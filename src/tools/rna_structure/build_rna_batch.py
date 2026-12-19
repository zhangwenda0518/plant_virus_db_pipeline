#!/usr/bin/env python3
"""Build the segmented-RNA terminal batch set (5' 200 nt + 3' 200 nt).

Inputs
------
data/site/Plant_Virus_Ref.Info.tsv   (metadata, 8,787 records)
data/site/Plant_Virus_Ref.fasta      (reference sequences)

Selection
---------
Category startswith "Segmented"
Molecule_type contains "RNA" (DNA segmented viruses excluded)
Length >= 400 (so the two 200 nt windows do not overlap)

Outputs
-------
src/tools/rna_structure/data/rna_batch.fasta
src/tools/rna_structure/data/rna_batch_manifest.tsv
"""
from __future__ import annotations

import csv
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"
FASTA = ROOT / "data" / "site" / "Plant_Virus_Ref.fasta"
OUT_DIR = Path(__file__).resolve().parent / "data"
OUT_FASTA = OUT_DIR / "rna_batch.fasta"
OUT_MANIFEST = OUT_DIR / "rna_batch_manifest.tsv"

WINDOW = 200
MAX_RECORDS = 10_000  # 10,000 records -> 20,000 sequences


def norm_accession(acc: str) -> str:
    """Version-insensitive accession key."""
    return re.sub(r"\.\d+$", "", acc.strip())


def load_fasta(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return (exact first-word index, versionless index)."""
    exact: dict[str, str] = {}
    verless_candidates: dict[str, list[tuple[str, str]]] = defaultdict(list)
    acc = None
    chunks: list[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if acc is not None:
                    seq = "".join(chunks)
                    exact[acc] = seq
                    verless_candidates[norm_accession(acc)].append((acc, seq))
                acc = line[1:].strip().split(None, 1)[0]
                chunks = []
            else:
                chunks.append(line.strip())
        if acc is not None:
            seq = "".join(chunks)
            exact[acc] = seq
            verless_candidates[norm_accession(acc)].append((acc, seq))

    verless: dict[str, str] = {}
    for key, entries in verless_candidates.items():
        if len(entries) == 1:
            verless[key] = entries[0][1]
        else:
            # Ambiguous after dropping versions: keep exact matching only.
            print(f"[warn] ambiguous versionless accession {key}: "
                  f"{[e[0] for e in entries]}", file=sys.stderr)
    return exact, verless


def clean_rna(seq: str) -> str:
    seq = seq.upper().replace("T", "U")
    return re.sub(r"[^ACGTU]", "N", seq)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def main() -> int:
    with INFO.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))

    selected = []
    for row in rows:
        category = (row.get("Category") or "").strip()
        molecule = (row.get("Molecule_type") or "").strip()
        length_raw = (row.get("Length") or "").strip()
        if not category.startswith("Segmented"):
            continue
        if "RNA" not in molecule:
            continue
        if not length_raw.isdigit() or int(length_raw) < 2 * WINDOW:
            continue
        selected.append(row)

    exact, verless = load_fasta(FASTA)

    records = []
    missing = []
    too_short = []
    for row in selected:
        acc = (row.get("Accession") or "").strip()
        seq = exact.get(acc)
        if seq is None:
            seq = verless.get(norm_accession(acc))
        if seq is None:
            missing.append(acc)
            continue
        seq = clean_rna(seq)
        if len(seq) < 2 * WINDOW:
            too_short.append((acc, len(seq)))
            continue
        segment = (row.get("Segment_std") or "").strip() or (row.get("Segment") or "").strip() or "NA"
        species = (row.get("Species_ICTV") or "").strip() or (row.get("Species_NCBI") or "").strip() or "NA"
        records.append({
            "accession": acc,
            "segment": segment,
            "species": species,
            "species_header": species[:40],
            "sequence": seq,
        })

    # Hard cap: one representative record per (species, segment), chosen by
    # ascending accession. Only triggers when the expanded batch would exceed
    # 20,000 sequences; kept for reproducibility on larger metadata releases.
    deduped = False
    if len(records) > MAX_RECORDS:
        deduped = True
        by_key: dict[tuple[str, str], dict] = {}
        for rec in sorted(records, key=lambda r: r["accession"]):
            by_key.setdefault((rec["species"], rec["segment"]), rec)
        records = list(by_key.values())

    fasta_parts: list[str] = []
    manifest_rows: list[dict[str, object]] = []
    species_full: set[str] = set()
    for rec in records:
        seq = rec["sequence"]
        for region, fragment in (("5end", seq[:WINDOW]), ("3end", seq[-WINDOW:])):
            header = (
                f"seg|{rec['accession']}|{rec['segment']}|"
                f"{rec['species_header']}|{region}"
            )
            fasta_parts.append(f">{header}")
            fasta_parts.append(fragment)
            manifest_rows.append({
                "header": header,
                "accession": rec["accession"],
                "segment": rec["segment"],
                "species": rec["species"],
                "region": region,
                "length": len(fragment),
            })
        species_full.add(rec["species"])

    atomic_write(OUT_FASTA, "\n".join(fasta_parts) + "\n")
    manifest_text = "header\taccession\tsegment\tspecies\tregion\tlength\n"
    for m in manifest_rows:
        manifest_text += "\t".join(str(m[k]) for k in
                                   ("header", "accession", "segment", "species", "region", "length")) + "\n"
    atomic_write(OUT_MANIFEST, manifest_text)

    size = OUT_FASTA.stat().st_size
    print(f"metadata rows            : {len(rows)}")
    print(f"selected records         : {len(selected)}")
    print(f"usable records           : {len(records)}")
    print(f"missing from FASTA       : {len(missing)}")
    if missing:
        print("  first missing:", missing[:10])
    print(f"shorter than {2 * WINDOW} nt     : {len(too_short)}")
    if too_short:
        print("  first short:", too_short[:10])
    print(f"species-dedup applied    : {deduped}")
    print(f"batch sequences          : {len(manifest_rows)}")
    print(f"unique species           : {len(species_full)}")
    print(f"fasta size               : {size:,} bytes ({size / 1024 / 1024:.2f} MiB)")
    print(f"fasta                    : {OUT_FASTA}")
    print(f"manifest                 : {OUT_MANIFEST}")
    print("region counts            :", dict(Counter(m["region"] for m in manifest_rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
