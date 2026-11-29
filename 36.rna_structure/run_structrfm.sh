#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY -m pip install --no-cache-dir -q "huggingface_hub==0.34.4" -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | tail -1
mkdir -p /root/autodl-tmp/rna_out/structrfm
$PY - <<'PYS'
import os, io, json, re
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import torch
from transformers import AutoModel, AutoTokenizer
mp = "heqin-zhu/structRFM"
tok = AutoTokenizer.from_pretrained(mp)
model = AutoModel.from_pretrained(mp).cuda().eval()
fasta = io.open("/root/autodl-tmp/rna_select.fasta", encoding="utf-8").read()
results = []
for block in fasta.split(">")[1:]:
    lines = block.strip().splitlines()
    if not lines: continue
    name = lines[0].strip()
    seq = "".join(lines[1:]).replace("T","U")
    seq = re.sub(r"[^ACGU]", "N", seq)
    if len(seq) < 10 or len(seq) > 500: continue
    inputs = tok(seq, return_tensors="pt", max_length=512, truncation=True).to("cuda")
    with torch.no_grad():
        out = model(**inputs)
    lh = out.last_hidden_state[0].float().cpu()
    # pairwise base-pairing matrix: hidden states dot product head
    mat = torch.sigmoid(lh @ lh.T)
    pairs = []
    L = min(len(seq), lh.shape[0])
    m = mat[:L,:L]
    # simple Nussinov-style greedy tracing on prob>0.5 antidiagonal-ish pairs
    prob = [(float(m[i,j]), i, j) for i in range(L) for j in range(i+4, min(i+80, L))]
    prob = [p for p in prob if p[0] > 0.5]
    prob.sort(reverse=True)
    used = set(); pairs_ok = []
    for p, i, j in prob:
        if i in used or j in used: continue
        used.add(i); used.add(j); pairs_ok.append((i, j, round(p, 3)))
    results.append({"name": name, "len": len(seq), "n_pairs": len(pairs_ok),
                    "pairs": pairs_ok[:200], "hidden_shape": list(lh.shape)})
    print(name[:40], "| len", len(seq), "| pairs>0.5:", len(pairs_ok))
io.open("/root/autodl-tmp/rna_out/structrfm/structrfm_results.json", "w").write(json.dumps(results, ensure_ascii=False))
print("saved structrfm_results.json")
PYS
echo "=== BPfold predict (PSTVd) ==="
$PY - <<'PYS'
import os
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1]
try:
    from BPfold.predict import predict
    import inspect
    print("BPfold.predict sig:", inspect.signature(predict))
except Exception as e:
    print("BPfold import err:", e)
PYS
echo STRUCT_DONE
