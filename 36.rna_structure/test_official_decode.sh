#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
/root/miniconda3/bin/python - <<'PYS'
import os, io, re, numpy as np, torch
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoTokenizer
import multimolecule
from BPfold.util.RNA_kit import mat2connects, remove_lone_pairs
import glob as _g
_cands = _g.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")
MP = _cands[0] if _cands else "multimolecule/bpfold"
print("using local ckpt:", MP)
tok = AutoTokenizer.from_pretrained(MP)
model = multimolecule.AutoModel.from_pretrained(MP).cuda().eval()
tests = []
for f in ("PSTVd_full.fa", "TMV_3end300.fa"):
    p = f"/root/autodl-tmp/rna_out/rnafold/{f}"
    if os.path.exists(p):
        lines = open(p).read().splitlines()
        tests.append((f, lines[0][1:], lines[1]))
for name, hdr, seq in tests:
    seq = seq.replace("U","T")
    inputs = tok(seq, return_tensors="pt").to("cuda")
    with torch.no_grad():
        out = model(**inputs)
    cm = out.contact_map[0].float().cpu().numpy()
    L = len(seq)
    cm = cm[:L,:L]
    # 官方解码：对称化 + mat2connects + remove_lone_pairs
    mat = np.maximum(cm, cm.T)
    conn = mat2connects(mat)
    conn = remove_lone_pairs(conn)
    import numpy as _np
    c_arr = _np.array(conn)
    n_official = int(((c_arr >= 0).sum()) // 2) if c_arr.min() >= -1 else int((c_arr > 0).sum() // 2)
    # 旧贪婪
    prob = [(float(cm[i,j]), i, j) for i in range(L-4) for j in range(i+4, L)]
    prob=[p for p in prob if p[0]>0.5]; prob.sort(reverse=True)
    used=set(); ng=0
    for p,i,j in prob:
        if i in used or j in used: continue
        used.add(i); used.add(j); ng+=1
    print(f"{name:22} len={L:4} | 官方 mat2connects: {n_official:3} 对 | 旧贪婪: {ng:3} 对")
PYS
