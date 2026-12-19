# -*- coding: utf-8 -*-
"""Create a Chinese query set by translating the clean English eval questions.

The translation keeps virus names, country names, numbers and qualifiers intact;
the English question is retained for side-by-side analysis.

Output: eval/eval_zh_v1.jsonl (compatible with eval_retrieval.py)

Usage:
    python src/knowledge/rag/build_zh_queries.py [--per-source 50]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
DATA = EVAL / "eval_dataset_v1_clean.jsonl"
OUT = EVAL / "eval_zh_v1.jsonl"
CHAT_URL = "https://api.deepseek.com/chat/completions"

PROMPT = """Translate each English plant-virus question into Simplified Chinese.

Rules:
- Keep virus names, country names, host scientific names, numbers and units unchanged.
- Keep the full meaning; do not answer the question and do not add facts.
- Use natural academic Chinese, not literal word-by-word translation.
- Return JSON only: {"translations":[{"id":"...","zh":"..."}]} for every input id.

Questions:
%s
"""


def api_key() -> str:
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DeepSeek key not found")
    return m.group(1)


def chat(payload: dict, key: str) -> dict:
    req = urllib.request.Request(CHAT_URL, data=json.dumps(payload).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def translate(batch: list, key: str) -> dict:
    text = "\n".join(json.dumps({"id": r["id"], "question": r["question"]}, ensure_ascii=False)
                     for r in batch)
    resp = chat({"model": "deepseek-chat", "temperature": 0,
                 "messages": [{"role": "user", "content": PROMPT % text}],
                 "response_format": {"type": "json_object"}}, key)
    data = json.loads(resp["choices"][0]["message"]["content"])
    return {x["id"]: x["zh"] for x in data.get("translations", [])
            if x.get("id") and x.get("zh")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-source", type=int, default=50)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    picked, counts = [], {}
    for r in rows:
        src = (r.get("anchors") or [{}])[0].get("source", "?")
        if counts.get(src, 0) >= args.per_source:
            continue
        counts[src] = counts.get(src, 0) + 1
        picked.append(r)
    print("selected", len(picked), counts, flush=True)

    key = api_key()
    batches = [picked[i:i + 10] for i in range(0, len(picked), 10)]
    zh = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(translate, b, key): b for b in batches}
        for fut in as_completed(futures):
            try:
                zh.update(fut.result())
            except Exception as e:  # noqa: BLE001
                print("batch failed:", str(e)[:200], flush=True)
    print("translated", len(zh), flush=True)

    with OUT.open("w", encoding="utf-8") as f:
        for r in picked:
            if r["id"] not in zh:
                continue
            f.write(json.dumps({
                "id": r["id"],
                "question": zh[r["id"]],
                "question_en": r["question"],
                "answer": r["answer"],
                "anchors": r["anchors"],
                "source_sections": r.get("source_sections"),
                "chunk_name": r.get("chunk_name"),
            }, ensure_ascii=False) + "\n")
    print("written", OUT, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
