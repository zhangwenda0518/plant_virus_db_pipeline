#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_protein_gap.py

Which reference proteins still have no structure model, and why.

The accounting file already reconciles the totals (22,110 reference CDS, 19,970
with a model). This script lists the remaining 2,130 and sorts them by what it
would take to fold them:

    <=400 aa        fits the free ESM Atlas API (single call per protein)
    401-700 / 701-1000 / 1001-2000 / 2001-3000   need GPU folding
    >3000 aa        polyproteins; whole-chain folding is not meaningful — split
                    into domains first

Outputs:
    data/site/protein_gap.json   counts + reason per bucket
    data/site/pending_protein_models.faa    the full queue (2,130 sequences)
"""
from __future__ import annotations

import collections
import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
STRUCT = (ROOT / "src/tools/uniprot_structures" / "webapp" / "data" /
          "structures_index_merged.json")
PROT_FA = D / "Plant_Virus_proteins.faa"
OUT_JSON = D / "protein_gap.json"
OUT_FA = D / "pending_protein_models.faa"

BUCKETS = [("<=400", 0, 400, "fits free ESM Atlas API"),
           ("401-700", 401, 700, "needs GPU folding"),
           ("701-1000", 701, 1000, "needs GPU folding"),
           ("1001-2000", 1001, 2000, "needs GPU folding"),
           ("2001-3000", 2001, 3000, "needs GPU folding"),
           (">3000", 3001, 10 ** 9, "polyprotein: split into domains first")]


def main() -> int:
    ref = set()
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip()
            if pid:
                ref.add(pid)

    covered = set()
    doc = json.loads(STRUCT.read_text(encoding="utf-8"))
    for sp in doc.get("species", []):
        for p in sp.get("proteins") or []:
            acc = re.sub(r"_\d+$", "", (p.get("acc") or "").strip())
            if acc in ref:
                covered.add(acc)

    missing = sorted(ref - covered)

    # sequences + lengths from the full-layer protein FASTA
    seqs = {}
    cur = None
    buf = []
    with open(PROT_FA, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith(">"):
                if cur:
                    seqs[cur] = "".join(buf)
                m = re.search(r"protein_id=([^\]]+)", line)
                cur = m.group(1) if m else None
                buf = []
            elif cur:
                buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)

    counts = collections.Counter()
    queue = []
    for pid in missing:
        seq = seqs.get(pid)
        if not seq:
            counts["no sequence"] += 1
            continue
        L = len(seq)
        for name, lo, hi, _ in BUCKETS:
            if lo <= L <= hi:
                counts[name] += 1
                break
        queue.append((pid, L, seq))

    with open(OUT_FA, "w", encoding="utf-8") as f:
        for pid, L, seq in queue:
            f.write(f">{pid} length={L}\n")
            for i in range(0, L, 60):
                f.write(seq[i:i + 60] + "\n")

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reference_distinct": len(ref),
        "with_model": len(covered),
        "missing": len(missing),
        "buckets": {name: counts.get(name, 0) for name, _, _, _ in BUCKETS},
        "no_sequence": counts.get("no sequence", 0),
        "reasons": {name: note for name, _, _, note in BUCKETS},
        "queue_fasta": "data/site/pending_protein_models.faa",
        "queue_sequences": len(queue),
    }
    tmp = OUT_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_JSON)
    print(f"wrote {OUT_JSON} · missing {len(missing):,} · " +
          " · ".join(f"{k} {v}" for k, v in payload["buckets"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
