#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
/root/miniconda3/bin/python - <<'PYS'
import os, io, json, re
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import torch
from transformers import AutoTokenizer
import multimolecule
tok = AutoTokenizer.from_pretrained("multimolecule/bpfold")
model = multimolecule.AutoModel.from_pretrained("multimolecule/bpfold").cuda().eval()
fasta = io.open("/root/autodl-tmp/rna_select.fasta", encoding="utf-8").read()
results = []
for block in fasta.split(">")[1:]:
    lines = block.strip().splitlines()
    if not lines: continue
    name = lines[0].strip()
    seq = re.sub(r"[^ACGU]", "N", "".join(lines[1:]).replace("T","U"))
    if len(seq) < 10 or len(seq) > 500: continue
    inputs = tok(seq, return_tensors="pt").to("cuda")
    with torch.no_grad():
        out = model(**inputs)
    cm = out.contact_map[0].float().cpu() if hasattr(out, "contact_map") and out.contact_map is not None else None
    if cm is None:
        print(name[:30], "no contact_map"); continue
    L = len(seq)
    cm = cm[:L,:L]
    prob = [(float(cm[i,j]), i, j) for i in range(L-4) for j in range(i+4, L)]
    prob = [p for p in prob if p[0] > 0.5]
    prob.sort(reverse=True)
    used = set(); pairs = []
    for p, i, j in prob:
        if i in used or j in used: continue
        used.add(i); used.add(j); pairs.append([i, j, round(p,3)])
    results.append({"name": name, "len": L, "n_pairs": len(pairs), "pairs": pairs[:300],
                    "source": "multimolecule/bpfold contact_map > 0.5 conflict-free greedy"})
    print(f"{name[:38]:38} | pairs>0.5: {len(pairs)}")
io.open("/root/autodl-tmp/rna_out/bpfold_results.json", "w").write(json.dumps(results, ensure_ascii=False))
print("saved bpfold_results.json")
PYS
