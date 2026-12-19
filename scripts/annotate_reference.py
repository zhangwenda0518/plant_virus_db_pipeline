#!/usr/bin/env python3
"""Annotate the reference layer without deleting records.

The published reference set is intentionally kept at 8,787 rows so downstream
joins (primers, structures, genome maps) still resolve.  This script adds
audit columns and companion tables:

* ``Sequence_MD5`` / ``Duplicate_Group`` / ``Duplicate_Of``
* ``Host_Scope`` / ``Plant_Scope`` (the five animal-host records are flagged)
* ``Accession_Versioned`` (312 FASTA headers lack the metadata version suffix)

Outputs
-------
- ``docs/data/Plant_Virus_Ref.Info.tsv`` (in place, atomic)
- ``docs/data/Plant_Virus_Ref.accession_map.tsv``
- ``docs/data/Plant_Virus_Ref.duplicates.tsv``
- ``docs/data/Plant_Virus_Ref.nonplant.tsv``
- ``docs/data/Plant_Virus_Ref.audit.json``

Run from the repository root:

    python scripts/annotate_reference.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs/data"
INFO = DATA / "Plant_Virus_Ref.Info.tsv"
FASTA = DATA / "Plant_Virus_Ref.fasta"

NONPLANT_HOST = re.compile(
    r"\b(?:bat|homo sapiens|bos taurus|sus scrofa|mus musculus|rattus|gallus|"
    r"aves|mammalia|human|cattle|pig|mouse|fish|danio|insecta|drosophila)\b",
    re.I,
)


def read_fasta(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return (header -> sequence, header -> md5)."""
    seqs: dict[str, str] = {}
    current: str | None = None
    chunks: list[bytes] = []
    with path.open("rb") as handle:
        for line in handle:
            if line.startswith(b">"):
                if current is not None:
                    seqs[current] = b"".join(chunks).decode("ascii", "replace")
                current = line[1:].split()[0].decode("ascii", "replace")
                chunks = []
            else:
                chunks.append(line.strip())
        if current is not None:
            seqs[current] = b"".join(chunks).decode("ascii", "replace")
    return seqs, {
        name: hashlib.md5(seq.upper().encode("ascii", "replace")).hexdigest()
        for name, seq in seqs.items()
    }


def choose_representative(members: list[str]) -> str:
    def rank(acc: str) -> tuple[int, int, str]:
        return (0 if acc.startswith("NC_") else 1, 0 if "." in acc else 1, acc)

    return sorted(members, key=rank)[0]


def main() -> int:
    with INFO.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    audit_cols = [
        "Sequence_MD5", "Duplicate_Group", "Duplicate_Of",
        "Host_Scope", "Plant_Scope", "Accession_Versioned",
    ]
    fieldnames = [name for name in fieldnames if name not in audit_cols]
    _, md5_by_header = read_fasta(FASTA)
    fa_by_base: dict[str, str] = {}
    for header in md5_by_header:
        fa_by_base.setdefault(header.split(".")[0], header)

    # Duplicate groups are keyed by sequence md5; the representative prefers
    # a versioned RefSeq accession.
    groups: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        acc = (row.get("Accession") or "").strip()
        digest = (
            md5_by_header.get(acc)
            or md5_by_header.get(acc.split(".")[0])
            or md5_by_header.get(fa_by_base.get(acc, ""))
        )
        row["Sequence_MD5"] = digest or ""
        if digest:
            groups[digest].append(acc)

    group_of: dict[str, str] = {}
    duplicate_of: dict[str, str] = {}
    duplicates: list[dict[str, object]] = []
    for index, (digest, members) in enumerate(sorted(groups.items()), 1):
        if len(members) < 2:
            continue
        group_id = f"DUP{index:04d}"
        representative = choose_representative(members)
        for acc in members:
            group_of[acc] = group_id
            duplicate_of[acc] = "" if acc == representative else representative
        duplicates.append(
            {
                "group": group_id,
                "representative": representative,
                "members": ",".join(sorted(members)),
                "n": len(members),
                "sequence_md5": digest,
            }
        )

    nonplant: list[dict[str, str]] = []
    for row in rows:
        acc = (row.get("Accession") or "").strip()
        host = (row.get("Host") or "").strip()
        if host and NONPLANT_HOST.search(host):
            scope = "nonplant"
            nonplant.append(
                {
                    "Accession": acc,
                    "Host": host,
                    "Species_NCBI": row.get("Species_NCBI", ""),
                    "GenBank_Title": row.get("GenBank_Title", ""),
                    "Category": row.get("Category", ""),
                }
            )
        elif host:
            scope = "plant"
        else:
            scope = "unknown"
        row["Host_Scope"] = scope
        row["Plant_Scope"] = "0" if scope == "nonplant" else "1"
        row["Duplicate_Group"] = group_of.get(acc, "")
        row["Duplicate_Of"] = duplicate_of.get(acc, "")
        row["Accession_Versioned"] = "1" if "." in acc else "0"

    out_fields = fieldnames + [
        "Sequence_MD5",
        "Duplicate_Group",
        "Duplicate_Of",
        "Host_Scope",
        "Plant_Scope",
        "Accession_Versioned",
    ]
    tmp = INFO.with_suffix(INFO.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=out_fields, delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, INFO)

    # FASTA header -> metadata accession map (resolves the 312 versionless headers).
    by_exact = {(r.get("Accession") or "").strip(): r for r in rows}
    by_base = defaultdict(list)
    for row in rows:
        acc = (row.get("Accession") or "").strip()
        by_base[acc.split(".")[0]].append(acc)
    mapping = []
    for header in md5_by_header:
        if header in by_exact:
            mapping.append((header, header, "exact"))
        elif by_base.get(header):
            mapping.append((header, sorted(by_base[header])[0], "version_suffix"))
        elif by_base.get(header.split(".")[0]):
            mapping.append(
                (header, sorted(by_base[header.split(".")[0]])[0], "metadata_versionless")
            )
        else:
            mapping.append((header, "", "unmatched"))
    with (DATA / "Plant_Virus_Ref.accession_map.tsv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["fasta_header", "metadata_accession", "match_type"])
        writer.writerows(mapping)

    with (DATA / "Plant_Virus_Ref.duplicates.tsv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["group", "representative", "members", "n", "sequence_md5"],
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(duplicates)

    with (DATA / "Plant_Virus_Ref.nonplant.tsv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["Accession", "Host", "Species_NCBI", "GenBank_Title", "Category"],
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(nonplant)

    unmatched = sum(1 for _, meta, kind in mapping if kind == "unmatched")
    summary = {
        "records": len(rows),
        "unique_sequences": len(groups),
        "duplicate_groups": len(duplicates),
        "duplicate_records": sum(int(d["n"]) for d in duplicates),
        "nonplant_records": len(nonplant),
        "metadata_versionless_accessions": sum(1 for r in rows if r["Accession_Versioned"] == "0"),
        "fasta_versionless_headers": sum(1 for h in md5_by_header if "." not in h),
        "accession_map_unmatched": unmatched,
        "generated": "2026-12-06",
    }
    (DATA / "Plant_Virus_Ref.audit.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
