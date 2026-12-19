#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY -m pip install --no-cache-dir -q multimolecule -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | tail -1
$PY - <<'PYS'
import os, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import multimolecule
print("multimolecule OK, attrs:", [a for a in dir(multimolecule) if "Model" in a or "Auto" in a][:10])
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1].replace("U","T")
from transformers import AutoTokenizer
try:
    tok = AutoTokenizer.from_pretrained("multimolecule/bpfold")
    model = None
    for cls_name in ("AutoModelForTokenClassification", "AutoModel"):
        try:
            model = getattr(__import__("multimolecule", fromlist=[cls_name]), cls_name).from_pretrained("multimolecule/bpfold")
            print("loaded via", cls_name); break
        except Exception as e:
            print(cls_name, "fail:", str(e)[:100])
    if model is None: raise SystemExit("no loader worked")
    model = model.cuda().eval()
    inputs = tok(seq, return_tensors="pt").to("cuda")
    with torch.no_grad():
        out = model(**inputs)
    print("output type:", type(out).__name__, "| keys:", list(out.keys()) if hasattr(out,"keys") else dir(out)[:8])
    lg = out.logits if hasattr(out, "logits") else out[0]
    print("logits shape:", tuple(lg.shape))
    # 猜测: [1, L, L, 4]? 或 token-level
    import json
    json.dump({"shape": list(lg.shape)}, open("/root/autodl-tmp/rna_out/mm_probe.json", "w"))
except Exception as e:
    print("ERR:", str(e)[:300])
PYS
