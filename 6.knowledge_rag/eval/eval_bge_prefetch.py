# -*- coding: utf-8 -*-
"""Prefetch the two BAAI models from hf-mirror into the local HF cache.

    HF_ENDPOINT=https://hf-mirror.com python eval_bge_prefetch.py [--only m3|rr]
"""
from __future__ import annotations

import argparse
import os
import sys
import time

MODELS = {
    "m3": "BAAI/bge-m3",
    "rr": "BAAI/bge-reranker-v2-m3",
}
IGNORE = ["*.h5", "*.msgpack", "*.onnx", "onnx/*", "*.ot", "flax_model*", "tf_model*"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["m3", "rr"], default=None)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    print("HF_ENDPOINT =", os.environ["HF_ENDPOINT"], flush=True)
    from huggingface_hub import snapshot_download

    for tag, repo in MODELS.items():
        if args.only and args.only != tag:
            continue
        t0 = time.time()
        print("== downloading", tag, repo, flush=True)
        path = snapshot_download(
            repo_id=repo,
            repo_type="model",
            ignore_patterns=IGNORE,
            max_workers=8,
            resume_download=True,
        )
        size = sum(os.path.getsize(os.path.join(dp, f))
                   for dp, _, fs in os.walk(path) for f in fs
                   if os.path.exists(os.path.join(dp, f)))
        print("== done", tag, path, round(size / 1e9, 2), "GB",
              round((time.time() - t0) / 60, 1), "min", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
