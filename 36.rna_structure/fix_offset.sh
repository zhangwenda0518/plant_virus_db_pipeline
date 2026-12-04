#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
/root/miniconda3/bin/python - <<'PYS'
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
    seq = re.sub(r"[^ACGU]", "N", "".join(lines[1:]).replace("T","U"))
    if len(seq) < 10 or len(seq) > 500: continue
    inputs = tok(seq, return_tensors="pt", max_length=512, truncation=True).to("cuda")
    with torch.no_grad():
        out = model(**inputs)
    h = out.last_hidden_state[0].float()
    # token -> residue offset: find CLS position
    ids = inputs["input_ids"][0].tolist()
    try:
        cls_pos = ids.index(tok.cls_token_id)
    except ValueError:
        cls_pos = 0
    off = 1 if ids[0] == tok.cls_token_id else 0
    L = len(seq)
    h_res = h[off:off+L]
    mat = torch.sigmoid(h_res @ h_res.T)
    prob = [(float(mat[i,j]), i, j) for i in range(L) for j in range(i+4, min(i+int(L*0.8), L))]
    prob = [p for p in prob if p[0] > 0.6]
    prob.sort(reverse=True)
    used = set(); pairs = []
    for p, i, j in prob:
        if i in used or j in used: continue
        used.add(i); used.add(j); pairs.append([i, j, round(p,3)])
    results.append({"name": name, "len": L, "n_pairs": len(pairs), "pairs": pairs[:250], "cls_offset": off})
    print(name[:38], "| pairs>0.6:", len(pairs))
io.open("/root/autodl-tmp/rna_out/structrfm/structrfm_results.json", "w").write(json.dumps(results, ensure_ascii=False))
print("saved (offset-corrected)")
PYS
