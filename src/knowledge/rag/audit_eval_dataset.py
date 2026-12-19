# -*- coding: utf-8 -*-
"""LLM audit of the easy-dataset QA set against its source passages.

For every row in eval_dataset_v1.jsonl the judge receives the question, the
generated answer and the original passage text (looked up by manifest rowid)
and returns:
  answerable 0/1   can the source answer the question at all
  supported  0/1/2 all key claims supported / minor gaps / contradicted
  complete   0/1/2 covers every part asked / partial / misses the point
  issue      short taxonomy tag + reason

Outputs
-------
eval/audit_v1.jsonl              one verdict per dataset id (resumable)
eval/eval_dataset_v1_clean.jsonl rows with answerable=1, supported>=1, complete>=1
eval/audit_summary.json          aggregate pass rate and issue distribution

Usage:
    python audit_eval_dataset.py [--workers 6] [--limit N]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(os.environ.get("PVDB_ROOT", r"D:/桌面/C-host_classify/plant_virus_db_pipeline"))
EVAL = ROOT / "src/knowledge/rag" / "eval"
DATA = EVAL / "eval_dataset_v1.jsonl"
OUT = EVAL / "audit_v1.jsonl"
CLEAN = EVAL / "eval_dataset_v1_clean.jsonl"
SUMMARY = EVAL / "audit_summary.json"
DB = Path("D:/acdrun/kb_sag2.sqlite")
CHAT_URL = "https://api.deepseek.com/chat/completions"
LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def api_key() -> str:
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DeepSeek key not found")
    return m.group(1)


def chat(payload: dict, key: str) -> dict:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(CHAT_URL, data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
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
    raise RuntimeError("judge request failed: %s" % last)


def source_text(con: sqlite3.Connection, anchors: list) -> str:
    parts = []
    for a in anchors[:6]:
        row = con.execute("SELECT text FROM passages WHERE rowid=?", (a.get("rowid"),)).fetchone()
        if row:
            parts.append("[%s | %s]\n%s" % (a.get("source"), a.get("section") or "-",
                                            row[0][:1600]))
    return "\n\n".join(parts)


PROMPT = """You are auditing a question-answer pair generated from a plant-virus knowledge base.

Judge ONLY against the SOURCE text below. Be strict about facts, but do not require
the answer to use the source's wording.

Return JSON with exactly these keys:
- "answerable": 1 if the source contains enough information to answer the question, else 0
- "supported": 2 if every factual claim in the answer is supported by the source;
  1 if the main claim is supported but some detail is unsupported or slightly off;
  0 if the answer contradicts the source or its core claim is absent
- "complete": 2 if the answer addresses every part of the question;
  1 if it answers only part; 0 if it misses the point
- "issue": one of none, unsupported_detail, wrong_fact, ambiguous_question,
  partial_answer, multi_answer, source_missing, other
- "reason": one short sentence (max 40 words)

QUESTION:
%s

ANSWER:
%s

SOURCE:
%s
"""


def judge(con: sqlite3.Connection, row: dict, key: str) -> dict:
    src = source_text(con, row.get("anchors") or [])
    if not src:
        return {"id": row["id"], "answerable": 0, "supported": 0, "complete": 0,
                "issue": "source_missing", "reason": "no source passage for anchors"}
    prompt = PROMPT % (row["question"], row["answer"], src)
    resp = chat({"model": "deepseek-chat", "temperature": 0,
                 "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}}, key)
    try:
        data = json.loads(resp["choices"][0]["message"]["content"])
    except Exception:
        return {"id": row["id"], "answerable": 0, "supported": 0, "complete": 0,
                "issue": "other", "reason": "judge returned invalid JSON"}

    def as_int(name, lo, hi):
        try:
            return max(lo, min(hi, int(data.get(name, lo))))
        except Exception:
            return lo

    return {"id": row["id"], "answerable": as_int("answerable", 0, 1),
            "supported": as_int("supported", 0, 2),
            "complete": as_int("complete", 0, 2),
            "issue": str(data.get("issue") or "other")[:40],
            "reason": str(data.get("reason") or "")[:240]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    done = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [r for r in rows if r["id"] not in done]
    log("rows=%d judged=%d todo=%d" % (len(rows), len(done), len(todo)))

    key = api_key()
    written = 0

    def work_safe(row):
        c = sqlite3.connect(DB)
        try:
            return judge(c, row, key)
        finally:
            c.close()

    with OUT.open("a", encoding="utf-8") as out, ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work_safe, r): r for r in todo}
        for fut in as_completed(futures):
            row = futures[fut]
            try:
                verdict = fut.result()
            except Exception as e:  # noqa: BLE001
                verdict = {"id": row["id"], "answerable": 0, "supported": 0, "complete": 0,
                           "issue": "other", "reason": ("judge error: %s" % e)[:240]}
            out.write(json.dumps(verdict, ensure_ascii=False) + "\n")
            out.flush()
            written += 1
            if written % 20 == 0:
                log("  audited %d/%d" % (written, len(todo)))

    verdicts = {}
    for line in OUT.read_text(encoding="utf-8").splitlines():
        try:
            v = json.loads(line)
            verdicts[v["id"]] = v
        except Exception:
            pass
    audited = [verdicts[r["id"]] for r in rows if r["id"] in verdicts]
    passed = [v for v in audited if v["answerable"] == 1 and v["supported"] >= 1 and v["complete"] >= 1]
    issues = Counter(v["issue"] for v in audited)
    summary = {
        "n_rows": len(rows),
        "n_audited": len(audited),
        "n_pass": len(passed),
        "pass_rate": round(len(passed) / len(audited), 4) if audited else 0.0,
        "supported_dist": dict(Counter(v["supported"] for v in audited)),
        "complete_dist": dict(Counter(v["complete"] for v in audited)),
        "answerable_dist": dict(Counter(v["answerable"] for v in audited)),
        "issue_dist": dict(issues.most_common()),
        "clean_file": str(CLEAN),
    }
    SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    with CLEAN.open("w", encoding="utf-8") as f:
        for r in rows:
            v = verdicts.get(r["id"])
            if v and v["answerable"] == 1 and v["supported"] >= 1 and v["complete"] >= 1:
                r = dict(r)
                r["audit"] = v
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    log(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
