#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/fold_pending_esm.py

Fold the missing reference proteins that fit the free ESM Atlas API (<=400 aa).

Input : data/site/pending_protein_models.faa   (queue produced by build_protein_gap.py)
        ../../src/db_builder/orf_annotation/static_data/reference_cds.tsv (protein_id -> genome)
Output: ../structures_esmfold2_batch3/<genome>_prot_<protein_id>_1.pdb + results.tsv

The file name keeps the `<genome>_prot_<acc>_1` convention so
scripts/merge_esmfold_sources.py can resolve the species from the genome prefix.

    python3 scripts/fold_pending_esm.py --workers 4 --max-len 400
    python3 scripts/fold_pending_esm.py --dry
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
QUEUE = D / "pending_protein_models.faa"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
OUT = ROOT / "src/tools/uniprot_structures" / "structures_esmfold2_batch3"
RESULTS = OUT / "results.tsv"
URL = "https://api.esmatlas.com/foldSequence/v1/pdb/"


def load_queue():
    seqs, cur, buf = {}, None, []
    with open(QUEUE, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith(">"):
                if cur:
                    seqs[cur] = "".join(buf)
                m = re.match(r">(\S+)\s+length=(\d+)", line)
                cur = m.group(1) if m else None
                buf = []
            elif cur:
                buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)
    return seqs


def genome_of():
    m = {}
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip()
            orf = (r.get("orf_id") or "").strip()
            if pid and orf:
                m.setdefault(pid, orf.split("|")[0])
    return m


def mean_plddt(pdb: str):
    vals = []
    for ln in pdb.splitlines():
        if ln.startswith("ATOM") and ln[12:16].strip() == "CA":
            try:
                vals.append(float(ln[60:66]))
            except ValueError:
                pass
    return round(sum(vals) / len(vals), 2) if vals else None


def fold(pid: str, seq: str, name: str, retries: int = 5):
    req = urllib.request.Request(
        URL, data=seq.encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "pvdb/1.0"})
    t0 = time.time()
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read().decode("utf-8", "ignore")
            if not body.startswith("HEADER") and "ATOM" not in body:
                raise ValueError("unexpected payload")
            (OUT / f"{name}.pdb").write_text(body, encoding="utf-8")
            return {"id": name, "protein_id": pid, "len": len(seq),
                    "plddt": mean_plddt(body), "status": "ok",
                    "seconds": round(time.time() - t0, 1)}
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code in (413, 400):   # too long / bad input: retrying is pointless
                raise
            time.sleep(4 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001 - network hiccup, back off and retry
            last = type(exc).__name__
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(last or "failed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--max-len", type=int, default=400)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    seqs = load_queue()
    gmap = genome_of()
    todo = []
    for pid, seq in seqs.items():
        if len(seq) > args.max_len or pid not in gmap:
            continue
        name = f"{gmap[pid]}_prot_{pid}_1"
        if (OUT / f"{name}.pdb").exists():
            continue
        todo.append((pid, seq, name))
    print(f"queue {len(seqs)} · foldable <= {args.max_len} aa · todo {len(todo)}", flush=True)
    if args.dry or not todo:
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    new = not RESULTS.exists()
    with open(RESULTS, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "protein_id", "len", "plddt",
                                           "status", "seconds"], delimiter="\t")
        if new:
            w.writeheader()
        ok = fail = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(fold, pid, seq, name): pid for pid, seq, name in todo}
            for fut in as_completed(futs):
                pid = futs[fut]
                try:
                    row = fut.result()
                    ok += 1
                except Exception as exc:  # noqa: BLE001 - record and continue
                    row = {"id": "", "protein_id": pid, "len": "", "plddt": "",
                           "status": f"fail:{type(exc).__name__}", "seconds": ""}
                    fail += 1
                w.writerow(row)
                fh.flush()
                if (ok + fail) % 10 == 0:
                    print(f"  {ok} ok · {fail} fail · {ok + fail}/{len(todo)}", flush=True)
    print(f"done: {ok} ok · {fail} fail", flush=True)
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
