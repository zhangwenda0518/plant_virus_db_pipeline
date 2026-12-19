# -*- coding: utf-8 -*-
"""Optional HyDE leg: DeepSeek writes a hypothetical answer per question,
then the answer text is dense-retrieved with bge-m3.

Writes eval_bge_hyde_questions.jsonl (question field = hypothetical answer,
anchors preserved) for eval_bge_dense_eval.py --tag hyde.

    OMP_NUM_THREADS=16 python eval_bge_hyde.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from eval_bge_common import load_rows  # noqa: E402

HOME = Path(os.path.expanduser("~"))
ENV = Path(os.environ.get("KB_ENV_FILE", HOME / "plant_virus_db_pipeline" / "6.knowledge_rag" / ".env"))

SYSTEM = ("You are a plant virology reference assistant. Write a concise, factual "
          "hypothetical passage (3-6 sentences) that would answer the user's question. "
          "Use domain terminology, virus/host names and specific facts where possible. "
          "Do not add caveats; write as if excerpted from a reference database.")


def load_env(path: Path) -> dict:
    env = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def call(api_url: str, api_key: str, model: str, question: str, timeout: int = 90) -> str:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": question}],
        "temperature": 0.0,
        "max_tokens": 400,
    }).encode("utf-8")
    url = api_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + api_key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    return (d["choices"][0]["message"]["content"] or "").strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "eval_dataset_v1.jsonl"))
    ap.add_argument("--out", default=str(HERE / "eval_bge_hyde_questions.jsonl"))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    env = load_env(ENV)
    api_url = env.get("AI_API_URL", "")
    api_key = env.get("AI_API_KEY", "")
    model = env.get("AI_MODEL", "deepseek-chat")
    if not api_url or not api_key:
        print("ERROR: AI_API_URL/AI_API_KEY missing in", ENV, flush=True)
        return 1
    print("endpoint:", api_url, "model:", model, flush=True)

    rows = load_rows(args.questions, args.limit)
    out_path = Path(args.out)
    done = {}
    if out_path.exists():
        with out_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    done[rec["id"]] = rec
    todo = [r for r in rows if r["id"] not in done]
    print("questions:", len(rows), "cached:", len(done), "todo:", len(todo), flush=True)

    t0 = time.time()
    n_ok = n_err = 0
    mode = "a" if done else "w"
    with out_path.open(mode, encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(call, api_url, api_key, model, r["question"]): r for r in todo}
        for fut in as_completed(futs):
            r = futs[fut]
            try:
                hypo = fut.result()
                if not hypo:
                    raise ValueError("empty completion")
                rec = {"id": r["id"], "question": hypo,
                       "original_question": r["question"], "anchors": r["anchors"]}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                n_ok += 1
            except Exception as e:
                n_err += 1
                print("ERR", r["id"], repr(e)[:200], flush=True)
            if (n_ok + n_err) % 25 == 0:
                rate = (n_ok + n_err) / max(time.time() - t0, 1e-6)
                print("  %d/%d  %.2f q/s  err=%d" % (n_ok + n_err, len(todo), rate, n_err),
                      flush=True)
    print("DONE ok=%d err=%d in %.1fs -> %s" % (n_ok, n_err, time.time() - t0, out_path),
          flush=True)
    return 0 if n_err == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
