# -*- coding: utf-8 -*-
"""Fold missing unique proteins with the free ESM Atlas API (<=400 aa).

Input : data/site/missing_reps.faa   (2,813 reps with no homolog/own structure)
Output: src/tools/uniprot_structures/structures_esmfold2_batch2/
          <id>.pdb, results.tsv, batch2.log

ESM Atlas: POST raw sequence to https://api.esmatlas.com/foldSequence/v1/pdb/
Limit: 400 aa (returns HTTP 413 above that).
"""
from __future__ import annotations
import argparse, os, re, sys, time, threading, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
FAA = ROOT / "data" / "site" / "missing_reps.faa"
OUT = ROOT / "src/tools/uniprot_structures" / "structures_esmfold2_batch2"
URL = "https://api.esmatlas.com/foldSequence/v1/pdb/"
LOG = OUT / "batch2.log"
TSV = OUT / "results.tsv"

def load_faa():
    seqs = {}; cur = None; buf = []
    for line in open(FAA, encoding="utf-8"):
        if line.startswith(">"):
            if cur: seqs[cur] = "".join(buf)
            cur = line[1:].strip(); buf = []
        else:
            buf.append(line.strip())
    if cur: seqs[cur] = "".join(buf)
    return seqs

def mean_plddt(pdb_text):
    vals = []
    for line in pdb_text.splitlines():
        if line.startswith("ATOM") and line[12:16].strip() == "CA":
            try: vals.append(float(line[60:66]))
            except ValueError: pass
    if not vals: return None
    v = sum(vals) / len(vals)
    return round(v * 100, 2) if v <= 1.5 else round(v, 2)

_lock = threading.Lock()
_last = [0.0]
def throttle(qps=1.5):
    with _lock:
        now = time.time()
        wait = _last[0] + 1.0 / qps - now
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()

def fold(pid, seq, timeout=180):
    for attempt in range(2):
        throttle()
        req = urllib.request.Request(URL, data=seq.encode("ascii"),
              headers={"Content-Type": "application/x-www-form-urlencoded",
                       "User-Agent": "plant-virus-db/missing-esmfold"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "replace")
            if body.startswith("HEADER") and "ATOM" in body:
                p = OUT / f"{pid}.pdb"
                p.write_text(body, encoding="utf-8")
                return "ok", mean_plddt(body), len(seq)
            return "bad_response", None, len(seq)
        except urllib.error.HTTPError as e:
            if e.code == 413: return "too_long", None, len(seq)
            if attempt == 1: return f"http_{e.code}", None, len(seq)
            time.sleep(3)
        except Exception as e:
            if attempt == 1: return f"err_{type(e).__name__}", None, len(seq)
            time.sleep(3)
    return "failed", None, len(seq)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-len", type=int, default=400)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    seqs = load_faa()
    todo = [(pid, s) for pid, s in seqs.items()
            if 0 < len(s) <= args.max_len and not (OUT / f"{pid}.pdb").exists()]
    if args.limit:
        todo = todo[:args.limit]
    print(f"input {len(seqs)}, todo {len(todo)}, max_len {args.max_len}, workers {args.workers}", flush=True)
    done = 0
    with open(LOG, "a", encoding="utf-8") as log, open(TSV, "a", encoding="utf-8") as tsv:
        if TSV.stat().st_size == 0:
            tsv.write("id\tlen\tplddt\tstatus\tseconds\n"); tsv.flush()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(fold, pid, s): (pid, s) for pid, s in todo}
            for fut in as_completed(futs):
                pid, s = futs[fut]
                t0 = time.time()
                status, plddt, n = fut.result()
                done += 1
                tsv.write(f"{pid}\t{n}\t{plddt if plddt is not None else ''}\t{status}\t{time.time()-t0:.1f}\n")
                tsv.flush()
                if done % 25 == 0 or status != "ok":
                    msg = f"[{done}/{len(todo)}] {pid} len={n} {status} plddt={plddt}"
                    print(msg, flush=True); log.write(msg+"\n"); log.flush()
    print(f"FINISHED {done}/{len(todo)}", flush=True)

if __name__ == "__main__":
    main()
