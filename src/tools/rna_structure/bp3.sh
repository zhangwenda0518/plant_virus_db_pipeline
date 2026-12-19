#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY - <<'PYS'
import os, inspect
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from BPfold import predict as bp
print("init sig:", inspect.signature(bp.BPfold_predict.__init__))
print("methods:", [m for m in dir(bp.BPfold_predict) if not m.startswith("_")])
import BPfold
print("pkg home:", getattr(BPfold, "__doc__", "")[:100])
PYS
$PY -m pip show BPfold | grep -E "Home|Summary"
echo "=== HF 上找 BPfold 权重 ==="
curl -s --max-time 20 "https://hf-mirror.com/api/models?search=BPfold" | head -c 500
echo
curl -s --max-time 20 "https://hf-mirror.com/api/models?author=heqin-zhu" | python3 -c "import sys,json; [print(m['modelId']) for m in json.load(sys.stdin)]" 2>/dev/null
