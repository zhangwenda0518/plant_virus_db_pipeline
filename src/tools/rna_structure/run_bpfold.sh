#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY -m pip install --no-cache-dir -q einops -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | tail -1
$PY - <<'PYS'
import os, io, json
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import torch
from BPfold import predict as bp
import inspect
fn = getattr(bp, "predict_ss", None) or getattr(bp, "predict", None)
print("BPfold fn:", inspect.signature(fn) if fn else list(dir(bp))[:20])
fasta = io.open("/root/autodl-tmp/rna_select.fasta", encoding="utf-8").read()
out = {}
for block in fasta.split(">")[1:]:
    lines = block.strip().splitlines()
    if not lines: continue
    name = lines[0].strip(); seq = "".join(lines[1:]).replace("T","U")
    try:
        if fn:
            r = fn(seq) if "seq" in str(inspect.signature(fn)) else fn([seq])
            out[name] = str(r)[:2000]
            print(name[:40], "OK", str(r)[:80])
    except Exception as e:
        print(name[:40], "ERR", str(e)[:120])
        break
io.open("/root/autodl-tmp/rna_out/bpfold_probe.json", "w").write(json.dumps(out, ensure_ascii=False))
PYS
echo BP_DONE
