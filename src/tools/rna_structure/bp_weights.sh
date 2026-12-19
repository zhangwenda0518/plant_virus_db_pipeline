#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
/root/miniconda3/bin/python - <<'PYS'
import os
from huggingface_hub import snapshot_download
p = snapshot_download("multimolecule/bpfold")
print("ckpt:", p)
for root, d, files in os.walk(p):
    for f in files:
        print(" ", os.path.join(root, f).replace(p, "."))
PYS
