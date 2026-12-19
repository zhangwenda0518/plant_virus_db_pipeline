#!/usr/bin/env python3
"""Deterministic deep-research reports over the plant virus knowledge base.

Pipeline (no LLM, no generation model):

    topic -> fixed outline -> per-section BM25 retrieval -> cited report

Each section is retrieved independently from the same BM25 knowledge base the
ask-endpoint uses (``kb.search``).  The "writer" only quotes or closely
paraphrases retrieved passages and attributes them to a numbered evidence
ledger; it never adds a claim that is not in the evidence.  When the optional
``web_evidence`` module is present (owned by another component), its results
are appended per section and marked ``kind="Web"``.  A missing/failing
``web_evidence`` module degrades the report to KB-only instead of failing.

Routes registered by :func:`register_research_routes` (nginx strips the public
``/knowledge`` prefix, so these are the upstream Flask paths):

    GET  /research                         self-contained HTML page
    POST /research/api                     JSON report
    POST /web_evidence/search_and_visit    proxy for the primer-side agent
    GET  /research/health                  readiness / degradation status
"""

import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import jsonify, request

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

__all__ = ["register_research_routes"]

# Runtime log: one JSONL line per generated report.  No secrets are written.
RESEARCH_LOG = Path(__file__).resolve().parent / "research_log.jsonl"
SSO_QUOTA_DB = os.environ.get("KNOWLEDGE_CHAT_DB", "/opt/plant_virus_db/knowledge_chats.db")
SSO_DAILY_RESEARCH = int(os.environ.get("PVDB_RAG_DAILY_RESEARCH", "30"))


def _sso_research_gate():
    user = pvdb_sso.current_user(request)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "rag_research",
                                      user["uid"], SSO_DAILY_RESEARCH)
    if not ok:
        return jsonify({"ok": False, "error": "daily research limit reached for this account",
                        "used": used, "limit": SSO_DAILY_RESEARCH}), 429
    return None

MAX_TOPIC_CHARS = 500
DEFAULT_SECTIONS = 4
MIN_SECTIONS = 3
MAX_SECTIONS = 5

KB_TOP_K = 6
KB_PER_DOC_LIMIT = 2
KB_EVIDENCE_PER_SECTION = 4
WEB_EVIDENCE_PER_SECTION = 2

QUOTE_CHARS = 300
EXCERPT_CHARS = 600

# Fixed planner.  Deterministic and domain-specific: the five questions a
# plant-virology reader expects answered for any virus/topic.
SECTION_PLAN = (
    ("Overview and taxonomy", "taxonomy family genus"),
    ("Hosts, vectors and transmission", "host vector transmission"),
    ("Symptoms, detection and primers", "symptoms detection primer"),
    ("Genetic diversity, evolution and epidemiology",
     "phylogeny recombination population"),
    ("Gaps and open questions", "research gaps"),
)

_CITATION_RE = re.compile(r"\[(\d{1,3})\]")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\"'])")


# ---------------------------------------------------------------------------
# small type/format helpers
# ---------------------------------------------------------------------------

def _as_text(value) -> str:
    """Render a scalar/list/dict value as text without raising."""
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _item_get(item, key, default=None):
    """Read ``key`` from a dict passage or an attribute-style passage."""
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _safe_float(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return round(f, 2)


def _coerce_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _clamp_sections(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_SECTIONS
    return max(MIN_SECTIONS, min(MAX_SECTIONS, n))


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_text(text, limit=None) -> str:
    """Collapse whitespace and drop Markdown heading lines.

    Headings in the shipped ICTV/DPV reports carry no prose value on their
    own; keeping them would make the report read like a table of contents.
    """
    t = _as_text(text)
    t = re.sub(r"^#{1,6}\s+.*$", "", t, flags=re.MULTILINE)
    # DPV figure captions arrive as Markdown images; they are not prose evidence.
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    if limit is not None and len(t) > limit:
        t = t[:limit]
    return t


def _sentences(text):
    text = _clean_text(text)
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_RE.split(text) if s.strip()]


def _clip(text, limit) -> str:
    text = _clean_text(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + " …"


def _excerpt(text, limit=EXCERPT_CHARS) -> str:
    """First one or two sentences of a passage, capped at ``limit`` chars."""
    sents = _sentences(text)
    if not sents:
        return _clip(text, limit)
    out = sents[0]
    for sent in sents[1:2]:
        if len(out) + 1 + len(sent) <= limit:
            out = out + " " + sent
        else:
            break
    return _clip(out, limit)


def _split_for_two(text, limit=EXCERPT_CHARS):
    """Split one passage into two paragraph-sized chunks, if possible."""
    sents = _sentences(text)
    if len(sents) >= 2:
        first = _clip(sents[0], limit // 2)
        rest = _clip(" ".join(sents[1:]), limit)
        if first and rest:
            return first, rest
    words = _clean_text(text).split()
    if len(words) >= 12:
        mid = len(words) // 2
        first = _clip(" ".join(words[:mid]), limit)
        rest = _clip(" ".join(words[mid:]), limit)
        if first and rest:
            return first, rest
    return None


# ---------------------------------------------------------------------------
# optional web evidence (owned by another module; imported lazily)
# ---------------------------------------------------------------------------

def _load_web_module():
    """Import ``web_evidence`` lazily; return None when unavailable."""
    try:
        import web_evidence  # noqa: PLC0415 - deliberately lazy/optional
        return web_evidence
    except Exception:
        return None


def _web_status() -> dict:
    mod = _load_web_module()
    if mod is None:
        return {"enabled": False, "available": False,
                "note": "web_evidence module unavailable"}
    status_fn = getattr(mod, "status", None)
    if callable(status_fn):
        try:
            value = status_fn()
        except Exception as exc:
            return {"enabled": False, "available": True,
                    "note": f"web_evidence.status() failed: {exc}"}
        if isinstance(value, dict):
            return value
        return {"enabled": bool(value), "available": True, "status": value}
    return {"enabled": None, "available": True,
            "note": "web_evidence.status() not implemented"}


def _call_web_search(module, query: str, goal: str) -> dict:
    """Run ``web_evidence.search_and_visit`` defensively. Never raises."""
    if module is None or not callable(getattr(module, "search_and_visit", None)):
        return {"enabled": False, "results": [],
                "note": "web_evidence module unavailable"}
    try:
        result = module.search_and_visit(query, goal=goal,
                                         top_k=WEB_EVIDENCE_PER_SECTION)
    except Exception as exc:
        return {"enabled": False, "results": [],
                "note": f"web evidence call failed: {exc}"}
    if not isinstance(result, dict):
        return {"enabled": False, "results": [],
                "note": "web evidence returned an invalid payload"}
    return result


# ---------------------------------------------------------------------------
# retrieval -> evidence
# ---------------------------------------------------------------------------

def _normalise_search_result(raw):
    """Accept list, tuple, dict-with-results, or object-with-results."""
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = raw.get("results") or raw.get("passages") or []
    raw = list(raw)
    return raw


def _kb_evidence(kb, query, warnings):
    """Return up to ``KB_EVIDENCE_PER_SECTION`` normalised KB evidence items."""
    try:
        try:
            raw = kb.search(query, top_k=KB_TOP_K,
                            per_doc_limit=KB_PER_DOC_LIMIT)
        except TypeError:
            # Older/custom KBs may not accept the keyword arguments.
            raw = kb.search(query)
    except Exception as exc:
        warnings.append(f"KB search failed: {exc}")
        return []

    items = []
    for passage in _normalise_search_result(raw):
        if len(items) >= KB_EVIDENCE_PER_SECTION:
            break
        text = _clean_text(_item_get(passage, "text"))
        if len(text) < 60:
            continue
        section = _as_text(_item_get(passage, "section"))
        if "figure" in section.lower() or "image" in section.lower():
            continue
        items.append({
            "kind": "KB",
            "source": _as_text(_item_get(passage, "source")) or "KB",
            "title": _as_text(_item_get(passage, "title")) or "Untitled",
            "section": _as_text(_item_get(passage, "section")),
            "text": text,
            "score": _safe_float(_item_get(passage, "score")),
            "url": "",
            "doi": _as_text(_item_get(passage, "doi")),
            "year": _as_text(_item_get(passage, "year")),
            "provider": "",
        })
    return items


def _web_evidence(module, query, goal, notes):
    """Return up to ``WEB_EVIDENCE_PER_SECTION`` normalised web evidence items."""
    result = _call_web_search(module, query, goal)
    if not result.get("enabled"):
        notes.append(_as_text(result.get("note")) or "web evidence unavailable")
        return []

    items = []
    for hit in result.get("results") or []:
        if len(items) >= WEB_EVIDENCE_PER_SECTION:
            break
        if not _item_get(hit, "ok", True):
            err = _as_text(_item_get(hit, "error"))
            if err and len(notes) < 3:
                notes.append(f"web result skipped: {err}")
            continue
        text = _clean_text(_item_get(hit, "summary") or
                           _item_get(hit, "evidence"))
        if not text:
            continue
        title = (_as_text(_item_get(hit, "title")) or
                 _as_text(_item_get(hit, "url")) or "Web result")
        items.append({
            "kind": "Web",
            "source": "Web",
            "title": title,
            "section": "",
            "text": text,
            "score": None,
            "url": _as_text(_item_get(hit, "url")),
            "doi": _as_text(_item_get(hit, "doi")),
            "year": _as_text(_item_get(hit, "year")),
            "provider": _as_text(_item_get(hit, "source")),
            "rational": _as_text(_item_get(hit, "rational")),
            "fetched_at": _as_text(_item_get(hit, "fetched_at")),
        })
    if not items and result.get("note"):
        notes.append(_as_text(result.get("note")))
    return items


def _collect_section(kb, index, title, query, topic, include_web, web_module,
                     warnings):
    notes = []
    kb_items = _kb_evidence(kb, query, warnings)
    web_items = []
    if include_web:
        web_items = _web_evidence(web_module, f"{topic} {title}", title, notes)
    else:
        notes.append("web evidence disabled by request")

    if not kb_items and not web_items:
        notes.append("no evidence retrieved")

    # De-duplicate notes while preserving their order.
    note = "; ".join(dict.fromkeys(n for n in notes if n))
    return {
        "index": index,
        "title": title,
        "query": query,
        "kb_items": kb_items,
        "web_items": web_items,
        "n_kb": len(kb_items),
        "n_web": len(web_items),
        "note": note,
    }


# ---------------------------------------------------------------------------
# evidence ledger + section prose
# ---------------------------------------------------------------------------

def _build_ledger(sections):
    """Assign a global [N] to every evidence item, in report order."""
    ledger, citations = [], []
    ref = 0
    for section in sections:
        for item in section["kb_items"] + section["web_items"]:
            ref += 1
            item["ref"] = ref
            entry = {
                "ref": ref,
                "kind": item["kind"],
                "source": item["source"],
                "title": item["title"],
                "section": item.get("section", ""),
                "report_section": section["title"],
                "score": item.get("score"),
                "url": item.get("url", ""),
                "doi": item.get("doi", ""),
                "quote": item["text"][:QUOTE_CHARS],
            }
            ledger.append(entry)
            citations.append({
                "ref": ref,
                "kind": item["kind"],
                "source": item["source"],
                "title": item["title"],
                "section": item.get("section", ""),
                "report_section": section["title"],
                "url": item.get("url", ""),
                "doi": item.get("doi", ""),
            })
    return ledger, citations


def _attribution(item) -> str:
    title = item.get("title") or "Untitled"
    if item.get("kind") == "Web":
        bits = [f'Web source "{title}"']
        if item.get("url"):
            bits.append(f"({item['url']})")
        if item.get("provider"):
            bits.append(f"via {item['provider']}")
        return " ".join(bits) + ": "
    source = item.get("source") or "KB"
    section = item.get("section")
    where = f', section "{section}"' if section else ""
    return f'{source} "{title}"{where}: '


def _section_paragraphs(section):
    """Compose 2-4 paragraphs from retrieved passages only.

    Every paragraph is ``attribution + verbatim excerpt + [N]``.  No fact is
    synthesised: the narrative glue is limited to attribution metadata and
    the citation marker.
    """
    items = section["kb_items"] + section["web_items"]
    if not items:
        return []

    paragraphs = []
    for item in items[:4]:
        excerpt = _excerpt(item["text"])
        if not excerpt:
            continue
        paragraphs.append(f"{_attribution(item)}{excerpt} [{item['ref']}]")

    extra = items[4:]
    if extra and paragraphs:
        refs = ", ".join(f"[{it['ref']}]" for it in extra)
        paragraphs[-1] += (f" Additional sources retrieved for this section: "
                          f"{refs}.")

    if len(paragraphs) == 1:
        split = _split_for_two(items[0]["text"])
        if split:
            first, rest = split
            paragraphs = [
                f"{_attribution(items[0])}{first} [{items[0]['ref']}]",
                f"{rest} [{items[0]['ref']}]",
            ]
        else:
            paragraphs.append(
                "Only one evidence passage was retrieved for this section, "
                "so it should be read as provisional."
            )
    return paragraphs[:4]


# ---------------------------------------------------------------------------
# rendering (Markdown + simple escaped HTML; no Markdown library)
# ---------------------------------------------------------------------------

def _md_cell(value) -> str:
    text = _as_text(value).replace("\\", "\\\\").replace("|", "\\|")
    return re.sub(r"\s+", " ", text).strip()


def _ledger_where(entry) -> str:
    if entry.get("url"):
        return entry["url"]
    if entry.get("doi"):
        return f"doi:{entry['doi']}"
    if entry.get("score") is not None:
        return f"{entry['score']:.2f}"
    return ""


def _open_question(topic, section_title) -> str:
    return (f'What primary literature or reference descriptions cover '
            f'"{section_title}" for "{topic}"?')


def _render_markdown(topic, sections, ledger, generated_at) -> str:
    lines = [f"# Deep research report: {topic}", ""]
    lines.append(f"Generated: {generated_at}")
    lines.append("")
    lines.append(
        "Deterministic report: every statement below is quoted from retrieved "
        "knowledge-base passages (and optional web evidence). [N] citations "
        "resolve to the evidence ledger at the end."
    )
    lines.append("")
    lines.append("## Outline")
    lines.append("")
    for i, section in enumerate(sections, start=1):
        lines.append(f"{i}. {section['title']}")
    lines.append("")

    for i, section in enumerate(sections, start=1):
        lines.append(f"## {i}. {section['title']}")
        lines.append("")
        lines.append(f"Retrieval query: `{section['query']}`")
        lines.append("")
        paragraphs = section["paragraphs"]
        if not paragraphs:
            lines.append("No evidence retrieved for this section.")
            lines.append("")
            lines.append(f"**Open question:** "
                         f"{_open_question(topic, section['title'])}")
            lines.append("")
        else:
            for paragraph in paragraphs:
                lines.append(paragraph)
                lines.append("")

    lines.append("## Evidence ledger")
    lines.append("")
    lines.append("| # | Kind | Source | Title | Section | Score / URL | Quote |")
    lines.append("|---|------|--------|-------|---------|-------------|-------|")
    for entry in ledger:
        lines.append(
            "| {ref} | {kind} | {source} | {title} | {section} | {where} | "
            "{quote} |".format(
                ref=entry["ref"],
                kind=_md_cell(entry["kind"]),
                source=_md_cell(entry["source"]),
                title=_md_cell(entry["title"]),
                section=_md_cell(entry["section"] or entry["report_section"]),
                where=_md_cell(_ledger_where(entry)),
                quote=_md_cell(entry["quote"]),
            )
        )
    lines.append("")
    return "\n".join(lines)


def _html_with_citations(text) -> str:
    """Escape text, then turn [N] markers into spans (input is untrusted)."""
    escaped = html.escape(_as_text(text))
    return _CITATION_RE.sub(r'<span class="cit">[\1]</span>', escaped)


def _render_html(topic, sections, ledger, generated_at) -> str:
    esc = html.escape
    parts = ['<article class="research-report">']
    parts.append(f"<h2>Deep research report: {esc(topic)}</h2>")
    parts.append(f'<p class="meta">Generated: {esc(generated_at)}</p>')
    parts.append("<h3>Outline</h3><ol>")
    for section in sections:
        parts.append(f"<li>{esc(section['title'])}</li>")
    parts.append("</ol>")

    for i, section in enumerate(sections, start=1):
        parts.append(f'<section class="rs-section" id="rs-sec-{i}">')
        parts.append(f"<h3>{i}. {esc(section['title'])}</h3>")
        paragraphs = section["paragraphs"]
        if not paragraphs:
            parts.append('<p class="rs-empty">No evidence retrieved for this '
                         'section.</p>')
            parts.append(
                f"<p><strong>Open question:</strong> "
                f"{esc(_open_question(topic, section['title']))}</p>")
        else:
            for paragraph in paragraphs:
                parts.append(f"<p>{_html_with_citations(paragraph)}</p>")
        parts.append("</section>")

    parts.append("<h3>Evidence ledger</h3>")
    parts.append('<table class="ledger"><thead><tr><th>#</th><th>Kind</th>'
                 '<th>Source</th><th>Title</th><th>Section</th>'
                 '<th>Score / URL</th><th>Quote</th></tr></thead><tbody>')
    for entry in ledger:
        parts.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "<td>{}</td><td>{}</td></tr>".format(
                entry["ref"],
                esc(entry["kind"]),
                esc(entry["source"]),
                esc(entry["title"]),
                esc(entry["section"] or entry["report_section"]),
                esc(_ledger_where(entry)),
                esc(entry["quote"]),
            )
        )
    parts.append("</tbody></table>")
    parts.append("</article>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# runtime log
# ---------------------------------------------------------------------------

def _write_log(entry) -> None:
    try:
        with open(RESEARCH_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # observability must never break a report


# ---------------------------------------------------------------------------
# HTTP handlers
# ---------------------------------------------------------------------------

def _research_report(get_kb):
    denied = _sso_research_gate()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}

    topic = _as_text(payload.get("topic")).strip()
    if not topic:
        return jsonify({"ok": False, "error": "topic is required"}), 400
    if len(topic) > MAX_TOPIC_CHARS:
        return jsonify({
            "ok": False,
            "error": f"topic must be at most {MAX_TOPIC_CHARS} characters",
        }), 400

    max_sections = _clamp_sections(payload.get("max_sections"))
    include_web = _coerce_bool(payload.get("include_web"), True)

    started = time.time()
    warnings = []

    try:
        kb = get_kb()
    except Exception as exc:
        return jsonify({
            "ok": False,
            "error": f"knowledge base unavailable: {exc}",
        }), 500

    web_module = None
    if include_web:
        web_module = _load_web_module()
        if web_module is None:
            warnings.append(
                "web_evidence module unavailable; report is KB-only")

    sections = []
    for index, (title, suffix) in enumerate(SECTION_PLAN[:max_sections],
                                           start=1):
        query = f"{topic} {suffix}"
        section = _collect_section(kb, index, title, query, topic,
                                   include_web, web_module, warnings)
        sections.append(section)

    # The ledger assigns the global [N] numbers first; paragraphs cite them.
    ledger, citations = _build_ledger(sections)
    for section in sections:
        section["paragraphs"] = _section_paragraphs(section)

    generated_at = _utc_now()
    report_md = _render_markdown(topic, sections, ledger, generated_at)
    report_html = _render_html(topic, sections, ledger, generated_at)

    kb_sources = {}
    stats_fn = getattr(kb, "stats", None)
    if callable(stats_fn):
        try:
            stats = stats_fn()
            if isinstance(stats, dict):
                kb_sources = stats
        except Exception as exc:
            warnings.append(f"kb.stats() failed: {exc}")

    sections_out = [{
        "title": section["title"],
        "query": section["query"],
        "n_kb": section["n_kb"],
        "n_web": section["n_web"],
        "note": section["note"],
    } for section in sections]

    result = {
        "ok": True,
        "topic": topic,
        "outline": [{"index": s["index"], "title": s["title"],
                     "query": s["query"]} for s in sections],
        "report_md": report_md,
        "report_html": report_html,
        "citations": citations,
        "evidence_ledger": ledger,
        "sections": sections_out,
        "generated_at": generated_at,
        "kb_sources": kb_sources,
        "warnings": warnings,
    }

    _write_log({
        "ts": generated_at,
        "topic": topic,
        "max_sections": max_sections,
        "include_web": include_web,
        "n_citations": len(citations),
        "n_kb": sum(s["n_kb"] for s in sections),
        "n_web": sum(s["n_web"] for s in sections),
        "duration_ms": int((time.time() - started) * 1000),
        "warnings_count": len(warnings),
    })
    return jsonify(result)


def _research_health(get_kb):
    kb_loaded = False
    kb_error = ""
    try:
        kb = get_kb()
        kb_loaded = bool(getattr(kb, "_loaded", False))
        stats_fn = getattr(kb, "stats", None)
        if not kb_loaded and callable(stats_fn):
            stats = stats_fn() or {}
            kb_loaded = bool(stats.get("loaded")) or bool(
                stats.get("total_docs"))
    except Exception as exc:
        kb_error = str(exc)

    payload = {
        "status": "ok",
        "web_evidence": _web_status(),
        "kb_loaded": kb_loaded,
    }
    if kb_error:
        payload["kb_error"] = kb_error
    return jsonify(payload)


def _web_evidence_proxy():
    denied = _sso_research_gate()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    query = _as_text(payload.get("query")).strip()
    if not query:
        return jsonify({"ok": False, "error": "query is required"}), 400
    if len(query) > MAX_TOPIC_CHARS:
        return jsonify({
            "ok": False,
            "error": f"query must be at most {MAX_TOPIC_CHARS} characters",
        }), 400

    goal = _as_text(payload.get("goal")).strip()[:MAX_TOPIC_CHARS] or query
    try:
        top_k = int(payload.get("top_k", 3))
    except (TypeError, ValueError):
        top_k = 3
    top_k = max(1, min(10, top_k))

    module = _load_web_module()
    if module is None or not callable(getattr(module, "search_and_visit",
                                              None)):
        return jsonify({
            "enabled": False,
            "query": query,
            "goal": goal,
            "note": "web_evidence module unavailable",
            "results": [],
        })

    try:
        result = module.search_and_visit(query, goal=goal, top_k=top_k)
    except Exception as exc:
        return jsonify({
            "enabled": False,
            "query": query,
            "goal": goal,
            "note": f"web evidence call failed: {exc}",
            "results": [],
        })

    if not isinstance(result, dict):
        return jsonify({
            "enabled": False,
            "query": query,
            "goal": goal,
            "note": "web evidence returned an invalid payload",
            "results": [],
        })

    result.setdefault("enabled", True)
    result.setdefault("query", query)
    result.setdefault("goal", goal)
    result.setdefault("results", [])
    return jsonify(result)


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------

def register_research_routes(app, get_kb) -> None:
    """Attach the research routes to ``app`` exactly once.

    ``get_kb`` is a zero-argument callable returning the knowledge base (in
    production ``lambda: _init_kb()``).  Registration is idempotent so an
    application import (gunicorn ``api_server:app``) and a test import of the
    same module cannot double-register the endpoints.
    """
    if "research_page" in getattr(app, "view_functions", {}):
        return

    app.add_url_rule(
        "/research", "research_page",
        lambda: _research_page(), methods=["GET"])
    app.add_url_rule(
        "/research/api", "research_report",
        lambda: _research_report(get_kb), methods=["POST"])
    app.add_url_rule(
        "/research/health", "research_health",
        lambda: _research_health(get_kb), methods=["GET"])
    app.add_url_rule(
        "/web_evidence/search_and_visit", "web_evidence_proxy",
        lambda: _web_evidence_proxy(), methods=["POST"])


# ---------------------------------------------------------------------------
# self-contained page (public URL is /knowledge/research)
# ---------------------------------------------------------------------------

PAGE = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title data-i18n="Research Report · PVDP|深度研究报告 · PVDP">Research Report · PVDP</title>
<link rel="canonical" href="http://39.106.101.94/knowledge/research">
<style>
:root{--ink:#134e6f;--accent:#1f6fa9;--line:#e0e6eb;--muted:#5d6b7a;--bg:#f4f7f9}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:#1c2833;line-height:1.6}
.hero{background:linear-gradient(135deg,#134e6f 0%,#1a5276 45%,#1f6fa9 100%);color:#fff;padding:28px 24px 24px}
.hero .in,.wrap{max-width:1100px;margin:0 auto}
.hero h1{margin:0;font-size:24px;letter-spacing:.2px}
.hero p{margin:8px 0 0;opacity:.88;font-size:13px;max-width:900px}
.wrap{padding:22px 18px 40px}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin-bottom:18px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.field{margin-bottom:14px}
label{display:block;font-size:12px;font-weight:600;color:var(--muted);margin-bottom:6px;letter-spacing:.02em}
input[type=text],select{width:100%;max-width:560px;padding:9px 11px;border:1px solid #cfd8df;border-radius:7px;font-size:14px;background:#fff;color:#1c2833}
.row{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end}
.row .field{margin-bottom:0}
button{padding:9px 18px;border:0;border-radius:7px;background:var(--ink);color:#fff;font-size:14px;cursor:pointer;font-family:inherit}
button:disabled{opacity:.55;cursor:default}
button.ghost{background:#fff;color:var(--ink);border:1px solid var(--ink)}
#status{font-size:13px;color:var(--muted);min-height:20px;margin:14px 0 0}
.research-report{background:#fff;border:1px solid var(--line);border-radius:10px;padding:22px 26px;margin-top:16px;overflow-x:auto;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.research-report h2{margin:0 0 4px;font-size:20px;color:var(--ink)}
.research-report .meta{color:var(--muted);font-size:12px;margin:0 0 16px}
.research-report h3{font-size:16px;margin:22px 0 8px;color:var(--ink)}
.research-report p{margin:0 0 10px;font-size:14px}
.research-report .rs-empty{color:#8a6d1f;background:#fdf7e3;border:1px solid #f0e2b6;border-radius:6px;padding:8px 10px}
.research-report .cit{color:var(--accent);font-weight:600;font-size:12px;white-space:nowrap}
table.ledger{width:100%;border-collapse:collapse;font-size:12px;margin-top:6px}
table.ledger th,table.ledger td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
table.ledger th{background:#f1f5f8;font-weight:600;color:var(--muted)}
table.ledger td:last-child{max-width:360px;word-break:break-word}
table.ledger td:nth-child(1){width:34px;text-align:right}
footer{max-width:1100px;margin:0 auto;padding:0 18px 30px;color:var(--muted);font-size:12px}
footer a{color:var(--accent)}
@media(max-width:640px){.hero h1{font-size:20px}.research-report{padding:16px}}
</style>
</head>
<body>
<script src="/lib/site-nav.js?v=14"></script>

<div class="hero"><div class="in">
<h1 data-i18n="Research Report|深度研究报告">Research Report</h1>
<p data-i18n="Create a report from knowledge base passages and optional web sources. The report lists numbered citations and can be saved as Markdown. No language model is used.|根据知识库片段和可选的网络来源整理报告。报告含编号引文，可保存为 Markdown，全程不调用大语言模型。">Create a report from knowledge base passages and optional web sources. The report lists numbered citations and can be saved as Markdown. No language model is used.</p>
</div></div>

<div class="wrap">
<form class="card" id="rf">
  <div class="field">
    <label for="topic" data-i18n="Topic|研究主题">Topic</label>
    <input type="text" id="topic" maxlength="500" autocomplete="off" placeholder="Enter a research topic" data-i18n-ph="Enter a research topic|请输入研究主题">
  </div>
  <div class="row">
    <div class="field">
      <label for="maxs" data-i18n="Sections|章节数">Sections</label>
      <select id="maxs">
        <option value="3">3</option>
        <option value="4" selected>4</option>
        <option value="5">5</option>
      </select>
    </div>
    <div class="field" style="padding-bottom:9px">
      <label style="display:flex;align-items:center;gap:7px;margin:0;font-weight:500;color:#1c2833;font-size:13px">
        <input type="checkbox" id="web" checked> <span data-i18n="Include web evidence|包含网络证据">Include web evidence</span>
      </label>
    </div>
    <div class="field">
      <button type="submit" id="go" data-i18n="Generate report|生成报告">Generate report</button>
    </div>
    <div class="field">
      <button type="button" id="dl" class="ghost" disabled data-i18n="Download Markdown|下载 Markdown">Download Markdown</button>
    </div>
  </div>
  <p id="status" role="status"></p>
</form>
<div id="out"></div>
</div>

<footer><span data-i18n="Plant Virus Knowledge Base|植物病毒知识库">Plant Virus Knowledge Base</span> · <a href="/knowledge/" data-i18n="Ask the knowledge base|知识库问答">Ask the knowledge base</a></footer>

<script>
(function(){
  var form=document.getElementById('rf'),topicEl=document.getElementById('topic'),
      maxEl=document.getElementById('maxs'),webEl=document.getElementById('web'),
      btn=document.getElementById('go'),dl=document.getElementById('dl'),
      out=document.getElementById('out'),statusEl=document.getElementById('status'),
      last=null;
  var statusCopy=null;
  function paintStatus(){
    if(statusCopy)statusEl.textContent=document.documentElement.lang.indexOf('zh')===0?statusCopy[1]:statusCopy[0];
  }
  function setStatus(en,zh){statusCopy=[en,zh||en];paintStatus();}
  document.addEventListener('pvdb:langchange',paintStatus);
  form.addEventListener('submit',function(e){
    e.preventDefault();
    var topic=topicEl.value.trim();
    if(!topic){setStatus('Please enter a topic.','请输入研究主题。');topicEl.focus();return;}
    var body={topic:topic,max_sections:parseInt(maxEl.value,10),include_web:webEl.checked};
    btn.disabled=true;dl.disabled=true;last=null;out.innerHTML='';
    setStatus('Retrieving evidence and composing report…','正在检索证据并生成报告…');
    fetch('/knowledge/research/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
      .then(function(r){return r.json().then(function(d){return {status:r.status,data:d};}).catch(function(){return {status:r.status,data:{}};});})
      .then(function(res){
        btn.disabled=false;
        var d=res.data||{};
        if(res.status!==200||!d.ok){var reason=(d&&d.error)||('HTTP '+res.status);setStatus('Error: '+reason,'错误：'+reason);return;}
        last=d;
        setStatus('Report ready: '+d.sections.length+' sections, '+d.citations.length+' citations'+
          (d.warnings&&d.warnings.length?' · warnings: '+d.warnings.length:'')+'.',
          '报告已生成：'+d.sections.length+' 节，'+d.citations.length+' 条引用'+
          (d.warnings&&d.warnings.length?'，'+d.warnings.length+' 条提醒':'')+'。');
        out.innerHTML=d.report_html; /* server-generated and HTML-escaped */
        dl.disabled=false;
      })
      .catch(function(err){btn.disabled=false;setStatus('Network error: '+err.message,'网络错误：'+err.message);});
  });
  dl.addEventListener('click',function(){
    if(!last||!last.report_md)return;
    var blob=new Blob([last.report_md],{type:'text/markdown;charset=utf-8'});
    var a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download='research-report.md';
    document.body.appendChild(a);a.click();
    setTimeout(function(){URL.revokeObjectURL(a.href);if(a.parentNode)a.parentNode.removeChild(a);},1000);
  });
  topicEl.addEventListener('keydown',function(e){
    if(e.key==='Enter'){e.preventDefault();if(form.requestSubmit){form.requestSubmit();}else{form.dispatchEvent(new Event('submit',{cancelable:true}));}}
  });
})();
</script>
</body>
</html>
'''


def _research_page():
    return PAGE
