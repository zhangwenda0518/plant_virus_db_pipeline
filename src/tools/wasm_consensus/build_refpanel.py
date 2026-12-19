#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build the plant virus reference panel consumed by the ViralWasm-Consensus fork.

Input : data/site/Plant_Virus_Ref.Info.tsv + data/site/Plant_Virus_Ref.fasta
Output: app/public/refpanel/index.json + app/public/refpanel/s/<id>.json

Each species becomes one lazy-loaded shard so the browser only downloads the
references it actually needs. Within a species, references are grouped by
segment and capped at --max-per-segment.

Usage:
    python build_refpanel.py                     # full panel
    python build_refpanel.py --species "Begomovirus coheni"
    python build_refpanel.py --complete-only     # default, kept explicit
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent.parent
DEFAULT_INFO = PROJECT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
DEFAULT_FASTA = PROJECT / "data" / "site" / "Plant_Virus_Ref.fasta"
DEFAULT_OUT = HERE / "app" / "public" / "refpanel"

UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def slugify(name: str, used: set[str]) -> str:
    base = UNSAFE.sub("_", name).strip("_")[:60] or "species"
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    candidate = f"{base}_{digest}"
    n = 2
    while candidate in used:
        candidate = f"{base}_{digest}_{n}"
        n += 1
    used.add(candidate)
    return candidate


def read_fasta(path: Path) -> dict[str, str]:
    sequences: dict[str, str] = {}
    acc = None
    chunks: list[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if acc is not None:
                    sequences[acc] = "".join(chunks).upper()
                acc = line[1:].split()[0]
                chunks = []
            elif acc is not None:
                chunks.append(line)
        if acc is not None:
            sequences[acc] = "".join(chunks).upper()
    return sequences


def read_info(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def species_name(row: dict[str, str]) -> str:
    return (row.get("Species_Canonical") or "").strip() or \
        (row.get("Species_ICTV") or "").strip() or \
        (row.get("Species_NCBI") or "").strip()


def segment_name(row: dict[str, str]) -> str:
    seg = (row.get("Segment_std") or "").strip()
    if seg:
        seg = re.sub(r"^DNA[\s_]?([AB])$", r"DNA-\1", seg, flags=re.I)
        return seg
    title = (row.get("GenBank_Title") or "")
    match = re.search(r"DNA[\s-]?([AB])\b", title, re.I)
    if match:
        return f"DNA-{match.group(1).upper()}"
    match = re.search(r"\bRNA[\s-]?(\d+)\b", title, re.I)
    if match:
        return f"RNA{match.group(1)}"
    match = re.search(r"\bsegment\s+([A-Za-z0-9]+)\b", title, re.I)
    if match:
        return f"segment {match.group(1).upper()}"
    return "NA"


def rank(row: dict[str, str]) -> tuple:
    """Lower is better: complete before partial, RefSeq before others, longer first."""
    complete = 0 if (row.get("Nuc_Completeness") == "complete") else 1
    refseq = 0 if (row.get("Sequence_Type") == "RefSeq") else 1
    try:
        length = -int(row.get("Length") or 0)
    except ValueError:
        length = 0
    return (complete, refseq, length, row.get("Accession") or "")


def build(args: argparse.Namespace) -> int:
    info_path = Path(args.info).resolve()
    fasta_path = Path(args.fasta).resolve()
    out_dir = Path(args.out).resolve()

    for path in (info_path, fasta_path):
        if not path.exists():
            print(f"ERROR: missing input {path}", file=sys.stderr)
            return 2

    print(f"Reading {info_path.name} ...")
    rows = read_info(info_path)
    print(f"  {len(rows)} reference rows")

    print(f"Reading {fasta_path.name} ...")
    sequences = read_fasta(fasta_path)
    print(f"  {len(sequences)} sequences")

    # species -> segment -> rows
    grouped: dict[str, dict[str, list[dict[str, str]]]] = defaultdict(lambda: defaultdict(list))
    meta: dict[str, dict[str, str]] = {}
    missing_fasta = 0
    skipped_no_species = 0

    for row in rows:
        acc = (row.get("Accession") or "").strip()
        name = species_name(row)
        if not name:
            skipped_no_species += 1
            continue
        if args.species and args.species.lower() not in name.lower():
            continue
        if acc not in sequences:
            missing_fasta += 1
            continue
        if args.complete_only and row.get("Nuc_Completeness") != "complete":
            # Keep partial references only when the species has no complete genome at all;
            # that decision is made after grouping, so record them separately.
            pass
        grouped[name][segment_name(row)].append(row)
        if name not in meta:
            meta[name] = {
                "family": (row.get("VMR_Family") or "").strip(),
                "genus": (row.get("VMR_Genus") or "").strip(),
                "ictv": (row.get("Species_ICTV") or "").strip(),
            }

    if missing_fasta:
        print(f"WARNING: {missing_fasta} rows missing from FASTA", file=sys.stderr)

    out_s_dir = out_dir / "s"
    out_s_dir.mkdir(parents=True, exist_ok=True)

    used_ids: set[str] = set()
    index_entries: list[dict] = []
    total_refs = 0
    total_bases = 0

    for name in sorted(grouped, key=str.lower):
        by_segment = grouped[name]
        if list(by_segment.keys()) == ["NA"]:
            # Non-segmented species: call the single component "genome" instead of "NA".
            by_segment = {"genome": by_segment["NA"]}
        complete_any = any(
            row.get("Nuc_Completeness") == "complete"
            for segment_rows in by_segment.values()
            for row in segment_rows
        )
        refs: list[dict] = []
        segments: list[str] = []
        for segment in sorted(by_segment, key=lambda s: (s == "NA", s)):
            candidates = sorted(by_segment[segment], key=rank)
            if args.complete_only and complete_any:
                candidates = [row for row in candidates if row.get("Nuc_Completeness") == "complete"] or candidates[:1]
            selected = candidates[: args.max_per_segment]
            if not selected:
                continue
            segments.append(segment)
            for row in selected:
                acc = row["Accession"].strip()
                refs.append({
                    "acc": acc,
                    "seg": segment,
                    "len": len(sequences[acc]),
                    "topology": (row.get("Topology") or "").strip(),
                    "completeness": (row.get("Nuc_Completeness") or "").strip(),
                    "sequence_type": (row.get("Sequence_Type") or "").strip(),
                    "seq": sequences[acc],
                })

        if not refs:
            continue

        species_id = slugify(name, used_ids)
        doc = {
            "id": species_id,
            "name": name,
            "family": meta.get(name, {}).get("family", ""),
            "genus": meta.get(name, {}).get("genus", ""),
            "ictv": meta.get(name, {}).get("ictv", ""),
            "refs": refs,
        }
        shard_path = out_s_dir / f"{species_id}.json"
        with shard_path.open("w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))

        index_entries.append({
            "id": species_id,
            "name": name,
            "family": doc["family"],
            "genus": doc["genus"],
            "n": len(refs),
            "segments": segments,
        })
        total_refs += len(refs)
        total_bases += sum(ref["len"] for ref in refs)

    if not index_entries:
        print("ERROR: no species selected/built", file=sys.stderr)
        return 1

    index = {
        "schema": 1,
        "generated": dt.date.today().isoformat(),
        "source": {
            "info": str(info_path),
            "fasta": str(fasta_path),
        },
        "params": {
            "max_per_segment": args.max_per_segment,
            "complete_only": args.complete_only,
        },
        "n_species": len(index_entries),
        "n_refs": total_refs,
        "species": index_entries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.json"
    with index_path.open("w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, separators=(",", ":"))

    shard_bytes = sum((out_s_dir / f"{entry['id']}.json").stat().st_size for entry in index_entries)
    print(f"\nBuilt {len(index_entries)} species / {total_refs} references")
    print(f"  index.json : {index_path.stat().st_size / 1024:.1f} KB")
    print(f"  shards     : {shard_bytes / 1048576:.1f} MB ({len(index_entries)} files)")
    print(f"  total seq  : {total_bases / 1048576:.1f} Mb")
    print(f"  output     : {out_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--info", default=str(DEFAULT_INFO), help="Plant_Virus_Ref.Info.tsv")
    parser.add_argument("--fasta", default=str(DEFAULT_FASTA), help="Plant_Virus_Ref.fasta")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output refpanel directory")
    parser.add_argument("--max-per-segment", type=int, default=6, help="max references per species x segment")
    parser.add_argument("--complete-only", action="store_true", default=True, help="prefer complete genomes (default)")
    parser.add_argument("--include-partial", dest="complete_only", action="store_false", help="also keep partial records")
    parser.add_argument("--species", default="", help="only build species whose name contains this substring")
    return build(parser.parse_args())


if __name__ == "__main__":
    sys.exit(main())
