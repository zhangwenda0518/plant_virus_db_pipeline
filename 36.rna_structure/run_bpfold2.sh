#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY - <<'PYS'
import os, io, json, inspect
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from BPfold import predict as bp
fn = bp.BPfold_predict
print("sig:", inspect.signature(fn))
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1]
import torch
with torch.no_grad():
    r = fn(seq)
print("return type:", type(r))
if isinstance(r, (list, tuple)):
    print("len:", len(r), "| item0:", str(r[0])[:200])
elif isinstance(r, dict):
    print("keys:", list(r.keys())[:10])
else:
    print("value:", str(r)[:400])
PYS
