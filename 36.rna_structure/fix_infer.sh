#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
$PY -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple datasets 2>&1 | tail -1
echo "=== BPfold pkg ==="
$PY -c "import BPfold, os; print('BPfold dir:', os.path.dirname(BPfold.__file__))" 2>&1 | tail -1
$PY -m pip show -f BPfold 2>/dev/null | grep -E "Location|Files" -A 8 | head -12
echo "=== RNAfold baseline on 10 seqs ==="
mkdir -p /root/autodl-tmp/rna_out/rnafold
while IFS= read -r -d '' block; do :; done < /dev/null
python_split() { :; }
$PY - <<'PYS'
import re, io, os
fasta = io.open("/root/autodl-tmp/rna_select.fasta", encoding="utf-8").read()
os.makedirs("/root/autodl-tmp/rna_out/rnafold", exist_ok=True)
for block in fasta.split(">")[1:]:
    lines = block.strip().splitlines()
    if not lines: continue
    name = lines[0].split("|")[0].strip().replace(" ", "_") or "seq"
    seq = "".join(lines[1:])
    io.open(f"/root/autodl-tmp/rna_out/rnafold/{name}.fa", "w").write(f">{name}\n{seq}\n")
print("split:", len(os.listdir("/root/autodl-tmp/rna_out/rnafold")))
PYS
cd /root/autodl-tmp/rna_out/rnafold
for f in *.fa; do RNAfold --noPS < "$f" > "${f%.fa}.fold.txt" 2>/dev/null; done
ls *.fold.txt | wc -l
head -3 $(ls *.fold.txt | head -1)
echo "=== structRFM load test (PSTVd) ==="
$PY - <<'PYS'
import os
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from transformers import AutoModel, AutoTokenizer
mp = "heqin-zhu/structRFM"
tok = AutoTokenizer.from_pretrained(mp)
model = AutoModel.from_pretrained(mp).cuda().eval()
seq = open("/root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa").read().split("\n")[1]
inputs = tok(seq, return_tensors="pt").to("cuda")
import torch
with torch.no_grad():
    out = model(**inputs)
print("PSTVd len:", len(seq), "| last_hidden:", tuple(out.last_hidden_state.shape), "| keys:", list(out.keys()))
PYS
echo INFER_TEST_DONE
