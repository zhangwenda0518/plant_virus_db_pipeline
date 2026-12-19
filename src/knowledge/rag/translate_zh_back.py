# -*- coding: utf-8 -*-
"""Back-translate the Chinese query set into English for retrieval testing.

This simulates the production "translate query -> search English KB" path
without touching the online service.

Output: eval/eval_zh_backen_v1.jsonl (question = English back-translation)

Usage:
    python src/knowledge/rag/translate_zh_back.py
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
EVAL = ROOT / "src/knowledge/rag" / "eval"
DATA = EVAL / "eval_zh_v1.jsonl"
OUT = EVAL / "eval_zh_backen_v1.jsonl"
CHAT_URL = "https://api.deepseek.com/chat/completions"

PROMPT = """Translate each Chinese plant-virus question into English for literature retrieval.

Rules:
- Keep virus names, country names, host scientific names, numbers and units accurate.
- If a virus name is Chinese-only, give the standard English/ICTV name in parentheses.
- Do not answer the question; do not add facts.
- Return JSON only: {"translations":[{"id":"...","en":"..."}]} for every input id.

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
    text = "\n".join(json.dumps({"id": r["id"], "question": r["question"]},
                                ensure_ascii=False) for r in batch)
    resp = chat({"model": "deepseek-chat", "temperature": 0,
                 "messages": [{"role": "user", "content": PROMPT % text}],
                 "response_format": {"type": "json_object"}}, key)
    data = json.loads(resp["choices"][0]["message"]["content"])
    return {x["id"]: x["en"] for x in data.get("translations", [])
            if x.get("id") and x.get("en")}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    rows = [json.loads(l) for l in DATA.read_text(encoding="utf-8").splitlines() if l.strip()]
    key = api_key()
    batches = [rows[i:i + 10] for i in range(0, len(rows), 10)]
    en = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(translate, b, key): b for b in batches}
        for fut in as_completed(futures):
            try:
                en.update(fut.result())
            except Exception as e:  # noqa: BLE001
                print("batch failed:", str(e)[:200], flush=True)
    print("translated", len(en), "/", len(rows), flush=True)

    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            if r["id"] not in en:
                continue
            f.write(json.dumps({
                "id": r["id"],
                "question": en[r["id"]],
                "question_zh": r["question"],
                "question_original_en": r.get("question_en"),
                "answer": r["answer"],
                "anchors": r["anchors"],
                "source_sections": r.get("source_sections"),
                "chunk_name": r.get("chunk_name"),
            }, ensure_ascii=False) + "\n")
    print("written", OUT, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
