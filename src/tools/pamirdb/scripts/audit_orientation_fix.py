# -*- coding: utf-8 -*-
"""Audit the PAmiRDB orientation fix: old vs new prediction sets.

Checks
------
1. How many old edges survive at the same site, move, or disappear.
2. How many new edges appear.
3. Whether new alignments are antiparallel: the ungapped target line must be a
   substring of ``reverse(positive-strand window)``, not of the same-sense
   window.
4. Coordinate sanity and consensus/status/family distributions.

Usage:
    python -I src/tools/pamirdb/scripts/audit_orientation_fix.py \
        --old src/tools/pamirdb/backup_old/predictions_v7_annotated.json \
        --new src/tools/pamirdb/data/predictions_v7_annotated.json \
        --fasta src/tools/pamirdb/data/virus_genomes/viruses_full.fasta \
        --out src/tools/pamirdb/data/orientation_fix_audit.json
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter


def load_fasta(path: str) -> dict[str, str]:
    seqs: dict[str, str] = {}
    cid = None
    buf: list[str] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                if cid:
                    seqs[cid] = "".join(buf)
                cid = line[1:].split("|")[0].split()[0]
                buf = []
            else:
                buf.append(line)
    if cid:
        seqs[cid] = "".join(buf)
    return seqs


def rows_of(doc) -> list[dict]:
    if isinstance(doc, dict):
        return list(doc.get("results") or [])
    return list(doc or [])


def key_of(r: dict) -> tuple[str, str]:
    return (str(r.get("mirna_id") or ""), str(r.get("target_virus_id") or ""))


def orientation(r: dict, seqs: dict[str, str]) -> str:
    acc = str(r.get("target_virus_id") or "")
    seq = seqs.get(acc)
    if not seq:
        return "missing_sequence"
    try:
        start = int(r.get("target_start"))
        end = int(r.get("target_end"))
    except (TypeError, ValueError):
        return "bad_coordinates"
    win = seq[max(0, start) : max(0, end)].upper()
    if not win:
        return "empty_window"
    aln = r.get("alignment") or r.get("miranda_alignment") or ""
    lines = aln.split("\n")
    if len(lines) < 3:
        return "no_alignment"
    tline = lines[2].replace("target 3' ", "").replace(" 5'", "").strip()
    ung = re.sub(r"[^ACGU]", "", tline).replace("U", "T")
    if not ung:
        return "no_alignment"
    rev = win[::-1]
    if ung in rev:
        return "antiparallel"
    if ung in win:
        return "same_sense"
    return "no_match"


def summarize(rows: list[dict], seqs: dict[str, str]) -> dict:
    orient = Counter(orientation(r, seqs) for r in rows)
    sites = []
    for r in rows:
        try:
            sites.append((int(r["target_start"]), int(r["target_end"])))
        except (KeyError, TypeError, ValueError):
            pass
    return {
        "rows": len(rows),
        "pairs": len({key_of(r) for r in rows}),
        "orientation": dict(orient),
        "consensus": dict(Counter(r.get("consensus_level") for r in rows)),
        "status": dict(Counter(r.get("targeting_status") for r in rows)),
        "families_top10": Counter(
            (r.get("target_virus_family") or "unknown").lower() for r in rows
        ).most_common(10),
        "target_span_min": min((s for s, _ in sites), default=None),
        "target_span_max": max((e for _, e in sites), default=None),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--site-tolerance", type=int, default=3)
    args = ap.parse_args()

    seqs = load_fasta(args.fasta)
    with open(args.old, encoding="utf-8") as fh:
        old_rows = rows_of(json.load(fh))
    with open(args.new, encoding="utf-8") as fh:
        new_rows = rows_of(json.load(fh))

    old_by_key = {key_of(r): r for r in old_rows}
    new_by_key = {key_of(r): r for r in new_rows}

    retained_same = retained_moved = 0
    moved_examples = []
    for key in old_by_key.keys() & new_by_key.keys():
        o, n = old_by_key[key], new_by_key[key]
        try:
            same = (
                abs(int(o["target_start"]) - int(n["target_start"])) <= args.site_tolerance
                and abs(int(o["target_end"]) - int(n["target_end"])) <= args.site_tolerance
            )
        except (KeyError, TypeError, ValueError):
            same = False
        if same:
            retained_same += 1
        else:
            retained_moved += 1
            if len(moved_examples) < 10:
                moved_examples.append({
                    "mirna_id": key[0], "virus": key[1],
                    "old": [o.get("target_start"), o.get("target_end")],
                    "new": [n.get("target_start"), n.get("target_end")],
                })

    report = {
        "old": summarize(old_rows, seqs),
        "new": summarize(new_rows, seqs),
        "pairs": {
            "old": len(old_by_key),
            "new": len(new_by_key),
            "retained_same_site": retained_same,
            "retained_moved": retained_moved,
            "lost": len(old_by_key.keys() - new_by_key.keys()),
            "new_only": len(new_by_key.keys() - old_by_key.keys()),
            "moved_examples": moved_examples,
        },
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
        fh.write("\n")

    print(json.dumps(report["pairs"], ensure_ascii=False, indent=1))
    print("new orientation:", report["new"]["orientation"])
    print("old orientation:", report["old"]["orientation"])
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
