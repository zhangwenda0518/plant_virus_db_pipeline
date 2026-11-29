#!/usr/bin/env python3
"""按 worklist 拆分成员单序列 fasta。用法: python split_seqs.py <faa> <worklist> <out_dir>"""
import sys, os
faa, worklist, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out, exist_ok=True)
need = set()
for l in open(worklist):
    if l.strip():
        need.add(l.split("\t")[0].strip())
seqs, name = {}, None
for l in open(faa):
    if l.startswith(">"):
        name = l[1:].split()[0]
        if name.startswith("lcl|"):
            name = name[4:]
        seqs[name] = []
    elif name:
        seqs[name].append(l.strip())
n = 0
for m in need:
    if m in seqs:
        with open(os.path.join(out, m + ".fa"), "w") as f:
            f.write(">" + m + "\n" + "\n".join(seqs[m]) + "\n")
        n += 1
    else:
        print("MISSING in faa:", m)
print(f"DONE {n}/{len(need)} member fasta")
