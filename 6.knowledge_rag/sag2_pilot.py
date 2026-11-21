# -*- coding: utf-8 -*-
"""SAG2-style multi-hop retrieval pilot over the whole knowledge base.

Index: SQLite FTS5 over every passage produced by PlantVirusKnowledgeBase
(ICTV, DPV, ViroidDB, Papers, Antivirals, CountryRegs).

Query: BM25 top-100 -> JEV decision-model scoring (DeepSeek chat) -> expansion
terms from selected passages -> second-round retrieval -> diversify -> top-k.

Usage:
    python 6.knowledge_rag/sag2_pilot.py --build
    python 6.knowledge_rag/sag2_pilot.py --query "..." [--compare]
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "6.knowledge_rag"))

from retriever import PlantVirusKnowledgeBase  # noqa: E402

DB = Path("D:/acdrun/kb_sag2.sqlite")
CHAT_URL = "https://api.deepseek.com/chat/completions"


def api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    src = ROOT / "21.symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)", src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("no DeepSeek key")
    return m.group(1)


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
    q = " OR ".join(toks[:24])
    if not q:
        return []
    sql = ("SELECT rowid, source, title, section, text FROM passages "
           "WHERE passages MATCH ? ORDER BY bm25(passages) LIMIT ?")
    try:
        return con.execute(sql, (q, limit)).fetchall()
    except sqlite3.OperationalError:
        return []


def score_candidates(question: str, selected: list, cands: list, key: str):
    if not cands:
        return []
    ctx = "\n".join("[%d] %s" % (i, c[4][:500]) for i, c in enumerate(cands))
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
