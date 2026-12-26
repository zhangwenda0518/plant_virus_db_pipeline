# -*- coding: utf-8 -*-
"""Result export + lightweight visualization for PVDB analysis tasks.

One module renders the same structured result (`blocks.json` / the Analyze
`/result` payload) into:

* ``markdown`` — cited, human-readable report with tables and the Newick tree;
* ``html``     — a self-contained styled report (inline CSS + SVG tree, no JS);
* ``csv`` / ``tsv`` — the per-sequence summary rows;
* ``json``     — the full result payload plus task metadata;
* ``svg``      — the phylogenetic tree preview alone.

All values are escaped; previews are bounded (``max_rows``) while the complete
artifacts stay available through the task download links.  Usable from the MCP
tool ``export_task_result`` and as a CLI::

    python -m agent_runtime.export --input blocks.json --format html --out report.html
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

MAX_ROWS_DEFAULT = 20
RETENTION_NOTE = ("Preview rows are bounded; download the complete job bundle "
                  "(summary.tsv / blocks.json / orfs.tsv / download.zip) for all records.")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _esc(value: Any) -> str:
    if value is None:
        return "—"
    return html.escape(str(value), quote=True)


def _short(value: Any, limit: int = 160) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _num(value: Any, digits: int = 2) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            if math.isnan(value) or math.isinf(value):
                return "—"
            if value.is_integer():
                return str(int(value))
            return ("%." + str(digits) + "f") % value
        return str(value)
    return _esc(value)


# ---------------------------------------------------------------------------
# Generic table helpers
# ---------------------------------------------------------------------------

_COL_PRIORITY = ("query_id", "accession", "species_ictv", "species_ncbi", "family",
                 "genus", "status", "confidence", "best_accession", "name", "id",
                 "task_id", "search_id", "iso3", "pair_id", "orf_id")


def _columns(rows: Sequence[Dict[str, Any]], columns: Optional[Sequence[str]] = None,
             max_cols: int = 12) -> List[str]:
    if columns:
        return [str(c) for c in columns]
    if rows and isinstance(rows[0], dict):
        keys = [str(c) for c in rows[0].keys()]
        def rank(item: Tuple[int, str]):
            idx, key = item
            low = key.lower()
            for pi, pref in enumerate(_COL_PRIORITY):
                if low == pref or low.startswith(pref + "_"):
                    return (0, pi, idx)
            return (1, 0, idx)
        ordered = [k for _, k in sorted(((rank((i, k)), k) for i, k in enumerate(keys)))]
        return ordered[:max_cols]
    return []


def rows_to_delimited(rows: Sequence[Dict[str, Any]], *, columns: Optional[Sequence[str]] = None,
                      delimiter: str = ",") -> str:
    cols = _columns(rows, columns, max_cols=200)
    if not cols:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(cols)
    for row in rows:
        if not isinstance(row, dict):
            row = {"value": row}
        writer.writerow(["" if row.get(c) is None else row.get(c) for c in cols])
    return buf.getvalue()


def rows_to_markdown(rows: Sequence[Dict[str, Any]], *, columns: Optional[Sequence[str]] = None,
                     max_rows: Optional[int] = None, max_cols: int = 12) -> str:
    cols = _columns(rows, columns, max_cols=max_cols)
    if not cols:
        return "_(no rows)_\n"
    def cell(v: Any) -> str:
        if v is None:
            return "—"
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        return str(v).replace("|", "\\|").replace("\n", " ")
    lines = ["| " + " | ".join(cols) + " |",
             "| " + " | ".join("---" for _ in cols) + " |"]
    shown = rows if max_rows is None else list(rows)[:max_rows]
    for row in shown:
        if not isinstance(row, dict):
            row = {"value": row}
        lines.append("| " + " | ".join(cell(row.get(c)) for c in cols) + " |")
    return "\n".join(lines) + "\n"


def _rows_to_html_table(rows: Sequence[Dict[str, Any]], *, columns: Optional[Sequence[str]] = None,
                        max_rows: Optional[int] = None, numeric_cols: Optional[Sequence[str]] = None,
                        bar_col: Optional[str] = None, max_cols: int = 14) -> str:
    cols = _columns(rows, columns, max_cols=max_cols)
    if not cols:
        return '<p class="muted">No rows.</p>'
    numeric = set(numeric_cols or [])
    shown = list(rows) if max_rows is None else list(rows)[:max_rows]
    max_bar = 0.0
    if bar_col:
        for r in rows:
            try:
                max_bar = max(max_bar, float((r or {}).get(bar_col) or 0))
            except (TypeError, ValueError):
                continue
    out = ['<div class="table-wrap"><table><thead><tr>']
    for c in cols:
        cls = ' class="num"' if c in numeric else ""
        out.append("<th%s>%s</th>" % (cls, _esc(c)))
    out.append("</tr></thead><tbody>")
    for row in shown:
        if not isinstance(row, dict):
            row = {"value": row}
        out.append("<tr>")
        for c in cols:
            v = row.get(c)
            cls = ' class="num"' if c in numeric else ""
            if bar_col and c == bar_col and max_bar > 0:
                try:
                    pct = max(0.0, min(100.0, 100.0 * float(v or 0) / max_bar))
                except (TypeError, ValueError):
                    pct = 0.0
                out.append(
                    '<td class="barcell"><span class="barnum">%s</span>'
                    '<span class="bar"><i style="width:%.1f%%"></i></span></td>' % (_num(v), pct))
            else:
                out.append("<td%s>%s</td>" % (cls, _num(v) if isinstance(v, (int, float, bool)) or v is None else _esc(_short(v, 220))))
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


# ---------------------------------------------------------------------------
# Newick -> SVG (lightweight rectangular phylogram)
# ---------------------------------------------------------------------------

class _NNode:
    __slots__ = ("name", "length", "children")

    def __init__(self) -> None:
        self.name = ""
        self.length = 0.0
        self.children: List["_NNode"] = []


def parse_newick(text: str) -> _NNode:
    s = str(text or "").strip()
    if not s:
        raise ValueError("empty Newick")
    s = s.rstrip(";").strip()
    idx = 0
    n = len(s)

    def skip_ws() -> None:
        nonlocal idx
        while idx < n and s[idx].isspace():
            idx += 1

    def parse_subtree() -> _NNode:
        nonlocal idx
        skip_ws()
        node = _NNode()
        if idx < n and s[idx] == "(":
            idx += 1
            while True:
                node.children.append(parse_subtree())
                skip_ws()
                if idx < n and s[idx] == ",":
                    idx += 1
                    continue
                if idx < n and s[idx] == ")":
                    idx += 1
                    break
                raise ValueError("malformed Newick near position %d" % idx)
        skip_ws()
        start = idx
        while idx < n and s[idx] not in ":,();":
            idx += 1
        node.name = s[start:idx].strip().strip("'\"")
        skip_ws()
        if idx < n and s[idx] == ":":
            idx += 1
            skip_ws()
            start = idx
            while idx < n and s[idx] not in ",();":
                idx += 1
            try:
                node.length = max(0.0, float(s[start:idx].strip()))
            except ValueError:
                node.length = 0.0
        return node

    root = parse_subtree()
    skip_ws()
    if idx < n:
        raise ValueError("unexpected trailing Newick text")
    return root


def newick_to_svg(newick: str, *, width: int = 760, height: Optional[int] = None,
                  title: str = "Phylogenetic tree") -> str:
    """Render a compact rectangular phylogram; returns standalone SVG markup."""
    try:
        root = parse_newick(newick)
    except Exception as exc:  # noqa: BLE001 - preview must never crash the report
        w = int(width)
        h = int(height or 90)
        msg = html.escape("Tree preview unavailable: %s" % str(exc)[:120])
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                'viewBox="0 0 %d %d" role="img" aria-label="%s">'
                '<rect width="100%%" height="100%%" fill="#f8fbfd"/>'
                '<text x="16" y="%d" font-size="12" fill="#6b7b87" '
                'font-family="system-ui,sans-serif">%s</text></svg>'
                % (w, h, w, h, html.escape(title), h // 2 + 4, msg))

    leaves: List[_NNode] = []
    depths: Dict[int, Tuple[float, int]] = {}

    def walk(node: _NNode, cum: float, depth: int) -> None:
        cur = cum + node.length
        depths[id(node)] = (cur, depth)
        if not node.children:
            leaves.append(node)
            return
        for ch in node.children:
            walk(ch, cur, depth + 1)

    walk(root, 0.0, 0)
    max_cum = max((depths[id(leaf)][0] for leaf in leaves), default=0.0)
    max_depth = max((depths[id(leaf)][1] for leaf in leaves), default=1)
    w = int(width)
    h = int(height or max(220, min(520, 46 + len(leaves) * 24)))
    left, top, bottom, label_room = 18.0, 26.0, 22.0, 230.0
    plot_w = max(80.0, w - left - label_room)
    plot_h = max(40.0, h - top - bottom)
    step = plot_h / max(1, len(leaves))
    y_pos: Dict[int, float] = {}
    x_pos: Dict[int, float] = {}

    for i, leaf in enumerate(leaves):
        y_pos[id(leaf)] = top + step * (i + 0.5)
        cum, depth = depths[id(leaf)]
        if max_cum > 0:
            x_pos[id(leaf)] = left + plot_w * (cum / max_cum)
        else:
            x_pos[id(leaf)] = left + plot_w * (depth / max(1, max_depth))

    # internal nodes: x from cumulative distance; y = mean of children
    def layout(node: _NNode) -> float:
        if not node.children:
            return y_pos[id(node)]
        ys = [layout(ch) for ch in node.children]
        y_pos[id(node)] = sum(ys) / len(ys)
        cum, depth = depths[id(node)]
        if max_cum > 0:
            x_pos[id(node)] = left + plot_w * (cum / max_cum)
        else:
            x_pos[id(node)] = left + plot_w * (depth / max(1, max_depth))
        return y_pos[id(node)]

    layout(root)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
        'role="img" aria-labelledby="tree-title tree-desc" font-family="system-ui,-apple-system,Segoe UI,sans-serif">'
        % (w, h, w, h),
        '<title id="tree-title">%s</title>' % html.escape(title),
        '<desc id="tree-desc">Exploratory neighbor-joining tree drawn as a rectangular phylogram. '
        'Query tips are highlighted; branch lengths are Newick distances.</desc>',
        '<rect width="100%" height="100%" rx="10" fill="#f7fafc" stroke="#e1e9ef"/>',
        '<text x="16" y="18" font-size="11" font-weight="700" fill="#1a5276">%s</text>' % html.escape(title),
    ]
    edge_color = "#6b8ea3"

    def draw(node: _NNode) -> None:
        x = x_pos[id(node)]
        y = y_pos[id(node)]
        if node.children:
            child_ys = [y_pos[id(c)] for c in node.children]
            parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1.1"/>'
                         % (x, min(child_ys), x, max(child_ys), edge_color))
            for ch in node.children:
                cx, cy = x_pos[id(ch)], y_pos[id(ch)]
                parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1.1"/>'
                             % (x, cy, cx, cy, edge_color))
                draw(ch)
        else:
            is_query = "query" in node.name.lower()
            color = "#b45309" if is_query else "#1a5276"
            parts.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s"/>' % (x, y, color))
            label = _short(node.name or "tip", 36)
            weight = ' font-weight="700"' if is_query else ""
            parts.append('<text x="%.1f" y="%.1f" font-size="10.5" fill="%s"%s>%s</text>'
                         % (x + 8, y + 3.5, color, weight, html.escape(label)))

    draw(root)
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Report content helpers (Analyze end_to_end payload)
# ---------------------------------------------------------------------------

def _summary_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    rows = summary.get("rows")
    if isinstance(rows, list) and rows:
        return [r for r in rows if isinstance(r, dict)]
    seqs = payload.get("sequences")
    if isinstance(seqs, list):
        return [r for r in seqs if isinstance(r, dict)]
    return []


def _block(payload: Dict[str, Any], name: str) -> Dict[str, Any]:
    blocks = payload.get("blocks") if isinstance(payload.get("blocks"), dict) else {}
    value = blocks.get(name)
    return value if isinstance(value, dict) else {}


def _collect_highlights(payload: Dict[str, Any]) -> Dict[str, Any]:
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    cls = _block(payload, "classification")
    hv = _block(payload, "host_vector")
    identity = _block(payload, "identity")
    health = _block(payload, "symptoms")
    quarantine = _block(payload, "quarantine")
    primers = _block(payload, "primers")
    annotation = _block(payload, "annotation")
    phylogeny = _block(payload, "phylogeny")
    return {
        "summary": summary,
        "best_hit": cls.get("best_hit") if isinstance(cls.get("best_hit"), dict) else {},
        "identity_hits": identity.get("top_hits") if isinstance(identity.get("top_hits"), list) else [],
        "hosts": hv.get("hosts") if isinstance(hv.get("hosts"), list) else [],
        "vectors": hv.get("vectors") if isinstance(hv.get("vectors"), list) else [],
        "transmission": hv.get("transmission") if isinstance(hv.get("transmission"), list) else [],
        "diseases": health.get("diseases") if isinstance(health.get("diseases"), list) else [],
        "quarantine": quarantine.get("rows") if isinstance(quarantine.get("rows"), list) else [],
        "jurisdictions": quarantine.get("jurisdictions") if isinstance(quarantine.get("jurisdictions"), list) else [],
        "primers": primers.get("rows") if isinstance(primers.get("rows"), list) else [],
        "orfs": annotation.get("orfs") if isinstance(annotation.get("orfs"), list) else [],
        "phylogeny": phylogeny,
        "sources": payload.get("sources") if isinstance(payload.get("sources"), list) else [],
        "manifest": payload.get("manifest") if isinstance(payload.get("manifest"), dict) else {},
    }


def _md_table(rows: Sequence[Dict[str, Any]], columns: Sequence[str], max_rows: int = 12) -> str:
    return rows_to_markdown(rows, columns=list(columns), max_rows=max_rows, max_cols=len(columns))


# ---------------------------------------------------------------------------
# Markdown report
# ---------------------------------------------------------------------------

def render_markdown_report(payload: Dict[str, Any], *, task: Optional[Dict[str, Any]] = None,
                           max_rows: int = MAX_ROWS_DEFAULT) -> str:
    payload = payload if isinstance(payload, dict) else {"result": payload}
    task = task if isinstance(task, dict) else {}
    h = _collect_highlights(payload)
    title = payload.get("title") or task.get("title") or task.get("instructions") or "PVDB analysis report"
    lines: List[str] = ["# PVDB analysis report — %s" % _short(title, 120), ""]
    meta = [
        ("task_id", task.get("task_id") or payload.get("task_id")),
        ("job_id", task.get("job_id") or task.get("provider_job_id") or payload.get("job_id")),
        ("data_version", payload.get("data_version")),
        ("engine_version", payload.get("engine_version")),
        ("generated", payload.get("generated")),
        ("schema", payload.get("schema")),
        ("primary_query_id", payload.get("primary_query_id") or h["summary"].get("primary_query_id")),
    ]
    for key, value in meta:
        if value not in (None, ""):
            lines.append("- **%s**: `%s`" % (key, value))
    lines.append("- Exported: %s" % _now_iso())
    lines.append("")

    s = h["summary"]
    if not s and not any(payload.get("blocks") or {}):
        lines += ["## Result", "",
                  "```json",
                  json.dumps(payload.get("result", payload), ensure_ascii=False, indent=2, default=str)[:6000],
                  "```", ""]
        deliverables = payload.get("deliverables")
        if isinstance(deliverables, list) and deliverables:
            lines.append(rows_to_markdown([d for d in deliverables if isinstance(d, dict)],
                                          columns=["name", "url"], max_rows=20))
            lines.append("")
    if s:
        lines += ["## Summary", "",
                  "- Sequences: %s · classified: %s · uncertain: %s · total nt: %s" % (
                      s.get("n_sequences", "—"), s.get("n_classified", "—"),
                      s.get("n_uncertain", "—"), s.get("total_nt", "—")), ""]
        rows = _summary_rows(payload)
        if rows:
            lines.append(rows_to_markdown(rows, max_rows=max_rows, max_cols=20))
            lines.append("")

    if h["best_hit"] or h["identity_hits"]:
        lines += ["## Classification & closest hits", ""]
        if h["best_hit"]:
            lines.append("**Best hit:** `%s` · %s · %s / %s · confidence %s · containment %s · identity %s%%" % (
                h["best_hit"].get("accession", "—"), h["best_hit"].get("species_ictv") or h["best_hit"].get("species") or "—",
                h["best_hit"].get("family", "—"), h["best_hit"].get("genus", "—"),
                h["best_hit"].get("confidence", "—"),
                _num(h["best_hit"].get("kmer_containment")),
                _num(h["best_hit"].get("aligned_identity_pct"))))
            lines.append("")
        if h["identity_hits"]:
            lines.append(rows_to_markdown(h["identity_hits"], columns=[
                "accession", "species", "containment", "jaccard", "aligned_identity_pct"], max_rows=10))
            lines.append("")

    hv_cols = ["name", "count", "source"] if h["hosts"] else []
    if h["hosts"] or h["vectors"] or h["transmission"]:
        hv = _block(payload, "host_vector")
        lines += ["## Hosts, vectors & transmission", "",
                  "- Hosts: %s · vectors: %s · transmission rows: %s" % (
                      hv.get("n_hosts", len(h["hosts"])), hv.get("n_vectors", len(h["vectors"])),
                      hv.get("n_transmission", len(h["transmission"]))), ""]
        if h["hosts"]:
            lines.append("**Top hosts**")
            lines.append("")
            lines.append(rows_to_markdown(h["hosts"], columns=hv_cols, max_rows=10))
            lines.append("")
        if h["vectors"]:
            lines.append("**Vectors:** " + ", ".join(str(v) for v in h["vectors"][:15]))
            lines.append("")
        if h["transmission"]:
            lines.append(rows_to_markdown(h["transmission"], columns=["vector", "host", "mode", "evidence_doi"], max_rows=8))
            lines.append("")

    if h["diseases"]:
        lines += ["## Diseases & symptoms", ""]
        lines.append(rows_to_markdown(
            [{"id": d.get("id"), "name": d.get("name"), "evidence_status": d.get("evidence_status"),
              "symptoms": "; ".join(str(x) for x in (d.get("symptoms") or []))} for d in h["diseases"]],
            columns=["id", "name", "evidence_status", "symptoms"], max_rows=10))
        lines.append("")
    if h["quarantine"] or h["jurisdictions"]:
        lines += ["## Quarantine / regulatory", "",
                  "- Jurisdictions: %s" % (", ".join(map(str, h["jurisdictions"])) or "—"), ""]
        if h["quarantine"]:
            lines.append(rows_to_markdown(h["quarantine"], columns=["iso3", "name", "status_group", "status_raw"],
                                          max_rows=10))
            lines.append("")
    if h["primers"]:
        pr = _block(payload, "primers")
        lines += ["## Detection primers", "",
                  "- Pairs: %s · rows: %s" % (pr.get("n_pairs", "—"), pr.get("n_rows", "—")), ""]
        lines.append(rows_to_markdown(h["primers"], columns=["pair_id", "type", "fwd", "rev"], max_rows=8))
        lines.append("")
    if h["orfs"]:
        ann = _block(payload, "annotation")
        lines += ["## ORF prediction", "",
                  "- ORFs: %s (returned %s; min length %s nt)" % (
                      ann.get("n_orfs", "—"), ann.get("n_returned", len(h["orfs"])),
                      ann.get("min_length_nt", "—")), ""]
        lines.append(rows_to_markdown(h["orfs"], columns=[
            "orf_id", "strand", "start", "end", "length_nt", "length_aa"], max_rows=12))
        lines.append("")
    phylo = h["phylogeny"]
    if phylo.get("newick"):
        lines += ["## Phylogeny (exploratory)", "",
                  "- Method: %s" % _short(phylo.get("method") or "—", 240),
                  "- Tips: %s" % phylo.get("n_tips", "—"), ""]
        if phylo.get("note"):
            lines += ["_%s_" % _short(phylo["note"], 300), ""]
        lines += ["```newick", str(phylo.get("newick")), "```", ""]
    if h["sources"] or h["manifest"]:
        lines += ["## Sources & provenance", ""]
        sources = h["sources"] or (h["manifest"].get("datasets") if isinstance(h["manifest"], dict) else []) or []
        if sources:
            lines.append(rows_to_markdown(sources, columns=["dataset", "layer", "n", "version"], max_rows=20))
            lines.append("")
    n_uncertain = h["summary"].get("n_uncertain")
    if n_uncertain:
        lines += ["## Uncertain sequences", "",
                  "- %s sequence(s) were flagged uncertain; see `uncertain/reasons.json` and `uncertain/unclassified.fasta` in the job bundle." % n_uncertain, ""]
    lines += ["---",
              "_Similarity-based exploratory analysis output, not a diagnostic conclusion. "
              "Data version %s; cite the dataset id and retrieval date._" % (payload.get("data_version") or "unknown"),
              ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HTML report (self-contained, inline CSS + SVG)
# ---------------------------------------------------------------------------

_REPORT_CSS = """
:root{--bg:#f1f6f4;--card:#fff;--ink:#12261c;--body:#3d4f45;--muted:#6b7f75;--line:#dce6df;
--deep:#134e6f;--green:#1f6b4a;--green-l:#e8f3ec;--amber:#8a5a00;--amber-l:#fbf0dc;--mono:ui-monospace,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.55}
.hero{background:linear-gradient(135deg,#0e3b53 0%,#134e6f 48%,#1f6b4a 100%);color:#fff;padding:28px 24px 24px}
.hero-in{max-width:1120px;margin:0 auto}
.eyebrow{font-size:10px;letter-spacing:.16em;text-transform:uppercase;font-weight:800;color:#9ed8b6;margin-bottom:8px}
h1{font-size:clamp(20px,3vw,28px);margin:0 0 8px;line-height:1.22}
.badges{display:flex;gap:7px;flex-wrap:wrap;margin-top:12px}
.badge{font-size:11px;font-weight:700;background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.22);border-radius:999px;padding:3px 10px}
.wrap{max-width:1120px;margin:0 auto;padding:20px 20px 40px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin:0 0 14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;box-shadow:0 1px 3px rgba(20,60,34,.05);margin:0 0 14px}
.card.inline{margin:0}
.card h2{margin:0 0 8px;font-size:14.5px;color:var(--deep)}
.card h3{margin:12px 0 5px;font-size:12.5px;color:var(--green)}
.muted{color:var(--muted);font-size:11.5px}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin:0 0 14px}
.metric{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.metric b{display:block;font-size:20px;color:var(--deep);line-height:1.2;font-variant-numeric:tabular-nums}
.metric span{font-size:10.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;font-weight:700}
.table-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:10px;margin:8px 0}
table{border-collapse:collapse;width:100%;font-size:12px}
th,td{padding:6px 9px;text-align:left;border-bottom:1px solid #edf2ee;vertical-align:top}
th{background:#f4f9f6;font-size:10.5px;text-transform:uppercase;letter-spacing:.03em;color:#3b5648;font-weight:800;white-space:nowrap}
tr:last-child td{border-bottom:none}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.barcell{position:relative;min-width:120px}
.barnum{font-variant-numeric:tabular-nums;font-weight:700;margin-right:6px}
.bar{display:inline-block;width:70px;height:6px;background:#e8f0eb;border-radius:4px;vertical-align:middle;overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,#1f6b4a,#4aa37a);border-radius:4px}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0}
.chip{font-size:11px;font-weight:600;background:var(--green-l);border:1px solid #cfe3d5;border-radius:999px;padding:2px 9px;color:#21553c}
.pill{display:inline-block;font-size:10px;font-weight:800;border-radius:999px;padding:2px 8px;text-transform:uppercase;letter-spacing:.03em}
.pill.ok{background:#e5f3ea;color:#17553a}.pill.warn{background:var(--amber-l);color:var(--amber)}.pill.bad{background:#fbe5e5;color:#9b2c2c}
pre{font-family:var(--mono);font-size:11px;line-height:1.55;background:#0f2a20;color:#d7f0e1;border-radius:9px;padding:10px 12px;overflow-x:auto;white-space:pre-wrap;word-break:break-all}
details summary{cursor:pointer;font-size:12px;color:var(--deep);font-weight:700;margin-top:6px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px}
.kv{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;font-size:12px;margin:6px 0}
.kv dt{color:var(--muted);font-weight:600}.kv dd{margin:0;word-break:break-word}
.note{font-size:11.5px;color:var(--muted);background:#f4f9f6;border-left:3px solid #9cc7ad;border-radius:0 8px 8px 0;padding:8px 11px;margin:8px 0 0;line-height:1.65}
footer{max-width:1120px;margin:0 auto;padding:0 20px 30px;font-size:11px;color:var(--muted)}
@media screen {
  .hero-in,.wrap,footer{max-width:none}
  .hero,.wrap,footer{padding-inline:clamp(14px,2vw,48px)}
  .two{grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr))}
  .card,.two>*,.kv>*{min-width:0;overflow-wrap:anywhere}
  .card svg{max-width:100%;height:auto}
}
@media(max-width:640px){.wrap{padding:14px 12px 28px}.hero{padding:20px 14px}}
@media print{body{background:#fff}.card,.metric{box-shadow:none;break-inside:avoid}.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def render_html_report(payload: Dict[str, Any], *, task: Optional[Dict[str, Any]] = None,
                       max_rows: int = MAX_ROWS_DEFAULT, export_at: Optional[str] = None) -> str:
    payload = payload if isinstance(payload, dict) else {"result": payload}
    task = task if isinstance(task, dict) else {}
    h = _collect_highlights(payload)
    s = h["summary"]
    title = payload.get("title") or task.get("title") or task.get("instructions") or "PVDB analysis report"
    task_id = task.get("task_id") or payload.get("task_id")
    job_id = task.get("job_id") or task.get("provider_job_id") or payload.get("job_id")
    generated = payload.get("generated") or ""
    data_version = payload.get("data_version") or "unknown"
    engine_version = payload.get("engine_version") or "—"
    primary = payload.get("primary_query_id") or s.get("primary_query_id") or "—"
    best = h["best_hit"]
    badges = [
        "data version %s" % data_version,
        "engine %s" % engine_version,
        ("generated %s" % generated) if generated else "",
        ("task %s" % task_id) if task_id else "",
        ("job %s" % job_id) if job_id else "",
    ]
    out: List[str] = [
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
        "<title>PVDB report — %s</title>" % _esc(_short(title, 120)),
        "<style>%s</style></head><body>" % _REPORT_CSS,
        "<header class=\"hero\"><div class=\"hero-in\"><div class=\"eyebrow\">PVDB · Analyze report</div>",
        "<h1>%s</h1>" % _esc(_short(title, 140)),
        "<div class=\"badges\">%s</div>" % "".join(
            '<span class="badge">%s</span>' % _esc(b) for b in badges if b),
        "</div></header><main class=\"wrap\">",
    ]

    metrics = []
    if s:
        metrics = [
            ("Sequences", s.get("n_sequences", "—")),
            ("Classified", s.get("n_classified", "—")),
            ("Uncertain", s.get("n_uncertain", "—")),
            ("Total nt", s.get("total_nt", "—")),
            ("ORFs", (_block(payload, "annotation").get("n_orfs", "—"))),
            ("Primer pairs", (_block(payload, "primers").get("n_pairs", "—"))),
        ]
    if metrics:
        out.append('<section class="metrics">%s</section>' % "".join(
            '<div class="metric"><b>%s</b><span>%s</span></div>' % (_esc(v), _esc(k)) for k, v in metrics))

    rows = _summary_rows(payload)
    if not s and not any(payload.get("blocks") or {}):
        generic = json.dumps(payload.get("result", payload), ensure_ascii=False, indent=2, default=str)
        deliv = payload.get("deliverables") if isinstance(payload.get("deliverables"), list) else []
        out.append('<section class="card"><h2>Result</h2><pre>%s</pre>%s</section>' % (
            _esc(generic[:6000]),
            _rows_to_html_table(deliv, columns=["name", "url"], max_rows=20) if deliv else ""))
    if rows:
        out.append('<section class="card"><h2>Per-sequence summary</h2>%s'
                   '<p class="note">%s</p></section>' % (
                       _rows_to_html_table(rows, max_rows=max_rows, max_cols=20), _esc(RETENTION_NOTE)))

    cls_html: List[str] = []
    if best:
        cls_html.append('<dl class="kv">')
        for k, v in (("Best accession", best.get("accession")), ("Species (ICTV)", best.get("species_ictv") or best.get("species")),
                     ("Family / genus", "%s / %s" % (best.get("family") or "—", best.get("genus") or "—")),
                     ("Confidence", best.get("confidence")), ("Containment", _num(best.get("kmer_containment"))),
                     ("Aligned identity %", _num(best.get("aligned_identity_pct")))):
            cls_html.append("<dt>%s</dt><dd>%s</dd>" % (_esc(k), _num(v) if not isinstance(v, str) else _esc(v)))
        cls_html.append("</dl>")
    if h["identity_hits"]:
        cls_html.append('<h3>Closest reference hits</h3>' + _rows_to_html_table(
            h["identity_hits"], columns=["accession", "species", "containment", "jaccard", "aligned_identity_pct"],
            max_rows=10, numeric_cols=["containment", "jaccard", "aligned_identity_pct"]))
    if cls_html:
        out.append('<section class="card"><h2>Classification &amp; closest hits</h2>%s</section>' % "".join(cls_html))

    hv_html: List[str] = []
    if h["hosts"] or h["vectors"] or h["transmission"]:
        hv = _block(payload, "host_vector")
        hv_html.append('<p class="muted">Hosts: %s · vectors: %s · transmission rows: %s</p>' % (
            _esc(hv.get("n_hosts", len(h["hosts"]))), _esc(hv.get("n_vectors", len(h["vectors"]))),
            _esc(hv.get("n_transmission", len(h["transmission"])))))
        if h["hosts"]:
            hv_html.append("<h3>Top hosts</h3>" + _rows_to_html_table(
                h["hosts"], columns=["name", "count", "source"], max_rows=10, numeric_cols=["count"], bar_col="count"))
        if h["vectors"]:
            hv_html.append("<h3>Vectors</h3><div class=\"chips\">%s</div>" % "".join(
                '<span class="chip">%s</span>' % _esc(v) for v in h["vectors"][:20]))
        if h["transmission"]:
            hv_html.append("<h3>Transmission evidence</h3>" + _rows_to_html_table(
                h["transmission"], columns=["vector", "host", "mode", "evidence_doi"], max_rows=8))
    if hv_html:
        out.append('<section class="card"><h2>Hosts, vectors &amp; transmission</h2>%s</section>' % "".join(hv_html))

    grid: List[str] = []
    if h["diseases"]:
        grid.append('<div class="card inline"><h2>Diseases &amp; symptoms</h2>%s</div>' % _rows_to_html_table(
            [{"id": d.get("id"), "name": d.get("name"), "status": d.get("evidence_status"),
              "symptoms": "; ".join(str(x) for x in (d.get("symptoms") or []))} for d in h["diseases"]],
            columns=["id", "name", "status", "symptoms"], max_rows=8))
    q_html: List[str] = []
    if h["jurisdictions"]:
        q_html.append('<div class="chips">%s</div>' % "".join(
            '<span class="chip">%s</span>' % _esc(x) for x in h["jurisdictions"]))
    if h["quarantine"]:
        q_html.append(_rows_to_html_table(h["quarantine"], columns=["iso3", "name", "status_group", "status_raw"],
                                          max_rows=10))
    if q_html:
        grid.append('<div class="card inline"><h2>Quarantine / regulatory</h2>%s</div>' % "".join(q_html))
    if h["primers"]:
        pr = _block(payload, "primers")
        grid.append('<div class="card inline"><h2>Detection primers <span class="muted">(%s pairs)</span></h2>%s'
                    '<p class="note">%s</p></div>' % (
                        _esc(pr.get("n_pairs", len(h["primers"]))),
                        _rows_to_html_table(h["primers"], columns=["pair_id", "type", "fwd", "rev"], max_rows=8),
                        _esc(_short(pr.get("note") or "", 240))))
    if grid:
        out.append('<section class="two">%s</section>' % "".join(grid))

    if h["orfs"]:
        ann = _block(payload, "annotation")
        out.append('<section class="card"><h2>ORF prediction <span class="muted">(%s ORFs)</span></h2>%s'
                   '<p class="note">%s</p></section>' % (
                       _esc(ann.get("n_orfs", len(h["orfs"]))),
                       _rows_to_html_table(h["orfs"], columns=[
                           "orf_id", "strand", "start", "end", "length_nt", "length_aa", "protein_preview"],
                           max_rows=max_rows, numeric_cols=["start", "end", "length_nt", "length_aa"],
                           bar_col="length_nt"),
                       _esc(ann.get("note") or "Six-frame ORF prediction; not a homology annotation.")))

    phylo = h["phylogeny"]
    if phylo.get("newick"):
        svg = newick_to_svg(phylo.get("newick"), width=860, title="Exploratory phylogeny — %s" % primary)
        out.append('<section class="card"><h2>Phylogeny (exploratory)</h2>'
                   '<p class="muted">%s · tips %s</p>%s'
                   '<p class="note">%s</p>'
                   '<details><summary>Raw Newick</summary><pre>%s</pre></details></section>' % (
                       _esc(_short(phylo.get("method") or "—", 220)), _esc(phylo.get("n_tips", "—")), svg,
                       _esc(_short(phylo.get("note") or "", 280)), _esc(phylo.get("newick"))))

    sources = h["sources"] or (h["manifest"].get("datasets") if isinstance(h["manifest"], dict) else []) or []
    if sources:
        out.append('<section class="card"><h2>Sources &amp; provenance</h2>%s</section>' % _rows_to_html_table(
            sources, columns=["dataset", "layer", "n", "version"], max_rows=20))

    if s.get("n_uncertain"):
        out.append('<section class="card"><h2>Uncertain sequences</h2><p class="note">%s sequence(s) flagged '
                   'uncertain — see uncertain/reasons.json and uncertain/unclassified.fasta in the job bundle.</p></section>'
                   % _esc(s.get("n_uncertain")))

    out.append("</main><footer>Similarity-based exploratory analysis output, not a diagnostic conclusion. "
               "Data version %s · exported %s · generated by Plant Virus DB (PVDB) report exporter."
               % (_esc(data_version), _esc(export_at or _now_iso())))
    out.append("</footer></body></html>")
    return "".join(out)


# ---------------------------------------------------------------------------
# Format dispatcher
# ---------------------------------------------------------------------------

def export_report(payload: Dict[str, Any], fmt: str = "markdown", *,
                  task: Optional[Dict[str, Any]] = None, max_rows: int = MAX_ROWS_DEFAULT,
                  filename_stem: Optional[str] = None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {"result": payload}
    task = task if isinstance(task, dict) else {}
    fmt = str(fmt or "markdown").strip().lower()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(filename_stem or task.get("task_id") or "pvdb_report")).strip("_") or "pvdb_report"
    if fmt == "html":
        content, media, ext = render_html_report(payload, task=task, max_rows=max_rows), "text/html; charset=utf-8", ".html"
    elif fmt in ("markdown", "md"):
        fmt = "markdown"
        content, media, ext = render_markdown_report(payload, task=task, max_rows=max_rows), "text/markdown; charset=utf-8", ".md"
    elif fmt in ("csv", "tsv"):
        rows = _summary_rows(payload)
        content = rows_to_delimited(rows, delimiter="," if fmt == "csv" else "\t")
        media = "text/csv; charset=utf-8" if fmt == "csv" else "text/tab-separated-values; charset=utf-8"
        ext = "." + fmt
        if not content:
            content = "_no summary rows_\n"
    elif fmt == "svg":
        phylo = _block(payload, "phylogeny")
        if not phylo.get("newick"):
            raise ValueError("result has no phylogeny.newick to export as svg")
        content, media, ext = newick_to_svg(phylo["newick"], width=860,
                                            title="Exploratory phylogeny — %s" % (payload.get("primary_query_id") or "query")), "image/svg+xml; charset=utf-8", ".svg"
    elif fmt == "json":
        doc = {"exported_at": _now_iso(), "task": task, "result": payload}
        content = json.dumps(doc, ensure_ascii=False, indent=2, default=str) + "\n"
        media, ext = "application/json; charset=utf-8", ".json"
    else:
        raise ValueError("format must be one of markdown, html, csv, tsv, json, svg")
    raw = content.encode("utf-8")
    return {
        "format": fmt,
        "media_type": media,
        "filename": stem + ext,
        "content": content,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export a PVDB analysis result (blocks.json / result JSON)")
    parser.add_argument("--input", required=True, help="path to blocks.json or /result JSON")
    parser.add_argument("--format", default="html",
                        choices=["html", "markdown", "md", "csv", "tsv", "json", "svg"])
    parser.add_argument("--out", help="output file (default: <input-stem>.report.<ext>)")
    parser.add_argument("--max-rows", type=int, default=MAX_ROWS_DEFAULT)
    parser.add_argument("--task-json", default="", help="optional task metadata JSON file")
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    task = {}
    if args.task_json:
        try:
            task = json.loads(Path(args.task_json).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            task = {}
    try:
        out = export_report(payload, args.format, task=task, max_rows=max(1, args.max_rows))
    except ValueError as exc:
        parser.error(str(exc))
    if args.out:
        target = Path(args.out)
    else:
        target = Path(args.input).with_name(Path(args.input).stem + ".report" +
                                            Path(out["filename"]).suffix)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out["content"], encoding="utf-8")
    print("wrote %s (%d bytes, sha256 %s…)" % (target, out["bytes"], out["sha256"][:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
