#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
PY=/root/miniconda3/bin/python
mkdir -p /root/autodl-tmp/rna_out/rnafold_batch
$PY - <<'PYS'
import io, os, subprocess, re
src = "/root/autodl-tmp/rna_batch.fasta"
outdir = "/root/autodl-tmp/rna_out/rnafold_batch"
blocks = [b for b in io.open(src, encoding="utf-8").read().split(">")[1:] if b.strip()]
print("blocks:", len(blocks))
# 合并成一个大 FASTA 交给 RNAfold（--noPS 输出 dot-bracket）
pool = os.path.join(outdir, "pool.fa")
with io.open(pool, "w", encoding="utf-8") as f:
    for b in blocks:
        lines = b.strip().splitlines()
        name = lines[0].strip()
        seq = "".join(lines[1:]).replace("U", "T")
        f.write(f">{name}\n{seq}\n")
print("pool written")
r = subprocess.run(["RNAfold", "--noPS", "--noLP", "-i", pool], capture_output=True, text=True)
print("rc:", r.returncode, "| stderr:", r.stderr[:200])
lines = r.stdout.splitlines()
recs = []
i = 0
while i < len(lines):
    if lines[i].startswith(">"):
        name = lines[i][1:].strip()
        seq = lines[i+1].strip() if i+1 < len(lines) else ""
        dbn_line = lines[i+2].strip() if i+2 < len(lines) else ""
        m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)\s*$", dbn_line)
        if m:
            recs.append({"name": name, "seq_len": len(seq), "dbn": m.group(1), "mfe": float(m.group(2))})
        i += 3
    else:
        i += 1
print("parsed:", len(recs))
import json
io.open(os.path.join(outdir, "rnafold_batch.json"), "w").write(json.dumps(recs))
print("saved rnafold_batch.json")
PYS
echo RF_DONE
