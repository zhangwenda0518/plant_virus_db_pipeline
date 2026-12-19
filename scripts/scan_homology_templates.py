#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/scan_homology_templates.py

Can the long missing reference proteins be homology-modelled?

Builds a template sequence pool from the structure files already on disk
(homology models, AF3, ESMFold, SELF, AFDB, PDB), then searches the >400 aa
queue against it with mmseqs and reports how many have a usable template.

    python3 scripts/scan_homology_templates.py --min-pident 30 --min-cover 0.5
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "15.uniprot_plant_virus_structures"
QUEUE = ROOT / "docs" / "data" / "pending_protein_models.faa"
OUT = ROOT / "docs" / "data" / "homology_gap_scan.json"
DIRS = ["structures_homology", "structures_pdb", "structures_alphafold",
        "structures_esmfold2", "structures_selffold"]

THREE = {"ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q",
         "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K",
         "MET": "M", "PHE": "F", "PRO": "P", "SER": "S", "THR": "T", "TRP": "W",
         "TYR": "Y", "VAL": "V"}


def pdb_seq(path: Path) -> str:
    seen = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for ln in f:
            if ln.startswith("ATOM") and ln[12:16].strip() == "CA":
                res = ln[17:20].strip()
                aa = THREE.get(res)
                if not aa:
                    continue
                key = (ln[21], int(ln[22:26]))
                seen[key] = aa
    return "".join(seen[k] for k in sorted(seen))


def load_queries(min_len: int):
    seqs, cur, buf = {}, None, []
    with open(QUEUE, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith(">"):
                if cur:
                    seqs[cur] = "".join(buf)
                cur = line[1:].split()[0]
                buf = []
            elif cur:
                buf.append(line.strip())
    if cur:
        seqs[cur] = "".join(buf)
    return {k: v for k, v in seqs.items() if len(v) > min_len}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-pident", type=float, default=30.0)
    ap.add_argument("--min-cover", type=float, default=0.5)
    ap.add_argument("--min-len", type=int, default=400)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    queries = load_queries(args.min_len)
    tmp = Path(tempfile.mkdtemp(prefix="hscan_"))
    qfa, tfa = tmp / "q.faa", tmp / "t.faa"
    with open(qfa, "w", encoding="utf-8") as f:
        for q, s in queries.items():
            f.write(f">{q}\n{s}\n")

    n_tpl = 0
    with open(tfa, "w", encoding="utf-8") as f:
        for d in DIRS:
            base = MOD / d
            if not base.is_dir():
                continue
            for p in base.iterdir():
                if p.suffix.lower() != ".pdb":
                    continue
                seq = pdb_seq(p)
                if len(seq) < 30:
                    continue
                f.write(f">{p.stem}\n{seq}\n")
                n_tpl += 1

    m8 = tmp / "hits.m8"
    cmd = ["mmseqs", "easy-search", str(qfa), str(tfa), str(m8), str(tmp / "mm"),
           "--format-output", "query,target,pident,alnlen,qlen,tlen,evalue",
           "-s", "7.5", "--max-seqs", "10", "--threads", str(args.threads)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)

    best = {}
    with open(m8, encoding="utf-8", errors="ignore") as f:
        for line in f:
            q, t, pid, aln, qlen, tlen, ev = line.rstrip("\n").split("\t")
            qlen = int(qlen)
            cover = int(aln) / qlen if qlen else 0
            cand = (float(pid), cover, t)
            if q not in best or cand[0] > best[q][0]:
                best[q] = cand

    tiers = {"pident>=30 & cover>=0.5": 0, "pident>=25 & cover>=0.4": 0,
             "any hit": 0}
    for q in queries:
        hit = best.get(q)
        if not hit:
            continue
        pid, cover, _ = hit
        tiers["any hit"] += 1
        if pid >= args.min_pident and cover >= args.min_cover:
            tiers["pident>=30 & cover>=0.5"] += 1
        if pid >= 25 and cover >= 0.4:
            tiers["pident>=25 & cover>=0.4"] += 1

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "queries": len(queries),
        "templates": n_tpl,
        "thresholds": {"min_pident": args.min_pident, "min_cover": args.min_cover},
        "tiers": tiers,
        "examples": sorted(
            [{"query": q, "target": v[2], "pident": round(v[0], 1),
              "cover": round(v[1], 2)} for q, v in best.items()],
            key=lambda x: -x["pident"])[:10],
    }
    tmp_json = OUT.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp_json, OUT)
    print(f"queries {len(queries):,} · templates {n_tpl:,} · {tiers}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
