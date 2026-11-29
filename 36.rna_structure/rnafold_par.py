# -*- coding: utf-8 -*-
"""RNAfold full-length, 4-way parallel, per-sequence resume, long-seq truncation."""
import io, os, re, json, subprocess
from multiprocessing import Pool
NL = chr(10)
SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full"
JSONL = OUT + "/rnafold_full.jsonl"
CAP = 10000

def fold_one(item):
    name, seq = item
    note = ""
    if len(seq) > CAP:
        seq = seq[:5000] + "N" * 20 + seq[-5000:]
        note = "truncated_10kb_ends"
    p = subprocess.run(["RNAfold", "--noPS", "--noLP"], input=">" + name + NL + seq + NL,
                       capture_output=True, text=True)
    ls = p.stdout.splitlines()
    if len(ls) < 3:
        return {"name": name, "len": len(seq), "mfe": None, "dbn": None, "note": "ERROR"}
    dl = ls[2].strip()
    m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)\s*$", dl)
    if not m:
        return {"name": name, "len": len(seq), "mfe": None, "dbn": None, "note": "PARSE_FAIL"}
    return {"name": name, "len": len(seq), "mfe": float(m.group(2)),
            "dbn": m.group(1), "note": note}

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
        name = ls[0].strip()
        if name in done:
            continue
        todo.append((name, "".join(ls[1:]).replace("U", "T")))
    print("done=%d todo=%d" % (len(done), len(todo)), flush=True)
    if not todo:
        print("RNAFOLD_ALL_DONE", flush=True)
        return
    n = 0
    with io.open(JSONL, "a", encoding="utf-8") as jf, Pool(4) as pool:
        for rec in pool.imap_unordered(fold_one, todo, chunksize=1):
            jf.write(json.dumps(rec) + NL)
            n += 1
            if n % 200 == 0:
                jf.flush()
                print("[rnafold] %d/%d" % (n, len(todo)), flush=True)
    print("RNAFOLD_ALL_DONE", flush=True)

if __name__ == "__main__":
    main()
