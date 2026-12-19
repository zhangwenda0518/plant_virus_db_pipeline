# -*- coding: utf-8 -*-
"""SAG2-style multi-hop retrieval pilot over the whole knowledge base.

Index: SQLite FTS5 over every passage produced by PlantVirusKnowledgeBase
(ICTV, DPV, ViroidDB, Papers, CNKI, Antivirals, CountryRegs).

Query: BM25 top-100 -> JEV decision-model scoring (DeepSeek chat) -> expansion
terms from selected passages -> second-round retrieval -> diversify -> top-k.

Usage:
    python src/knowledge/rag/sag2_pilot.py --build
    python src/knowledge/rag/sag2_pilot.py --query "..." [--compare]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/rag"))

from retriever import PlantVirusKnowledgeBase  # noqa: E402

_SERVER_DB = Path("/opt/plant_virus_db/kb_sag2.sqlite")
DB = Path(os.environ.get("KB_SAG2_DB",
                         str(_SERVER_DB if _SERVER_DB.exists() else Path("D:/acdrun/kb_sag2.sqlite"))))
CHAT_URL = "https://api.deepseek.com/chat/completions"


def _env_key(path: Path) -> str:
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in ("DEEPSEEK_API_KEY", "AI_API_KEY"):
                return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("AI_API_KEY")
    if key:
        return key
    key = _env_key(Path("/opt/plant_virus_db/.env"))
    if key:
        return key
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    if src.exists():
        m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                      src.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    raise SystemExit("no DeepSeek key")


def chat(payload: dict, key: str) -> dict:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(CHAT_URL, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def build() -> int:
    kb = PlantVirusKnowledgeBase()
    kb.load_all()
    print("passages:", len(kb._passages), flush=True)
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.execute("CREATE VIRTUAL TABLE passages USING fts5(text, source UNINDEXED, title UNINDEXED, section UNINDEXED, doc_id UNINDEXED)")
    rows = [(p["text"], p["source"], p["title"], p.get("section", ""), p["doc_id"]) for p in kb._passages]
    con.executemany("INSERT INTO passages(text, source, title, section, doc_id) VALUES (?,?,?,?,?)", rows)
    con.commit()
    print("indexed:", con.execute("select count(*) from passages").fetchone()[0], "->", DB, flush=True)
    con.close()
    return 0


def fts_top(con, query: str, limit: int = 100):
    toks = re.findall(r"[A-Za-z0-9-]+", query)
    # FTS5 treats a bare hyphen as a column filter (OsRAV15-OsMYC2 ->
    # "no such column: OsMYC2"), so quote every term and split hyphens.
    clean = []
    for t in toks[:24]:
        t = t.strip("-").replace("-", " ").strip()
        if t:
            clean.append('"%s"' % t.replace('"', '""'))
    q = " OR ".join(clean)
    if not q:
        return []
    sql = ("SELECT rowid, source, title, section, text FROM passages "
           "WHERE passages MATCH ? ORDER BY bm25(passages) LIMIT ?")
    try:
        return con.execute(sql, (q, limit)).fetchall()
    except sqlite3.OperationalError:
        return []


def score_candidates(question: str, selected: list, cands: list, key: str,
                     chars: int = 500):
    if not cands:
        return []
    ctx = "\n".join("[%d] %s" % (i, c[4][:chars]) for i, c in enumerate(cands))
    sel = chr(10).join(str(s[4])[:300] for s in selected[:5]) or "(none yet)"
    prompt = ("Question: %s\n\nAlready selected evidence:\n%s\n\n"
              "Candidate passages:\n%s\n\n"
              "For each candidate, score 0-3 whether it provides a necessary fact to answer the question "
              "(3=direct answer, 2=needed supporting fact, 1=background, 0=irrelevant). "
              "Return JSON: {\"scores\":[{\"i\":0,\"score\":2}, ...]} for every candidate index."
              % (question, sel, ctx))
    resp = chat({"model": "deepseek-chat", "temperature": 0,
                 "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}}, key)
    try:
        data = json.loads(resp["choices"][0]["message"]["content"])
    except Exception:
        return []
    out = []
    for it in data.get("scores", []):
        try:
            i = int(it.get("i")); s = float(it.get("score"))
        except Exception:
            continue
        if 0 <= i < len(cands):
            out.append((s, cands[i]))
    out.sort(key=lambda x: -x[0])
    return out


def expansion_terms(question: str, selected: list, key: str):
    text = "\n".join("[%s] %s" % (s[2], s[4][:400]) for s in selected[:5])
    prompt = ("Question: %s\n\nEvidence passages:\n%s\n\n"
              "Extract up to 12 search terms (entity names, virus names, countries, hosts, measures) "
              "that could retrieve missing evidence. Return JSON {\"terms\":[...]}." % (question, text))
    resp = chat({"model": "deepseek-chat", "temperature": 0,
                 "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}}, key)
    try:
        data = json.loads(resp["choices"][0]["message"]["content"])
        return [t for t in data.get("terms", []) if isinstance(t, str) and len(t) >= 3][:12]
    except Exception:
        return []


def deep_search(query: str, top_k: int = 10):
    key = api_key()
    con = sqlite3.connect(DB)
    base = fts_top(con, query, 100)
    selected = []
    if base:
        scored = score_candidates(query, [], base[:40], key)
        selected = [c for s, c in scored if s >= 2][:8]
        if not selected:
            # keep a BM25 fallback instead of returning an empty evidence set
            selected = [c for _, c in scored[:5]] or base[:5]
    terms = expansion_terms(query, selected, key) if selected else []
    extra = []
    for t in terms:
        extra.extend(fts_top(con, t, 20))
    seen = {c[0] for c in selected}
    uniq = []
    for c in extra:
        if c[0] not in seen:
            seen.add(c[0]); uniq.append(c)
    if uniq:
        scored2 = score_candidates(query, selected, uniq[:40], key)
        selected += [c for s, c in scored2 if s >= 2]
    # dedupe by rowid, diversify max 2 per title
    out, per_title = [], {}
    for c in selected:
        t = c[2]
        if per_title.get(t, 0) >= 2:
            continue
        per_title[t] = per_title.get(t, 0) + 1
        out.append({"source": c[1], "title": c[2], "section": c[3], "text": c[4]})
        if len(out) >= top_k:
            break
    con.close()
    return out, terms


def deep_search_fast(query: str, top_k: int = 10):
    """One-LLM-call variant for interactive use (target ~3 s).

    BM25 candidates -> a single relevance scoring call -> top passages.
    No expansion round; callers should fall back to BM25 on timeout.
    """
    key = api_key()
    con = sqlite3.connect(DB)
    base = fts_top(con, query, 60)
    if not base:
        con.close()
        return []
    scored = score_candidates(query, [], base[:18], key, chars=240)
    selected = [c for s, c in scored if s >= 2][:6]
    if not selected:
        selected = [c for _, c in scored[:4]] or base[:4]
    # bridge queries mention a country; pull its regulation passage directly
    # (country names live in the document title, not in the FTS-indexed body)
    qlow = query.lower()
    for (ctitle,) in con.execute(
            "SELECT DISTINCT title FROM passages WHERE source='CountryRegs'"):
        country = (ctitle or "").split("  ")[0].strip()
        if len(country) < 4 or country.lower() not in qlow:
            continue
        row = con.execute(
            "SELECT rowid, source, title, section, text FROM passages "
            "WHERE source='CountryRegs' AND title=? ORDER BY length(text) DESC LIMIT 1",
            (ctitle,)).fetchone()
        if row and row[0] not in {c[0] for c in selected}:
            selected.insert(0, row)
            break
    # host binomials in the query should keep a matching DPV host passage
    for b in re.findall(r"\b([A-Z][a-z]{2,}\s+[a-z]{2,})\b", query):
        pool = base + fts_top(con, b, 20)
        for c in pool:
            if c[1] == "DPV" and b.lower() in c[4].lower() \
                    and c[0] not in {x[0] for x in selected}:
                selected.append(c)
                break
    out, per_title = [], {}
    for c in selected:
        t = c[2]
        if per_title.get(t, 0) >= 2:
            continue
        per_title[t] = per_title.get(t, 0) + 1
        out.append({"source": c[1], "title": c[2], "section": c[3],
                    "text": c[4], "score": 0})
        if len(out) >= top_k:
            break
    con.close()
    return out


def deep_search_quota(query: str, top_k: int = 10, quotas=None):
    """Multi-hop retrieval with per-source quotas.

    Country names are resolved against CountryRegs titles and host binomials
    against DPV host passages; these mandatory hops are kept even when the LLM
    scorer ranks them low. Remaining slots are filled by scored BM25 candidates.
    """
    quotas = quotas or {"CountryRegs": 3, "DPV": 5, "Papers": 1,
                        "ICTV": 1, "Antivirals": 0}
    key = api_key()
    con = sqlite3.connect(DB)
    base = fts_top(con, query, 100)
    pool, seen = [], set()

    def add_pool(c):
        if c[0] not in seen:
            seen.add(c[0])
            pool.append(c)

    for c in base:
        add_pool(c)

    qlow = query.lower()
    country_rows = []
    for (ctitle,) in con.execute(
            "SELECT DISTINCT title FROM passages WHERE source='CountryRegs'"):
        country = (ctitle or "").split("  ")[0].strip()
        if len(country) < 4 or country.lower() not in qlow:
            continue
        row = con.execute(
            "SELECT rowid, source, title, section, text FROM passages "
            "WHERE source='CountryRegs' AND title=? AND lower(text) LIKE '%virus%' "
            "ORDER BY length(text) DESC LIMIT 30",
            (ctitle,)).fetchall()
        # prefer pest-list pages over covers/annexes: rank by virus mentions
        row.sort(key=lambda r: ((r[4] or "").lower().count("virus"), len(r[4])),
                 reverse=True)
        for r in row[:4]:
            country_rows.append(r)
            add_pool(r)
        break

    host_rows = []
    for b in re.findall(r"\b([A-Z][a-z]{2,}\s+[a-z]{2,})\b", query):
        cand = []
        if country_rows:
            ctext = " ".join(r[4] for r in country_rows).lower()
            for (t,) in con.execute(
                    "SELECT DISTINCT title FROM passages WHERE source='DPV'"):
                if not t or t.lower() not in ctext:
                    continue
                row = con.execute(
                    "SELECT rowid, source, title, section, text FROM passages "
                    "WHERE source='DPV' AND title=? AND section='Host Range and Symptomatology' "
                    "ORDER BY length(text) DESC LIMIT 1", (t,)).fetchone()
                if row and b.lower() in row[4].lower():
                    cand.append(row)
                    add_pool(row)
        for c in fts_top(con, b, 300):
            if c[1] == "DPV" and b.lower() in c[4].lower() and c not in cand:
                cand.append(c)
                add_pool(c)
        for c in cand:
            host_rows.append(c)

    scored = score_candidates(query, [], pool[:40], key, chars=300)
    selected = [c for s, c in scored if s >= 2]

    ordered, ids = [], set()

    def take(c):
        if c[0] not in ids:
            ids.add(c[0])
            ordered.append(c)

    for c in country_rows:
        take(c)
    for c in host_rows:
        take(c)
    for c in selected:
        take(c)

    for src, need in quotas.items():
        have = sum(1 for c in ordered if c[1] == src)
        if have >= need:
            continue
        for c in pool:
            if c[1] == src and c[0] not in ids:
                take(c)
                have += 1
                if have >= need:
                    break

    for c in selected + pool:
        take(c)

    out, per_title = [], {}
    for c in ordered:
        t = c[2]
        if per_title.get(t, 0) >= 2:
            continue
        per_title[t] = per_title.get(t, 0) + 1
        out.append({"source": c[1], "title": c[2], "section": c[3],
                    "text": c[4], "score": 0})
        if len(out) >= top_k:
            break
    con.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--query", default="")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--topk", type=int, default=10)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if args.build:
        return build()
    if not args.query:
        print("use --build or --query")
        return 1
    if not DB.exists():
        print("index missing; run --build")
        return 1
    if args.compare:
        kb = PlantVirusKnowledgeBase()
        kb.load_all()
        base = kb.search(args.query, top_k=10)
        print("=== BM25 baseline ===")
        for r in base[:10]:
            print(" [%s] %s | %s" % (r.get("source"), str(r.get("title"))[:60], r.get("section", "")))
    results, terms = deep_search(args.query, args.topk)
    print("=== SAG2-style ===")
    print("terms:", terms)
    for r in results:
        print(" [%s] %s | %s | %s" % (r["source"], r["title"][:60], r["section"], r["text"][:90].replace("\n", " ")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
