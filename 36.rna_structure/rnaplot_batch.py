# -*- coding: utf-8 -*-
"""Batch RNAplot (ViennaRNA) SVG rendering for all full-length 2D records."""
import io, json, os, re, subprocess, time
from concurrent.futures import ThreadPoolExecutor

OUT = "/root/autodl-tmp/rnaplot_svg"
SRC = "/root/autodl-tmp/zfold_pstvd/../../rna_out/full/rnafold_hybrid.jsonl"
SRC = "/root/autodl-tmp/rna_out/full/rnafold_hybrid.jsonl"
DONE = OUT + "/done.txt"

def safe(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:150]

def render(rec):
    name = rec["name"]; seq = rec["seq"].replace("U", "T"); dbn = rec["dbn"]
    fn = safe(name) + ".svg"
    outp = os.path.join(OUT, fn)
    if os.path.exists(outp) and os.path.getsize(outp) > 500:
        return (name, fn, "skip", 0)
    t0 = time.time()
    inp = ">" + name + "\n" + seq + "\n" + dbn + "\n"
    try:
        r = subprocess.run(["RNAplot", "--output-format=svg"], input=inp,
                           capture_output=True, text=True, timeout=120, cwd=OUT)
        ok = os.path.exists(outp) and os.path.getsize(outp) > 500
    except Exception:
        ok = False
    return (name, fn, "ok" if ok else "fail", time.time() - t0)

def main():
    os.makedirs(OUT, exist_ok=True)
    recs = []
    for line in io.open(SRC, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("mode") != "full_length":
            continue
        recs.append({"name": r["name"], "dbn": r["dbn"], "len": r["len"], "mfe": r["mfe"],
                     "seq": r.get("seq", "")})
    # rnafold_hybrid.jsonl 不含 seq；从 rna_full.fasta 补
    need = {r["name"] for r in recs if not r["seq"]}
    seqs = {}
    if need:
        name = None; buf = []
        for line in io.open("/root/autodl-tmp/rna_full.fasta", encoding="utf-8"):
            line = line.strip()
            if line.startswith(">"):
                if name and name in need: seqs[name] = "".join(buf)
                name = line[1:].strip(); buf = []
            elif line: buf.append(line)
        if name and name in need: seqs[name] = "".join(buf)
    for r in recs:
        if not r["seq"]: r["seq"] = seqs.get(r["name"], "")
    recs = [r for r in recs if r["seq"]]
    print("targets:", len(recs), flush=True)
    ok = fail = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(render, r) for r in recs]
        for i, f in enumerate(futs, 1):
            try:
                name, fn, st, dt = f.result()
                if st in ("ok", "skip"): ok += 1
                else: fail += 1
                if i % 200 == 0:
                    el = time.time() - t0
                    print("progress", i, "ok", ok, "fail", fail, "%.1f/s" % (i / max(el, 1e-6)), flush=True)
            except Exception as e:
                fail += 1
    print("DONE ok", ok, "fail", fail, flush=True)

if __name__ == "__main__":
    main()
