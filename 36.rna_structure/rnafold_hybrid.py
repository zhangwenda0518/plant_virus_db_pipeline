# -*- coding: utf-8 -*-
"""RNAfold hybrid: full-length for small genomes (<=1500nt), terminal 500nt windows for large.

Small genomes get full-length MFE + dot-bracket; large genomes get 5-prime and 3-prime
500nt window folds (genome-scale long-range pairing is not reliable beyond ~1.5kb).
Resumable via JSONL.
"""
import io, os, re, json, subprocess
from multiprocessing import Pool
NL = chr(10)
SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full"
JSONL = OUT + "/rnafold_hybrid.jsonl"
SMALL = 1500
WIN = 500

def fold(name, seq):
    p = subprocess.run(["RNAfold", "--noPS", "--noLP"],
                       input=">" + name + NL + seq + NL, capture_output=True, text=True)
    ls = p.stdout.splitlines()
    if len(ls) < 3:
        return None
    m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)\s*$", ls[2].strip())
    if not m:
        return None
    return m.group(1), float(m.group(2))

def job(item):
    name, seq = item
    L = len(seq)
    recs = []
    if L <= SMALL:
        r = fold(name, seq.replace("U", "T"))
        if r:
            recs.append({"name": name, "len": L, "mode": "full_length",
                         "region": "full", "mfe": r[1], "n_pairs": r[0].count("("),
                         "dbn": r[0]})
    else:
        for region, sub in (("5prime", seq[:WIN]), ("3prime", seq[-WIN:])):
            r = fold(name + "#" + region, sub.replace("U", "T"))
            if r:
                recs.append({"name": name, "len": L, "mode": "terminal_window",
                             "region": region, "mfe": r[1], "n_pairs": r[0].count("("),
                             "dbn": r[0]})
    return recs

def main():
    os.makedirs(OUT, exist_ok=True)
    done = set()
    if os.path.exists(JSONL):
        for line in io.open(JSONL, encoding="utf-8"):
            try:
                done.add(json.loads(line)["name"])
            except Exception:
                pass
    blocks = [b for b in io.open(SRC, encoding="utf-8").read().split(">")[1:] if b.strip()]
    todo = []
    for b in blocks:
        ls = b.strip().splitlines()
        if not ls:
            continue
        n = ls[0].strip()
        if n in done:
            continue
        todo.append((n, "".join(ls[1:])))
    print("done=%d todo=%d" % (len(done), len(todo)), flush=True)
    if not todo:
        print("RNAFOLD_HYBRID_DONE", flush=True)
        return
    n = 0
    with io.open(JSONL, "a", encoding="utf-8") as jf, Pool(6) as pool:
        for recs in pool.imap_unordered(job, todo, chunksize=4):
            for r in recs:
                jf.write(json.dumps(r) + NL)
            n += 1
            if n % 250 == 0:
                jf.flush()
                print("[hybrid] %d/%d" % (n, len(todo)), flush=True)
    print("RNAFOLD_HYBRID_DONE", flush=True)

if __name__ == "__main__":
    main()
