# -*- coding: utf-8 -*-
"""End-to-end evaluation of the production /knowledge/ RAG endpoint.

Calls POST /knowledge/query for every clean-v1 question, records the answer,
cited sources, latency and citation flag, then asks DeepSeek to grade:
  correctness 0/1/2  (2 = both key facts, 1 = partial, 0 = wrong/refusal)
  grounded    0/1    (are the claims supported by the returned sources)
  hallucination 0/1  (invented facts not present in sources)

Outputs
-------
eval/e2e_rag_v1.jsonl
eval/e2e_rag_summary.json

Usage:
    python src/knowledge/rag/eval_e2e_rag.py [--limit 200] [--workers 4]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
DATA = EVAL / "eval_dataset_v1_clean.jsonl"
OUT = EVAL / "e2e_rag_v1.jsonl"
SUMMARY = EVAL / "e2e_rag_summary.json"
import os as _os
QUERY_URL = _os.environ.get("E2E_QUERY_URL", "http://39.106.101.94/knowledge/query")
CHAT_URL = "https://api.deepseek.com/chat/completions"
LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def api_key() -> str:
    env_key = (os.environ.get("AI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if env_key:
        return env_key
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DeepSeek key not found")
    return m.group(1)


def post_json(url: str, payload: dict, timeout: int = 180, headers=None) -> dict:
    body = json.dumps(payload).encode()
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=body, headers=h)
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("request failed: %s" % last)


def ask(query: str) -> dict:
    t0 = time.perf_counter()
    res = post_json(QUERY_URL, {"query": query}, timeout=180)
    res["_client_ms"] = int((time.perf_counter() - t0) * 1000)
    return res


JUDGE = """You are grading a retrieval-augmented answer against a reference answer and the sources it cited.

Return JSON only:
- "correctness": 2 if the answer contains the reference answer's key facts (paraphrase allowed);
  1 if it contains part of them or omits a required hop; 0 if it contradicts, is generic, or refuses
- "grounded": 1 if the answer's factual claims are supported by the cited sources, else 0
- "hallucination": 1 if the answer states facts absent from / contradicting the cited sources, else 0
- "reason": one short sentence (max 40 words)

QUESTION:
%s

REFERENCE ANSWER:
%s

CITED SOURCE TITLES:
%s

CITED SOURCE EXCERPTS:
%s

SYSTEM ANSWER:
%s
"""


JUDGE_V2 = """You are grading a retrieval-augmented answer against a reference answer and the sources it cited.

Return JSON only:
- "correctness": 2 if the answer covers the reference answer's key facts (paraphrase allowed) and does not contradict them.
  Extra correct detail that is absent from the reference does NOT lower the score; only wrong, contradictory or
  source-unsupported claims do. When the reference says a fact is "not specified / not stated / cannot be determined",
  either (a) the answer also says it is not specified, or (b) the answer gives additional detail that the cited
  sources support — BOTH count as correct; do not penalise (b).
  1 if the answer covers only part of the key facts or omits a required hop;
  0 if it contradicts the reference, is generic, refuses, or asserts a different fact than the one asked.
  Identifier rule: if the answer attributes the answer to a different document / accession / notification number,
  strain or date than the reference does, score at most 1 (unless the reference itself leaves it unspecified).
- "grounded": 1 if the answer's factual claims are supported by the cited sources, else 0
- "hallucination": 1 if the answer states facts absent from / contradicting the cited sources, else 0
- "reason": one short sentence (max 40 words)

QUESTION:
%s

REFERENCE ANSWER:
%s

CITED SOURCE TITLES:
%s

CITED SOURCE EXCERPTS:
%s

SYSTEM ANSWER:
%s
"""


def judge(item: dict, res: dict, key: str, prompt: str | None = None) -> dict:
    sources = res.get("sources") or []
    titles = "\n".join("- [%s] %s" % (s.get("source", ""), s.get("title", ""))
                       for s in sources[:10]) or "(none)"
    excerpts = []
    for s in sources[:4]:
        t = (s.get("text") or s.get("snippet") or "")[:900]
        if t:
            excerpts.append("[%s] %s: %s" % (s.get("source", ""), s.get("title", ""), t))
    prompt = (prompt or JUDGE) % (item["question"], item["answer"], titles,
                                  "\n\n".join(excerpts) or "(none)", res.get("answer", "")[:4000])
    resp = post_json(CHAT_URL, {
        "model": "deepseek-chat", "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
    }, timeout=180, headers={"Authorization": "Bearer " + key})
    try:
        data = json.loads(resp["choices"][0]["message"]["content"])
    except Exception:
        data = {}
    def as_int(k, lo, hi):
        try:
            return max(lo, min(hi, int(data.get(k, lo))))
        except Exception:
            return lo
    return {"correctness": as_int("correctness", 0, 2),
            "grounded": as_int("grounded", 0, 1),
            "hallucination": as_int("hallucination", 0, 1),
            "reason": str(data.get("reason") or "")[:240]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--questions", type=Path, default=DATA)
    ap.add_argument("--out", type=str, default="",
                    help="override output file stem (writes e2e_rag_<stem>.jsonl)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    suffix = "_zh" if "zh" in args.questions.stem else ""
    if args.out:
        suffix = "_" + args.out.lstrip("_")
        out_path = EVAL / ("e2e_rag_v1%s.jsonl" % suffix)
        summary_path = EVAL / ("e2e_rag_summary%s.json" % suffix)
    else:
        out_path = EVAL / ("e2e_rag_v1%s.jsonl" % suffix)
        summary_path = EVAL / ("e2e_rag_summary%s.json" % suffix)
    rows = [json.loads(l) for l in args.questions.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit:
        rows = rows[: args.limit]
    done = set()
    if args.resume and out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [r for r in rows if r["id"] not in done]
    log("rows=%d done=%d todo=%d" % (len(rows), len(done), len(todo)))

    key = api_key()
    written = 0

    def work(row):
        res = ask(row["question"])
        verdict = judge(row, res, key)
        srcs = res.get("sources") or []
        cited = [s.get("title", "") for s in srcs]
        anchors = [a for a in (row.get("anchors") or []) if a.get("title")]
        hit = any(a["title"].lower() in c.lower() or c.lower() in a["title"].lower()
                  for a in anchors for c in cited)
        # section-level hit: the (source, title, section) triple must be in the
        # returned sources. Title-level hits overstate retrieval because one
        # DPV/ICTV entry has dozens of sections and a title match can come from
        # a section that does not contain the asked fact.
        def nm(v):
            return " ".join((v or "").split()).lower()
        sec_keys = {(nm(s.get("source")), nm(s.get("title")), nm(s.get("section")))
                    for s in srcs}
        sec_hit = any((nm(a.get("source")), nm(a["title"]), nm(a.get("section"))) in sec_keys
                      for a in anchors if nm(a.get("section")))
        return {
            "id": row["id"],
            "question": row["question"],
            "gold": row["answer"],
            "answer": res.get("answer", ""),
            "cited_titles": cited,
            "sources": [{"ref": s.get("ref"), "source": s.get("source"),
                         "title": s.get("title"), "section": s.get("section", ""),
                         "text": (s.get("text") or "")[:900]} for s in srcs],
            "anchor_hit_in_citations": hit,
            "anchor_section_hit": sec_hit,
            "citation_valid": res.get("citation_valid"),
            "latency_ms": res.get("elapsed_ms") or res.get("_client_ms"),
            "route": res.get("route"),
            **verdict,
        }

    with out_path.open("a", encoding="utf-8") as out, ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work, r): r for r in todo}
        for fut in as_completed(futures):
            row = futures[fut]
            try:
                rec = fut.result()
            except Exception as e:  # noqa: BLE001
                rec = {"id": row["id"], "question": row["question"], "gold": row["answer"],
                       "error": str(e)[:300], "correctness": 0, "grounded": 0,
                       "hallucination": 0, "anchor_hit_in_citations": False}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            written += 1
            if written % 10 == 0:
                log("  e2e %d/%d" % (written, len(todo)))

    recs = []
    for line in out_path.read_text(encoding="utf-8").splitlines():
        try:
            recs.append(json.loads(line))
        except Exception:
            pass
    ok = [r for r in recs if "error" not in r]
    n = len(ok)
    hit = [r for r in ok if r.get("anchor_hit_in_citations")]
    miss = [r for r in ok if not r.get("anchor_hit_in_citations")]
    sec = [r for r in ok if r.get("anchor_section_hit")]
    lat = sorted(r.get("latency_ms") or 0 for r in ok)
    summary = {
        "n": n,
        "n_errors": len(recs) - n,
        "correct_rate": round(sum(1 for r in ok if r["correctness"] == 2) / n, 4) if n else 0,
        "partial_rate": round(sum(1 for r in ok if r["correctness"] == 1) / n, 4) if n else 0,
        "wrong_rate": round(sum(1 for r in ok if r["correctness"] == 0) / n, 4) if n else 0,
        "grounded_rate": round(sum(1 for r in ok if r["grounded"] == 1) / n, 4) if n else 0,
        "hallucination_rate": round(sum(1 for r in ok if r["hallucination"] == 1) / n, 4) if n else 0,
        "anchor_in_citations_rate": round(len(hit) / n, 4) if n else 0,
        "anchor_section_hit_rate": round(len(sec) / n, 4) if n else 0,
        "correct_when_section_hit": round(sum(1 for r in sec if r["correctness"] == 2) / len(sec), 4) if sec else 0,
        "correct_when_anchor_hit": round(sum(1 for r in hit if r["correctness"] == 2) / len(hit), 4) if hit else 0,
        "correct_when_anchor_missed": round(sum(1 for r in miss if r["correctness"] == 2) / len(miss), 4) if miss else 0,
        "grounded_when_anchor_hit": round(sum(1 for r in hit if r["grounded"] == 1) / len(hit), 4) if hit else 0,
        "grounded_when_anchor_missed": round(sum(1 for r in miss if r["grounded"] == 1) / len(miss), 4) if miss else 0,
        "server_citation_valid_rate": round(sum(1 for r in ok if r.get("citation_valid")) / n, 4) if n else 0,
        "avg_latency_ms": round(sum(lat) / n) if n else 0,
        "p50_latency_ms": lat[len(lat) // 2] if lat else 0,
        "p90_latency_ms": lat[int(len(lat) * 0.9)] if lat else 0,
        "routes": dict(Counter(r.get("route") for r in ok)),
        "correctness_dist": dict(Counter(r["correctness"] for r in ok)),
        "questions_file": str(args.questions),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    log(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
