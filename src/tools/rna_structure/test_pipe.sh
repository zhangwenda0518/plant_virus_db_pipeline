export PATH=/root/miniconda3/bin:$PATH
/root/miniconda3/bin/python - <<'PYS'
import os, glob
from transformers import pipeline
MP = glob.glob("/root/autodl-tmp/hf_cache/hub/models--multimolecule--bpfold/snapshots/*")[0]
p = pipeline("rna-secondary-structure", model=MP, device=0)
for fa in ("PSTVd_full.fa", "TMV_3end300.fa"):
    lines = open(f"/root/autodl-tmp/rna_out/rnafold/{fa}").read().splitlines()
    seq = lines[1]
    out = p(seq)
    dbn = out[0]["text"] if isinstance(out, list) else out["text"]
    npairs = dbn.count("(")
    print(f"{fa:18} len={len(seq)} | 官方 pipeline pairs={npairs}")
    print("  dbn[:80]:", dbn[:80])
PYS
