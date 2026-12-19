#!/usr/bin/env python3
"""Split the reference FASTA/metadata into family/genus panels for /tools/phylo/.

2026-12-18: rebuilt from the current Plant_Virus_Ref.fasta/.Info.tsv with
**one sequence per species** (prefer RefSeq, then complete, then longest) and
the unclassified genus dropped by default, so random sampling no longer picks
multiple strains of the same species or floods the panel with Unclassified.

Outputs:
  refs/catalog.json        family -> genus -> {count, file, species}
  refs/<slug>.fasta        one FASTA per genus (headers: accession species)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from Bio import SeqIO


def slug(text: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", text or "Unclassified").strip("_")
    return value or "Unclassified"


def best_score(row: dict, seq_len: int) -> tuple[int, int, int]:
    seq_type = (row.get("Sequence_Type") or "").lower()
    complete = (row.get("Nuc_Completeness") or "").lower()
    return (
        1 if "refseq" in seq_type else 0,
        1 if "complete" in complete else 0,
        seq_len,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fasta", required=True, type=Path)
    parser.add_argument("--info", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--keep-unclassified", action="store_true",
                        help="keep the Unclassified genus (default: dropped)")
    args = parser.parse_args()

    meta: dict[str, dict] = {}
    with args.info.open(encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            acc = (row.get("Accession") or "").strip()
            if not acc:
                continue
            meta[acc] = {
                "family": (row.get("VMR_Family") or "").strip() or "Unclassified",
                "genus": (row.get("VMR_Genus") or "").strip() or "Unclassified",
                "species": (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip(),
                "segment": (row.get("Segment") or "").strip(),
                "length": (row.get("Length") or "").strip(),
                "title": (row.get("GenBank_Title") or "").strip(),
                "row": row,
            }

    seqs: dict[str, str] = {}
    for record in SeqIO.parse(str(args.fasta), "fasta"):
        acc = record.id.split("|")[0]
        seqs[acc] = str(record.seq)

    # one best sequence per (family, genus, species)
    chosen: dict[tuple[str, str, str], tuple[tuple[int, int, int], str]] = {}
    for acc, info in meta.items():
        seq = seqs.get(acc)
        if seq is None:
            continue
        if info["genus"] == "Unclassified" and not args.keep_unclassified:
            continue
        species = info["species"] or acc
        key = (info["family"], info["genus"], species)
        score = best_score(info["row"], len(seq))
        cur = chosen.get(key)
        if cur is None or score > cur[0]:
            chosen[key] = (score, acc)

    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (family, genus, _species), (_score, acc) in chosen.items():
        groups[(family, genus)].append(acc)
    for key in groups:
        groups[key].sort(key=lambda acc: (meta[acc]["species"], acc))

    args.out.mkdir(parents=True, exist_ok=True)
    # remove stale panels from earlier builds so the directory matches catalog
    for old in args.out.glob("*.fasta"):
        old.unlink()

    catalog: dict[str, dict] = {}
    used_files: set[str] = set()
    for (family, genus), rows in sorted(groups.items()):
        base = slug(f"{family}__{genus}")
        file_name = base + ".fasta"
        n = 2
        while file_name in used_files:
            file_name = f"{base}_{n}.fasta"
            n += 1
        used_files.add(file_name)
        with (args.out / file_name).open("w", encoding="utf-8") as handle:
            for acc in rows:
                species = meta[acc]["species"]
                handle.write(f">{acc} {species}\n")
                seq = seqs[acc]
                for start in range(0, len(seq), 80):
                    handle.write(seq[start:start + 80] + "\n")
        fam = catalog.setdefault(family, {"genera": {}})
        fam["genera"][genus] = {
            "count": len(rows),
            "file": file_name,
            "species": len(rows),
        }

    (args.out / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(len(v) for v in groups.values())
    print(f"families={len(catalog)} genera={sum(len(v['genera']) for v in catalog.values())} sequences={total}")


if __name__ == "__main__":
    main()
