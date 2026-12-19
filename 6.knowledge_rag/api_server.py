#!/usr/bin/env python3
"""Plant Virus Knowledge RAG — Flask API + Web UI"""

import os, json, re, sys, uuid, sqlite3, urllib.parse, urllib.request, time, threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path
from flask import Flask, request, jsonify, render_template_string, g, Response, stream_with_context
from retriever import (
    get_kb,
    PlantVirusKnowledgeBase,
    classify_meta_query,
    evidence_strength,
    format_kb_stats,
    has_cjk,
    identity_answer,
)
from research_api import register_research_routes
import answer_prompt
import structured_retrieval as sr

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

app = Flask(__name__)
pvdb_sso.install_identity(app)
kb = None

# 2026-12: per-virus profile JSON (regulations / diseases / outbreaks / control)
REPO_ROOT = Path(__file__).resolve().parent.parent
VIRUS_PAGES_DIR = REPO_ROOT / "docs" / "data" / "virus_pages"
SEARCH_INDEX = REPO_ROOT / "docs" / "data" / "global_search_index.json"
_LOCAL_VIRUS_INDEX = {"mtime": None, "records": []}


def _local_virus_records():
    """Read the core search index directly (same machine; avoids HTTP timeout)."""
    try:
        mtime = SEARCH_INDEX.stat().st_mtime
        if _LOCAL_VIRUS_INDEX.get("mtime") == mtime:
            return _LOCAL_VIRUS_INDEX["records"]
        doc = json.loads(SEARCH_INDEX.read_text(encoding="utf-8"))
        recs = [r for r in (doc.get("records") or []) if r.get("t") == "virus"]
        _LOCAL_VIRUS_INDEX["mtime"] = mtime
        _LOCAL_VIRUS_INDEX["records"] = recs
        return recs
    except Exception:
        return []


def _local_virus_lookup(entity):
    raw = (entity or "").strip().lower()
    if not raw:
        return None
    variants = [raw]
    base = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", raw).strip()
    if base and base not in variants:
        variants.append(base)
    # "Tomato yellow leaf curl virus-Israel" / "... - Israel" -> species base
    base2 = re.split(r"\s*[-–—]\s*", base)[0].strip()
    if base2 and base2 not in variants:
        variants.append(base2)
    recs = _local_virus_records()
    for ent in variants:
        exact = [r for r in recs if str(r.get("n") or "").strip().lower() == ent]
        if exact:
            return exact[0]
        alias = [r for r in recs
                 if any(str(a).strip().lower() == ent for a in (r.get("a") or []))]
        if alias:
            return alias[0]
    for ent in variants:
        sub = [r for r in recs if ent in str(r.get("n") or "").lower()]
        if sub:
            return sub[0]
    return None

# ---- 安全护栏 ----
# SSRF：LLM 端点只允许 DeepSeek 官方主机（客户端传入 base_url/api_url 时同样校验）。
# 注意不能只做 startswith("https://api.deepseek.com")——"https://api.deepseek.com.evil.com"
# 也能通过；必须解析 URL 并严格比对 hostname（顺带挡掉 userinfo 伪造 "https://api.deepseek.com@evil.com"）。
ALLOWED_LLM_HOSTNAME = "api.deepseek.com"
DEFAULT_LLM_URL = "https://api.deepseek.com/v1/chat/completions"
MAX_QUERY_CHARS = 32 * 1024   # 单次输入长度上限（含 /query 与 /search）
MAX_API_KEY_CHARS = 512
# Characters of each fragment handed to the generator. Raised from 1200 so the
# neighbour sections merged in by hybrid.expand_struct() survive truncation.
FRAG_CHARS = int(os.environ.get("KNOWLEDGE_FRAG_CHARS", "1600"))
# passages allowed from the same document (DPV entries average 31 sections,
# ICTV 70: 2 starves the section that carries the answer)
PER_DOC_LIMIT = int(os.environ.get("KNOWLEDGE_PER_DOC", "2"))
# DPV/ICTV entries get one extra passage; country files must not
STRUCT_CAP_BONUS = int(os.environ.get("KNOWLEDGE_STRUCT_CAP_BONUS", "1"))
# Section-aware post-retrieval enhancement (query-hint re-rank, CountryRegs /
# DPV / ICTV same-document supplementary section, near-duplicate filtering).
# KNOWLEDGE_STRUCT_ENHANCE=0 restores the previous retrieval output exactly.
STRUCT_ENHANCE = os.environ.get("KNOWLEDGE_STRUCT_ENHANCE", "1") not in ("0", "false", "False")
try:
    STRUCT_EXTRA_CHARS = int(os.environ.get("KNOWLEDGE_STRUCT_EXTRA_CHARS", "700"))
except ValueError:
    STRUCT_EXTRA_CHARS = 700
try:
    STRUCT_MAX_EXTRA = int(os.environ.get("KNOWLEDGE_STRUCT_MAX_EXTRA", "3"))
except ValueError:
    STRUCT_MAX_EXTRA = 3
# Output token budget for generation. Concise prompt targets 150-450 words;
# 1800 keeps room for detailed comparisons while bounding runaway answers.
# KNOWLEDGE_MAX_TOKENS=2500 restores the previous hard-coded cap.
try:
    MAX_TOKENS = int(os.environ.get("KNOWLEDGE_MAX_TOKENS", "1800"))
except ValueError:
    MAX_TOKENS = 1800
# Overlap the backbone hybrid retrieval with the aspect-decomposition LLM call
# (network wait) so query latency does not add the two budgets. Set
# KNOWLEDGE_ASPECT_OVERLAP=0 for the old sequential order.
ASPECT_OVERLAP = os.environ.get("KNOWLEDGE_ASPECT_OVERLAP", "1") not in ("0", "false", "False")


def _llm_url_allowed(url: str) -> bool:
    """仅允许 https、hostname 严格等于 api.deepseek.com 且端口为 443/缺省的端点。"""
    try:
        p = urllib.parse.urlsplit(str(url))
    except Exception:
        return False
    if p.scheme != "https" or (p.hostname or "").lower() != ALLOWED_LLM_HOSTNAME:
        return False
    try:
        port = p.port
    except ValueError:
        return False
    return port in (None, 443)

def _init_kb():
    """One KB singleton shared with hybrid/retriever.

    This used to build a second PlantVirusKnowledgeBase of its own, so every
    boot parsed the corpus twice (~2.5 GB each) and took twice as long. The
    shared instance also keeps /query, /search and /stats consistent.
    """
    global kb
    if kb is None:
        kb = get_kb(os.environ.get("KB_DIR") or None)
    return kb


# Deterministic deep-research report routes (planner -> per-section BM25 ->
# cited Markdown/HTML + evidence ledger). Registered at import time so
# gunicorn's ``api_server:app`` target gets them too.
register_research_routes(app, lambda: _init_kb())

def _load_env():
    cfg = {}
    for p in [Path("/opt/plant_virus_db/.env"), Path(".env")]:
        if p.exists():
            with open(p) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


# ---- 会话历史（按浏览器 cookie 身份保存，SQLite 持久化）----
CHAT_DB = Path(os.environ.get("KNOWLEDGE_CHAT_DB", "/opt/plant_virus_db/knowledge_chats.db"))
SSO_DAILY_QUERIES = int(os.environ.get("PVDB_RAG_DAILY_QUERIES", "100"))


def _db():
    conn = sqlite3.connect(CHAT_DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS conversations(
        id TEXT PRIMARY KEY, client_id TEXT NOT NULL,
        user_id TEXT DEFAULT '', title TEXT, created_at TEXT)""")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
    if "user_id" not in cols:
        conn.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT DEFAULT ''")
    conn.execute("""CREATE TABLE IF NOT EXISTS messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT NOT NULL,
        role TEXT NOT NULL, content TEXT NOT NULL,
        sources TEXT, created_at TEXT)""")
    conn.execute("""CREATE INDEX IF NOT EXISTS idx_conv_client
        ON conversations(client_id, created_at DESC)""")
    return conn


def _ensure_client():
    """Logged-in users use the SSO uid (cross-device history); guests keep pvdb_cid."""
    user = pvdb_sso.current_user(request)
    if user:
        cid = user["uid"]
        old = request.cookies.get("pvdb_cid")
        if old and old != cid:
            # First login in this browser: claim the anonymous conversation list.
            try:
                conn = _db()
                conn.execute("UPDATE conversations SET client_id=?, user_id=? "
                             "WHERE client_id=?", (cid, user["uid"], old))
                conn.commit()
                conn.close()
            except Exception:
                pass
        return cid
    cid = request.cookies.get("pvdb_cid")
    if not cid or len(cid) < 8:
        cid = uuid.uuid4().hex
        g.new_cid = cid
    return cid


def _sso_uid():
    user = pvdb_sso.current_user(request)
    return user.get("uid") if user else ""


def _quota_gate():
    user = pvdb_sso.current_user(request)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(str(CHAT_DB), "rag",
                                      user["uid"], SSO_DAILY_QUERIES)
    if not ok:
        return jsonify({"error": "daily query limit reached for this account",
                        "used": used, "limit": SSO_DAILY_QUERIES}), 429
    return None


@app.after_request
def _set_cid_cookie(resp):
    if getattr(g, "new_cid", None):
        # httponly: 会话标识不暴露给前端 JS（降低 XSS 后会话被顶替的风险）
        resp.set_cookie("pvdb_cid", g.new_cid, max_age=10 * 365 * 24 * 3600,
                        samesite="Lax", httponly=True)
    return resp


def _conv_owned(conv_id, cid):
    if not conv_id:
        return None
    conn = _db()
    row = conn.execute("SELECT id FROM conversations WHERE id=? AND client_id=?",
                       (conv_id, cid)).fetchone()
    conn.close()
    return row[0] if row else None


def _recent_messages(conv_id, limit=6):
    conn = _db()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE conv_id=? ORDER BY id DESC LIMIT ?",
        (conv_id, limit)).fetchall()
    conn.close()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def _save_message(conv_id, role, content, sources=None):
    conn = _db()
    conn.execute(
        "INSERT INTO messages(conv_id, role, content, sources, created_at) VALUES(?,?,?,?,?)",
        (conv_id, role, content[:20000],
         json.dumps(sources, ensure_ascii=False) if sources else None,
         __import__("time").strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()


# ---- Agentic trace / literature contract -----------------------------------
# The UI shows what the retriever actually did instead of a generic spinner.
# Every field below is measured or read from the retrieval result; nothing is
# invented for display.
def _ms_since(t0):
    return int((time.perf_counter() - t0) * 1000)


def _labels(q):
    """Return L(en, zh) matching the language of the question."""
    zh = has_cjk(q)

    def L(en, zh_text):
        return zh_text if zh else en

    return L


def _trace_step(step, label, detail="", status="done", ms=None, code=""):
    d = {"step": step, "label": label, "detail": detail, "status": status}
    if ms is not None:
        d["ms"] = ms
    if code:
        d["code"] = code
    return d


_PAPER_META = {
    "Journal": "journal",
    "Virus": "virus",
    "Host": "host",
    "First author": "first_author",
}


def _paper_struct(r):
    """Papers 的 text 形如 'Journal: ...\\nVirus: ...\\n\\n摘要'，拆成卡片字段。"""
    text = (r.get("text") or "").strip()
    meta, body = {}, []
    in_body = False
    for line in text.splitlines():
        if not in_body:
            if not line.strip():
                in_body = True
                continue
            m = re.match(r"^(Journal|Virus|Host|First author):\s*(.*)$", line)
            if m:
                meta[_PAPER_META[m.group(1)]] = m.group(2).strip()
                continue
            in_body = True
        body.append(line)
    abstract = "\n".join(body).strip()
    # Many paper records are metadata-only. Showing "Journal: ... Virus: ..."
    # as the abstract is worse than showing nothing, so mark it absent.
    if abstract.startswith(("Journal:", "Virus:", "Host:", "First author:")):
        abstract = ""
    doi = (r.get("doi") or "").strip()
    pmid = (r.get("pmid") or "").strip()
    if doi:
        url = f"https://doi.org/{doi}"
    elif pmid:
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
    else:
        url = ""
    return {
        "ref": r.get("ref"),
        "title": (r.get("title") or "").strip(),
        "abstract": abstract[:1600],
        "year": (r.get("year") or "").strip(),
        "doi": doi,
        "pmid": pmid,
        "journal": meta.get("journal", ""),
        "virus": meta.get("virus", ""),
        "host": meta.get("host", ""),
        "first_author": meta.get("first_author", ""),
        "url": url,
        "section": r.get("section", ""),
    }


def _build_sources(results):
    """Dedup by (source, title), preserving retrieval order; keep first ref number.

    `text` carries a short excerpt: the e2e judge needs it to check groundedness
    (it used to grade titles only, so "hallucination" was judged blind) and the
    UI can use it for citation previews.
    """
    seen, sources = set(), []
    for i, r in enumerate(results, 1):
        key = (r["source"], r["title"])
        if key in seen:
            continue
        seen.add(key)
        s = {"ref": i, "title": r["title"], "source": r["source"],
             "section": r.get("section") or ""}
        try:
            extra_secs = sr.extra_sections(r, primary_label=r.get("section") or "")
            if extra_secs:
                base_sec = r.get("section") or ""
                s["sections"] = ([base_sec] if base_sec else []) + extra_secs
        except Exception:  # noqa: BLE001
            pass
        if r.get("text"):
            body = r["text"]
            supp = r.get("supplement_text") or ""
            if supp and len(body) > 600:
                s["text"] = (body[:340].rstrip() + " … " + supp[:240].rstrip())[:600]
            else:
                s["text"] = body[:600]
        if r.get("doi"):
            s["doi"] = r["doi"]
            s["url"] = f"https://doi.org/{r['doi']}"
        elif r.get("pmid"):
            s["pmid"] = r["pmid"]
            s["url"] = f"https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/"
        if r.get("year"):
            s["year"] = r["year"]
        sources.append(s)
    return sources


# ---- optional SAG2 deep retrieval (3 s budget, BM25 fallback) ----------------
_DEEP_SEM = threading.Semaphore(2)
DEEP_TIMEOUT = float(os.environ.get("KNOWLEDGE_DEEP_TIMEOUT", "3"))
DEEP_QUOTA_TIMEOUT = float(os.environ.get("KNOWLEDGE_DEEP_QUOTA_TIMEOUT", "8"))


def _deep_retrieve(q, top_k=8, quota=False):
    """Run the one-call SAG2 variant; raises on index/key problems."""
    if quota:
        from sag2_pilot import deep_search_quota
        rows = deep_search_quota(q, top_k=top_k)
    else:
        from sag2_pilot import deep_search_fast
        rows = deep_search_fast(q, top_k=top_k)
    for r in rows:
        r.setdefault("fields", {})
        r.setdefault("score", 0)
    return rows


def _merge_deep(base, deep, limit=12):
    """Deep hits first, then BM25 hits, deduped by (source, title, section)."""
    out, seen = [], set()
    for r in list(deep or []) + list(base or []):
        k = (r.get("source"), r.get("title"), r.get("section"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
        if len(out) >= limit:
            break
    return out


def _run_deep(q, top_k=8, quota=False):
    """Deadline-bounded SAG2 call; the worker keeps running until it finishes."""
    if not _DEEP_SEM.acquire(blocking=False):
        return [], "busy"
    ex = ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(_deep_retrieve, q, top_k, quota)
    fut.add_done_callback(lambda _f: _DEEP_SEM.release())
    try:
        rows = fut.result(timeout=DEEP_QUOTA_TIMEOUT if quota else DEEP_TIMEOUT)
        return rows, "ok" if rows else "empty"
    except FutureTimeout:
        return [], "timeout"
    except Exception as e:  # noqa: BLE001
        return [], "error: %s" % str(e)[:80]
    finally:
        ex.shutdown(wait=False)


# ---- hybrid retrieval (BM25 + dense + RRF + rerank, deadline-bounded) ---------
_HYBRID_SLOTS = int(os.environ.get("KNOWLEDGE_HYBRID_SLOTS", "4"))
_HYBRID_SEM = threading.Semaphore(_HYBRID_SLOTS)
HYBRID_TIMEOUT = float(os.environ.get("KNOWLEDGE_HYBRID_TIMEOUT", "4"))
HYBRID_RERANK = int(os.environ.get("KNOWLEDGE_HYBRID_RERANK", "30"))
# Trace label must describe the deployed configuration, not the 11-22 torch
# reranker. The KB page used to hard-code "hybrid(bm25+rerank)" even after the
# switch to BM25+bge-m3 RRF; derive it from the env the worker actually sees.
def _hybrid_code() -> str:
    fused = os.environ.get("KNOWLEDGE_FUSION", "1") not in ("0", "false")
    code = "hybrid(bm25+dense)" if fused else "hybrid(bm25)"
    if HYBRID_RERANK > 0:
        code += "+rerank"
    return code

# Visibility: how often a query silently fell back to plain BM25. A non-zero
# "timeout"/"busy" rate means the host is too loaded and quality is running on
# the degraded path (this is how "Nicaraguan" lost its own documents).
_RETRIEVAL_DEGRADED = {"busy": 0, "timeout": 0, "error": 0}

# Hybrid document search is ~3-5 s on the 4-vCPU host. Cache the assembled
# document-level response for repeat queries (page examples, Back/Forward,
# multiple users asking the same hot virus). The KB is static until restart.
_SEARCH_CACHE = {}
_SEARCH_CACHE_LOCK = threading.Lock()
_SEARCH_CACHE_TTL = 600
_SEARCH_CACHE_MAX = 64
SEARCH_FULL_LIMIT = 40   # documents cached per query; UI shows 20 then loads 40


def _bump_degraded(kind: str) -> None:
    if kind in _RETRIEVAL_DEGRADED:
        _RETRIEVAL_DEGRADED[kind] += 1


def _hybrid_retrieve(q, top_k=8, per_doc_limit=None, priority=False, rerank=None,
                     diversify=False):
    """Hybrid search with a deadline; falls back to plain BM25 on any failure.

    diversify=True disables struct lookup/expand for document-level search:
    expansion can fill all top-k slots with one entity's sections, which is
    useful context for the LLM but wrong for a result list.
    """
    per_doc_limit = PER_DOC_LIMIT if per_doc_limit is None else per_doc_limit
    kb_inst = None
    base = None

    def _fallback():
        """BM25 fallback, computed only when the hybrid leg actually fails."""
        nonlocal base, kb_inst
        if base is None:
            try:
                kb_inst = kb_inst or get_kb()
                base = kb_inst.search(q, top_k=top_k, per_doc_limit=per_doc_limit)
            except Exception:
                base = []
        return base

    try:
        # The base query must not silently degrade to BM25 just because the
        # slot table is full (that is what lost "Nicaraguan" its own documents
        # under load). Base waits briefly; per-aspect calls still give up fast.
        got = (_HYBRID_SEM.acquire(timeout=3.0) if priority
               else _HYBRID_SEM.acquire(blocking=False))
        if not got:
            _bump_degraded("busy")
            return _fallback(), "busy"
        ex = ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(_hybrid_worker, q, top_k, per_doc_limit, rerank, diversify)
        fut.add_done_callback(lambda _f: _HYBRID_SEM.release())
        try:
            rows, info = fut.result(timeout=HYBRID_TIMEOUT)
            return (rows if rows else _fallback()), ("ok" if rows else "empty")
        except FutureTimeout:
            _bump_degraded("timeout")
            return _fallback(), "timeout"
        except Exception as e:  # noqa: BLE001
            _bump_degraded("error")
            return _fallback(), "error: %s" % str(e)[:80]
        finally:
            ex.shutdown(wait=False)
    except Exception:
        _bump_degraded("error")
        return _fallback(), "error"


def _hybrid_worker(q, top_k, per_doc_limit, rerank=None, diversify=False):
    from hybrid import hybrid_search
    rr = HYBRID_RERANK if rerank is None else int(rerank)
    # apply_doc_cap tops up with same-document overflow when the pool is
    # doc-poor. That is right for LLM context but wrong for a result list, so
    # ask for a wider pool and impose a strict cap afterwards.
    ask_k = max(top_k * 3, 80) if diversify else top_k
    rows, info = hybrid_search(
        q, top_k=ask_k, per_doc_limit=per_doc_limit,
        rerank=rr if rr > 0 else 0,
        # A family chapter has dozens of sections; the default 50-candidate
        # BM25 pool can be 100% one document. Widen it so the strict cap below
        # actually has other documents to promote.
        bm25_k=200 if diversify else 50,
        expand_struct=0 if diversify else None,
        struct_lookup=0 if diversify else None)
    if diversify:
        out, seen = [], {}
        for r in rows:
            key = (r.get("source", ""), r.get("title", ""))
            if seen.get(key, 0) >= per_doc_limit:
                continue
            seen[key] = seen.get(key, 0) + 1
            out.append(r)
            if len(out) >= top_k:
                break
        rows = out
    for r in rows:
        r.setdefault("fields", {})
        r.setdefault("score", 0)
    return rows, info


def _hybrid_warmup():
    """Preload the BM25 KB and the cross-encoder in the background at boot.

    Each component loads independently so one failure (e.g. no dense index on
    the server) cannot leave the reranker unloaded.
    """
    def run():
        ok = []
        try:
            from hybrid import _get_kb
            _get_kb()
            ok.append("kb")
        except Exception as e:  # noqa: BLE001
            print("hybrid warmup kb failed:", str(e)[:120], flush=True)
        rerank_on = bool(HYBRID_RERANK) or int(os.environ.get("KNOWLEDGE_RERANK_TOP", "0") or 0) > 0
        if rerank_on:
            try:
                from hybrid import _get_ce
                _get_ce()
                ok.append("reranker")
            except Exception as e:  # noqa: BLE001
                print("hybrid warmup reranker failed:", str(e)[:120], flush=True)
        else:
            # rerank is off in this deployment: loading bge-reranker-v2-m3
            # would cost ~2.2 GB and minutes of start-up for nothing
            ok.append("reranker-off")
        # one dummy query warms the full path (first BM25 scan + first torch
        # inference are ~5-10x slower than steady state on 2-core servers)
        try:
            from hybrid import hybrid_search
            hybrid_search("warmup tomato virus", top_k=8, per_doc_limit=2,
                          rerank=HYBRID_RERANK)
            ok.append("first-query")
        except Exception as e:  # noqa: BLE001
            print("hybrid warmup first-query failed:", str(e)[:120], flush=True)
        print("hybrid warmup done:", ",".join(ok) or "nothing", flush=True)
    threading.Thread(target=run, daemon=True).start()


_hybrid_warmup()


# ---- multi-aspect retrieval (question -> aspect sub-queries -> merged pools) ---
MULTIASPECT_ENABLED = os.environ.get("KNOWLEDGE_MULTIASPECT", "1") not in ("0", "false")
ASPECT_TIMEOUT = float(os.environ.get("KNOWLEDGE_ASPECT_TIMEOUT", "3"))
_ASPECT_CACHE = {}
_ASPECT_CACHE_LOCK = threading.Lock()
ASPECT_PROMPT = (
    "Decompose the plant-virology question into 1-3 distinct retrieval aspects "
    "(taxonomy, host range, transmission, symptoms, genome, detection, "
    "geographic distribution, control). Each aspect = a short English keyword "
    'query of 2-6 words. Return JSON only: {"aspects": ["...", "..."]}.\n\n'
    "Question: ")

def _decompose_aspects(q):
    """1-3 aspect sub-queries (LLM); [] on any failure or when trivial."""
    if not MULTIASPECT_ENABLED:
        return []
    with _ASPECT_CACHE_LOCK:
        if q in _ASPECT_CACHE:
            return _ASPECT_CACHE[q]
    cfg = _load_env()
    key = cfg.get("AI_API_KEY") or cfg.get("DEEPSEEK_API_KEY")
    url = cfg.get("AI_API_URL") or DEFAULT_LLM_URL
    if not key or not _llm_url_allowed(url):
        return []
    payload = {"model": cfg.get("AI_MODEL") or "deepseek-chat", "temperature": 0,
               "messages": [{"role": "user", "content": ASPECT_PROMPT + q}],
               "response_format": {"type": "json_object"}}
    try:
        body = json.dumps(payload).encode()
        req = urllib.request.Request(body and url, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=ASPECT_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        aspects = [str(a).strip()[:80] for a in
                   (json.loads(data["choices"][0]["message"]["content"]).get("aspects") or [])]
        aspects = [a for a in aspects if a][:3]
    except Exception:  # noqa: BLE001
        aspects = []
    with _ASPECT_CACHE_LOCK:
        if len(_ASPECT_CACHE) > 512:
            _ASPECT_CACHE.clear()
        _ASPECT_CACHE[q] = aspects
    return aspects


def _multiaspect_retrieve(q, top_k=12, per_doc_limit=None):
    """Backbone full-query hybrid + parallel per-aspect hybrids, round-robin merged."""
    per_doc_limit = PER_DOC_LIMIT if per_doc_limit is None else per_doc_limit
    # The aspect decomposition is an LLM network wait; start the backbone
    # hybrid retrieval first so the two overlap (same queries, same output).
    base_fut = None
    base_ex = None
    if MULTIASPECT_ENABLED and ASPECT_OVERLAP:
        base_ex = ThreadPoolExecutor(max_workers=1)
        base_fut = base_ex.submit(_hybrid_retrieve, q, top_k, per_doc_limit, True)

    def _base_result():
        if base_fut is not None:
            try:
                return base_fut.result(timeout=HYBRID_TIMEOUT + 5)
            except Exception:  # noqa: BLE001
                return _hybrid_retrieve(q, top_k, per_doc_limit, priority=True)
        return _hybrid_retrieve(q, top_k, per_doc_limit, priority=True)

    try:
        aspects = _decompose_aspects(q)
        if len(aspects) <= 1:
            rows, note = _base_result()
            if MULTIASPECT_ENABLED:
                note = (note + " · aspects:1").strip()
            return rows, note, aspects
        per_aspect = max(4, top_k // 3)
        aspect_rows = {}
        ex = ThreadPoolExecutor(max_workers=min(3, len(aspects)))
        try:
            futs = {a: ex.submit(_hybrid_retrieve, a, per_aspect, per_doc_limit, False, 0)
                    for a in aspects[:3]}
            for a, f in futs.items():
                try:
                    rows_a, _note_a = f.result(timeout=HYBRID_TIMEOUT + 1)
                    aspect_rows[a] = rows_a or []
                except Exception:  # noqa: BLE001
                    aspect_rows[a] = []
        finally:
            ex.shutdown(wait=False)
        base_rows, base_note = _base_result()
    finally:
        if base_ex is not None:
            base_ex.shutdown(wait=False)
    lists = [base_rows] + [aspect_rows[a] for a in aspects[:3] if aspect_rows.get(a)]
    seen, out, docc = set(), [], {}
    rank = 0
    while len(out) < top_k:
        progressed = False
        for rows in lists:
            if rank < len(rows):
                progressed = True
                r = rows[rank]
                k = (r.get("source"), r.get("title"), r.get("section"))
                if k not in seen:
                    dk = (r.get("source"), r.get("title"))
                    lim = per_doc_limit + (STRUCT_CAP_BONUS
                                           if r.get("source") in ("DPV", "ICTV") else 0)
                    if docc.get(dk, 0) < lim:
                        seen.add(k)
                        docc[dk] = docc.get(dk, 0) + 1
                        out.append(r)
                        if len(out) >= top_k:
                            break
        if not progressed:
            break
        rank += 1
    if len(out) < top_k:
        for rows in lists:
            for r in rows:
                k = (r.get("source"), r.get("title"), r.get("section"))
                if k not in seen:
                    seen.add(k)
                    out.append(r)
                    if len(out) >= top_k:
                        break
            if len(out) >= top_k:
                break
    note = base_note + " · aspects:%d" % len(aspects)
    return out, note, aspects


# ---- Chinese query translation ------------------------------------------------
_ZH_CACHE = {}
_ZH_LOCK = threading.Lock()
_ZH_PROMPT = ("Translate the plant-virus question into English for literature retrieval. "
              "Keep virus names, country names, host scientific names, numbers and units. "
              "Do not answer or add facts. Return JSON only: {\"en\":\"...\"}.\n\n")


def _translate_query(q):
    """Return an English retrieval query for CJK input, or '' on any failure."""
    if not has_cjk(q):
        return ""
    with _ZH_LOCK:
        if q in _ZH_CACHE:
            return _ZH_CACHE[q]
    cfg = _load_env()
    key = cfg.get("AI_API_KEY") or cfg.get("DEEPSEEK_API_KEY")
    url = cfg.get("AI_API_URL") or DEFAULT_LLM_URL
    if not key or not _llm_url_allowed(url):
        return ""
    payload = {"model": cfg.get("AI_MODEL") or "deepseek-chat", "temperature": 0,
               "messages": [{"role": "user", "content": _ZH_PROMPT + q}],
               "response_format": {"type": "json_object"}}
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        text = data["choices"][0]["message"]["content"]
        en = str(json.loads(text).get("en") or "").strip()
    except Exception:  # noqa: BLE001
        return ""
    if not en:
        return ""
    with _ZH_LOCK:
        if len(_ZH_CACHE) > 512:
            _ZH_CACHE.clear()
        _ZH_CACHE[q] = en
    return en


def _build_literature(results):
    seen, lit = set(), []
    for i, r in enumerate(results, 1):
        if r.get("source") != "Papers":
            continue
        key = r.get("doi") or r.get("pmid") or (r.get("title") or "").lower()[:120]
        if key in seen:
            continue
        seen.add(key)
        item = _paper_struct(dict(r, ref=i))
        lit.append(item)
    return lit


# ---- Structured tools: virus profile / primers / structures / literature ----
# These call the unified read-only API gateway (:5010). Every call is recorded in
# the trace, so the UI can show the same "agent used these tools" story as the
# reference project. A failure is non-fatal: the knowledge-base answer continues.
TOOL_API_URL = os.environ.get("PVDB_API_URL", "http://127.0.0.1:5010/api/v1").rstrip("/")
TOOLS_ENABLED = os.environ.get("PVDB_TOOLS_ENABLED", "1") != "0"
TOOL_TIMEOUT = float(os.environ.get("PVDB_TOOL_TIMEOUT", "3"))

_TOOL_LABELS = {
    "virus_profile": ("Calling search_virus_profile", "调用 search_virus_profile",
                      "Loaded virus profile", "已加载病毒档案"),
    "primers": ("Calling search_primers", "调用 search_primers",
                "Loaded primers", "已加载引物"),
    "structures": ("Calling search_structures", "调用 search_structures",
                   "Loaded structures", "已加载结构"),
    "literature": ("Calling search_literature", "调用 search_literature",
                   "Loaded literature", "已加载文献"),
}


def _api_get(path, params=None, timeout=None):
    import requests
    url = f"{TOOL_API_URL}/{path.lstrip('/')}"
    r = requests.get(url, params=params or {}, timeout=timeout or TOOL_TIMEOUT,
                     headers={"Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _is_conn_error(e):
    return type(e).__name__ in (
        "ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout")


def _query_entity(q):
    """Fallback entity extraction when the KB top hit is not a virus title."""
    m = re.search(
        r"\b([A-Z][A-Za-z0-9-]*(?:\s+[a-z][A-Za-z0-9-]*){0,4}\s+virus)\b", q)
    if m:
        return m.group(1)
    m = re.search(r"\b([A-Z]{2,8}V)\b", q)
    return m.group(1) if m else None


def _entity_from_results(results):
    """Use the best DPV/ICTV title as the virus entity; skip family reports."""
    for r in results:
        title = re.sub(r"_+", " ", (r.get("title") or "")).strip()
        if not title:
            continue
        tl = title.lower()
        if tl.endswith("viridae") or tl.endswith("virinae"):
            continue
        if r.get("source") in ("DPV", "ICTV"):
            return title
    return None


def _wants_primers(q):
    ql = q.lower()
    return any(k in ql for k in (
        "primer", "pcr", "real-time", "lamp", "rpa", "detection", "assay",
        "diagnos", "引物", "检测", "扩增", "诊断"))


def _wants_structures(q):
    ql = q.lower()
    return any(k in ql for k in (
        "structure", "3d", "protein", "plddt", "alphafold", "fold", "domain",
        "结构", "蛋白", "三维", "折叠", "结构域"))


def _primer_type(q):
    ql = q.lower()
    if "qpcr" in ql or "real-time" in ql or "qrt-pcr" in ql or "定量" in q:
        return "qPCR"
    if "pcr" in ql or "rt-pcr" in ql:
        return "PCR"
    return None


def _plan_tools(q, results, L):
    """Return (entity, ordered tool names, note shown in the trace)."""
    if not TOOLS_ENABLED:
        return None, [], L("Tool calls disabled — knowledge base only",
                           "工具调用已关闭——仅用知识库")
    entity = _entity_from_results(results) or _query_entity(q)
    if not entity:
        return None, [], L("No virus entity detected — knowledge base only",
                           "未识别到病毒实体——仅用知识库")
    plan = ["virus_profile"]
    if _wants_primers(q):
        plan.append("primers")
    if _wants_structures(q):
        plan.append("structures")
    plan.append("literature")
    return entity, plan, ""


def _tool_virus_profile(entity):
    # Local-first: the index lives on the same machine, so a gateway hiccup or
    # a 5–10 s HTTP timeout must not drop the profile tool.
    local = _local_virus_lookup(entity)
    hits = [local] if local else []
    if not hits:
        data = _api_get("search", {"q": entity, "type": "virus", "limit": 6})
        hits = data.get("data") or []
    if not hits:
        return None
    exact = [h for h in hits
             if str(h.get("n") or "").strip().lower() == entity.strip().lower()]
    rec = exact[0] if exact else hits[0]
    # 2026-12: 补齐新路由深链（/explore/、病害、检疫、疫情），旧结果只带
    # primers/phylo 两条；前端与模型都依赖 links 指路。
    links = dict(rec.get("x") or {})
    name_q = urllib.parse.quote(rec.get("n") or entity)
    links.setdefault("profile", rec.get("u") or f"/viruspage/?name={name_q}")
    links.setdefault("explore", "/explore/")
    links.setdefault("diseases", f"/diseases/?virus={name_q}")
    links.setdefault("regulatory", f"/regulatory/?virus={name_q}")
    links.setdefault("alerts", f"/alerts/?virus={name_q}")
    links.setdefault("knowledge", f"/knowledge/?aq={name_q}")
    # 2026-12: 把档案 JSON 里的检疫/病害/疫情/防控明细带进工具结果，
    # 让 KB agent 能逐条引用，而不是只知道计数。
    profile = {}
    slug = str(rec.get("slug") or "").strip()
    if slug:
        p = VIRUS_PAGES_DIR / f"{slug}.json"
        if p.exists():
            try:
                bundle = json.loads(p.read_text(encoding="utf-8"))
                regs = (bundle.get("regulations") or {}).get("rows") or []
                dis = (bundle.get("diseases") or {}).get("rows") or []
                outb = (bundle.get("outbreaks") or {}).get("rows") or []
                ctrl = (bundle.get("control") or {}).get("strategies") or []
                profile = {
                    "slug": slug,
                    "regulations": [{
                        "jurisdiction": r.get("jurisdiction"),
                        "iso3": r.get("iso3"),
                        "status": r.get("status_raw") or r.get("status_group"),
                        "authority": r.get("authority"),
                        "year": r.get("year") or str(r.get("effective_date") or "")[:4],
                        "source_url": r.get("source_url"),
                    } for r in regs[:8]],
                    "diseases": [{
                        "name": d.get("name"),
                        "confidence": d.get("confidence"),
                        "evidence": d.get("n_supported") or d.get("n_candidate"),
                        "url": d.get("url") or (d.get("pvdcdb") or {}).get("url"),
                    } for d in dis[:8]],
                    "outbreaks": [{
                        "date": r.get("date"),
                        "country": r.get("country"),
                        "title": (r.get("title") or "")[:180],
                        "source": r.get("source"),
                        "url": r.get("url") or r.get("source_url"),
                    } for r in outb[:5]],
                    "control": [{
                        "key": s.get("key"),
                        "name": s.get("name_en") or s.get("name_zh"),
                        "name_zh": s.get("name_zh"),
                        "confidence": s.get("confidence"),
                    } for s in ctrl[:6]],
                    "ai_summary": {
                        "en": (REPO_ROOT / "docs/data/virus_ai_summaries" / f"{slug}.en.json").exists(),
                        "zh": (REPO_ROOT / "docs/data/virus_ai_summaries" / f"{slug}.zh.json").exists(),
                        "url": links.get("profile"),
                    },
                }
            except Exception:
                profile = {}
    return {
        "name": rec.get("n") or entity,
        "summary": rec.get("s") or "",
        "aliases": [a for a in (rec.get("a") or []) if a][:8],
        "counts": rec.get("c") or {},
        "url": rec.get("u") or "",
        "links": links,
        "image": rec.get("img") or "",
        "profile": profile,
    }


def _tool_primers(entity, ptype=None):
    fields = ("Species,Pair_ID,Type,Segment,Fwd_Seq,Rev_Seq,Fwd_Tm,Rev_Tm,"
              "Product,GC_Fwd,GC_Rev,Method,Num_Seqs")
    params = {"q": entity, "page_size": 12, "sort": "Product", "order": "asc",
              "fields": fields}
    if ptype:
        params["Type"] = ptype
    data = _api_get("primers/catalog", params)
    items = data.get("data") or []
    if not items and ptype:
        params.pop("Type", None)
        data = _api_get("primers/catalog", params)
        items = data.get("data") or []
    seen, out = set(), []
    for p in items:
        key = (p.get("Fwd_Seq"), p.get("Rev_Seq"))
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
        if len(out) >= 5:
            break
    return {
        "items": out,
        "total": (data.get("meta") or {}).get("total", len(out)),
        "type": ptype or "all",
        "url": "/primers/search?q=" + urllib.parse.quote(entity),
    }


def _tool_structures(entity):
    data = _api_get("structures/rvpsd.proteins",
                    {"species": entity, "page_size": 6,
                     "sort": "plddt", "order": "desc"})
    items = data.get("data") or []
    total = (data.get("meta") or {}).get("total", len(items))
    if not items:
        data = _api_get("structures/rvpsd.proteins",
                        {"q": entity, "page_size": 6,
                         "sort": "plddt", "order": "desc"})
        items = data.get("data") or []
        total = (data.get("meta") or {}).get("total", len(items))
    try:
        uni = _api_get("structures/uniprot/proteins",
                       {"q": entity, "page_size": 4})
        uni_total = (uni.get("meta") or {}).get("total", 0)
        uni_items = uni.get("data") or []
    except Exception:
        uni_total, uni_items = 0, []
    return {
        "items": [{"acc": p.get("acc"), "product": p.get("product"),
                   "plddt": p.get("plddt"), "host": p.get("host"),
                   "species": p.get("species")} for p in items],
        "total": total,
        "uniprot_total": uni_total,
        "uniprot": [{"accession": p.get("accession"), "entry": p.get("entry"),
                     "organism": p.get("organism"), "length": p.get("length")}
                    for p in uni_items],
        "url": "/structures3d/",
    }


def _tool_literature(entity):
    fields = ("pmid,doi,title,abstract,journal,year,first_author,"
              "virus_name,host_plant")
    params = {"q": entity, "page_size": 6, "sort": "year", "order": "desc",
              "fields": fields}
    data = _api_get("literature/curated", params)
    items = data.get("data") or []
    total = (data.get("meta") or {}).get("total", len(items))
    if not items:
        data = _api_get("literature/papers", params)
        items = data.get("data") or []
        total = (data.get("meta") or {}).get("total", len(items))
    out = []
    for p in items:
        doi = (p.get("doi") or "").strip()
        pmid = str(p.get("pmid") or "").strip()
        if doi:
            url = f"https://doi.org/{doi}"
        elif pmid:
            url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
        else:
            url = ""
        out.append({
            "title": p.get("title") or "",
            "abstract": p.get("abstract") or "",
            "year": str(p.get("year") or ""),
            "journal": p.get("journal") or "",
            "doi": doi,
            "pmid": pmid,
            "virus": p.get("virus_name") or "",
            "host": p.get("host_plant") or "",
            "first_author": p.get("first_author") or "",
            "url": url,
        })
    return {
        "items": out,
        "total": total,
        "url": "/literature/?search=" + urllib.parse.quote(entity),
    }


def _iter_tool_calls(entity, plan, q, L):
    """Yield ('step', trace_step) and ('result', tool_name, payload).

    Running steps are emitted before the HTTP call; done/warn steps replace them
    by the same ``step`` id. A connection failure short-circuits the remaining
    tools so the answer can proceed on the knowledge base alone.
    """
    resolved = entity
    api_down = False
    for name in plan:
        if api_down:
            break
        run_en, run_zh, done_en, done_zh = _TOOL_LABELS[name]
        call_entity = entity if name == "virus_profile" else resolved
        detail = f"q={call_entity!r}"
        if name == "primers":
            ptype = _primer_type(q)
            if ptype:
                detail += f" · type={ptype}"
        yield ("step", _trace_step("tool_" + name, L(run_en, run_zh),
                                   detail, status="running"))
        t0 = time.perf_counter()
        try:
            if name == "virus_profile":
                data = _tool_virus_profile(entity)
            elif name == "primers":
                data = _tool_primers(resolved, _primer_type(q))
            elif name == "structures":
                data = _tool_structures(resolved)
            else:
                data = _tool_literature(resolved)
        except Exception as e:
            if _is_conn_error(e):
                detail = L("Tool service unavailable — continuing with knowledge base",
                           "工具服务不可用——继续使用知识库")
            else:
                detail = f"{type(e).__name__}: {str(e)[:160]}"
            yield ("step", _trace_step("tool_" + name, L(done_en, done_zh),
                                       detail, status="warn", ms=_ms_since(t0)))
            if _is_conn_error(e):
                api_down = True
            continue
        if not data:
            yield ("step", _trace_step(
                "tool_" + name, L(done_en, done_zh),
                L("No matching records", "未匹配到记录"),
                status="warn", ms=_ms_since(t0)))
            continue
        if name == "virus_profile":
            resolved = data.get("name") or resolved
            detail = data.get("summary") or resolved
            items = None
        elif name == "primers":
            items = data.get("items") or []
            products = [p.get("Product") for p in items if p.get("Product")]
            detail = L(
                f"{len(items)} pairs · product {min(products)}–{max(products)} bp" if products
                else f"{len(items)} pairs",
                f"{len(items)} 对 · 产物 {min(products)}–{max(products)} bp" if products
                else f"{len(items)} 对")
        elif name == "structures":
            items = data.get("items") or []
            top = items[0] if items else {}
            detail = L(
                f"{data.get('total', len(items))} RVPSD models · top pLDDT {top.get('plddt')}",
                f"{data.get('total', len(items))} 个 RVPSD 模型 · 最高 pLDDT {top.get('plddt')}")
        else:
            items = data.get("items") or []
            years = [p.get("year") for p in items if p.get("year")]
            span = f"{min(years)}–{max(years)}" if years else "n/a"
            detail = L(f"{len(items)} papers · {span}", f"{len(items)} 篇论文 · {span}")
        if name != "virus_profile" and not items:
            yield ("step", _trace_step(
                "tool_" + name, L(done_en, done_zh),
                L("No matching records", "未匹配到记录"),
                status="warn", ms=_ms_since(t0)))
            continue
        yield ("step", _trace_step("tool_" + name, L(done_en, done_zh),
                                   detail, ms=_ms_since(t0)))
        yield ("result", name, data)


def _paper_card_from_tool(p, ref):
    return {
        "ref": ref,
        "title": p.get("title") or "",
        "abstract": (p.get("abstract") or "")[:1600],
        "year": str(p.get("year") or ""),
        "doi": p.get("doi") or "",
        "pmid": str(p.get("pmid") or ""),
        "journal": p.get("journal") or "",
        "virus": p.get("virus") or "",
        "host": p.get("host") or "",
        "first_author": p.get("first_author") or "",
        "url": p.get("url") or "",
        "section": "",
    }


def _tool_outputs(tool_data):
    """Convert tool payloads into numbered fragment drafts and UI cards."""
    frags, cards = [], []
    p = tool_data.get("virus_profile")
    if p:
        counts = p.get("counts") or {}
        count_txt = ", ".join(f"{k}={v}" for k, v in counts.items()
                              if isinstance(v, (int, float)))
        text = p.get("summary") or ""
        if count_txt:
            text += f"\nCounts: {count_txt}"
        if p.get("aliases"):
            text += "\nAliases: " + ", ".join(p["aliases"][:6])
        prof = p.get("profile") or {}
        regs = prof.get("regulations") or []
        if regs:
            text += "\nQuarantine status: " + "; ".join(
                f"{r.get('jurisdiction')} — {r.get('status')}"
                + (f" ({r.get('year')})" if r.get("year") else "")
                + (f" [{r.get('source_url')}]" if r.get("source_url") else "")
                for r in regs[:6])
        dis = prof.get("diseases") or []
        if dis:
            text += "\nLinked diseases: " + "; ".join(
                f"{d.get('name')} ({d.get('confidence') or 'n/a'})" for d in dis[:6])
        outb = prof.get("outbreaks") or []
        if outb:
            text += "\nOutbreaks: " + "; ".join(
                f"{r.get('date') or ''} {r.get('country') or ''} {r.get('title') or ''}".strip()
                for r in outb[:4])
        ctrl = prof.get("control") or []
        if ctrl:
            text += "\nControl: " + "; ".join(
                (s.get("name") or s.get("name_zh") or s.get("key") or "") for s in ctrl[:5])
        if prof.get("ai_summary"):
            ai = prof["ai_summary"]
            if ai.get("en") or ai.get("zh"):
                text += f"\nAI Summary available: {ai.get('url') or ''}"
        if p.get("links"):
            text += "\nDeep links: " + "; ".join(
                f"{k}={v}" for k, v in p["links"].items() if v)
        frags.append({"header": p.get("name") or "", "text": text,
                      "source": "Virus Profile", "title": p.get("name") or "",
                      "url": p.get("url") or ""})
        cards.append({"kind": "profile", "data": p})
    pr = tool_data.get("primers")
    if pr and pr.get("items"):
        for item in pr["items"][:5]:
            text = (f"Species: {item.get('Species')}; Pair: {item.get('Pair_ID')}; "
                    f"Type: {item.get('Type')}; Forward: {item.get('Fwd_Seq')}; "
                    f"Reverse: {item.get('Rev_Seq')}; Tm: {item.get('Fwd_Tm')}/"
                    f"{item.get('Rev_Tm')}; Product: {item.get('Product')} bp; "
                    f"GC: {item.get('GC_Fwd')}/{item.get('GC_Rev')}; "
                    f"Method: {item.get('Method')}")
            frags.append({"header": f"{item.get('Pair_ID')} · {item.get('Species')}",
                          "text": text, "source": "Primers",
                          "title": f"{item.get('Pair_ID')} · {item.get('Species')}",
                          "url": pr.get("url") or ""})
        cards.append({"kind": "primers", "data": pr})
    st = tool_data.get("structures")
    if st and st.get("items"):
        for item in st["items"][:5]:
            text = (f"Protein: {item.get('product') or 'n/a'}; "
                    f"Accession: {item.get('acc')}; pLDDT: {item.get('plddt')}; "
                    f"Host: {item.get('host') or 'n/a'}; Source: RVPSD")
            frags.append({"header": f"{item.get('product') or 'protein'} · {item.get('acc')}",
                          "text": text, "source": "Structure",
                          "title": f"{item.get('product') or 'protein'} · {item.get('acc')}",
                          "url": st.get("url") or ""})
        if st.get("uniprot"):
            text = "UniProt structure coverage: " + "; ".join(
                f"{u.get('accession')} {u.get('entry')} ({u.get('organism')})"
                for u in st["uniprot"][:4])
            frags.append({"header": "UniProt structure coverage", "text": text,
                          "source": "Structure", "title": "UniProt structure coverage",
                          "url": st.get("url") or ""})
        cards.append({"kind": "structures", "data": st})
    lt = tool_data.get("literature")
    if lt and lt.get("items"):
        for item in lt["items"][:6]:
            frags.append({
                "header": f"{item.get('title')} ({item.get('year')}, {item.get('journal')})",
                "text": (item.get("abstract") or "")[:900],
                "source": "Literature", "title": item.get("title") or "",
                "url": item.get("url") or "", "year": item.get("year") or "",
                "paper": item})
    return frags, cards


def _merge_tool_outputs(fragments, tool_data):
    """Append tool fragments at N+1... and return (sources, literature, cards)."""
    tool_frags, tool_cards = _tool_outputs(tool_data)
    sources, literature = [], []
    seen_src, seen_paper = set(), set()
    base_n = len(fragments)
    for i, tf in enumerate(tool_frags, base_n + 1):
        fragments.append(f"[{i}] [{tf['source']}] {tf['header']}\n{tf['text']}")
        key = (tf["source"], tf["title"])
        if key not in seen_src:
            seen_src.add(key)
            src = {"ref": i, "title": tf["title"], "source": tf["source"],
                   "url": tf["url"]}
            if tf.get("year"):
                src["year"] = tf["year"]
            sources.append(src)
        if tf.get("paper"):
            card = _paper_card_from_tool(tf["paper"], i)
            pkey = card.get("doi") or card.get("pmid") or \
                (card.get("title") or "").lower()[:120]
            if pkey not in seen_paper:
                seen_paper.add(pkey)
                literature.append(card)
    return sources, literature, tool_cards


def _source_digest(results):
    counts = Counter(r["source"] for r in results)
    return " · ".join(f"{k} {v}" for k, v in counts.most_common())


def _section_label(r):
    """Leaf section plus its genus/species context (ICTV concatenates chapters)."""
    sec = (r.get("section") or "").strip()
    tx = (r.get("taxon") or "").strip()
    if not sec:
        return ""
    if tx and not re.match(r"^(Family|Genus|Species):", sec, re.I):
        return f"{tx} › {sec}"
    return sec


def _frag_header(i, r):
    """Fragment header: provenance + all sections included in expanded text."""
    h = f"[{i}] [{r['source']}] {r['title']}"
    sec = _section_label(r)
    if sec:
        h += f" — Section: {sec}"
    try:
        extra = sr.extra_sections(r, primary_label=sec)
        if extra:
            h += f" (also includes: {'; '.join(extra)})"
    except Exception:  # noqa: BLE001
        pass
    if r["source"] == "Papers":
        prov = []
        if r.get("year"): prov.append(r["year"])
        if r.get("doi"): prov.append(f"doi:{r['doi']}")
        elif r.get("pmid"): prov.append(f"PMID:{r['pmid']}")
        if prov: h += f" ({', '.join(prov)})"
    return h


def _frag_text(r):
    """Per-result character budget (expanded results get bounded extra room)."""
    text = r.get("text") or ""
    cap = r.get("frag_chars")
    try:
        cap = int(cap) if cap else FRAG_CHARS
    except (TypeError, ValueError):
        cap = FRAG_CHARS
    cap = max(FRAG_CHARS, min(cap, FRAG_CHARS + max(0, STRUCT_EXTRA_CHARS) + 64))
    return text[:cap]


def _build_messages(sys_prompt, history, ctx, q):
    msgs = [{"role": "system", "content": sys_prompt}]
    for m in history:
        msgs.append({"role": "user" if m["role"] == "user" else "assistant",
                     "content": m["content"][:800]})
    msgs.append({"role": "user", "content": f"Fragments:\n\n{ctx}\n\nQuestion: {q}"})
    return msgs


def _iter_llm(api_url, api_key, model, msgs):
    """Stream DeepSeek deltas as (kind, text); kind is 'reasoning' or 'content'."""
    import requests
    with requests.post(
        api_url,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "messages": msgs, "temperature": 0.2,
              "max_tokens": MAX_TOKENS, "stream": True},
        timeout=(15, 180),
        stream=True,
    ) as r:
        r.raise_for_status()
        for raw in r.iter_lines(decode_unicode=True):
            if not raw:
                continue
            line = raw.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
                if obj.get("error"):
                    raise RuntimeError(str(obj.get("error")))
                delta = (obj.get("choices") or [{}])[0].get("delta") or {}
            except RuntimeError:
                raise
            except Exception:
                continue
            rc = delta.get("reasoning_content")
            if rc:
                yield ("reasoning", rc)
            c = delta.get("content")
            if c:
                yield ("content", c)


def _sse(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


SYS_PROMPT = answer_prompt.SYS_PROMPT


EVIDENCE_MODE = os.environ.get("KNOWLEDGE_EVIDENCE_MODE", "soft")
# Kept as module aliases for compatibility; actual wording lives in
# answer_prompt.py (legacy strings via KNOWLEDGE_PROMPT_STYLE=legacy).
_EVIDENCE_HARD = answer_prompt.EVIDENCE_HARD
_EVIDENCE_SOFT = answer_prompt.EVIDENCE_SOFT


def knowledge_evidence_note() -> str:
    """Evidence instruction appended when the evidence gate looks weak.

    soft (default): answer supported parts, name the unsupported ones.
    hard: strict wording for partial evidence (kept via KNOWLEDGE_EVIDENCE_MODE).
    Set KNOWLEDGE_PROMPT_STYLE=legacy to restore the pre-2026-12 wording.
    """
    return answer_prompt.get_evidence_note(EVIDENCE_MODE)


def _classify_meta_route(q):
    """Meta shortcut with content-question guard.

    retriever.classify_meta_query matches the bare English pattern
    "how many species/viruses..." even inside taxonomic questions such as
    "When was the family Anaerodiviridae established and how many species
    does it currently include?".  Only route those to live stats when the
    query actually refers to the corpus/system; otherwise answer from the KB.
    """
    return sr.refine_meta_kind(q, classify_meta_query(q))


def _enhance_retrieval(q, results, top_k=12):
    """Apply deterministic hint re-rank + supplementary section evidence.

    Wrapped in try/except: any failure falls back to the untouched retrieval
    output so the previous behaviour is preserved.
    """
    if not STRUCT_ENHANCE or not results:
        return results
    try:
        return sr.enhance_results(
            q, results, kb=_init_kb(),
            base_chars=FRAG_CHARS, extra_chars=STRUCT_EXTRA_CHARS,
            max_extra=STRUCT_MAX_EXTRA)
    except Exception:  # noqa: BLE001
        return results


@app.route("/query", methods=["POST"])
def query():
    denied = _quota_gate()
    if denied:
        return denied
    t0 = time.perf_counter()
    data = request.get_json(force=True)
    q = str(data.get("query") or "").strip()
    conv_id = (data.get("conversation_id") or "").strip()
    if not q: return jsonify({"error": "query required"}), 400
    if len(q) > MAX_QUERY_CHARS:
        return jsonify({"error": f"query too long (max {MAX_QUERY_CHARS} chars)"}), 400
    user_key = str(data.get("api_key") or "")
    if len(user_key) > MAX_API_KEY_CHARS:
        return jsonify({"error": "api_key too long"}), 400
    conv_id = conv_id[:64]
    deep_raw = data.get("deep")
    deep_quota = deep_raw in ("quota", "2", 2)
    deep = bool(deep_raw)
    kb = _init_kb()
    cid = _ensure_client()
    L = _labels(q)
    trace = [_trace_step("received", L("Question received", "已接收问题"), q[:160])]
    # 会话：无效/他人的 conv_id 一律视为新开会话
    if conv_id and not _conv_owned(conv_id, cid):
        conv_id = ""
    is_new = not conv_id
    if is_new:
        conv_id = uuid.uuid4().hex[:16]
        conn = _db()
        conn.execute("INSERT INTO conversations(id, client_id, user_id, title, created_at) VALUES(?,?,?,?,?)",
                     (conv_id, cid, _sso_uid(), q[:40], __import__("time").strftime("%Y-%m-%d %H:%M")))
        conn.commit(); conn.close()
    history = [] if is_new else _recent_messages(conv_id, 6)

    # ── META route: corpus stats / identity ────────────────────────────────
    # These questions are about the system, not about plant virology.  Sending
    # them to the generator previously wasted a retrieval + LLM call and let
    # the model invent a corpus size.  Answer from live statistics instead.
    meta_kind = _classify_meta_route(q)
    if meta_kind:
        lang = "zh" if has_cjk(q) else "en"
        answer = (
            identity_answer(lang)
            if meta_kind == "identity"
            else format_kb_stats(kb.stats(), lang)
        )
        _save_message(conv_id, "user", q)
        _save_message(conv_id, "assistant", answer)
        trace += [
            _trace_step("relevance", L("Checking query relevance", "判断问题类型"),
                        L("Meta question — answered from live statistics",
                          "系统/统计问题——使用实时统计回答")),
            _trace_step("shortcut", L("No retrieval, no LLM", "无需检索、无需 LLM"),
                        L("0 fragments · 0 API calls", "0 个片段 · 0 次 API 调用"),
                        ms=_ms_since(t0)),
        ]
        return jsonify({
            "answer": answer, "sources": [], "fragments": [], "query": q,
            "conversation_id": conv_id, "route": "meta",
            "evidence": {"coverage": None, "weak": False},
            "citation_valid": True, "trace": trace, "literature": [],
            "reasoning": "", "elapsed_ms": _ms_since(t0),
        })

    # 多轮追问：把上一条用户消息主题并入检索词（轻量 query rewrite），
    # 否则 "How is it transmitted?" 这类追问检索不到指代对象
    retrieval_q = q
    if has_cjk(q):
        en_q = _translate_query(q)
        if en_q:
            retrieval_q = en_q
            trace.append(_trace_step(
                "query_translation", L("Translating Chinese query", "中文查询翻译"),
                L("retrieval uses the English translation", "检索使用英文翻译")))
    if history:
        last_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
        if last_user:
            retrieval_q = f"{last_user[:120]} {retrieval_q}"
    t_ret = time.perf_counter()
    base_results, hybrid_note, aspects = _multiaspect_retrieve(
        retrieval_q, int(os.environ.get("KNOWLEDGE_TOP_K", "12")), PER_DOC_LIMIT)
    results = base_results
    deep_note = ""
    if deep:
        deep_rows, deep_note = _run_deep(retrieval_q, 8, deep_quota)
        if deep_rows:
            results = _merge_deep(base_results, deep_rows)
        trace.append(_trace_step(
            "deep_retrieval", L("SAG2 deep retrieval", "SAG2 深度检索"),
            L(f"{len(deep_rows)} hits · {deep_note}" + (" · quota" if deep_quota else ""),
              f"{len(deep_rows)} 条 · {deep_note}" + (" · 来源配额" if deep_quota else "")),
            status="done" if deep_rows else "warn"))
    results = _enhance_retrieval(
        retrieval_q, results, int(os.environ.get("KNOWLEDGE_TOP_K", "12")))
    retrieval_ms = _ms_since(t_ret)
    rewritten = retrieval_q != q
    trace.append(_trace_step(
        "relevance", L("Checking query relevance", "判断问题类型"),
        L("Knowledge-base question", "知识库内容问题") +
        (L(" · query rewritten with previous turn", " · 已结合上一轮追问改写") if rewritten else "")))
    trace.append(_trace_step(
        "retrieval", L("Hybrid retrieval", "混合检索"),
        L(f"{len(results)} fragments · {hybrid_note}", f"命中 {len(results)} 个片段 · {hybrid_note}"),
        code=_hybrid_code(), ms=retrieval_ms))
    if not results:
        trace.append(_trace_step("hits", L("No matching fragments", "未命中片段"),
                                 L("BM25 and full-text fallback both returned nothing",
                                   "BM25 与全文兜底均无结果"), status="warn"))
        answer = "No relevant information found in the knowledge base."
        _save_message(conv_id, "user", q)
        _save_message(conv_id, "assistant", answer)
        return jsonify({"answer": answer,
                        "sources": [], "literature": [], "fragments": [], "query": q,
                        "conversation_id": conv_id, "route": "kb",
                        "evidence": {"coverage": 0.0, "weak": True},
                        "citation_valid": True, "trace": trace,
                        "reasoning": "", "elapsed_ms": _ms_since(t0)})
    trace.append(_trace_step("hits", L("Loaded fragments", "已加载片段"),
                             _source_digest(results) + f" · top score {results[0].get('score')}"))
    # Pre-generation evidence gate: KB coverage is measured before tools; the
    # final evidence step is emitted after tool calls, which may add direct
    # structured evidence (primers/structures/literature).
    strength = evidence_strength(retrieval_q, results, top_n=min(len(results), 10))
    cov = strength.get("coverage")

    fragments = [f"{_frag_header(i, r)}\n{_frag_text(r)}" for i, r in enumerate(results, 1)]

    entity, plan, plan_note = _plan_tools(q, results, L)
    plan_names = {
        "virus_profile": L("Virus profile", "病毒档案"),
        "primers": L("Primers", "引物"),
        "structures": L("Structures", "结构"),
        "literature": L("Literature", "文献"),
    }
    trace.append(_trace_step(
        "tool_plan", L("Planning tool calls", "规划工具调用"),
        (" · ".join(plan_names[n] for n in plan)) if plan else plan_note,
        status="done" if plan else "warn"))
    tool_data = {}
    if plan:
        for ev in _iter_tool_calls(entity, plan, q, L):
            if ev[0] == "step":
                if ev[1].get("status") != "running":
                    trace.append(ev[1])
            else:
                tool_data[ev[1]] = ev[2]
    tool_sources, tool_lit, tool_cards = _merge_tool_outputs(fragments, tool_data)
    ctx = "\n\n".join(fragments)
    strength = dict(strength)
    tool_frag_count = len(fragments) - len(results)
    if tool_frag_count:
        strength["tool_fragments"] = tool_frag_count
        if strength.get("weak") and tool_frag_count >= 2:
            strength["weak"] = False
            strength["boosted_by_tools"] = True
    sources = _build_sources(results)
    seen_src = {(s.get("source"), s.get("title")) for s in sources}
    for s in tool_sources:
        k = (s["source"], s["title"])
        if k not in seen_src:
            seen_src.add(k)
            sources.append(s)
    literature = _build_literature(results)
    seen_paper = {(p.get("doi") or p.get("pmid") or
                   (p.get("title") or "").lower()[:120]) for p in literature}
    for card in tool_lit:
        k = card.get("doi") or card.get("pmid") or \
            (card.get("title") or "").lower()[:120]
        if k not in seen_paper:
            seen_paper.add(k)
            literature.append(card)
    cov_txt = "n/a" if cov is None else f"{cov:.2f}"
    ev_detail = L(
        f"coverage {cov_txt} · {'weak' if strength.get('weak') else 'strong'}",
        f"覆盖率 {cov_txt} · {'弱' if strength.get('weak') else '强'}")
    if strength.get("tool_fragments"):
        ev_detail += L(f" · +{strength['tool_fragments']} tool fragments",
                       f" · +{strength['tool_fragments']} 个工具片段")
    trace.append(_trace_step(
        "evidence", L("Assessing evidence", "评估证据强度"), ev_detail,
        status="warn" if strength.get("weak") else "done"))
    env = _load_env()
    api_key = env.get("AI_API_KEY", "")
    api_url = env.get("AI_API_URL", DEFAULT_LLM_URL)
    model = env.get("AI_MODEL", "deepseek-chat")
    # SSRF 护栏：客户端可传 base_url/api_url，但只允许 DeepSeek 官方前缀，
    # 否则 400 拒绝（服务端不再代访任意 URL）；env 配置的白名单外端点同样拒绝。
    req_url = str(data.get("base_url") or data.get("api_url") or "").strip()
    if req_url:
        if not _llm_url_allowed(req_url):
            return jsonify({"error": "base_url not allowed (only https://api.deepseek.com)"}), 400
        api_url = req_url
    elif not _llm_url_allowed(api_url):
        return jsonify({"error": "AI_API_URL outside allow-list (https://api.deepseek.com)"}), 500
    if not api_key and not user_key:
        trace.append(_trace_step(
            "generate", L("Answer not generated", "未生成回答"),
            L("API key not configured — returning retrieved fragments only",
              "未配置 API Key——仅返回检索片段"), status="warn"))
        answer = "API key not configured."
        _save_message(conv_id, "user", q)
        _save_message(conv_id, "assistant", answer, sources)
        return jsonify({"answer": answer, "sources": sources,
                        "literature": literature, "tool_cards": tool_cards,
                        "fragments": fragments, "query": q,
                        "conversation_id": conv_id, "route": "kb", "evidence": strength,
                        "citation_valid": True, "invalid_citations": [],
                        "trace": trace, "reasoning": "", "elapsed_ms": _ms_since(t0)})
    reasoning = ""
    gen_started = time.perf_counter()
    try:
        import requests
        sys_prompt = SYS_PROMPT
        if strength.get("weak"):
            # The fragments matched only part of the question. Say so in the
            # prompt instead of hoping the model notices the gap itself.
            sys_prompt += knowledge_evidence_note()
        msgs = _build_messages(sys_prompt, history, ctx, q)
        r = requests.post(api_url, headers={"Authorization": f"Bearer {user_key or api_key}", "Content-Type": "application/json"}, json={"model": model, "messages": msgs, "temperature": 0.2, "max_tokens": MAX_TOKENS, "stream": False}, timeout=150)
        r.raise_for_status()
        payload = r.json()
        if payload.get("error"):
            raise RuntimeError(str(payload["error"]))
        message = payload["choices"][0]["message"]
        answer = message.get("content") or ""
        reasoning = message.get("reasoning_content") or ""
    except Exception as e:
        answer = f"AI generation failed: {e}"
    gen_ms = _ms_since(gen_started)
    trace.append(_trace_step(
        "generate", L("Generating answer", "生成回答"),
        f"{model} · " + L("non-stream", "同步"),
        ms=gen_ms, status="warn" if answer.startswith("AI generation failed:") else "done"))
    if reasoning:
        trace.append(_trace_step(
            "reasoning", L("Model reasoning", "模型推理"),
            L(f"{len(reasoning)} chars", f"{len(reasoning)} 字符")))
    _save_message(conv_id, "user", q)
    _save_message(conv_id, "assistant", answer, sources)
    # Citation sanity check (same contract as the pv_rag pipeline): [N] must
    # point at a fragment that was actually in the prompt.  Surfaced, not
    # blocking — the UI can flag an invalid answer.
    _cit = sr.citation_report(answer, len(fragments))
    cited, invalid_citations = set(_cit["cited"]), _cit["invalid"]
    trace.append(_trace_step(
        "citations", L("Verifying citations", "校验引用"),
        L(f"{len(cited)} cited · {len(invalid_citations)} invalid",
          f"{len(cited)} 处引用 · {len(invalid_citations)} 处无效"),
        status="warn" if invalid_citations else "done"))
    return jsonify({"answer": answer, "sources": sources,
                    "literature": literature, "tool_cards": tool_cards,
                    "fragments": fragments, "query": q,
                    "conversation_id": conv_id, "route": "kb",
                    "evidence": strength, "trace": trace, "reasoning": reasoning,
                    "citation_valid": not invalid_citations,
                    "invalid_citations": invalid_citations,
                    "elapsed_ms": _ms_since(t0)})


@app.route("/query/stream", methods=["POST"])
def query_stream():
    """SSE variant of /query: emits real pipeline steps, answer deltas, then done.

    The browser reads ``event: step|delta|reasoning|done|error`` frames.  The
    non-stream route stays in place for clients that cannot consume SSE.
    """
    denied = _quota_gate()
    if denied:
        return denied
    t0 = time.perf_counter()
    data = request.get_json(force=True) or {}
    q = str(data.get("query") or "").strip()
    conv_id = (data.get("conversation_id") or "").strip()
    if not q:
        return jsonify({"error": "query required"}), 400
    if len(q) > MAX_QUERY_CHARS:
        return jsonify({"error": f"query too long (max {MAX_QUERY_CHARS} chars)"}), 400
    user_key = str(data.get("api_key") or "")
    if len(user_key) > MAX_API_KEY_CHARS:
        return jsonify({"error": "api_key too long"}), 400
    conv_id = conv_id[:64]
    cid = _ensure_client()
    L = _labels(q)

    # Conversation bookkeeping runs before the first byte so the cookie and
    # conv_id are available even if the client disconnects immediately.
    if conv_id and not _conv_owned(conv_id, cid):
        conv_id = ""
    is_new = not conv_id
    if is_new:
        conv_id = uuid.uuid4().hex[:16]
        conn = _db()
        conn.execute("INSERT INTO conversations(id, client_id, user_id, title, created_at) VALUES(?,?,?,?,?)",
                     (conv_id, cid, _sso_uid(), q[:40], __import__("time").strftime("%Y-%m-%d %H:%M")))
        conn.commit(); conn.close()
    history = [] if is_new else _recent_messages(conv_id, 6)
    meta_kind = _classify_meta_route(q)
    env = _load_env()
    api_key = env.get("AI_API_KEY", "")
    api_url = env.get("AI_API_URL", DEFAULT_LLM_URL)
    model = env.get("AI_MODEL", "deepseek-chat")
    req_url = str(data.get("base_url") or data.get("api_url") or "").strip()
    url_error = ""
    if req_url:
        if not _llm_url_allowed(req_url):
            url_error = "base_url not allowed (only https://api.deepseek.com)"
        else:
            api_url = req_url
    elif not _llm_url_allowed(api_url):
        url_error = "AI_API_URL outside allow-list (https://api.deepseek.com)"
    if url_error:
        return jsonify({"error": url_error}), 400 if req_url else 500

    def gen():
        trace = [_trace_step("received", L("Question received", "已接收问题"), q[:160])]
        yield _sse("step", trace[-1])
        if meta_kind:
            lang = "zh" if has_cjk(q) else "en"
            rel = _trace_step("relevance", L("Checking query relevance", "判断问题类型"),
                              L("Meta question — answered from live statistics",
                                "系统/统计问题——使用实时统计回答"))
            yield _sse("step", rel)
            trace.append(rel)
            yield _sse("step", _trace_step("index", L("Loading live statistics", "加载实时统计"),
                                           L("no retrieval needed", "无需检索"),
                                           status="running"))
            kb = _init_kb()
            answer = (identity_answer(lang) if meta_kind == "identity"
                      else format_kb_stats(kb.stats(), lang))
            idx = _trace_step("index", L("Live statistics ready", "实时统计就绪"),
                              L(f"{len(kb._docs):,} documents", f"{len(kb._docs):,} 篇文档"),
                              ms=_ms_since(t0))
            yield _sse("step", idx)
            trace.append(idx)
            shortcut = _trace_step("shortcut", L("No retrieval, no LLM", "无需检索、无需 LLM"),
                                   L("0 fragments · 0 API calls", "0 个片段 · 0 次 API 调用"))
            yield _sse("step", shortcut)
            trace.append(shortcut)
            _save_message(conv_id, "user", q)
            _save_message(conv_id, "assistant", answer)
            yield _sse("delta", {"text": answer})
            yield _sse("done", {"answer": answer, "sources": [], "literature": [],
                                "fragments": [], "query": q, "conversation_id": conv_id,
                                "route": "meta", "evidence": {"coverage": None, "weak": False},
                                "trace": trace, "reasoning": "", "citation_valid": True,
                                "invalid_citations": [], "elapsed_ms": _ms_since(t0)})
            return

        yield _sse("step", _trace_step("relevance", L("Checking query relevance", "判断问题类型"),
                                       L("Knowledge-base question", "知识库内容问题")))
        trace.append(_trace_step("relevance", L("Checking query relevance", "判断问题类型"),
                                 L("Knowledge-base question", "知识库内容问题")))
        retrieval_q = q
        if has_cjk(q):
            en_q = _translate_query(q)
            if en_q:
                retrieval_q = en_q
                step = _trace_step("query_translation",
                                   L("Translating Chinese query", "中文查询翻译"),
                                   L("retrieval uses the English translation", "检索使用英文翻译"))
                yield _sse("step", step)
                trace.append(step)
        if history:
            last_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
            if last_user:
                retrieval_q = f"{last_user[:120]} {retrieval_q}"
        if retrieval_q != q:
            detail = L("Query rewritten with previous turn", "已结合上一轮追问改写")
            yield _sse("step", _trace_step("rewrite", L("Rewriting query", "改写检索词"), detail))
            trace.append(_trace_step("rewrite", L("Rewriting query", "改写检索词"), detail))
        yield _sse("step", _trace_step("index", L("Loading knowledge index", "加载知识索引"),
                                       L("first request may take a few seconds", "首次请求可能需要几秒"),
                                       status="running"))
        kb = _init_kb()
        yield _sse("step", _trace_step("index", L("Knowledge index ready", "知识索引就绪"),
                                       L(f"{len(kb._docs):,} documents", f"{len(kb._docs):,} 篇文档"),
                                       ms=_ms_since(t0)))
        trace.append(_trace_step("index", L("Knowledge index ready", "知识索引就绪"),
                                 L(f"{len(kb._docs):,} documents", f"{len(kb._docs):,} 篇文档"),
                                 ms=_ms_since(t0)))
        t_ret = time.perf_counter()
        results, hybrid_note, aspects = _multiaspect_retrieve(
        retrieval_q, int(os.environ.get("KNOWLEDGE_TOP_K", "12")), PER_DOC_LIMIT)
        results = _enhance_retrieval(
        retrieval_q, results, int(os.environ.get("KNOWLEDGE_TOP_K", "12")))
        retrieval_ms = _ms_since(t_ret)
        step = _trace_step("retrieval", L("Hybrid retrieval", "混合检索"),
                           L(f"{len(results)} fragments · {hybrid_note}",
                             f"命中 {len(results)} 个片段 · {hybrid_note}"),
                           code=_hybrid_code(), ms=retrieval_ms)
        yield _sse("step", step)
        trace.append(step)
        if not results:
            step = _trace_step("hits", L("No matching fragments", "未命中片段"),
                               L("BM25 and full-text fallback both returned nothing",
                                 "BM25 与全文兜底均无结果"), status="warn")
            yield _sse("step", step)
            trace.append(step)
            answer = "No relevant information found in the knowledge base."
            _save_message(conv_id, "user", q)
            _save_message(conv_id, "assistant", answer)
            yield _sse("delta", {"text": answer})
            yield _sse("done", {"answer": answer, "sources": [], "literature": [],
                                "fragments": [], "query": q, "conversation_id": conv_id,
                                "route": "kb", "evidence": {"coverage": 0.0, "weak": True},
                                "trace": trace, "reasoning": "", "citation_valid": True,
                                "invalid_citations": [], "elapsed_ms": _ms_since(t0)})
            return
        step = _trace_step("hits", L("Loaded fragments", "已加载片段"),
                           _source_digest(results) + f" · top score {results[0].get('score')}")
        yield _sse("step", step)
        trace.append(step)
        strength = evidence_strength(retrieval_q, results, top_n=min(len(results), 10))
        cov = strength.get("coverage")

        fragments = [f"{_frag_header(i, r)}\n{_frag_text(r)}" for i, r in enumerate(results, 1)]

        entity, plan, plan_note = _plan_tools(q, results, L)
        plan_names = {
            "virus_profile": L("Virus profile", "病毒档案"),
            "primers": L("Primers", "引物"),
            "structures": L("Structures", "结构"),
            "literature": L("Literature", "文献"),
        }
        step = _trace_step(
            "tool_plan", L("Planning tool calls", "规划工具调用"),
            (" · ".join(plan_names[n] for n in plan)) if plan else plan_note,
            status="done" if plan else "warn")
        yield _sse("step", step)
        trace.append(step)
        tool_data = {}
        if plan:
            for ev in _iter_tool_calls(entity, plan, q, L):
                if ev[0] == "step":
                    yield _sse("step", ev[1])
                    if ev[1].get("status") != "running":
                        trace.append(ev[1])
                else:
                    tool_data[ev[1]] = ev[2]
        tool_sources, tool_lit, tool_cards = _merge_tool_outputs(fragments, tool_data)
        ctx = "\n\n".join(fragments)
        strength = dict(strength)
        tool_frag_count = len(fragments) - len(results)
        if tool_frag_count:
            strength["tool_fragments"] = tool_frag_count
            if strength.get("weak") and tool_frag_count >= 2:
                strength["weak"] = False
                strength["boosted_by_tools"] = True
        sources = _build_sources(results)
        seen_src = {(s.get("source"), s.get("title")) for s in sources}
        for s in tool_sources:
            k = (s["source"], s["title"])
            if k not in seen_src:
                seen_src.add(k)
                sources.append(s)
        literature = _build_literature(results)
        seen_paper = {(p.get("doi") or p.get("pmid") or
                       (p.get("title") or "").lower()[:120]) for p in literature}
        for card in tool_lit:
            k = card.get("doi") or card.get("pmid") or \
                (card.get("title") or "").lower()[:120]
            if k not in seen_paper:
                seen_paper.add(k)
                literature.append(card)
        cov_txt = "n/a" if cov is None else f"{cov:.2f}"
        ev_detail = L(
            f"coverage {cov_txt} · {'weak' if strength.get('weak') else 'strong'}",
            f"覆盖率 {cov_txt} · {'弱' if strength.get('weak') else '强'}")
        if strength.get("tool_fragments"):
            ev_detail += L(f" · +{strength['tool_fragments']} tool fragments",
                           f" · +{strength['tool_fragments']} 个工具片段")
        step = _trace_step(
            "evidence", L("Assessing evidence", "评估证据强度"), ev_detail,
            status="warn" if strength.get("weak") else "done")
        yield _sse("step", step)
        trace.append(step)
        if not api_key and not user_key:
            step = _trace_step("generate", L("Answer not generated", "未生成回答"),
                               L("API key not configured — returning retrieved fragments only",
                                 "未配置 API Key——仅返回检索片段"), status="warn")
            yield _sse("step", step)
            trace.append(step)
            answer = "API key not configured."
            _save_message(conv_id, "user", q)
            _save_message(conv_id, "assistant", answer, sources)
            yield _sse("delta", {"text": answer})
            yield _sse("done", {"answer": answer, "sources": sources, "literature": literature,
                                "tool_cards": tool_cards, "fragments": fragments, "query": q,
                                "conversation_id": conv_id,
                                "route": "kb", "evidence": strength, "trace": trace,
                                "reasoning": "", "citation_valid": True,
                                "invalid_citations": [], "elapsed_ms": _ms_since(t0)})
            return

        step = _trace_step("generate", L("Generating answer", "生成回答"),
                           f"{model} · " + L("stream", "流式"), status="running")
        yield _sse("step", step)
        gen_started = time.perf_counter()
        answer_parts, reasoning_parts = [], []
        try:
            import requests
            sys_prompt = SYS_PROMPT
            if strength.get("weak"):
                sys_prompt += knowledge_evidence_note()
            msgs = _build_messages(sys_prompt, history, ctx, q)
            for kind, text in _iter_llm(api_url, user_key or api_key, model, msgs):
                if kind == "reasoning":
                    reasoning_parts.append(text)
                    yield _sse("reasoning", {"text": text})
                else:
                    answer_parts.append(text)
                    yield _sse("delta", {"text": text})
            answer = "".join(answer_parts)
            reasoning = "".join(reasoning_parts)
            gen_status = "done"
        except Exception as e:
            answer = f"AI generation failed: {e}"
            reasoning = "".join(reasoning_parts)
            yield _sse("delta", {"text": answer})
            gen_status = "warn"
        gen_ms = _ms_since(gen_started)
        step = _trace_step("generate", L("Answer generated", "回答生成完成"),
                           f"{model} · " + L(f"{gen_ms} ms", f"{gen_ms} 毫秒"),
                           ms=gen_ms, status=gen_status)
        yield _sse("step", step)
        trace.append(step)
        if reasoning:
            step = _trace_step("reasoning", L("Model reasoning", "模型推理"),
                               L(f"{len(reasoning)} chars", f"{len(reasoning)} 字符"))
            yield _sse("step", step)
            trace.append(step)
        _save_message(conv_id, "user", q)
        _save_message(conv_id, "assistant", answer, sources)
        _cit = sr.citation_report(answer, len(fragments))
        cited, invalid_citations = set(_cit["cited"]), _cit["invalid"]
        step = _trace_step(
            "citations", L("Verifying citations", "校验引用"),
            L(f"{len(cited)} cited · {len(invalid_citations)} invalid",
              f"{len(cited)} 处引用 · {len(invalid_citations)} 处无效"),
            status="warn" if invalid_citations else "done")
        yield _sse("step", step)
        trace.append(step)
        yield _sse("done", {"answer": answer, "sources": sources,
                            "literature": literature, "tool_cards": tool_cards,
                            "fragments": fragments, "query": q,
                            "conversation_id": conv_id, "route": "kb",
                            "evidence": strength, "trace": trace, "reasoning": reasoning,
                            "citation_valid": not invalid_citations,
                            "invalid_citations": invalid_citations,
                            "elapsed_ms": _ms_since(t0)})

    def gen_guard():
        try:
            yield from gen()
        except Exception as e:
            yield _sse("error", {"error": str(e)})

    return Response(stream_with_context(gen_guard()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no",
                             "Connection": "keep-alive"})


# ---- 会话历史 API ----
@app.route("/conversations", methods=["GET"])
def conversations_list():
    cid = _ensure_client()
    conn = _db()
    rows = conn.execute(
        """SELECT c.id, c.title, c.created_at, COUNT(m.id) n
           FROM conversations c LEFT JOIN messages m ON m.conv_id = c.id
           WHERE c.client_id = ? GROUP BY c.id
           ORDER BY c.created_at DESC LIMIT 30""", (cid,)).fetchall()
    conn.close()
    return jsonify({"conversations": [
        {"id": r[0], "title": r[1], "created_at": r[2], "messages": r[3]} for r in rows]})


@app.route("/conversations/<conv_id>", methods=["GET"])
def conversations_get(conv_id):
    cid = _ensure_client()
    if not _conv_owned(conv_id, cid):
        return jsonify({"error": "not found"}), 404
    conn = _db()
    msgs = conn.execute(
        "SELECT role, content, sources FROM messages WHERE conv_id=? ORDER BY id",
        (conv_id,)).fetchall()
    conn.close()
    return jsonify({"id": conv_id, "messages": [
        {"role": r, "content": c, "sources": json.loads(s) if s else None}
        for r, c, s in msgs]})


@app.route("/conversations/<conv_id>", methods=["DELETE"])
def conversations_delete(conv_id):
    cid = _ensure_client()
    if not _conv_owned(conv_id, cid):
        return jsonify({"error": "not found"}), 404
    conn = _db()
    conn.execute("DELETE FROM messages WHERE conv_id=?", (conv_id,))
    conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
    conn.commit(); conn.close()
    return jsonify({"deleted": True})

@app.route("/search", methods=["GET"])
def search():
    t0 = time.perf_counter()
    q = request.args.get("q", "").strip()
    if not q: return jsonify({"error": "q required"}), 400
    if len(q) > MAX_QUERY_CHARS:
        return jsonify({"error": f"q too long (max {MAX_QUERY_CHARS} chars)"}), 400
    try:
        limit = int(request.args.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, SEARCH_FULL_LIMIT))
    kb = _init_kb()
    # Cache the full 40-document set per query, then slice per request. This
    # makes "Show more" instant instead of paying another 2-4 s hybrid pass.
    cache_key = q.lower()
    now = time.time()
    with _SEARCH_CACHE_LOCK:
        hit = _SEARCH_CACHE.get(cache_key)
        if hit and now - hit[0] < _SEARCH_CACHE_TTL:
            full = hit[1]
            results = full["results"][:limit]
            return jsonify({"query": q, "count": len(results), "results": results,
                            "total": full["total"], "limit": limit,
                            "has_more": full["total"] > limit,
                            "mode": full["mode"],
                            "retrieval_note": full["retrieval_note"],
                            "search_ms": full["search_ms"],
                            "elapsed_ms": _ms_since(t0), "cached": True})

    t_search = time.perf_counter()
    # Search uses the same hybrid stack as Ask AI: BM25 top-200 + bge-m3 dense
    # -> RRF. diversify=True disables struct lookup/expand and imposes a strict
    # 2-passage-per-document cap, so a family chapter cannot fill the list.
    # Falls back to BM25 on busy/timeout and reports which leg actually ran.
    try:
        passages, retrieval_note = _hybrid_retrieve(
            q, top_k=SEARCH_FULL_LIMIT * 2, per_doc_limit=2, priority=True,
            rerank=0, diversify=True)
    except Exception:  # noqa: BLE001
        passages, retrieval_note = [], "error"
    if not passages:
        passages = (kb.search(q, top_k=SEARCH_FULL_LIMIT * 2, per_doc_limit=2)
                    or kb.search_full_text(q, top_k=SEARCH_FULL_LIMIT))
        retrieval_note = "bm25"
    # A bare taxon query ("Alphaflexiviridae", "Potexvirus") should always
    # lead with that entity's own overview; dense/RRF diversity can otherwise
    # promote a random sub-section to slot 1.
    primary = []
    try:
        qn = re.sub(r"\b(viruses|virus|genus|family|taxonomy|overview|profile)\b",
                    " ", q.lower())
        qn = re.sub(r"\s+", " ", qn).strip(" ?.,;:")
        if qn:
            bm = kb.search(q, top_k=4, per_doc_limit=2)
            if bm and ((bm[0].get("title", "").strip().lower() == qn)
                       or (bm[0].get("taxon", "").strip().lower() == qn)):
                primary = bm[:2]
    except Exception:  # noqa: BLE001
        primary = []
    if primary:
        pkeys = {(r.get("source", ""), r.get("title", "")) for r in primary}
        passages = primary + [p for p in passages
                              if (p.get("source", ""), p.get("title", "")) not in pkeys]
    search_ms = _ms_since(t_search)
    # 段落聚合回文档级（保留最佳段落文本）
    agg, order = {}, []
    for p in passages:
        title, source = p.get("title", ""), p.get("source", "")
        if not title:  # search_full_text 兜底结果：没有文档元数据
            order.append(p)
            continue
        key = (source, title)
        if key not in agg:
            item = {"title": title, "source": source, "text": p.get("text", ""),
                    "section": p.get("section", ""), "taxon": p.get("taxon", ""),
                    "coverage": p.get("coverage"),
                    "fields": p.get("fields"), "score": p.get("score", 0)}
            for extra in ("doi", "pmid", "year"):
                if p.get(extra):
                    item[extra] = p[extra]
            if item.get("doi"):
                item["url"] = f"https://doi.org/{item['doi']}"
            elif item.get("pmid"):
                item["url"] = f"https://pubmed.ncbi.nlm.nih.gov/{item['pmid']}/"
            if source == "Papers":
                item["paper"] = _paper_struct(item)
            agg[key] = item
            order.append(item)
        else:
            agg[key]["score"] = max(agg[key]["score"], p.get("score", 0))
    full_results = order[:SEARCH_FULL_LIMIT]
    total = len(full_results)
    mode = "hybrid" if retrieval_note == "ok" else "bm25"
    with _SEARCH_CACHE_LOCK:
        if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAX:
            oldest = min(_SEARCH_CACHE, key=lambda k: _SEARCH_CACHE[k][0])
            _SEARCH_CACHE.pop(oldest, None)
        _SEARCH_CACHE[cache_key] = (now, {
            "query": q, "results": full_results, "total": total,
            "mode": mode, "retrieval_note": retrieval_note,
            "search_ms": search_ms})
    results = full_results[:limit]
    return jsonify({"query": q, "count": len(results), "results": results,
                    "total": total, "limit": limit,
                    "has_more": total > limit, "mode": mode,
                    "retrieval_note": retrieval_note,
                    "search_ms": search_ms, "elapsed_ms": _ms_since(t0),
                    "cached": False})

@app.route("/debug/retrieve", methods=["POST"])
def debug_retrieve():
    """Retrieval-only probe for offline evaluation (no generation, no LLM cost).

    Disabled unless KNOWLEDGE_DEBUG_TOKEN is set; callers must send the same
    value in the X-Debug-Token header. Used by eval/evidence_sweep.py to dump
    the exact production fragments for a (top_k, per_doc_cap) grid.
    """
    want = os.environ.get("KNOWLEDGE_DEBUG_TOKEN", "")
    if not want or request.headers.get("X-Debug-Token") != want:
        return jsonify({"error": "disabled"}), 403
    body = request.get_json(silent=True) or {}
    q = (body.get("q") or "").strip()
    if not q:
        return jsonify({"error": "q required"}), 400
    try:
        top_k = max(1, min(int(body.get("top_k", 9)), 24))
        cap = max(1, min(int(body.get("per_doc_limit", 2)), 8))
        bm25_k = max(10, min(int(body.get("bm25_k", 50)), 120))
        dense_k = max(5, min(int(body.get("dense_k", 25)), 80))
    except (TypeError, ValueError):
        return jsonify({"error": "bad numeric parameter"}), 400
    expand = body.get("expand_struct")
    expand = None if expand is None else int(bool(expand))
    lookup = body.get("struct_lookup")
    lookup = None if lookup is None else int(bool(lookup))
    import hybrid
    t0 = time.perf_counter()
    try:
        results, info = hybrid.hybrid_search(
            q, top_k=top_k, per_doc_limit=cap, rerank=0,
            bm25_k=bm25_k, dense_k=dense_k, expand_struct=expand,
            struct_lookup=lookup)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)[:200]}), 500
    frags = [{"rank": it.get("hybrid_rank"), "source": it.get("source", ""),
              "title": it.get("title", ""), "section": it.get("section", ""),
              "rowid": it.get("rowid"), "score": it.get("score"),
              "expanded": it.get("expanded"),
              "in_doc_lookup": it.get("in_doc_lookup"),
              "text": (it.get("text") or "")[:2400]} for it in results]
    return jsonify({"q": q, "frags": frags, "info": info,
                    "retrieve_ms": round((time.perf_counter() - t0) * 1000)})

@app.route("/stats", methods=["GET"])
def stats():
    kb = _init_kb()
    # Cached on the KB object — /stats no longer walks ~20K docs per request.
    out = kb.stats()
    out["retrieval_degraded"] = dict(_RETRIEVAL_DEGRADED)
    return jsonify(out)


METRICS_JSON = REPO_ROOT / "docs" / "data" / "metrics.json"


@app.route("/api/v1/metrics", methods=["GET"])
def api_metrics():
    """Ledger of every headline count: value, definition, method, sources, freshness.

    Produced offline by `python -m metrics.compute` from metrics/registry.py. Served
    read-only on purpose: a number that can be edited through the API is exactly how
    the card/data split happened in the first place.

    ?section=knowledge · ?id=kb.passages · ?conflicts=1
    """
    if not METRICS_JSON.exists():
        return jsonify({"error": "metrics.json not built",
                        "fix": "python -m metrics.compute"}), 503
    try:
        payload = json.loads(METRICS_JSON.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"metrics.json unreadable: {exc}"}), 500

    sec = (request.args.get("section") or "").strip()
    mid = (request.args.get("id") or "").strip()
    if mid:
        hit = [m for m in payload.get("metrics", []) if m.get("id") == mid]
        if not hit:
            return jsonify({"error": "unknown metric id", "id": mid}), 404
        return jsonify(hit[0])
    if sec:
        payload["metrics"] = [m for m in payload.get("metrics", [])
                              if m.get("section") == sec]
    if request.args.get("conflicts") in ("1", "true"):
        return jsonify({"generated": payload.get("generated"),
                        "conflicts": payload.get("conflicts", []),
                        "counts": payload.get("counts", {})})

    payload["served_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        payload["source_age_s"] = int(time.time() - METRICS_JSON.stat().st_mtime)
    except OSError:
        payload["source_age_s"] = None
    return jsonify(payload)

# Embedded HTML page
PAGE = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>PVDP · Plant Virus Knowledge Base</title>
<meta name="description" content="Retrieval-augmented Q&amp;A over ICTV taxonomy reports, DPV descriptions, ViroidDB and plant virology literature, with inline citations and DeepSeek reasoning.">
<link rel="canonical" href="https://39.106.101.94/knowledge/">
<link href="/lib/bootstrap.min.css" rel="stylesheet">
<link href="/lib/katex/katex.min.css" rel="stylesheet"><style>
:root{--ink:#1a5276;--ink2:#2c3e50;--muted:#5d6b7a;--line:#e3ebf1;--blue:#1f6fa9;--teal:#0f766e;--mint:#f0faf7;--amber:#b45309}
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif;background:#f4f6f8;color:var(--ink2);margin:0}
.hero{background:linear-gradient(135deg,#134e6f 0%,#1a5276 45%,#1f6fa9 100%);color:#fff;padding:30px 24px 26px}
.hero .in{max-width:1380px;margin:0 auto}
.hero h1{margin:0;font-size:22px;letter-spacing:.2px}
.hero p{margin:7px 0 0;opacity:.86;font-size:13px;max-width:860px;line-height:1.6}
.hero .pill{display:inline-flex;align-items:center;gap:5px;margin-top:10px;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.22);color:#eaf6ff;border-radius:20px;padding:3px 10px;font-size:11px;letter-spacing:.2px}
.main{max-width:1380px;margin:0 auto;padding:18px 16px 0}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:16px}
.stat{background:#fff;padding:13px 14px;border-radius:10px;text-align:center;box-shadow:0 1px 3px rgba(0,0,0,.04);border:1px solid #eef3f7}
.stat .val{font-size:21px;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums}
.stat .lbl{font-size:11px;color:#8a99a8;margin-top:2px}
.sbar{display:flex;gap:10px;margin-bottom:12px}
.sbar input{flex:1;padding:12px 18px;border:2px solid #e0e0e0;border-radius:10px;font-size:15px;outline:none;transition:.2s;background:#fff}
.sbar input:focus{border-color:#2e86c1;box-shadow:0 0 0 3px rgba(46,134,193,.12)}
.sbar button{padding:12px 26px;background:var(--ink);color:#fff;border:none;border-radius:10px;font-size:14px;cursor:pointer;font-weight:600}
.sbar button:hover{background:#2e86c1}
.sbar button.ask{background:linear-gradient(135deg,#0f766e,#1f6fa9);white-space:nowrap}
.sbar button.ask:hover{background:linear-gradient(135deg,#0f766e,#1f6fa9);filter:brightness(1.1)}
.sbar button.ask:disabled{opacity:.55;cursor:default}
.examples{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px}
.examples a{font-size:12px;color:#5d6b7a;text-decoration:none;background:#fff;padding:5px 12px;border-radius:14px;border:1px solid #e0e6eb;transition:.2s}
.examples a:hover{background:var(--ink);color:#fff;border-color:var(--ink)}
.examples .ex-label{font-size:10px;font-weight:700;letter-spacing:.6px;text-transform:uppercase;color:#9aa8b4;align-self:center;margin-right:2px}
.more-wrap{text-align:center;margin:14px 0 4px}
.more-btn{padding:9px 18px;border:1px solid #cfe0ec;background:#fff;color:#1f5fa0;border-radius:9px;font-size:13px;font-weight:600;cursor:pointer;font-family:inherit}
.more-btn:hover{background:#1f6fa9;color:#fff;border-color:#1f6fa9}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 560px;gap:20px;align-items:start;margin-bottom:24px}
.search-col{min-width:0}
@media(max-width:1120px){.grid{grid-template-columns:1fr}}
.res-head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px 10px;margin:0 0 12px;font-size:13px;color:#5d6b7a}
.res-head b{color:var(--ink);font-size:15px}
.res-head .muted{color:#98a6b3;font-size:11.5px}
.ask-ai{border:1px solid #bfe3d9;background:#f0faf7;color:#0f766e;border-radius:18px;padding:5px 12px;font-size:12px;font-weight:600;cursor:pointer;white-space:nowrap}
.ask-ai:hover{background:#0f766e;color:#fff;border-color:#0f766e}
.r-card{background:#fff;border-radius:10px;padding:15px 17px;margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.04);border:1px solid #eef3f7;border-left:3px solid #2e86c1;transition:.2s}
.r-card:hover{box-shadow:0 4px 14px rgba(0,0,0,.07);border-color:#dce8f0}
.r-card.paper{border-left-color:#2f8f6b;background:#fcfefd}
.r-title{font-size:14.5px;font-weight:600;color:var(--ink);margin:0 0 6px;line-height:1.45}
.r-meta{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.r-meta span{padding:2px 8px;border-radius:4px;font-size:11px;font-weight:500}
.t-ictv{background:#e3f2fd;color:#1565c0}.t-dpv{background:#e8f5e9;color:#2e7d32}.t-vdb{background:#fce4ec;color:#c62828}.t-pap{background:#fff8e1;color:#b26a00}
.t-fam{background:#f3e5f5;color:#6a1b9a}.t-gen{background:#e0f2f1;color:#00695c}.t-acr{background:#fff3e0;color:#e65100}
.t-virus{background:#e3f2fd;color:#1565c0}.t-primer{background:#fff3e0;color:#b45309}.t-struct{background:#e0f2f1;color:#00695c}.t-lit{background:#f3e5f5;color:#6a1b9a}
.r-text{font-size:12.8px;color:#5b6b7a;line-height:1.65;max-height:96px;overflow:hidden}
.r-text.exp{max-height:none}
.r-tog{font-size:11.5px;color:var(--blue);cursor:pointer;margin-top:5px;user-select:none;display:inline-block}
.r-src{font-size:11px;color:#8a99a8;margin-bottom:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.r-src .badge-src{padding:1px 6px;border-radius:3px;font-size:10px;font-weight:700;letter-spacing:.3px}
.paper-abs{font-size:12.8px;color:#4f6272;line-height:1.65;margin:0}
.paper-noabs{font-size:12px;color:#8a99a8;line-height:1.5;margin:3px 0 6px;font-style:italic}
.paper-abs .full{display:none}
.paper-abs.open .short{display:none}
.paper-abs.open .full{display:inline}
.paper-foot{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11px;color:#8a99a8;margin-top:7px}
.paper-foot .tag{background:#eef7f3;color:#2f6f63;border-radius:4px;padding:1px 6px}
.paper-foot a{color:var(--blue);text-decoration:none}
.paper-foot a:hover{text-decoration:underline}
.ai-panel{position:sticky;top:14px}
.ai-card{background:#fff;border-radius:12px;padding:14px;box-shadow:0 1px 4px rgba(0,0,0,.06);border:1px solid #eef3f7;display:flex;flex-direction:column;max-height:calc(100vh - 330px)}
.ai-card h3{font-size:15px;color:var(--ink);margin:0 0 10px;padding-bottom:8px;border-bottom:1px solid #eef3f7;display:flex;justify-content:space-between;align-items:center;gap:8px;flex:0 0 auto}
.ai-card h3 .sub{font-size:10.5px;color:#8a99a8;font-weight:400;letter-spacing:.2px}
.ai-out{font-size:13px;line-height:1.7;color:#3f4f5d;min-height:0;flex:1;overflow-y:auto;padding:2px 2px 4px}
.ai-out .empty{color:#98a6b3;font-size:12.5px;line-height:1.8;padding:6px 2px}
.convlist{display:flex;gap:6px;overflow-x:auto;padding:0 0 8px;font-size:11px;flex:0 0 auto;min-height:24px}
.conv-chip{flex:0 0 auto;background:#eef5fb;border:1px solid #d7e7f4;border-radius:12px;padding:3px 10px;cursor:pointer;color:var(--ink);max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.conv-chip:hover{background:#d7e7f4}
.conv-chip b{color:#c62828;cursor:pointer;margin-left:4px}
.newchat{font-size:11px;padding:3px 12px;border-radius:12px;border:1px solid var(--ink);background:#fff;color:var(--ink);cursor:pointer;white-space:nowrap;font-weight:500}
.newchat:hover{background:#eaf2f8}
#AO .m-user{background:var(--ink);color:#fff;margin-left:auto;padding:8px 12px;border-radius:12px 12px 3px 12px;font-size:13px;line-height:1.55;max-width:88%;margin:6px 0 10px;word-break:break-word;white-space:pre-wrap}
#AO .m-ai{background:#fff}
.agent-head{display:flex;align-items:center;gap:7px;font-size:11.5px;color:#71828f;margin:2px 0 7px}
.agent-head .agent-dot{width:7px;height:7px;border-radius:50%;background:#2f8f6b;box-shadow:0 0 0 3px rgba(47,143,107,.12)}
.agent-head b{color:#2f6f63;font-weight:700;letter-spacing:.2px}
.agent-head .agent-time{margin-left:auto;color:#9aa8b4;font-variant-numeric:tabular-nums}
.trace{background:linear-gradient(180deg,#f2fbf8,#f8fdfb);border:1px solid #d8eee7;border-radius:12px;padding:9px 11px;margin:0 0 10px}
.trace.running{border-color:#bfe3d9;box-shadow:inset 0 0 0 1px rgba(15,118,110,.04)}
.trace-head{display:flex;align-items:center;gap:7px;font-size:12px;color:#2f6f63;font-weight:700;cursor:pointer;user-select:none}
.trace-head .chev{margin-left:auto;color:#7ba79c;font-size:11px;transition:transform .15s}
.trace.closed .chev{transform:rotate(-90deg)}
.trace-head .state{font-weight:400;color:#7d968f;font-size:11px}
.trace-body{margin-top:7px;max-height:320px;overflow-y:auto;padding-right:2px}
.trace.closed .trace-body{display:none}
.trace-step{display:grid;grid-template-columns:17px minmax(0,1fr) auto;gap:8px;align-items:start;padding:5px 0;border-top:1px dashed #dcefe9}
.trace-step:first-child{border-top:0}
.trace-step .ic{width:15px;height:15px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:9px;font-weight:700;margin-top:1px}
.trace-step .ic.done{background:#d7f0e6;color:#0f766e}
.trace-step .ic.warn{background:#fdeccf;color:#b45309}
.trace-step .ic.run{background:#e3f0f9;color:#1f6fa9}
.trace-step .ic.tool{background:#e8f0fe;color:#1a73e8;font-size:10px}
.trace-step .ic.run .sp{width:8px;height:8px;border:2px solid #9cc8e6;border-top-color:#1f6fa9;border-radius:50%;animation:spin .8s linear infinite}
.trace-step .lbl{font-size:12.3px;font-weight:600;color:#24554c;line-height:1.35}
.trace-step .det{font-size:11.5px;color:#6b807a;line-height:1.45;margin-top:1px;word-break:break-word}
.trace-step code{background:#e8f3ef;border-radius:4px;padding:1px 5px;font-size:10.5px;color:#2f6f63;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.trace-step .ms{font-size:10.5px;color:#8aa19a;font-variant-numeric:tabular-nums;white-space:nowrap;margin-top:2px}
.thinking-line{display:flex;align-items:center;gap:7px;font-size:12px;color:#2f6f63;padding:1px 0 5px}
.dots{display:inline-flex;gap:3px}
.dots i{width:5px;height:5px;background:#63b3a1;border-radius:50%;animation:pulse 1.3s infinite ease-in-out}
.dots i:nth-child(2){animation-delay:.18s}.dots i:nth-child(3){animation-delay:.36s}
@keyframes pulse{0%,80%,100%{transform:scale(.45);opacity:.45}40%{transform:scale(1);opacity:1}}
@keyframes spin{to{transform:rotate(360deg)}}
.reasoning{margin-top:6px;border:1px solid #e2efeb;border-radius:8px;background:#fff;overflow:hidden}
.reasoning summary{cursor:pointer;font-size:11px;color:#7d968f;padding:5px 8px;user-select:none}
.reasoning pre{margin:0;padding:0 8px 8px;white-space:pre-wrap;word-break:break-word;font-family:inherit;font-size:11.5px;line-height:1.55;color:#5d6b7a;max-height:180px;overflow:auto}
.answer{font-size:13.4px;line-height:1.78;color:#2c3e50;word-break:break-word}
.answer h1,.answer h2,.answer h3,.answer h4{color:var(--ink);line-height:1.4;margin:14px 0 6px;font-weight:700}
.answer h1{font-size:17px}.answer h2{font-size:15.5px}.answer h3{font-size:14.2px}.answer h4{font-size:13.6px}
.answer p{margin:7px 0}
.answer ul,.answer ol{margin:6px 0 10px;padding-left:21px}
.answer li{margin:3px 0}
.answer strong{color:#143d59}
.answer em{color:#3f586b}
.answer code{background:#f1f6fa;border:1px solid #e3edf3;border-radius:4px;padding:1px 5px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.answer pre{background:#f7fafc;border:1px solid #e6eef4;border-radius:8px;padding:9px 11px;overflow:auto}
.answer pre code{border:0;background:none;padding:0}
.answer blockquote{margin:9px 0;border-left:3px solid #bcd8e8;background:#f7fbfd;padding:7px 11px;color:#4f6272;border-radius:0 6px 6px 0}
.answer table{width:100%;border-collapse:collapse;margin:10px 0;font-size:12.5px}
.answer th,.answer td{border:1px solid #e3ebf1;padding:6px 8px;text-align:left;vertical-align:top}
.answer th{background:#f2f7fb;color:#24506f;font-weight:600}
.answer hr{border:0;border-top:1px solid #e8eef3;margin:12px 0}
.answer a{color:var(--blue);text-decoration:none}
.answer a:hover{text-decoration:underline}
.tax-crumb{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:8px 0}
.tax-crumb span{background:#eef6ee;color:#2f6b39;border-radius:5px;padding:2px 8px;font-size:11px;font-weight:600}
.tax-crumb i{color:#9db8a4;font-style:normal;font-size:10px}
.chip-row{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin:7px 0}
.chip-label{font-size:10.5px;font-weight:700;color:#5b7186;margin-right:2px}
.chip{background:#f1f6fa;border:1px solid #dfeaf2;border-radius:999px;padding:2px 9px;font-size:11.5px;color:#33566e}
.chip-host,.chip-hosts{font-style:italic;background:#f5f0fa;border-color:#e6dbf2;color:#5b3d8f}
.chip-country,.chip-countries{background:#eef4fb;border-color:#d8e6f5;color:#1f5a96}
.mermaid-block{background:#fbfdfe;border:1px solid #e6eef4;border-radius:8px;padding:10px;margin:10px 0;text-align:center;overflow:auto}
.mermaid-block.mermaid-err{color:#a05a2c;background:#fdf7f0;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;text-align:left;white-space:pre-wrap}
.ev-bar{display:flex;align-items:center;gap:8px;margin:0 0 8px;background:#f5f9fc;border:1px solid #e4edf4;border-radius:6px;padding:5px 9px;font-size:10.5px;color:#5b7186}
.ev-track{flex:1;max-width:280px;height:6px;background:#e7eef4;border-radius:3px;overflow:hidden}
.ev-fill{height:100%;border-radius:3px}
.ev-strong{background:#3d9a5f}.ev-mid{background:#d9a13c}.ev-weak{background:#c96a5a}
.tbl-bar{display:flex;gap:6px;margin:8px 0 0}
.tbl-chart-btn{font-size:10.5px;background:#eef4fb;border:1px solid #d8e6f5;color:#1f5a96;border-radius:5px;padding:3px 9px;cursor:pointer}
.tbl-chart-btn:hover{background:#1f5a96;color:#fff}
.tbl-chart{width:100%;height:260px;margin:8px 0;border:1px solid #e6eef4;border-radius:8px;background:#fff}
.answer-toc{background:#f7fafc;border:1px solid #e6eef4;border-radius:8px;padding:8px 12px;margin:8px 0 12px;font-size:12px}
.answer-toc a{color:#1f6fa9;text-decoration:none;margin-right:12px;line-height:1.9}
.fasta-bar{display:flex;gap:6px;margin:4px 0 2px}
.fasta-btn{font-size:10px;background:#f1f6fa;border:1px solid #dfeaf2;color:#33566e;border-radius:4px;padding:1px 7px;cursor:pointer}
.fasta-btn:hover{background:#33566e;color:#fff}
.cit-tip{position:fixed;z-index:99;display:none;max-width:340px;background:#143d59;color:#eaf3fa;font-size:11px;line-height:1.5;border-radius:6px;padding:7px 10px;box-shadow:0 4px 14px rgba(20,61,89,.28);pointer-events:none}
.cit{display:inline-block;font-size:9.5px;line-height:1;vertical-align:super;background:#e3f0f9;color:#1f6fa9;border-radius:4px;padding:2px 4px;cursor:pointer;font-weight:700;text-decoration:none;margin:0 1px;transition:.15s}
.cit:hover{background:#1f6fa9;color:#fff}
.answer-tools{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin-top:9px;padding-top:8px;border-top:1px solid #eef3f7;font-size:10.5px;color:#8a99a8}
.answer-tools .badge{display:inline-flex;align-items:center;gap:4px;border-radius:10px;padding:2px 8px;font-weight:600}
.badge.good{background:#e8f6f0;color:#0f766e}
.badge.warn{background:#fdf0dc;color:#b45309}
.badge.neutral{background:#eef5fb;color:#3d6d91}
.answer-tools button{border:1px solid #dce5ec;background:#fff;color:#5d6b7a;border-radius:12px;padding:2px 9px;font-size:10.5px;cursor:pointer}
.answer-tools button:hover{border-color:#1f6fa9;color:#1f6fa9}
.lit-sec{margin-top:12px;border-top:1px solid #eef3f7;padding-top:10px}
.lit-sec-h{display:flex;align-items:center;gap:7px;font-size:12.5px;font-weight:700;color:var(--ink);margin-bottom:7px}
.lit-sec-h .q{font-weight:400;color:#8a99a8;font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:210px}
.lit-count{margin-left:auto;font-size:10.5px;color:#8a99a8;font-weight:400;white-space:nowrap}
.lit-card{position:relative;border-left:3px solid #2f8f6b;background:#fbfefc;border:1px solid #e6f2ed;border-left-width:3px;border-radius:0 10px 10px 0;padding:9px 11px;margin:8px 0;transition:.2s}
.lit-card:hover{box-shadow:0 3px 12px rgba(15,118,110,.09);border-color:#cfe8df}
.lit-card.flash{animation:flash 1.5s ease}
@keyframes flash{0%,100%{background:#fbfefc}30%{background:#e8f7f1;box-shadow:0 0 0 3px rgba(47,143,107,.16)}}
.lit-top{display:flex;gap:6px;align-items:baseline}
.lit-ref{font-size:10.5px;color:#2f8f6b;font-weight:700;flex:0 0 auto}
.lit-title{font-size:13.2px;line-height:1.45;color:#17435f;font-weight:600;margin:0}
.lit-abs{font-size:11.8px;line-height:1.6;color:#5b6b7a;margin:5px 0 6px}
.lit-abs .full{display:none}
.lit-abs.open .short{display:none}
.lit-abs.open .full{display:inline}
.lit-more{font-size:10.5px;color:#2f8f6b;cursor:pointer;user-select:none}
.lit-meta{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:10.5px;color:#7f8f9e;line-height:1.5}
.lit-meta .tag{background:#eef7f3;color:#2f6f63;border-radius:4px;padding:1px 6px}
.lit-meta a{color:var(--blue);text-decoration:none}
.lit-meta a:hover{text-decoration:underline}
.lit-meta .s2{display:inline-flex;align-items:center;justify-content:center;width:17px;height:17px;border-radius:50%;background:#e8f0fe;color:#1a73e8;font-size:8px;font-weight:800;text-decoration:none}
.lit-more-all{display:inline-block;margin-top:7px;font-size:11px;color:#2f8f6b;text-decoration:none;font-weight:600}
.lit-more-all:hover{text-decoration:underline}
/* ---- structured tool cards (virus profile / primers / structures) ---- */
.tool-card{border:1px solid #e3edf3;border-radius:12px;padding:10px 12px;margin:10px 0;background:#fbfdff}
.tool-card.profile{border-left:3px solid #1f6fa9}
.tool-card.primers{border-left:3px solid #b45309;background:#fffdf8}
.tool-card.structures{border-left:3px solid #0f766e;background:#fbfefc}
.tc-head{display:flex;align-items:center;gap:8px;margin-bottom:5px;flex-wrap:wrap}
.tc-badge{font-size:9px;font-weight:800;letter-spacing:.5px;padding:2px 6px;border-radius:4px;background:#eaf2f8;color:#1f6fa9}
.tool-card.primers .tc-badge{background:#fdf0dc;color:#b45309}
.tool-card.structures .tc-badge{background:#e8f6f0;color:#0f766e}
.tc-title{font-size:12.5px;font-weight:700;color:#1a5276;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tool-card.profile .tc-title{white-space:normal}
.tc-sub{font-size:11.5px;color:#5d6b7a;line-height:1.5;word-break:break-word}
.tc-chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:5px;font-size:10.5px;color:#4f6272}
.tc-chips span{background:#eef5fb;border-radius:4px;padding:1px 6px}
.tc-links{display:flex;gap:10px;flex-wrap:wrap;margin-top:6px;font-size:10.5px}
.tc-links a,.tc-more{color:#1f6fa9;text-decoration:none;font-weight:600}
.tc-links a:hover,.tc-more:hover{text-decoration:underline}
.pr-item{padding:6px 0;border-top:1px dashed #eef3f7}
.pr-item:first-of-type{border-top:0}
.pr-top{display:flex;align-items:center;gap:7px;font-size:11.5px;color:#4f6272}
.pr-top b{color:#17435f;font-size:11.5px}
.pr-top .tag{background:#fdf0dc;color:#b45309;border-radius:4px;padding:1px 5px;font-size:9.5px;font-weight:700}
.pr-item .seq{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:9.8px;line-height:1.5;color:#3f586b;word-break:break-all;margin-top:2px}
.pr-meta{font-size:10px;color:#8a99a8;margin-top:2px}
.tc-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11px;color:#4f6272;padding:4px 0;border-bottom:1px dashed #eef3f7}
.tc-row:last-of-type{border-bottom:0}
.tc-row b{color:#17435f;font-weight:600}
.tc-row .plddt{color:#0f766e;font-weight:700}
.tc-row .host{color:#8a99a8;font-size:10px}
.tc-note{font-size:10px;color:#8a99a8;margin-top:4px}
.tc-more{display:inline-block;margin-top:6px;font-size:10.5px}
.refs{margin-top:9px;font-size:11px;color:#6b7b8a}
.refs summary{cursor:pointer;color:#5d6b7a;font-weight:600;user-select:none;padding:3px 0}
.ref-row{display:grid;grid-template-columns:30px 42px minmax(0,1fr);gap:6px;align-items:start;padding:5px 0;border-bottom:1px dashed #eef3f7}
.ref-row:last-child{border-bottom:0}
.ref-row .n{color:#8a99a8;font-variant-numeric:tabular-nums}
.ref-row .badge-src{font-size:9.5px;padding:1px 5px;border-radius:3px;font-weight:700;text-align:center;height:17px;line-height:15px}
.ref-row .t{color:#4f6272;line-height:1.45}
.ref-row .sec{color:#9aa8b4;font-size:10.5px}
.ref-row a{color:var(--blue);text-decoration:none}
.emp{text-align:center;padding:52px 20px;color:#98a6b3;font-size:13px}
.emp .ic{font-size:42px;margin-bottom:10px}
footer{background:var(--ink);color:rgba(255,255,255,.7);text-align:center;padding:14px;margin-top:32px;font-size:12px}
footer a{color:rgba(255,255,255,.9)}
@media(max-width:1120px){
  .grid{display:flex;flex-direction:column;gap:16px}
  .search-col{display:contents}
  .sbar{order:1}.examples{order:2}.ai-panel{order:3;position:static;margin-bottom:6px}
  #R{order:4}
  .ai-card{max-height:none}
  .ai-out{max-height:58vh}
}
@media(max-width:640px){.hero{padding:22px 16px}.hero h1{font-size:19px}.stats{grid-template-columns:1fr 1fr}.stat:last-child{display:none}.sbar{flex-direction:column}.sbar button{width:100%}.main{padding:14px 12px 0}.res-head{flex-wrap:wrap}.lit-sec-h .q{max-width:130px}.answer{font-size:13px}}
/* ---- v2 workspace: accurate data cards, focusable answer, readable type ---- */
:root{--brand:#2f6f63;--brand2:#1f6fa9;--bg2:#f5f7f9;--line2:#e6edf2}
body{background:var(--bg2)}
.hero{padding:22px 24px 20px;background:linear-gradient(120deg,#123f56 0%,#16536f 48%,#1f6fa9 100%)}
.hero .in{max-width:1400px}
.hero h1{font-size:24px;font-weight:700;letter-spacing:.1px}
.hero p{max-width:1040px;font-size:13.5px;line-height:1.65;opacity:.9;margin-top:7px}
.hero-tags{display:flex;gap:8px;flex-wrap:wrap;margin-top:11px}
.hero .pill{margin-top:0}
.hero-links{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px;font-size:12px}
.hero-links a{color:#e3f3ff;text-decoration:none;border-bottom:1px solid rgba(255,255,255,.3);padding-bottom:1px}
.hero-links a:hover{border-bottom-color:#fff}
.main{max-width:1400px;padding:16px 18px 0}
.stats{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:12px}
a.stat{display:block;color:inherit;text-decoration:none;transition:transform .18s,box-shadow .18s,border-color .18s}
a.stat:hover{transform:translateY(-1px);box-shadow:0 6px 18px rgba(20,61,89,.08);border-color:#d5e5ef}
.stat{padding:14px 16px;text-align:left;border-radius:12px}
.stat .val{font-size:20px}
.stat .lbl{margin-top:3px}
.stat .sub{font-size:10.5px;color:#8a99a8;margin-top:2px;line-height:1.35}
.method-strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) auto;gap:12px;align-items:center;background:#fff;border:1px solid var(--line2);border-radius:12px;padding:11px 14px;margin:0 0 14px;font-size:12px;color:#5d6b7a;line-height:1.55}
.method-strip b{display:block;color:var(--ink);font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;margin-bottom:2px}
.method-strip a{color:var(--brand2);font-weight:600;text-decoration:none;white-space:nowrap}
.method-strip a:hover{text-decoration:underline}
.mode-toggle{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:#4f6272;background:#fff;border:1px solid #dce6ee;border-radius:16px;padding:6px 10px;cursor:pointer;white-space:nowrap;user-select:none}
.mode-toggle:hover{border-color:#9fc5dd;background:#f8fbfd}
.mode-toggle input{accent-color:#1f6fa9;margin:0}
/* One primary control bar for both Search and Ask AI. It sits above the
   two-column workspace, so the answering column ratio can never squeeze it
   into (or over) the AI panel. */
.sbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:#fff;border:1px solid var(--line2);border-radius:14px;padding:10px 12px;margin:0 0 14px;box-shadow:0 1px 3px rgba(20,61,89,.04)}
.sbar .scope{flex:0 0 auto;display:inline-flex;align-items:center;gap:6px;font-size:11px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;color:#2f6f63;background:#eef7f3;border:1px solid #d9ece5;border-radius:8px;padding:8px 10px;white-space:nowrap}
.sbar .scope i{width:7px;height:7px;border-radius:50%;background:#2f8f6b;font-style:normal}
.sbar input{flex:1 1 300px;min-width:200px;padding:11px 15px;font-size:14.5px;border:1.5px solid #d9e4ec;border-radius:9px;background:#fbfdfe}
.sbar button{padding:11px 18px;border-radius:9px;font-size:13.5px;white-space:nowrap}
.sbar .adv{position:relative;flex:0 0 auto}
.sbar .adv summary{list-style:none;cursor:pointer;font-size:12px;font-weight:600;color:#4f6272;background:#fff;border:1.5px solid #dce6ee;border-radius:9px;padding:10px 12px;white-space:nowrap;user-select:none}
.sbar .adv summary::-webkit-details-marker{display:none}
.sbar .adv summary:after{content:' \25BE';font-size:10px;color:#8a99a8}
.sbar .adv[open] summary{border-color:#9fc5dd;color:#1f6fa9;background:#f8fbfd}
.adv-pop{position:absolute;right:0;top:calc(100% + 6px);z-index:40;width:320px;background:#fff;border:1px solid #dce8f0;border-radius:12px;box-shadow:0 10px 30px rgba(20,61,89,.16);padding:11px 12px}
.adv-pop label{display:flex;align-items:flex-start;gap:7px;font-size:12.2px;color:#33566e;line-height:1.45;padding:5px 2px;cursor:pointer}
.adv-pop label input{flex:0 0 auto;margin-top:2px;accent-color:#1f6fa9}
.adv-pop .adv-note{font-size:10.8px;color:#8a99a8;line-height:1.5;border-top:1px solid #eef3f7;margin-top:6px;padding-top:7px}
/* ---- 3-mode workspace: Search / Deep Q&A / Site Assistant ---- */
.mode-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 10px}
.mode-tab{display:flex;flex-direction:column;align-items:flex-start;gap:1px;padding:8px 14px;border:1px solid #dce6ee;border-radius:10px;background:#fff;color:#4f6272;cursor:pointer;font-family:inherit;text-align:left;line-height:1.25}
.mode-tab b{font-size:13px;font-weight:700}
.mode-tab span{font-size:10.5px;color:#8a99a8}
.mode-tab:hover{border-color:#9fc5dd;background:#f8fbfd}
.mode-tab.active{border-color:#1f6fa9;background:#eef6fc;color:#143d59;box-shadow:inset 0 0 0 1px rgba(31,111,169,.08)}
.mode-tab.active span{color:#1f6fa9}
body.mode-search .ai-panel{display:none}
body.mode-search .grid,body.mode-search.answering .grid{grid-template-columns:minmax(0,1fr)}
body.mode-search .search-col{width:100%;max-width:1000px;margin:0 auto}
body.mode-deep .search-col{display:none}
body.mode-deep .grid,body.mode-deep.answering .grid{grid-template-columns:minmax(0,1fr)}
body.mode-deep .ai-panel{position:static;top:auto;width:100%;max-width:1100px;margin:0 auto}
body.mode-deep .ai-card{max-height:none}
body.mode-deep .ai-out{max-height:none;overflow:visible}
body.mode-deep #FOCUSBTN{display:none}
body.mode-site .grid{display:none}
body.mode-site .site-panel{display:block}
.site-panel{display:none;margin:0 0 24px}
.site-card{max-width:1100px;margin:0 auto;background:#fff;border:1px solid #eef3f7;border-radius:14px;padding:15px;box-shadow:0 1px 4px rgba(0,0,0,.06)}
.site-head{display:flex;justify-content:space-between;align-items:center;gap:10px;border-bottom:1px solid #eef3f7;padding-bottom:9px;margin-bottom:10px;color:#1a5276;font-size:15px}
.site-head .sub{font-size:10.5px;color:#8a99a8;font-weight:400}
.site-badge{font-size:10px;color:#1f5a96;background:#eef4fb;border-radius:10px;padding:2px 8px}
.site-actions{display:flex;gap:6px;align-items:center}
.site-log{min-height:180px}
.site-empty{color:#98a6b3;font-size:12.5px;line-height:1.8;padding:8px 2px}
.site-msg{display:flex;gap:10px;margin:10px 0}
.site-msg.user{justify-content:flex-end}
.site-bubble{max-width:86%;padding:9px 12px;border-radius:12px;font-size:13.2px;line-height:1.65;background:#f5f9fc;color:#2c3e50;border:1px solid #e6eef4}
.site-msg.user .site-bubble{background:#1a5276;color:#fff;border-color:#1a5276;border-radius:12px 12px 3px 12px}
.site-bubble p{margin:5px 0}
.site-bubble ul,.site-bubble ol{margin:5px 0 8px;padding-left:20px}
.site-bubble a{color:#1f6fa9}
.site-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:9px;margin-top:8px;width:100%}
.site-msg:not(.user)>div{flex:1;min-width:0}
.site-card-mini{border:1px solid #e3edf3;border-radius:10px;padding:9px 11px;background:#fbfdff;font-size:12px;color:#3f4f5d}
.site-card-mini h4{margin:0 0 5px;font-size:12px;color:#1a5276;font-weight:700}
.site-card-mini dl{display:grid;grid-template-columns:auto 1fr;gap:3px 8px;margin:0}
.site-card-mini dt{color:#7f8f9e;font-size:10.5px}
.site-card-mini dd{margin:0;font-size:11.5px}
.site-links{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.site-links a{font-size:11px;color:#1f6fa9;text-decoration:none;border:1px solid #dbe8f2;border-radius:6px;padding:2px 7px}
.site-bar{display:flex;align-items:center;gap:6px;margin:3px 0;font-size:11px}
.site-bar .lbl{width:38%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#5d6b7a}
.site-bar .track{flex:1;height:6px;background:#e7eef4;border-radius:3px;overflow:hidden}
.site-bar .fill{display:block;height:100%;background:#1f6fa9;border-radius:3px}
.site-bar .val{width:34px;text-align:right;color:#5d6b7a}
.site-tablescroll{overflow-x:auto;margin-top:4px}
.site-table{width:100%;min-width:460px;border-collapse:collapse;font-size:11px;margin-top:0}
.site-table th,.site-table td{border:1px solid #e3ebf1;padding:4px 6px;text-align:left}
.site-table th{background:#f2f7fb;color:#24506f}
.site-paper{font-size:11.5px;line-height:1.5;margin:5px 0;padding-left:2px}
.site-paper a{color:#1f6fa9;text-decoration:none}
.site-paper .meta{color:#8a99a8;font-size:10.5px}
.site-typing{color:#8a99a8;font-size:12px;padding:4px 2px}
@media(max-width:1120px){.sbar{position:static;padding:10px 12px;margin:0 0 14px}}
.grid{grid-template-columns:minmax(0,1fr) minmax(540px,.95fr);gap:18px}
body.answering .grid{grid-template-columns:minmax(0,.62fr) minmax(620px,1.38fr)}
body.focus-ai .grid{grid-template-columns:360px minmax(0,1fr)}
body.focus-ai .search-col{opacity:.9}
.ai-panel{top:76px}
.ai-card{max-height:calc(100vh - 96px);border-radius:14px;padding:15px}
.ai-card h3{font-size:15.5px}
.ai-head-actions{display:flex;gap:6px;align-items:center}
.ai-qctx{display:none;align-items:center;gap:7px;flex:0 0 auto;background:#f7fbfd;border:1px solid #e2edf4;border-radius:8px;padding:5px 8px;margin:0 0 8px;font-size:11.5px;line-height:1.4}
.ai-qctx.on{display:flex}
.ai-qctx .qctx-lbl{flex:0 0 auto;font-size:9.5px;font-weight:800;letter-spacing:.5px;text-transform:uppercase;color:#8a99a8}
.ai-qctx .qctx-txt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#24554c;font-weight:600;cursor:pointer}
.ai-qctx .qctx-txt:hover{text-decoration:underline}
.ai-qctx .qctx-top{flex:0 0 auto;border:1px solid #d7e7f4;background:#fff;color:#1f5a96;border-radius:6px;padding:2px 7px;font-size:10.5px;font-weight:600;cursor:pointer;font-family:inherit}
.ai-qctx .qctx-top:hover{background:#1f5a96;color:#fff;border-color:#1f5a96}
.conv-label{flex:0 0 auto;align-self:center;font-size:9.5px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;color:#9aa8b4;margin-right:2px}
.conv-chip.active{background:#e3f0f9;border-color:#9fc5dd;color:#143d59;font-weight:600}
.ai-out{font-size:13.5px}
.answer{font-size:14.6px;line-height:1.82;max-width:78ch}
.answer h2{font-size:16.5px;margin-top:18px}
.answer h3{font-size:15px}
.answer table{font-size:13px}
.r-card{padding:14px 16px;border-radius:12px}
.r-title{font-size:15px}
.r-title a{color:var(--ink);text-decoration:none}
.r-title a:hover{text-decoration:underline}
.r-text{font-size:13.2px;line-height:1.7}
.r-section{font-size:10.5px;color:#6f8494;background:#f3f8fb;border-radius:4px;padding:1px 7px}
.r-actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:8px;font-size:11px}
.r-actions a,.r-actions button{border:0;background:none;padding:0;color:var(--brand2);font-size:11px;font-weight:600;cursor:pointer;text-decoration:none;font-family:inherit}
.r-actions a:hover,.r-actions button:hover{text-decoration:underline}
mark{background:#fff1a8;color:inherit;border-radius:2px;padding:0 1px}
.res-head .mode{background:#eef4fb;color:#1f5a96;border-radius:10px;padding:1px 7px;font-size:10.5px;font-weight:600}
.res-head .res-q{color:#24554c;font-weight:600;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block;vertical-align:bottom}
.res-head .res-sub{font-size:10.5px;color:#98a6b3;font-weight:400}
.ai-empty-title{font-weight:700;color:#33566e;font-size:13px;margin-bottom:3px}
.ai-examples{display:flex;gap:7px;flex-wrap:wrap;margin-top:10px}
.ai-examples button{font-size:11.5px;border:1px solid #dce8f0;background:#f8fbfd;color:#33566e;border-radius:14px;padding:4px 10px;cursor:pointer;font-family:inherit}
.ai-examples button:hover{border-color:#1f6fa9;color:#1f6fa9}
.trace.closed{background:#f7fbfa;border-color:#e2efeb}
.trace.closed .trace-head{font-size:11.5px}
.answer:focus-visible,a:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid #2e86c1;outline-offset:2px}
footer{background:#123f56;padding:18px 14px;margin-top:28px;text-align:center;font-size:12px}
.foot-links{display:flex;gap:8px 16px;flex-wrap:wrap;justify-content:center;margin-bottom:7px}
.foot-links a{color:#e3f3ff;text-decoration:none}
.foot-links a:hover{text-decoration:underline}
.foot-meta{color:rgba(255,255,255,.62);font-size:11px;line-height:1.7}
@media(max-width:1180px){.grid{grid-template-columns:minmax(0,1fr) minmax(480px,.95fr)}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:1120px){body.answering .grid,body.focus-ai .grid{grid-template-columns:1fr}.method-strip{grid-template-columns:1fr 1fr}.method-strip a{grid-column:1/-1}}
@media(min-width:1121px){.ai-panel{top:76px}.ai-card{max-height:calc(100vh - 96px)}}
@media(max-width:640px){ #pvdb-nav{position:relative!important;top:auto!important}.hero h1{font-size:20px}.hero p{font-size:12.5px}.stats{grid-template-columns:1fr 1fr}.stat:last-child{display:block}.method-strip{grid-template-columns:1fr}.method-strip a{grid-column:auto}.sbar{flex-direction:row;flex-wrap:wrap;gap:8px}.sbar .scope{display:none}.sbar input{flex:1 1 100%}.sbar button{flex:1 1 calc(50% - 5px)}.sbar .adv{flex:1 1 100%}.sbar .adv summary{display:block;text-align:center}.adv-pop{position:static;width:auto;margin-top:6px}.mode-toggle{flex:0 0 auto}.answer{font-size:13.8px}.ai-card{max-height:none}.ai-out{max-height:62vh}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
.kb-sources{margin:14px 0 18px;border:1px solid #dce6ee;border-radius:12px;background:white;padding:0 14px;overflow-wrap:anywhere}
.kb-sources summary{font-size:13px;cursor:pointer;font-weight:650;color:#194966;padding:13px 0}
.kb-sources .stats{margin-top:4px}.kb-sources .method-strip{margin-bottom:12px}
.main .mode-tab{align-items:center;justify-content:center;min-height:44px}
.main :focus-visible{outline:3px solid #137a8c;outline-offset:2px}
@media(max-width:640px){
  .hero{padding:17px 18px}.hero-links{gap:8px 16px}
  .main .mode-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
  .main .mode-tab{padding:8px 4px;text-align:center}
  .main .mode-tab b{font-size:12px;line-height:1.3}
  .main .sbar input{min-width:0;font-size:16px}
  .main .grid,.main .site-panel,.main .ai-panel{min-width:0}
  .main .kb-sources .stat{min-width:0;padding:10px}
}
</style></head><body class="mode-search">
<script src="/lib/site-nav.js?v=20261218"></script>
<script src="/lib/autofill-guard.js?v=6"></script>
<script defer src="/lib/katex/katex.min.js"></script>
<script defer src="/lib/katex/contrib/auto-render.min.js"></script>
<script>
/* 2026-12-07 perf: mermaid (825 KB) and echarts (331 KB) are only needed when
   an answer contains a diagram/chart. Load them on first use instead of on
   every page view. */
window.pvdbLoadLib=function(src){
  var c=window.__pvdbLibP||(window.__pvdbLibP={});
  if(c[src])return c[src];
  return c[src]=new Promise(function(ok,no){var s=document.createElement('script');s.src=src;s.async=true;s.onload=ok;s.onerror=no;document.head.appendChild(s);});
};
</script>

<div class="hero"><div class="in">
<h1 data-i18n="PVDP · Plant Virus Knowledge Base|PVDP · 植物病毒知识库">PVDP · Plant Virus Knowledge Base</h1>
<p data-i18n="Search documents, ask a question with citations, or get help navigating PVDP.|检索文献与资料，获取带引文的回答，或请站内助手指引平台功能。">Search documents, ask a question with citations, or get help navigating PVDP.</p>
<div class="hero-links"><a href="/literature/" data-i18n="Literature|文献追踪">Literature</a><a href="/knowledge/research" data-i18n="Research report|研究报告">Research report</a><a href="/alerts/#regulatory" data-i18n="Regulatory status|监管信息">Regulatory status</a><a href="/help/#kb-eval" data-i18n="Methods|方法">Methods</a></div>
</div></div>
<main class="main" id="main" tabindex="-1">
<div class="mode-tabs" role="tablist" aria-label="Knowledge workspace mode">
<button class="mode-tab active" id="TAB-search" aria-controls="panel-search" data-mode="search" role="tab" aria-selected="true" onclick="setMode('search')"><b data-i18n="Search|检索">Search</b></button>
<button class="mode-tab" id="TAB-deep" aria-controls="panel-deep" data-mode="deep" role="tab" aria-selected="false" onclick="setMode('deep')"><b data-i18n="Deep Q&amp;A|深度问答">Deep Q&amp;A</b></button>
<button class="mode-tab" id="TAB-site" aria-controls="SITE" data-mode="site" role="tab" aria-selected="false" onclick="setMode('site')"><b data-i18n="Site Assistant|站内助手">Site Assistant</b></button>
</div>
<div class="sbar">
<span class="scope"><i></i>Knowledge base</span>
<input id="q" type="search" autocomplete="off" readonly onfocus="this.readOnly=false" onmousedown="this.readOnly=false" ontouchstart="this.readOnly=false" onpaste="this.dataset.pvdbTyped='1'" oninput="if(/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(this.value)&&!this.dataset.pvdbTyped){this.value=''}" placeholder="Search documents, or type a question&hellip;" onkeydown="this.readOnly=false;this.dataset.pvdbTyped='1';if(event.key==='Enter')runActive()"><button id="RUNBTN" onclick="runActive()" title="Run the active mode">Search</button>
<details class="adv" id="ADV"><summary title="Advanced AI retrieval options">Advanced</summary><div class="adv-pop"><label title="SAG2 multi-hop retrieval, 3 s budget, falls back to hybrid search"><input id="DEEP" type="checkbox"> Deep multi-hop (SAG2)</label><label title="Multi-hop retrieval with CountryRegs/DPV source quotas, 6 s budget"><input id="QUOTA" type="checkbox"> Source quotas (CountryRegs / DPV)</label><div class="adv-note">Applies to Deep Q&amp;A only. Deep runs an extra retrieval pass; quotas balance regulatory and DPV sources.</div></div></details>
</div>
<div class="examples" id="EXAMPLES"></div>
<details class="kb-sources"><summary data-i18n="{{total}} indexed documents · Sources and retrieval methods|已索引 {{total}} 篇文档 · 来源与检索方法">{{total}} indexed documents · Sources and retrieval methods</summary>
<div class="stats">
<a class="stat" href="#q"><div class="val">{{total}}</div><div class="lbl">Documents</div><div class="sub">all indexed sources</div></a>
<a class="stat" href="/literature/"><div class="val">{{papers}}</div><div class="lbl">Research Papers</div><div class="sub">with abstracts</div></a>
<a class="stat" href="/explore/"><div class="val">{{ictv}} + {{dpv}}</div><div class="lbl">ICTV + DPV</div><div class="sub">taxonomy &amp; descriptions</div></a>
<a class="stat" href="/alerts/#regulatory"><div class="val">{{regs}}</div><div class="lbl">CountryRegs</div><div class="sub">{{countries}} countries/regions</div></a>
</div>
<div class="method-strip">
<div><b>Retrieval</b>BM25 + bge-m3 dense &rarr; RRF &rarr; per-doc cap 2 &rarr; struct lookup/expand</div>
<div><b data-i18n="Internal retrieval benchmark|内部检索评测">Internal retrieval benchmark</b><span data-i18n="Top-10 hit rate: 93.62% over 596 questions (not answer accuracy).|596 道题的前十命中率为 93.62%，不代表问答准确率。">Top-10 hit rate: 93.62% over 596 questions (not answer accuracy).</span></div>
<div><b>Traceability</b>citation check &middot; evidence coverage &middot; source links</div>
<a href="/help/#kb-eval">Figure 1 &amp; methods &rarr;</a>
</div>
</details>
<div class="grid">
<div class="search-col" id="panel-search" role="tabpanel" aria-labelledby="TAB-search">
<div id="R"><div class="emp" id="E"><div class="ic">&#128269;</div>Search the knowledge base above</div></div>
</div>
<div class="ai-panel" id="panel-deep" role="tabpanel" aria-labelledby="TAB-deep">
<div class="ai-card"><h3><span>Deep Q&amp;A <span class="sub">trace + citations</span></span><span class="ai-head-actions"><button class="newchat" onclick="toggleFocus()" id="FOCUSBTN">Focus</button><button class="newchat" onclick="newChat()">+ New chat</button></span></h3><div class="convlist" id="convList"><span style="color:#aaa">Loading history...</span></div><div class="ai-qctx" id="AQCtx"><span class="qctx-lbl">Question</span><span class="qctx-txt" id="AQCtxText" onclick="reuseQuestion()" title="Put this question back in the search box"></span><button class="qctx-top" onclick="jumpAnswerTop()" title="Back to the start of this answer">&#8593; Top</button><button class="qctx-top" onclick="jumpAnswerEnd()" title="Jump to the end of this answer">&#8595; Latest</button></div><div id="AO" class="ai-out" role="log" aria-live="polite"><div class="empty"><div class="ai-empty-title">Evidence-grounded answers</div><div>Pick a suggestion above (it fills the search box), or type your own question, then run Deep Q&amp;A — the answer appears here with retrieval steps, evidence checks, literature cards and citations.</div></div></div></div>
</div></div>
<div class="site-panel" id="SITE" role="tabpanel" aria-labelledby="TAB-site">
<div class="site-card">
<div class="site-head"><span><b>Site Assistant</b> <span class="sub">live DB + site navigation</span></span><span class="site-actions"><span class="site-badge">/api/chat</span><button class="newchat" onclick="newSiteChat()">+ New chat</button></span></div>
<div id="SITE_LOG" class="site-log"><div class="site-empty">Ask about a module, counts, primers, quarantine, or where to find something. For mechanism/evidence questions, use Deep Q&amp;A.</div></div>
</div>
</div>
</main>
<footer><div class="foot-links"><a href="/">PVDP</a><a href="/viruspage/">Virus Profiles</a><a href="/explore/">Explorer</a><a href="/primers/">Primers</a><a href="/structures3d/">Structures 3D</a><a href="/alerts/#regulatory">Regulatory</a><a href="/country/">Country</a><a href="/literature/">Literature</a><a href="/reference/">Reference DB</a><a href="/help/#methods">Methods</a></div><div class="foot-meta">{{total}} documents &middot; {{passages}} passages &middot; {{regs}} CountryRegs / {{countries}} countries</div></footer>
<script>
var BUSY=false, CONV_ID=null, MSGS=[], LAST_Q='', RAF=null, STICK=true;
var AO=document.getElementById('AO');
var MODE='search', SITE_MSGS=[], SITE_BUSY=false;
function rememberQuery(mode,q){
  try{
    var u=new URL(location.href);
    u.searchParams.set('mode',mode);
    if(q)u.searchParams.set('q',q);else u.searchParams.delete('q');
    u.searchParams.delete('aq');
    history.replaceState(null,'',u);
  }catch(e){}
}
var EXAMPLES={
  search:[
    {t:'TMV transmission',q:'Tobacco mosaic virus transmission'},
    {t:'Potyvirus host & vector',q:'Potyvirus host range and vector'},
    {t:'Viroid replication',q:'viroid replication mechanism'},
    {t:'Geminiviridae vector',q:'Geminiviridae whitefly transmission'},
    {t:'RT-RPA rice detection',q:'RT-RPA detection rice virus'},
    {t:'RPA assays',q:'recombinase polymerase assay plant virus'}
  ],
  deep:[
    {t:'TYLCV symptoms',q:'How does TYLCV cause symptoms?'},
    {t:'Aphid vs whitefly',q:'Compare aphid and whitefly transmission of plant viruses'},
    {t:'Viroid replication',q:'What is the evidence for viroid replication by rolling-circle mechanism?'},
    {t:'Alphaflexiviridae',q:'Alphaflexiviridae genome organization and host range'},
    {t:'Why no viroid proteins?',q:'Why do viroid genomes not encode proteins?'},
    {t:'ToBRFV spread',q:'What evidence supports the rapid spread of tomato brown rugose fruit virus?'}
  ],
  site:[
    {t:'TYLCV primers',q:'Where can I find TYLCV primers?'},
    {t:'Primer counts',q:'How many primer pairs are indexed in the database?'},
    {t:'3D structures',q:'Which module has 3D protein structures?'},
    {t:'ToBRFV quarantine',q:'Where are the quarantine rules for tomato brown rugose fruit virus?'},
    {t:'NCBI submission',q:'How do I submit sequences to NCBI?'},
    {t:'Virus profile',q:'What does a virus profile page contain?'}
  ]
};
function renderExamples(mode){
  var box=document.getElementById('EXAMPLES');if(!box)return;
  var list=EXAMPLES[mode]||EXAMPLES.search;
  box.innerHTML='';
  var lbl=document.createElement('span');lbl.className='ex-label';lbl.textContent=T(pageZh(),'Try','试试');box.appendChild(lbl);
  list.forEach(function(x){
    var a=document.createElement('a');
    a.href='javascript:void(0)';a.textContent=x.t;a.title=x.q;
    a.onclick=function(e){if(e)e.preventDefault();fillQ(x.q)};
    box.appendChild(a);
  });
  if(mode==='search'){
    var r=document.createElement('a');r.href='/knowledge/research';r.textContent=T(pageZh(),'Research report →','研究报告 →');box.appendChild(r);
  }
}
function setMode(mode,silent){
  if(mode!=='search'&&mode!=='deep'&&mode!=='site')mode='search';
  MODE=mode;
  document.body.classList.remove('mode-search','mode-deep','mode-site');
  document.body.classList.add('mode-'+mode);
  if(mode!=='deep')document.body.classList.remove('answering');
  ['search','deep','site'].forEach(function(m){
    var b=document.getElementById('TAB-'+m);
    if(b){b.tabIndex=m===mode?0:-1;b.classList.toggle('active',m===mode);b.setAttribute('aria-selected',m===mode?'true':'false')}
  });
  var run=document.getElementById('RUNBTN');
  if(run){run.disabled=false;run.textContent=mode==='search'?T(pageZh(),'Search','检索'):(mode==='deep'?T(pageZh(),'✦ Ask AI','✦ 问 AI'):T(pageZh(),'Send','发送'));}
  var adv=document.getElementById('ADV');if(adv)adv.style.display=(mode==='deep')?'':'none';
  var i=document.getElementById('q');
  if(i)i.placeholder=mode==='search'?T(pageZh(),'Search documents…','检索文档…'):(mode==='deep'?T(pageZh(),'Ask a research question…','输入研究问题…'):T(pageZh(),'Ask about a module, counts, primers, quarantine…','问模块、计数、引物、检疫…'));
  if(i)i.setAttribute('aria-label',document.getElementById('TAB-'+mode).innerText);
  renderExamples(mode);
  if(!silent)rememberQuery(mode,(i&&i.value||'').trim());
}
document.querySelector('.mode-tabs').addEventListener('keydown',function(e){
  if(e.altKey||e.metaKey||e.ctrlKey||e.shiftKey)return;
  var tabs=Array.from(this.querySelectorAll('[role="tab"]'));
  var i=tabs.indexOf(e.target);if(i<0)return;
  if(e.key==='ArrowLeft')i=(i+tabs.length-1)%tabs.length;
  else if(e.key==='ArrowRight')i=(i+1)%tabs.length;
  else if(e.key==='Home')i=0;
  else if(e.key==='End')i=tabs.length-1;
  else return;
  e.preventDefault();setMode(tabs[i].dataset.mode);tabs[i].focus();
});
document.addEventListener('pvdb:langchange',function(){
  var i=document.getElementById('q');
  i.setAttribute('aria-label',document.getElementById('TAB-'+MODE).innerText);
  if(!BUSY&&!SITE_BUSY)setMode(MODE,true);
});
function runActive(){
  var q=(document.getElementById('q').value||'').trim();if(!q)return;
  if(MODE==='deep')A(q);else if(MODE==='site')sendSite(q);else S(q);
}
function newSiteChat(){
  SITE_MSGS=[];SITE_BUSY=false;
  var log=document.getElementById('SITE_LOG');
  if(log)log.innerHTML='<div class="site-empty">Ask about a module, counts, primers, quarantine, or where to find something. For mechanism/evidence questions, use Deep Q&amp;A.</div>';
}
function esc(t){return String(t==null?'':t).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;')}
function escBr(t){return esc(t).replace(/\n/g,'<br>')}
var CUR_Q='', LAST_RESULTS=[];
function escRe(s){return String(s).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}
function markTerms(s){
  var e=esc(s);var q=(CUR_Q||'').trim();if(!q)return e;
  var terms=q.split(/\s+/).filter(function(w){return w.length>=3}).slice(0,5);
  if(!terms.length)return e;
  try{return e.replace(new RegExp('('+terms.map(escRe).join('|')+')','ig'),'<mark>$1</mark>')}catch(x){return e}
}
function markBr(s){return markTerms(s).replace(/\n/g,'<br>')}
/* Search snippets come from raw corpus markdown (ICTV/DPV headers, "Book:",
   "---" rules). Strip that scaffolding so the result card reads like prose. */
function mdPlain(s){
  return String(s==null?'':s)
    .replace(/```[\s\S]*?```/g,' ')
    .replace(/^\s*#{1,6}\s*/gm,'')
    .replace(/^\s*[-*_]{3,}\s*$/gm,' ')
    .replace(/\*\*([^*]+)\*\*/g,'$1')
    .replace(/[*_`>]/g,'')
    .replace(/[ \t]+/g,' ')
    .replace(/\s*\n\s*/g,' ')
    .trim();
}
function cleanSnippet(r){
  var title=mdPlain(r&&r.title||'').toLowerCase();
  var raw=String(r&&r.text||'');
  // Work line by line: the ICTV overview passage stores "Book:", "Authors:"
  // and "Citation:" lines whose value merely repeats the book title, plus a
  // taxonomy bullet list that the Family/Genus chips already show.
  var kept=[];
  raw.split(/\r?\n/).forEach(function(line){
    var t=mdPlain(line).replace(/^\s*[-*+\u2022]\s*/,'').trim();
    if(!t)return;
    if(/^[-*_\s]{3,}$/.test(t))return;
    var m=t.match(/^(Book|Authors?|Citation|Further reading|References?|Resources?|Species List|Journal|Source|Family|Genus|Species)\s*:\s*(.*)$/i);
    if(m)return;
    if(/^(ICTV Report|DPV Description|Overview)$/i.test(t))return;
    kept.push(t);
  });
  var secName=mdPlain(r&&r.section||'').toLowerCase();
  if(secName&&kept.length&&mdPlain(kept[0]).toLowerCase()===secName)kept.shift();
  var out=kept.join(' ').replace(/\s+/g,' ').replace(/^\s*[·:;,\-\s]+/,'').trim();
  if(!out)out=mdPlain(raw);
  return out;
}
function isBareEmail(v){return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(v==null?"":v).trim())}
function askAIQuick(q){A(q)}
function askAbout(i){var r=(LAST_RESULTS||[])[i];if(r&&r.title)A(r.title)}
function toggleFocus(){var on=document.body.classList.toggle('focus-ai');var b=document.getElementById('FOCUSBTN');if(b)b.textContent=on?T(pageZh(),'Exit focus','退出专注'):T(pageZh(),'Focus','专注')}
function isZh(q){return /[\u4e00-\u9fff]/.test(String(q||''))}
function pageZh(){try{var v=localStorage.getItem('pvdb_lang');if(v)return v==='zh';}catch(e){}return (navigator.language||'').toLowerCase().indexOf('zh')===0}
function T(zh,en,cn){return zh?cn:en}
function fmtMs(ms){if(ms==null)return '';if(ms<1000)return Math.round(ms)+' ms';return (ms/1000).toFixed(ms<10000?1:0)+' s'}
function fmtNum(v){if(v==null||v==='')return '';if(isNaN(v))return String(v);return Number(v).toLocaleString()}
function scrollBottom(){AO.scrollTop=AO.scrollHeight}
AO.addEventListener('scroll',function(){STICK=(AO.scrollHeight-AO.scrollTop-AO.clientHeight)<80});
function jumpAnswerTop(){
  var ans=AO.querySelectorAll('.m-ai .answer');
  if(!ans.length){AO.scrollTo({top:0,behavior:'smooth'});return}
  var el=ans[ans.length-1];
  var top=el.getBoundingClientRect().top-AO.getBoundingClientRect().top+AO.scrollTop-8;
  AO.scrollTo({top:Math.max(0,top),behavior:'smooth'});
}
function jumpAnswerEnd(){STICK=true;AO.scrollTo({top:AO.scrollHeight,behavior:'smooth'})}
function reuseQuestion(){
  var t=document.getElementById('AQCtxText');if(!t)return;
  var q=(t.textContent||'').trim();if(!q)return;
  var i=document.getElementById('q');if(!i)return;
  i.value=q;i.focus();
  try{i.setSelectionRange(i.value.length,i.value.length)}catch(e){}
}

/* ---------- search results ---------- */
function srcClass(s){return s==='ICTV'?'t-ictv':s==='DPV'?'t-dpv':s==='Papers'?'t-pap':s==='Virus Profile'?'t-virus':s==='Primers'?'t-primer':s==='Structure'?'t-struct':s==='Literature'?'t-lit':'t-vdb'}
function fieldChips(r){var m='';var title=mdPlain(r&&r.title||'').toLowerCase();if(r.fields){if(r.fields.Family&&mdPlain(r.fields.Family).toLowerCase()!==title)m+='<span class="t-fam">'+esc(r.fields.Family)+'</span>';if(r.fields.Genus)m+='<span class="t-gen">'+esc(r.fields.Genus)+'</span>';if(r.fields.Acronym)m+='<span class="t-acr">'+esc(r.fields.Acronym)+'</span>'}return m}
function secLabel(r){if(!r||!r.section)return '';if(r.taxon&&!/^(Family|Genus|Species):/i.test(r.section))return r.taxon+' \u203a '+r.section;return r.section}
function shortTag(v,n){v=String(v||'');return v.length>n?v.slice(0,n-1)+'…':v}
function paperFoot(p,extra){var h='';if(p.year)h+='<span class="tag">'+esc(p.year)+'</span>';if(p.journal)h+='<span>'+esc(p.journal)+'</span>';if(p.virus)h+='<span class="tag" title="'+esc(p.virus)+'">'+esc(shortTag(p.virus,60))+'</span>';if(p.host)h+='<span class="tag" title="'+esc(p.host)+'">'+esc(shortTag(p.host,40))+'</span>';if(p.doi)h+='<a href="https://doi.org/'+esc(p.doi)+'" target="_blank" rel="noopener">DOI '+esc(p.doi)+'</a>';if(p.pmid)h+='<a href="https://pubmed.ncbi.nlm.nih.gov/'+esc(p.pmid)+'/" target="_blank" rel="noopener">PubMed</a>';if(extra)h+=extra;return h}
function paperResult(r,i){
  var p=r.paper||{};var abs=p.abstract||'';var cut=abs.length>280;var short=cut?abs.slice(0,280)+'…':abs;
  var title=markTerms(p.title||r.title);
  var tlink=p.doi?'<a href="https://doi.org/'+esc(p.doi)+'" target="_blank" rel="noopener">'+title+'</a>':title;
  var h='<div class="r-card paper"><div class="r-src"><span class="badge-src t-pap">PAPER</span>'+(p.journal?'<span class="r-section">'+esc(p.journal)+'</span>':'')+'</div>';
  h+='<div class="r-title" style="margin-top:4px">'+tlink+'</div>';
  if(abs)h+='<p class="paper-abs" id="pa'+i+'"><span class="short">'+esc(short)+'</span><span class="full">'+esc(abs)+'</span></p>';
  else h+='<div class="paper-noabs">'+T(pageZh(),'No abstract indexed — title and source metadata only.','未收录摘要——仅标题与来源元数据。')+'</div>';
  if(cut)h+='<a class="lit-more" onclick="toggleAbs(\'pa'+i+'\',this)">'+T(pageZh(),'Show abstract','展开摘要')+'</a>';
  h+='<div class="paper-foot">'+paperFoot(p)+'</div>';
  var acts='<div class="r-actions"><a href="/literature/?search='+encodeURIComponent(p.title||r.title)+'" target="_blank" rel="noopener">'+T(pageZh(),'Literature','文献库')+'</a>';
  if(p.virus)acts+='<a href="/virus360/?q='+encodeURIComponent(p.virus)+'" target="_blank" rel="noopener">Virus 360</a>';
  acts+='<button onclick="askAbout('+i+')">&#10022; '+T(pageZh(),'Ask AI','问 AI')+'</button></div>';
  return h+acts+'</div>';
}
function genericResult(r,i){
  var clean=cleanSnippet(r);var s=clean.substring(0,240);var more=clean.length>240;
  var q=mdPlain(r.title||'');var tlink=markTerms(q);
  if(r.source==='DPV'||r.source==='ICTV'||r.source==='ViroidDB')tlink='<a href="/virus360/?q='+encodeURIComponent(q)+'" target="_blank" rel="noopener">'+tlink+'</a>';
  else if(r.source==='CountryRegs')tlink='<a href="/alerts/#regulatory" target="_blank" rel="noopener">'+tlink+'</a>';
  var sl=secLabel(r);var h='<div class="r-card"><div class="r-src"><span class="badge-src '+srcClass(r.source)+'">'+esc(r.source)+'</span>'+(sl?'<span class="r-section">'+esc(mdPlain(sl))+'</span>':'')+'</div>';
  h+='<div class="r-title">'+tlink+'</div>';
  var m=fieldChips(r);if(m)h+='<div class="r-meta">'+m+'</div>';
  h+='<div class="r-text" id="t'+i+'">'+markBr(s)+'</div>';
  if(more)h+='<a class="r-tog" onclick="toggleText(\'t'+i+'\',\'f'+i+'\',this)">'+T(pageZh(),'Show more','展开')+'</a><div style="display:none" id="f'+i+'">'+escBr(clean.substring(240))+'</div>';
  var acts='<div class="r-actions">';
  if(r.source==='DPV'||r.source==='ICTV'||r.source==='ViroidDB'){
    acts+='<a href="/virus360/?q='+encodeURIComponent(q)+'" target="_blank" rel="noopener">Virus 360</a>';
    acts+='<a href="/explorer/?profile='+encodeURIComponent(q)+'" target="_blank" rel="noopener">Explorer</a>';
    acts+='<a href="/primers/search?q='+encodeURIComponent(q)+'" target="_blank" rel="noopener">Primers</a>';
  }else if(r.source==='CountryRegs'){
    acts+='<a href="/alerts/#regulatory" target="_blank" rel="noopener">Regulatory</a>';
  }
  acts+='<button onclick="askAbout('+i+')">&#10022; '+T(pageZh(),'Ask AI','问 AI')+'</button></div>';
  return h+acts+'</div>';
}
function toggleText(id,fid,el){var e=document.getElementById(id),f=document.getElementById(fid);if(!e)return;var open=e.classList.toggle('exp');e.style.maxHeight=open?'none':'96px';if(f)f.style.display=open?'block':'none';el.textContent=open?T(pageZh(),'Show less','收起'):T(pageZh(),'Show more','展开')}
function toggleAbs(id,el){var e=document.getElementById(id);if(!e)return;var open=e.classList.toggle('open');el.textContent=open?T(pageZh(),'Show less','收起'):T(pageZh(),'Show abstract','展开摘要')}
var SEARCH_LIMIT=20, SEARCH_MAX=40;
async function S(qOverride, limitOverride){
  var q=(qOverride!=null?qOverride:document.getElementById('q').value).trim();if(!q)return;
  setMode('search',true);rememberQuery('search',q);
  var lim=Math.min(Math.max(parseInt(limitOverride,10)||SEARCH_LIMIT,1),SEARCH_MAX);
  var _qe=document.getElementById('q');if(isBareEmail(q)&&_qe&&_qe.dataset.pvdbTyped!=='1'){_qe.value='';return;}
  LAST_Q=q;CUR_Q=q;LAST_RESULTS=[];document.body.classList.remove('answering');var E=document.getElementById('E');if(E)E.style.display='none';
  document.getElementById('R').innerHTML='<div class="emp"><div class="spinner-border text-primary mb-2"></div><div>'+T(pageZh(),'Hybrid search…','混合检索中…')+'</div></div>';
  try{
    var r=await fetch('/knowledge/search?q='+encodeURIComponent(q)+'&limit='+lim);
    var d=await r.json();var ms=(d.elapsed_ms!=null?d.elapsed_ms:(d.search_ms||0));
    if(!d.results||!d.results.length){document.getElementById('R').innerHTML='<div class="emp"><div class="ic">&#128533;</div><div>No results for "'+esc(q)+'"</div></div>';return}
    var zh=pageZh();
    var modeTxt=d.mode==='hybrid'?T(zh,'Hybrid · BM25 + dense','混合 · BM25 + 向量'):'BM25 · fast';
    var modeTip=d.mode==='hybrid'?'BM25 + bge-m3 dense, fused with RRF':T(zh,'BM25 fallback (hybrid dense leg unavailable/timeout)','BM25 回退（混合检索超时/不可用）');
    var cnt='<b>'+d.count+'</b>'+(d.has_more?' <span class="res-sub">/ '+d.total+'</span>':'')+' '+T(zh,'documents','篇文档');
    var h='<div class="res-head"><div>'+cnt+' <span class="muted">&middot; '+fmtMs(ms)+(d.cached?' &middot; '+T(zh,'cached','缓存'):'')+'</span> <span class="mode" title="'+modeTip+'">'+modeTxt+'</span> <span class="res-sub">'+T(zh,'for','检索词')+' &ldquo;<span class="res-q">'+esc(q)+'</span>&rdquo;</span></div><button class="ask-ai" onclick="A(CUR_Q)">&#10022; '+T(zh,'Deep answer','深度回答')+'</button></div>';
    LAST_RESULTS=d.results||[];
    d.results.forEach(function(x,i){h+=x.source==='Papers'?paperResult(x,i):genericResult(x,i)});
    if(d.has_more&&lim<SEARCH_MAX){
      var next=Math.min(lim+SEARCH_LIMIT,SEARCH_MAX);
      h+='<div class="more-wrap"><button class="more-btn" onclick="S(CUR_Q,'+next+')">'+T(zh,'Show more results','加载更多结果')+' ('+next+')</button></div>';
    }
    document.getElementById('R').innerHTML=h;
  }catch(e){document.getElementById('R').innerHTML='<div class="emp"><div>Error: '+esc(e.message)+'</div></div>'}
}
function Q(q){document.getElementById('q').value=q;S()}
function fillQ(q){var i=document.getElementById('q');if(!i)return;i.value=q;i.focus();try{i.setSelectionRange(q.length,q.length)}catch(e){}}

/* ---------- Site Assistant (/api/chat + live DB cards) ---------- */
function siteSafeHref(h){h=String(h||'').trim();return /^(https?:\/\/|\/)/i.test(h)?h:''}
function siteKv(items){
  var h='',n=0;
  (items||[]).forEach(function(it){if(!it)return;h+='<dt>'+esc(it.label||'')+'</dt><dd>'+esc(it.value==null?'':it.value)+'</dd>';n++});
  return n?'<dl>'+h+'</dl>':'';
}
function siteLinks(items){
  var h='';
  (items||[]).forEach(function(it){if(!it)return;var hr=siteSafeHref(it.href);if(!hr)return;h+='<a href="'+esc(hr)+'" target="_blank" rel="noopener">'+esc(it.label||it.href)+'</a>'});
  return h?'<div class="site-links">'+h+'</div>':'';
}
function siteBlocks(list){
  if(!Array.isArray(list)||!list.length)return '';
  var out='';
  list.forEach(function(b){
    if(!b)return;
    var t=b.type||'',inner='';
    if(t==='links')inner=siteLinks(b.items);
    else if(t==='species')inner=siteKv(b.fields)+siteLinks(b.links);
    else if(t==='stats'||t==='fields')inner=siteKv(t==='stats'?b.items:b.fields);
    else if(t==='bars'){
      var rows=(b.items||[]).filter(function(x){return x&&!isNaN(+x.value)});
      var max=1;rows.forEach(function(x){max=Math.max(max,+x.value)});
      inner=rows.map(function(x){
        var p=Math.max(2,Math.round(100*(+x.value)/max));
        return '<div class="site-bar"><span class="lbl">'+esc(x.label||'')+'</span><span class="track"><span class="fill" style="width:'+p+'%"></span></span><span class="val">'+esc(x.value)+'</span></div>';
      }).join('');
    }else if(t==='table'){
      var cols=b.columns||[],body=b.rows||[];
      if(cols.length&&body.length){
        inner='<div class="site-tablescroll"><table class="site-table"><thead><tr>'+cols.map(function(c){return '<th>'+esc(c)+'</th>'}).join('')+'</tr></thead><tbody>'+body.map(function(r){return '<tr>'+(r||[]).map(function(c){return '<td>'+esc(c==null?'':c)+'</td>'}).join('')+'</tr>'}).join('')+'</tbody></table></div>';
      }
    }else if(t==='papers'){
      inner=(b.items||[]).map(function(p){
        if(!p||!p.title)return '';
        var title=siteSafeHref(p.href)?'<a href="'+esc(p.href)+'" target="_blank" rel="noopener">'+esc(p.title)+'</a>':esc(p.title);
        var meta=[p.year,p.author,p.journal,p.doi?'DOI '+p.doi:''].filter(Boolean).map(esc).join(' · ');
        return '<div class="site-paper">'+title+(meta?'<div class="meta">'+meta+'</div>':'')+'</div>';
      }).join('');
    }
    if(!inner)return;
    out+='<div class="site-card-mini">'+(b.title?'<h4>'+esc(b.title)+'</h4>':'')+inner+'</div>';
  });
  return out?'<div class="site-cards">'+out+'</div>':'';
}
async function sendSite(qOverride){
  var q=(qOverride!=null?qOverride:document.getElementById('q').value).trim();
  if(!q||SITE_BUSY)return;
  setMode('site');rememberQuery('site',q);
  var log=document.getElementById('SITE_LOG');if(!log)return;
  var empty=log.querySelector('.site-empty');if(empty)empty.remove();
  SITE_BUSY=true;
  SITE_MSGS.push({role:'user',content:q});
  log.insertAdjacentHTML('beforeend','<div class="site-msg user"><div class="site-bubble">'+esc(q)+'</div></div>');
  var typing=document.createElement('div');
  typing.className='site-msg';
  typing.innerHTML='<div class="site-bubble site-typing">'+T(pageZh(),'Thinking…','思考中…')+'</div>';
  log.appendChild(typing);
  var input=document.getElementById('q');if(input)input.value='';
  try{
    var r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:q,context:'knowledge',conversation:SITE_MSGS.slice(-8),page_url:location.href})});
    var d=await r.json();
    var reply=d.reply||d.error||('HTTP '+r.status);
    var blocks=siteBlocks(d.blocks);
    typing.outerHTML='<div class="site-msg"><div class="site-bubble">'+mdRender(reply)+'</div></div>'+(blocks?'<div class="site-msg"><div>'+blocks+'</div></div>':'');
    SITE_MSGS.push({role:'assistant',content:reply});
  }catch(e){
    typing.outerHTML='<div class="site-msg"><div class="site-bubble">'+esc(T(pageZh(),'Request failed: ','请求失败：')+e.message)+'</div></div>';
  }
  SITE_BUSY=false;
  try{log.lastElementChild.scrollIntoView({behavior:'smooth',block:'center'})}catch(e){}
}
function askAI(){if(!LAST_Q){LAST_Q=document.getElementById('q').value.trim()}if(!LAST_Q)return;A(LAST_Q);try{document.querySelector('.ai-panel').scrollIntoView({behavior:'smooth',block:'start'})}catch(e){}}

/* ---------- markdown ---------- */
function inlineMd(s){
  s=esc(s);
  s=s.replace(/`([^`]+)`/g,'<code>$1</code>');
  s=s.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>');
  s=s.replace(/(^|[^*])\*([^*\n]+)\*/g,'$1<em>$2</em>');
  s=s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener">$1</a>');
  s=s.replace(/\[(\d+)\]/g,'<span class="cit" data-ref="$1">[$1]</span>');
  return s;
}
function splitRow(line){return line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(function(x){return x.trim()})}
function isBlockStart(line){return /^\s*$/.test(line)||/^#{1,6}\s+/.test(line)||/^\s*[-*]\s+/.test(line)||/^\s*\d+\.\s+/.test(line)||/^>\s?/.test(line)||/^```/.test(line)||/^---+$/.test(line.trim())||/^\s*\|.*\|\s*$/.test(line)}
/* Models sometimes wrap plain ranges/units in $...$ ("$10–15 nm$"); KaTeX
   then parses the en dash as a minus and emits "range10–15nm" garbage. Strip
   the delimiters from number/unit spans without LaTeX commands. */
function deMathPlain(t){
  return String(t||'').replace(/(^|[^$])\$([^$\n]{1,80})\$(?!\$)/g,function(m,pre,inner){
    if(/\\[a-zA-Z]/.test(inner)||/[\^_=]/.test(inner)||!/[0-9]/.test(inner))return m;
    return pre+inner;
  });
}
function mdRender(text){
  var lines=String(text||'').replace(/\r\n/g,'\n').split('\n'),out=[],i=0;
  while(i<lines.length){
    var line=lines[i];
    if(/^\s*$/.test(line)){i++;continue}
    var m;
    if((m=line.match(/^(#{1,6})\s+(.*)$/))){var lv=Math.min(4,m[1].length);out.push('<h'+lv+'>'+inlineMd(m[2])+'</h'+lv+'>');i++;continue}
    var dm=line.match(/^\s*::(taxonomy|hosts|countries)\s+(.*)$/);
    if(dm){var dItems=dm[2].split(/[,，]/).map(function(x){return x.trim()}).filter(Boolean);
      if(dm[1]==='taxonomy'){var parts=dm[2].split(/[›>]|->|→/).map(function(x){return x.trim()}).filter(Boolean);
        if(parts.length>1){var cr='';parts.forEach(function(p2,ix){cr+='<span>'+inlineMd(p2)+'</span>';if(ix<parts.length-1)cr+='<i>›</i>'});out.push('<div class="tax-crumb">'+cr+'</div>');i++;continue}}
      var lbl=dm[1]==='hosts'?'Hosts':'Countries';
      out.push('<div class="chip-row"><span class="chip-label">'+lbl+'</span>'+dItems.map(function(x){return '<span class="chip chip-'+dm[1]+'">'+inlineMd(x)+'</span>'}).join('')+'</div>');i++;continue}
    var mf=line.match(/^```(\w*)/);
    if(mf){var lang=(mf[1]||'').toLowerCase();var code=[];i++;while(i<lines.length&&!/^```/.test(lines[i])){code.push(lines[i]);i++}i++;
      if(lang==='mermaid'){var mj=esc(code.join('\n'));out.push('<div class="mermaid-block" data-raw="'+mj+'">'+mj+'</div>')}
      else{out.push('<pre><code>'+esc(code.join('\n'))+'</code></pre>')}
      continue}
    if(/^---+$/.test(line.trim())){out.push('<hr>');i++;continue}
    if(/^>\s?/.test(line)){var q=[];while(i<lines.length&&/^>\s?/.test(lines[i])){q.push(lines[i].replace(/^>\s?/,''));i++}out.push('<blockquote>'+inlineMd(q.join(' '))+'</blockquote>');continue}
    if(/^\s*[-*]\s+/.test(line)){out.push('<ul>');while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){out.push('<li>'+inlineMd(lines[i].replace(/^\s*[-*]\s+/,''))+'</li>');i++}out.push('</ul>');continue}
    if(/^\s*\d+\.\s+/.test(line)){out.push('<ol>');while(i<lines.length&&/^\s*\d+\.\s+/.test(lines[i])){out.push('<li>'+inlineMd(lines[i].replace(/^\s*\d+\.\s+/,''))+'</li>');i++}out.push('</ol>');continue}
    if(/^\s*\|.*\|\s*$/.test(line)&&i+1<lines.length&&/^\s*\|[\s:|-]+\|\s*$/.test(lines[i+1])){
      var head=splitRow(line);i+=2;out.push('<table><thead><tr>'+head.map(function(c){return '<th>'+inlineMd(c)+'</th>'}).join('')+'</tr></thead><tbody>');
      while(i<lines.length&&/^\s*\|.*\|\s*$/.test(lines[i])){var cells=splitRow(lines[i]);out.push('<tr>'+cells.map(function(c){return '<td>'+inlineMd(c)+'</td>'}).join('')+'</tr>');i++}
      out.push('</tbody></table>');continue;
    }
    var para=[line];i++;
    while(i<lines.length&&!isBlockStart(lines[i])){para.push(lines[i]);i++}
    out.push('<p>'+para.map(inlineMd).join('<br>')+'</p>');
  }
  return out.join('');
}

/* ---------- trace / answer ---------- */
function stepIcon(s){if(s.status==='running')return '<span class="ic run"><span class="sp"></span></span>';if(s.status==='warn')return '<span class="ic warn">!</span>';if(s.step&&s.step.indexOf('tool_')===0)return '<span class="ic tool">&#9881;</span>';return '<span class="ic done">&#10003;</span>'}
function renderTrace(m,i){
  var running=!!m.streaming;var open=(m.traceOpen===true)||running;
  var zh=m.zh;var steps=m.trace||[];
  var toolCount=steps.filter(function(s){return s.step&&s.step.indexOf('tool_')===0&&s.step!=='tool_plan'}).length;
  var h='<div class="trace '+(running?'running ':'')+(open?'':'closed')+'">';
  h+='<div class="trace-head" onclick="toggleTrace('+i+')"><span class="chev">&#9660;</span><span>'+(running?T(zh,'Thinking','思考中'):T(zh,'Thinking complete','思考完成'))+'</span><span class="state">'+(running?T(zh,'live pipeline','实时链路'):(steps.length+' '+T(zh,'steps','步')+' &middot; '+fmtMs(m.elapsed)+(toolCount?' &middot; '+toolCount+' '+T(zh,'tools','个工具'):'')))+'</span></div>';
  h+='<div class="trace-body">';
  if(running&&!m.content)h+='<div class="thinking-line"><span class="dots"><i></i><i></i><i></i></span>'+T(zh,'Retrieving and checking evidence...','正在检索并核对证据...')+'</div>';
  steps.forEach(function(s){
    h+='<div class="trace-step">'+stepIcon(s)+'<div><div class="lbl">'+esc(s.label||'')+'</div>'+(s.detail?'<div class="det">'+esc(s.detail)+'</div>':'')+(s.code?' <code>'+esc(s.code)+'</code>':'')+'</div><div class="ms">'+(s.ms!=null?fmtMs(s.ms):'')+'</div></div>';
  });
  if(m.reasoning)h+='<details class="reasoning" open><summary>'+T(zh,'Model reasoning','模型推理')+'</summary><pre>'+esc(m.reasoning)+'</pre></details>';
  h+='</div></div>';
  return h;
}
function renderTools(m,i){
  var ev=m.evidence||{};var cov=ev.coverage;var h='<div class="answer-tools">';
  var hasAnswer=!!m.content&&m.content.indexOf('API key not configured.')!==0&&m.content.indexOf('AI generation failed:')!==0&&m.content.indexOf('No relevant information found')!==0;
  var evLabel=ev.weak?T(m.zh,'weak','弱'):(ev.boosted_by_tools?T(m.zh,'strong · tools','强 · 工具补强'):T(m.zh,'strong','强'));
  if(cov!=null)h+='<span class="badge '+(ev.weak?'warn':'good')+'">'+T(m.zh,'Evidence','证据')+': '+evLabel+' ('+Number(cov).toFixed(2)+')</span>';
  if(ev.tool_fragments)h+='<span class="badge neutral">'+ev.tool_fragments+' '+T(m.zh,'tool fragments','工具片段')+'</span>';
  if(m.citationValid!=null&&hasAnswer)h+='<span class="badge '+(m.citationValid?'good':'warn')+'">'+T(m.zh,'Citations','引用')+': '+(m.citationValid?T(m.zh,'valid','有效'):T(m.zh,'check','需复核'))+'</span>';
  if(m.sources&&m.sources.length)h+='<span class="badge neutral">'+m.sources.length+' '+T(m.zh,'sources','个来源')+'</span>';
  h+='<button onclick="copyAnswer('+i+')">'+T(m.zh,'Copy','复制')+'</button>';
  h+='</div>';return h;
}
function profileCard(d,zh,ref){
  var c=d.counts||{};var chips=[];
  [['primers','primers','引物'],['structures','structures','结构'],['papers','papers','文献'],['photos','photos','照片']].forEach(function(x){
    if(c[x[0]])chips.push('<span>'+fmtNum(c[x[0]])+' '+T(zh,x[1],x[2])+'</span>');
  });
  var links=d.links||{};var lh='';
  if(d.url)lh+='<a href="'+esc(d.url)+'">Explorer</a>';
  if(links.primers)lh+='<a href="'+esc(links.primers)+'">'+T(zh,'Primers','引物')+'</a>';
  if(links.phylo)lh+='<a href="'+esc(links.phylo)+'">'+T(zh,'Phylogeny','进化')+'</a>';
  return '<div class="tool-card profile" data-ref="'+esc(ref||'')+'"><div class="tc-head"><span class="tc-badge">VIRUS PROFILE</span><span class="tc-title">'+esc(d.name||'')+'</span></div><div class="tc-sub">'+esc(d.summary||'')+'</div>'+(chips.length?'<div class="tc-chips">'+chips.join('')+'</div>':'')+(lh?'<div class="tc-links">'+lh+'</div>':'')+'</div>';
}
function primerCard(d,zh,ref){
  var items=(d.items||[]).slice(0,4);var h='<div class="tool-card primers" data-ref="'+esc(ref||'')+'"><div class="tc-head"><span class="tc-badge">PRIMERS</span><span class="tc-title">'+items.length+' / '+fmtNum(d.total)+' '+T(zh,'pairs','对')+'</span></div>';
  items.forEach(function(p){
    h+='<div class="pr-item"><div class="pr-top"><b>'+esc(p.Pair_ID||'')+'</b><span class="tag">'+esc(p.Type||'')+'</span><span>'+fmtNum(p.Product)+' bp</span></div>';
    h+='<div class="seq">F '+esc(p.Fwd_Seq||'')+'</div><div class="seq">R '+esc(p.Rev_Seq||'')+'</div>';
    h+='<div class="pr-meta">Tm '+esc(p.Fwd_Tm)+' / '+esc(p.Rev_Tm)+' &middot; GC '+esc(p.GC_Fwd)+' / '+esc(p.GC_Rev)+(p.Species?' &middot; '+esc(p.Species):'')+'</div></div>';
  });
  h+='<a class="tc-more" href="'+esc(d.url||'/primers/')+'" target="_blank" rel="noopener">'+T(zh,'Open primer database','打开引物库')+' &rarr;</a></div>';
  return h;
}
function structureCard(d,zh,ref){
  var items=(d.items||[]).slice(0,4);var h='<div class="tool-card structures" data-ref="'+esc(ref||'')+'"><div class="tc-head"><span class="tc-badge">STRUCTURES</span><span class="tc-title">'+fmtNum(d.total)+' '+T(zh,'RVPSD models','RVPSD 模型')+'</span></div>';
  items.forEach(function(p){
    h+='<div class="tc-row"><b>'+esc(p.product||'protein')+'</b><span>'+esc(p.acc||'')+'</span><span class="plddt">pLDDT '+esc(p.plddt)+'</span>'+(p.host?'<span class="host">'+esc(p.host)+'</span>':'')+'</div>';
  });
  if(d.uniprot_total)h+='<div class="tc-note">+ '+fmtNum(d.uniprot_total)+' UniProt '+T(zh,'proteins','蛋白')+'</div>';
  h+='<a class="tc-more" href="'+esc(d.url||'/structures3d/')+'" target="_blank" rel="noopener">'+T(zh,'Open 3D atlas','打开 3D 结构库')+' &rarr;</a></div>';
  return h;
}
function renderToolCards(m){
  var cards=m.toolCards||[];if(!cards.length)return '';
  function srcRef(src){var s=(m.sources||[]).find(function(x){return x.source===src});return s?s.ref:''}
  var h='';
  cards.forEach(function(c){
    if(c.kind==='profile')h+=profileCard(c.data||{},m.zh,srcRef('Virus Profile'));
    else if(c.kind==='primers')h+=primerCard(c.data||{},m.zh,srcRef('Primers'));
    else if(c.kind==='structures')h+=structureCard(c.data||{},m.zh,srcRef('Structure'));
  });
  return h;
}
function renderLiterature(m,i){
  var lit=m.literature||[];if(!lit.length)return '';
  var zh=m.zh;var h='<div class="lit-sec"><div class="lit-sec-h"><span>&#128218;</span><span>'+T(zh,'Literature','文献')+'</span><span class="q">&middot; '+esc(m.query||'')+'</span><span class="lit-count">'+lit.length+' '+T(zh,'papers','篇')+'</span></div>';
  lit.forEach(function(p,k){
    var abs=p.abstract||'';var cut=abs.length>320;var short=cut?abs.slice(0,320)+'…':abs;var id='lit'+i+'_'+k;
    h+='<article class="lit-card" data-ref="'+esc(p.ref)+'" id="'+id+'">';
    h+='<div class="lit-top"><span class="lit-ref">['+esc(p.ref)+']</span><h4 class="lit-title">'+esc(p.title)+'</h4></div>';
    h+='<p class="lit-abs" id="'+id+'a"><span class="short">'+esc(short)+'</span><span class="full">'+esc(abs)+'</span></p>';
    if(cut)h+='<span class="lit-more" onclick="toggleAbs(\''+id+'a\',this)">'+T(zh,'Show abstract','展开摘要')+'</span>';
    h+='<div class="lit-meta">'+paperFoot(p,'<a class="s2" href="https://www.semanticscholar.org/search?q='+encodeURIComponent(p.title)+'" target="_blank" rel="noopener" title="Semantic Scholar">S2</a>')+'</div>';
    h+='</article>';
  });
  h+='<a class="lit-more-all" href="/literature/?search='+encodeURIComponent(m.query||'')+'" target="_blank">'+T(zh,'Browse literature','浏览文献')+' &rarr;</a></div>';
  return h;
}
function renderRefs(m){
  var s=m.sources||[];if(!s.length)return '';
  var h='<details class="refs"><summary>'+T(m.zh,'References','参考来源')+' &middot; '+s.length+'</summary>';
  s.forEach(function(x){
    h+='<div class="ref-row" data-ref="'+esc(x.ref)+'"><span class="n">['+esc(x.ref)+']</span><span class="badge-src '+srcClass(x.source)+'">'+esc(x.source)+'</span><span class="t">'+esc(x.title)+(x.section?' <span class="sec">&middot; '+esc(x.section)+'</span>':'')+(x.url?' <a href="'+esc(x.url)+'" target="_blank" rel="noopener">link</a>':'')+'</span></div>';
  });
  return h+'</details>';
}
function renderAssistant(m,i){
  var h='<div class="m-ai">';
  h+='<div class="agent-head"><span class="agent-dot"></span><b>Plant Virus Agent</b><span class="agent-time">'+(m.streaming?T(m.zh,'thinking','思考中'):fmtMs(m.elapsed))+'</span></div>';
  if((m.trace&&m.trace.length)||m.streaming||m.reasoning)h+=renderTrace(m,i);
  if(m.done&&m.evidence&&typeof m.evidence.coverage==='number'){var pc=Math.round(m.evidence.coverage*100);var evc=pc>=75?'ev-strong':(pc>=40?'ev-mid':'ev-weak');var evl=m.zh?(pc>=75?'证据充分':(pc>=40?'部分覆盖':'证据薄弱')):(pc>=75?'Strong evidence':(pc>=40?'Partial evidence':'Weak evidence'));h+='<div class="ev-bar"><span>'+evl+' '+pc+'%</span><div class="ev-track"><div class="ev-fill '+evc+'" style="width:'+pc+'%"></div></div></div>'}
  if(m.content)h+='<div class="answer">'+mdRender(deMathPlain(m.content))+'</div>';
  if(m.done)h+=renderTools(m,i);
  if(m.done)h+=renderToolCards(m);
  if(m.done)h+=renderLiterature(m,i);
  if(m.done)h+=renderRefs(m);
  h+='</div>';return h;
}
function renderThread(forceBottom){
  var qc=document.getElementById('AQCtx'),qt=document.getElementById('AQCtxText');
  if(!MSGS.length){if(qc)qc.classList.remove('on');if(qt)qt.textContent='';AO.innerHTML='<div class="empty"><div class="ai-empty-title">AI answers with trace + citations</div><div>Pick a suggestion above (it fills the search box), or type your own question, then click ✦ Ask AI — the answer appears here with retrieval steps, evidence checks, literature cards and citations.</div></div>';return}
  var h='';
  MSGS.forEach(function(m,i){h+=m.role==='user'?'<div class="m-user">'+esc(m.content)+'</div>':renderAssistant(m,i)});
  var st=AO.scrollTop;AO.innerHTML=h;
  // Keep the current question visible above the answer pane: the history
  // chip row is NOT the question, and the answer itself scrolls.
  var lastQ='';for(var j=MSGS.length-1;j>=0;j--){if(MSGS[j].role==='user'){lastQ=MSGS[j].content;break}}
  if(qc&&qt){if(lastQ){qt.textContent=lastQ;qc.classList.add('on')}else{qt.textContent='';qc.classList.remove('on')}}
  if(!MSGS.some(function(m){return m.streaming})){
    if(window.renderMathInElement){try{renderMathInElement(AO,{delimiters:[{left:'$$',right:'$$',display:true},{left:'$',right:'$',display:false},{left:'\(',right:'\)',display:false}],ignoredTags:['script','noscript','style','textarea','pre','code'],ignoredClasses:['cit','tool-card','lit-card','ref-row','mermaid-block']});}catch(e){}}
    try{enhMermaid()}catch(e){}
    try{enhTables()}catch(e){}
    try{enhToc()}catch(e){}
    try{enhFasta()}catch(e){}
  }
  if(forceBottom||STICK)AO.scrollTop=AO.scrollHeight;else AO.scrollTop=st;
}
function scheduleRender(){if(RAF)return;RAF=requestAnimationFrame(function(){RAF=null;renderThread()})}
function toggleTrace(i){var m=MSGS[i];if(!m)return;m.traceOpen=!(m.traceOpen===true);m.userToggled=true;renderThread()}
function copyAnswer(i){var m=MSGS[i];if(!m||!m.content)return;try{navigator.clipboard.writeText(m.content);var b=event&&event.target;if(b){var o=b.textContent;b.textContent=T(m.zh,'Copied','已复制');setTimeout(function(){b.textContent=o},1200)}}catch(e){}}

/* ---------- rich render enhancements (mermaid / charts / toc / fasta / tooltip) ---------- */
var TIP=null;
function citTipInit(){
  if(TIP)return;TIP=document.createElement('div');TIP.className='cit-tip';document.body.appendChild(TIP);
  AO.addEventListener('mouseover',function(e){
    var c=e.target.closest?e.target.closest('.cit'):null;if(!c)return;
    var ref=c.getAttribute('data-ref');
    var row=document.querySelector('.ref-row[data-ref="'+ref+'"],.tool-card[data-ref="'+ref+'"],.lit-card[data-ref="'+ref+'"]');
    if(!row)return;
    TIP.textContent=row.textContent.trim().slice(0,180);
    TIP.style.display='block';
    TIP.style.left=Math.min(window.innerWidth-360,e.pageX+12)+'px';
    TIP.style.top=(e.pageY+14)+'px';
  });
  AO.addEventListener('mouseout',function(e){if(e.target.closest&&e.target.closest('.cit'))TIP.style.display='none'});
}
function uiZh(){return !!(MSGS.length&&MSGS[MSGS.length-1].zh)}
function enhMermaid(){
  var pending=AO.querySelectorAll('.mermaid-block:not([data-done])');
  if(!pending.length)return;
  if(!window.mermaid){
    if(window._mermaidLoading)return;
    window._mermaidLoading=true;
    window.pvdbLoadLib('/lib/mermaid/mermaid.min.js').then(function(){window._mermaidLoading=false;enhMermaid()},function(){window._mermaidLoading=false});
    return;
  }
  if(!window._mermaidInit){try{mermaid.initialize({startOnLoad:false,theme:'neutral',securityLevel:'strict',flowchart:{useMaxWidth:true}});window._mermaidInit=true}catch(e){return}}
  var nodes=[];AO.querySelectorAll('.mermaid-block:not([data-done])').forEach(function(n){nodes.push(n);n.setAttribute('data-done','1')});
  if(!nodes.length)return;
  function fail(n){n.classList.add('mermaid-err');n.textContent=n.getAttribute('data-raw')||n.textContent}
  nodes.forEach(function(n,ix){
    var txt=n.getAttribute('data-raw')||n.textContent;
    try{mermaid.render('mmd'+Date.now()+'-'+ix,txt,function(svg){n.innerHTML=svg},fail)}catch(e){fail(n)}
  });
}
function enhTables(){
  AO.querySelectorAll('.answer table').forEach(function(tb){
    if(tb.parentElement&&tb.parentElement.classList.contains('tbl-wrap'))return;
    var rows=[].slice.call(tb.querySelectorAll('tbody tr'));
    if(rows.length<2)return;
    var head=[].map.call(tb.querySelectorAll('thead th'),function(th){return th.textContent.trim()});
    var numCols=[];
    for(var c=1;c<head.length;c++){
      var ok=0,tot=0;
      rows.forEach(function(r){var cells=r.children;if(cells[c]){tot++;var v=parseFloat(String(cells[c].textContent).replace(/[,%\s]/g,''));if(!isNaN(v))ok++}});
      if(tot>0&&ok===tot)numCols.push(c);
    }
    if(!numCols.length)return;
    var wrap=document.createElement('div');wrap.className='tbl-wrap';
    tb.parentNode.insertBefore(wrap,tb);wrap.appendChild(tb);
    var bar=document.createElement('div');bar.className='tbl-bar';
    var btn=document.createElement('button');btn.className='tbl-chart-btn';btn.textContent=T(uiZh(),'📊 Chart','📊 图表');
    bar.appendChild(btn);wrap.parentNode.insertBefore(bar,wrap.nextSibling||wrap);
    bar.style.display='none';wrap.parentNode.insertBefore(bar,wrap);
    btn.onclick=function(){
      var cd=wrap.parentNode.querySelector('.tbl-chart');
      if(cd){cd.remove();btn.textContent=T(uiZh(),'📊 Chart','📊 图表');return}
      if(!window.echarts){
        if(btn.dataset.loading)return;
        btn.dataset.loading='1';btn.textContent=T(uiZh(),'Loading chart…','图表加载中…');
        window.pvdbLoadLib('/lib/echarts/echarts.min.js').then(function(){
          delete btn.dataset.loading;btn.textContent=T(uiZh(),'📊 Chart','📊 图表');btn.onclick();
        },function(){delete btn.dataset.loading;btn.textContent=T(uiZh(),'Chart failed','图表加载失败')});
        return;
      }
      cd=document.createElement('div');cd.className='tbl-chart';wrap.parentNode.insertBefore(cd,bar.nextSibling);
      var chart=echarts.init(cd);var cats=[];var series=[];
      numCols.forEach(function(ci){var s={name:head[ci]||('col'+ci),type:'bar',data:[]};rows.forEach(function(r){s.data.push(parseFloat(String(r.children[ci].textContent).replace(/[,%\s]/g,''))||0)});series.push(s)});
      rows.forEach(function(r){cats.push(r.children[0]?r.children[0].textContent.trim():'')});
      chart.setOption({tooltip:{},legend:{},grid:{left:50,right:16,bottom:46},xAxis:{type:'category',data:cats,axisLabel:{rotate:24,interval:0,fontSize:10}},yAxis:{type:'value'},series:series});
      btn.textContent=T(uiZh(),'✕ Close','✕ 收起');
    };
  });
}
function enhToc(){
  AO.querySelectorAll('.answer').forEach(function(a){
    if(a.querySelector('.answer-toc'))return;
    var hs=[].filter.call(a.querySelectorAll('h2,h3'),function(h){return h.textContent.trim().length>1});
    if(hs.length<3)return;
    var box=document.createElement('div');box.className='answer-toc';
    box.innerHTML='<b>'+T(uiZh(),'Contents','目录')+'</b><br>';
    hs.forEach(function(h,ix){if(!h.id)h.id='ans-h-'+Math.random().toString(36).slice(2,8);var ln=document.createElement('a');ln.href='#'+h.id;ln.textContent=h.textContent.trim().slice(0,42);box.appendChild(ln)});
    a.insertBefore(box,a.firstChild);
  });
}
function enhFasta(){
  AO.querySelectorAll('.answer pre code').forEach(function(cd){
    var pre=cd.parentElement;
    if(pre.parentElement&&pre.parentElement.classList.contains('fasta-wrap'))return;
    var t=cd.textContent.replace(/\s+/g,'');
    var isNuc=/^[ACGTNacgtn-]{15,}$/.test(t);
    var isProt=/^[ACDEFGHIKLMNPQRSTVWYacdefghiklmnpqrstvwy\*\.\-:|>]{25,}$/.test(t);
    if(!isNuc&&!isProt)return;
    var wrap=document.createElement('div');wrap.className='fasta-wrap';
    pre.parentNode.insertBefore(wrap,pre);wrap.appendChild(pre);
    var bar=document.createElement('div');bar.className='fasta-bar';
    var b1=document.createElement('button');b1.className='fasta-btn';b1.textContent=T(uiZh(),'Copy','复制');
    var b2=document.createElement('button');b2.className='fasta-btn';b2.textContent=T(uiZh(),'FASTA','FASTA');
    bar.appendChild(b1);bar.appendChild(b2);wrap.parentNode.insertBefore(bar,wrap);
    var seq=cd.textContent.trim();
    b1.onclick=function(){navigator.clipboard.writeText(seq)};
    b2.onclick=function(){var blob=new Blob(['>sequence\n'+seq.replace(/\s+/g,'')+'\n'],{type:'text/plain'});
      var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='sequence.fasta';a.click();URL.revokeObjectURL(a.href)};
  });
}

/* ---------- streaming ---------- */
function applyDone(m,d){
  m.content=d.answer||m.content;
  m.trace=(d.trace&&d.trace.length)?d.trace:m.trace;
  m.sources=d.sources||[];m.literature=d.literature||[];
  m.toolCards=d.tool_cards||[];
  m.evidence=d.evidence||null;m.citationValid=d.citation_valid;
  m.invalidCitations=d.invalid_citations||[];
  if(d.reasoning)m.reasoning=d.reasoning;
  m.elapsed=d.elapsed_ms||(Date.now()-m.started);
  if(!m.userToggled)m.traceOpen=false;
  m.streaming=false;m.done=true;
  if(d.conversation_id)CONV_ID=d.conversation_id;
  renderThread(true);
  requestAnimationFrame(function(){requestAnimationFrame(scrollLastAssistant)});
}
function scrollLastAssistant(){
  var els=AO.querySelectorAll('.m-ai');var el=els[els.length-1];if(!el)return;
  var top=el.getBoundingClientRect().top-AO.getBoundingClientRect().top+AO.scrollTop-6;
  AO.scrollTop=Math.max(0,top);
}
function handleSSE(block,m){
  var ev='message',data='';
  block.split(/\r?\n/).forEach(function(line){
    if(line.indexOf('event:')===0)ev=line.slice(6).trim();
    else if(line.indexOf('data:')===0)data+=line.slice(5).trim();
  });
  if(!data)return;var d;try{d=JSON.parse(data)}catch(e){return}
  if(ev==='step'){
    var idx=(m.trace||[]).findIndex(function(s){return s.step===d.step});
    if(idx>=0)m.trace[idx]=d;else (m.trace=m.trace||[]).push(d);
    renderThread();
  }else if(ev==='delta'){
    m.content+=(d.text||'');m.streaming=true;scheduleRender();
  }else if(ev==='reasoning'){
    m.reasoning=(m.reasoning||'')+(d.text||'');scheduleRender();
  }else if(ev==='done'){
    applyDone(m,d);
  }else if(ev==='error'){
    m.content+=(d.error||'Error');m.streaming=false;m.done=true;renderThread(true);
  }
}
async function streamAnswer(q,m){
  var resp=await fetch('/knowledge/query/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q,conversation_id:CONV_ID})});
  if(!resp.ok||!resp.body)throw new Error('HTTP '+resp.status);
  var reader=resp.body.getReader(),dec=new TextDecoder(),buf='';
  while(true){
    var _a=await reader.read(),done=_a.done,value=_a.value;
    if(done)break;
    buf+=dec.decode(value,{stream:true});
    var idx;
    while((idx=buf.indexOf('\n\n'))>=0){var block=buf.slice(0,idx);buf=buf.slice(idx+2);handleSSE(block,m)}
  }
  if(buf.trim())handleSSE(buf,m);
  if(!m.done){m.streaming=false;m.done=true;m.elapsed=m.elapsed||(Date.now()-m.started);renderThread(true)}
}
async function A(qOverride){
  var q=(qOverride!=null?qOverride:document.getElementById('q').value).trim();if(!q||BUSY)return;
  var _ae=document.getElementById('q');if(isBareEmail(q)&&_ae&&_ae.dataset.pvdbTyped!=='1'){_ae.value='';return;}
  setMode('deep',true);rememberQuery('deep',q);
  BUSY=true;var btn=document.getElementById('RUNBTN');if(btn)btn.disabled=true;
  document.getElementById('q').value='';
  var started=Date.now();
  MSGS.push({role:'user',content:q});
  var m={role:'assistant',content:'',trace:[],literature:[],sources:[],evidence:null,citationValid:null,reasoning:'',streaming:true,done:false,traceOpen:true,started:started,elapsed:0,zh:isZh(q),query:q};
  STICK=false;MSGS.push(m);renderThread(false);
  // Anchor the new question at the top of the answer pane instead of jumping
  // to the streaming tail (which used to clip the question out of view).
  var us=AO.querySelectorAll('.m-user');
  if(us.length){var rr=us[us.length-1].getBoundingClientRect(),ar=AO.getBoundingClientRect();AO.scrollTop+=rr.top-ar.top-8}
  document.body.classList.add('answering');
  // On narrow screens the answer panel sits below the fold; bring it into
  // view (leaving room for the fixed site nav) instead of silently streaming
  // into a panel the user cannot see.
  try{var ap=document.querySelector('.ai-panel');if(ap){var ar2=ap.getBoundingClientRect();if(ar2.top>window.innerHeight-160||ar2.bottom<120){window.scrollTo({top:window.scrollY+ar2.top-80,behavior:'smooth'})}}}catch(e){}
  try{
    var de=document.getElementById('DEEP'), qe=document.getElementById('QUOTA');
    if((de&&de.checked)||(qe&&qe.checked)){
      var rd=await fetch('/knowledge/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q,conversation_id:CONV_ID,deep:(qe&&qe.checked)?'quota':true})});
      var dd=await rd.json();if(dd.error)throw new Error(dd.error);applyDone(m,dd);
    }else{
      await streamAnswer(q,m);
    }
  }catch(e){
    try{
      var r=await fetch('/knowledge/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q,conversation_id:CONV_ID})});
      var d=await r.json();if(d.error)throw new Error(d.error);applyDone(m,d);
    }catch(e2){
      m.streaming=false;m.done=true;m.content='Error: '+e2.message;renderThread(true);
    }
  }
  BUSY=false;if(btn)btn.disabled=false;refreshConvs();
citTipInit();
}

/* ---------- history ---------- */
function refreshConvs(){fetch('/knowledge/conversations').then(function(r){return r.json()}).then(function(d){var list=d.conversations||[];var seen={},seenT={};list=list.filter(function(c){var t=(c.title||'').trim();if(seen[c.id]||seenT[t])return false;seen[c.id]=1;seenT[t]=1;return true});var html=list.length?'<span class="conv-label">Recent</span>'+list.map(function(c){return '<span class="conv-chip'+(c.id===CONV_ID?' active':'')+'" onclick="loadConv(\''+c.id+'\')" title="'+esc(c.title)+'">'+esc(c.title.length>18?c.title.slice(0,18)+'…':c.title)+'<b onclick="event.stopPropagation();delConv(\''+c.id+'\')">&times;</b></span>'}).join(''):'<span style="color:#aaa">No history yet</span>';document.getElementById('convList').innerHTML=html}).catch(function(){})}
function newChat(){CONV_ID=null;MSGS=[];document.body.classList.remove('answering','focus-ai');var fb=document.getElementById('FOCUSBTN');if(fb)fb.textContent=T(pageZh(),'Focus','专注');renderThread()}
function loadConv(id){fetch('/knowledge/conversations/'+id).then(function(r){return r.json()}).then(function(d){if(d.error)return;CONV_ID=id;MSGS=(d.messages||[]).map(function(m){if(m.role==='user')return {role:'user',content:m.content};return {role:'assistant',content:m.content,sources:m.sources||[],trace:[],literature:[],done:true,streaming:false,elapsed:0,zh:isZh(m.content),query:''}});renderThread(true)}).catch(function(){})}
function delConv(id){fetch('/knowledge/conversations/'+id,{method:'DELETE'}).then(function(){refreshConvs();if(CONV_ID===id){CONV_ID=null;MSGS=[];renderThread()}}).catch(function(){})}
refreshConvs();
/* Advanced popover closes on outside click / Escape, so it can never sit on
   top of the answer controls after the user has chosen a mode. */
document.addEventListener('click',function(e){var d=document.getElementById('ADV');if(d&&d.open&&!d.contains(e.target))d.open=false});
document.addEventListener('keydown',function(e){if(e.key==='Escape'){var d=document.getElementById('ADV');if(d)d.open=false}});

/* citation click -> jump to the matching card */
AO.addEventListener('click',function(e){
  var c=e.target.closest?e.target.closest('.cit'):null;
  if(c){var ref=c.getAttribute('data-ref');var refs=AO.querySelector('.refs');if(refs)refs.open=true;var el=document.querySelector('.tool-card[data-ref="'+ref+'"]')||document.querySelector('.lit-card[data-ref="'+ref+'"]')||document.querySelector('.ref-row[data-ref="'+ref+'"]');if(el){el.scrollIntoView({behavior:'smooth',block:'center'});el.classList.add('flash');setTimeout(function(){el.classList.remove('flash')},1600)}}
});
/* deep links: ?mode=search|deep|site&q=..., legacy ?aq= (deep) */
try{
  var _p=new URLSearchParams(location.search);
  var _m=_p.get('mode');
  if(_m!=='search'&&_m!=='deep'&&_m!=='site')_m=_p.get('aq')?'deep':'search';
  setMode(_m,true);
  var _q=_p.get('q')||_p.get('aq');
  if(_q&&!isBareEmail(_q)){
    document.getElementById('q').value=_q;
    if(_m==='deep')A(_q);else if(_m==='site')sendSite(_q);else S(_q);
  }
}catch(e){}
</script></body></html>
'''

@app.route("/")
def index():
    k = _init_kb()
    src = k.stats().get("sources", {})
    regdir = Path(__file__).resolve().parent / "databases" / "country_regs_md"
    try:
        countries = len({p.name.split("__", 1)[0] for p in regdir.glob("*.md")})
    except Exception:
        countries = 0
    return render_template_string(PAGE,
                                  total=format(len(k._docs), ","),
                                  papers=format(sum(1 for d in k._docs if d["source"] == "Papers"), ","),
                                  ictv=src.get("ICTV", 0), dpv=src.get("DPV", 0),
                                  regs=format(src.get("CountryRegs", 0), ","),
                                  countries=countries,
                                  passages=format(len(k._passages), ","))

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5002))
    app.run(host="0.0.0.0", port=port, debug=False)
