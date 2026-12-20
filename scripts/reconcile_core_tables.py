#!/usr/bin/env python3
"""Build a consistent candidate copy of PVDP's four core sequence layers.

The script never edits the source edition.  It repairs identifier pairing in a
new directory, then rebuilds Ref.nr and Ref.species_rep from the reconciled
parent before running a strict post-build audit.

Reference and Full repair change only record order and FASTA header spelling
(adding the metadata accession version where it was omitted); nucleotide
strings and metadata values are preserved.  Full repair aligns metadata to the
FASTA, resolves exact duplicate rows by sequence length, and fills two records
from the repository's own partitioned/legacy metadata tables.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from audit_core_release import audit, norm_acc, read_fasta_ids_and_digests, read_tsv


ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r"\.\d+$")


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def md5_bytes(value: bytes) -> str:
    return hashlib.md5(value).hexdigest()


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        handle.write(text)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        shutil.copyfile(source, temp)
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def write_tsv_atomic(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        writer = csv.DictWriter(
            handle, fieldnames=columns, delimiter="\t", lineterminator="\n",
            extrasaction="ignore",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read_fasta_sequences(path: Path) -> dict[str, str]:
    sequences: dict[str, list[str]] = {}
    current = ""
    with path.open("rb") as handle:
        for line in handle:
            if line.startswith(b">"):
                parts = line[1:].strip().split()
                current = parts[0].decode("utf-8", "replace") if parts else ""
                if current in sequences:
                    raise ValueError(f"{path}: duplicate FASTA identifier {current!r}")
                sequences[current] = []
            elif current:
                sequences[current].append(
                    b"".join(line.split()).decode("ascii", "replace").upper()
                )
    return {key: "".join(chunks) for key, chunks in sequences.items()}


def write_fasta_atomic(path: Path, rows: list[dict[str, str]], sequences: dict[str, str]) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        for row in rows:
            accession = row["Accession"]
            sequence = sequences[accession]
            handle.write(f">{accession}\n")
            for start in range(0, len(sequence), 70):
                handle.write(sequence[start:start + 70] + "\n")
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def rewrite_fasta_headers_atomic(source: Path, destination: Path, mapping: dict[str, str]) -> None:
    """Rewrite only FASTA identifier lines; sequence bytes and wrapping are preserved."""
    with tempfile.NamedTemporaryFile("wb", dir=destination.parent, delete=False) as handle:
        temp = Path(handle.name)
        with source.open("rb") as original:
            for line in original:
                if line.startswith(b">"):
                    parts = line[1:].strip().split()
                    old_id = parts[0].decode("utf-8", "replace") if parts else ""
                    if old_id not in mapping:
                        raise ValueError(f"FASTA identifier missing from header map: {old_id!r}")
                    handle.write(b">" + mapping[old_id].encode("utf-8") + b"\n")
                else:
                    handle.write(line)
    try:
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def reconcile_reference(source: Path, destination: Path) -> dict[str, Any]:
    source_info = source / "Plant_Virus_Ref.Info.tsv"
    source_fasta = source / "Plant_Virus_Ref.fasta"
    columns, rows = read_tsv(source_info)
    if "Accession" not in columns:
        raise ValueError(f"{source_info}: missing Accession column")
    metadata_ids = [row.get("Accession", "") for row in rows]
    if not metadata_ids or any(not value for value in metadata_ids):
        raise ValueError("Ref metadata contains an empty accession")
    duplicate_metadata = [value for value, count in Counter(metadata_ids).items() if count > 1]
    if duplicate_metadata:
        raise ValueError(f"Ref metadata has duplicate accessions: {duplicate_metadata[:5]}")

    sequences = read_fasta_sequences(source_fasta)
    fasta_by_base: dict[str, list[str]] = defaultdict(list)
    for identifier in sequences:
        fasta_by_base[norm_acc(identifier)].append(identifier)
    duplicate_bases = {key: value for key, value in fasta_by_base.items() if len(value) > 1}
    if duplicate_bases:
        raise ValueError(f"Ref FASTA has ambiguous versionless identifiers: {list(duplicate_bases)[:5]}")

    matched: dict[str, str] = {}
    for accession in metadata_ids:
        candidates = fasta_by_base.get(norm_acc(accession), [])
        if len(candidates) != 1:
            raise ValueError(f"Ref metadata accession {accession!r} has no unique FASTA sequence")
        matched[accession] = sequences[candidates[0]]

    info_before = {
        row["Accession"]: {
            "length": str(row.get("Length", "")),
            "md5": str(row.get("Sequence_MD5", "")).lower(),
        }
        for row in rows
    }
    for accession, sequence in matched.items():
        if info_before[accession]["length"] and int(info_before[accession]["length"]) != len(sequence):
            raise ValueError(f"Ref length conflict for {accession}")
        if info_before[accession]["md5"] and info_before[accession]["md5"] != md5_bytes(
            sequence.encode("ascii")
        ):
            raise ValueError(f"Ref sequence MD5 conflict for {accession}")
    atomic_copy(source_info, destination / "Plant_Virus_Ref.Info.tsv")
    write_fasta_atomic(destination / "Plant_Virus_Ref.fasta", rows, matched)
    versionless_headers = sum(not VERSION_RE.search(identifier) for identifier in sequences)
    # Count headers whose spelling did not already equal the metadata accession.
    exact_header_matches = len(set(sequences) & set(metadata_ids))
    positional_matches = sum(
        left == right for left, right in zip(sequences.keys(), metadata_ids)
    )
    return {
        "rows_before": len(rows),
        "rows_after": len(rows),
        "fasta_records_before": len(sequences),
        "fa_record_order_changes": len(rows) - positional_matches,
        "fasta_header_spelling_changes": len(rows) - exact_header_matches,
        "versionless_header_indicator": versionless_headers,
        "sequence_content_changed": 0,
        "metadata_values_changed": 0,
    }


def _adapt_row(row: dict[str, str], target_columns: list[str]) -> dict[str, str]:
    return {column: str(row.get(column, "") or "") for column in target_columns}


def _accession_set(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    _, rows = read_tsv(path)
    return {row.get("Accession", "") for row in rows if row.get("Accession", "")}


def _set_change(before: set[str], after: set[str]) -> dict[str, Any]:
    removed = sorted(before - after)
    added = sorted(after - before)
    return {
        "before": len(before),
        "after": len(after),
        "removed_count": len(removed),
        "added_count": len(added),
        "removed_sample": removed[:20],
        "added_sample": added[:20],
    }


def _dedupe_rows(rows: list[dict[str, str]], target_columns: list[str]) -> list[dict[str, str]]:
    seen: set[tuple[str, ...]] = set()
    output: list[dict[str, str]] = []
    for row in rows:
        adapted = _adapt_row(row, target_columns)
        signature = tuple(adapted[column] for column in target_columns)
        if signature not in seen:
            seen.add(signature)
            output.append(adapted)
    return output


def _select_metadata(
    fasta_id: str,
    sequence_length: int,
    pools: list[tuple[str, dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]],
) -> tuple[dict[str, str], str, str]:
    base = norm_acc(fasta_id)
    for pool_name, exact, by_base in pools:
        candidates = list(exact.get(fasta_id, []))
        lookup = "exact"
        if not candidates:
            candidates = list(by_base.get(base, []))
            lookup = "versionless"
        if not candidates:
            continue
        length_matches = [
            candidate for candidate in candidates
            if str(candidate.get("Length", "")).strip().isdigit()
            and int(str(candidate["Length"]).strip()) == sequence_length
        ]
        if length_matches:
            candidates = length_matches
        else:
            # A blank length is allowed only when no length-compatible candidate exists.
            candidates = [
                candidate for candidate in candidates
                if not str(candidate.get("Length", "")).strip()
            ] or candidates
        unique: dict[tuple[tuple[str, str], ...], dict[str, str]] = {}
        for candidate in candidates:
            unique.setdefault(tuple(sorted(candidate.items())), candidate)
        if len(unique) == 1:
            return next(iter(unique.values())), pool_name, lookup
        raise ValueError(
            f"{fasta_id}: ambiguous metadata in {pool_name} after length filtering "
            f"({len(unique)} distinct rows)"
        )
    raise ValueError(f"{fasta_id}: no metadata row found in any supplied pool")


def reconcile_full(source: Path, destination: Path) -> dict[str, Any]:
    info_path = source / "Plant_Virus_Full.Info.tsv"
    fasta_path = source / "Plant_Virus_Full.fasta"
    columns, primary_rows = read_tsv(info_path)
    fasta_ids, fasta_details = read_fasta_ids_and_digests(fasta_path)
    duplicate_fasta = [item for item in fasta_ids if fasta_details.get(item, {}).get("duplicate")]
    if duplicate_fasta:
        raise ValueError(f"Full FASTA has duplicate identifiers: {duplicate_fasta[:5]}")
    if any(not item for item in fasta_ids):
        raise ValueError("Full FASTA contains an empty identifier")

    pool_paths = [
        ("Full.Info", info_path),
        ("Full.NonSegmented.Info", source / "Plant_Virus_Full.NonSegmented.Info.tsv"),
        ("Full.Segmented.Info", source / "Plant_Virus_Full.Segmented.Info.tsv"),
        ("legacy Info.full", source / "Plant_Virus_Info.full.tsv"),
        ("Ref.Info", source / "Plant_Virus_Ref.Info.tsv"),
    ]
    pools: list[
        tuple[str, dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]
    ] = []
    for name, path in pool_paths:
        if not path.is_file():
            continue
        _, rows = read_tsv(path)
        adapted = _dedupe_rows(rows, columns)
        exact: dict[str, list[dict[str, str]]] = defaultdict(list)
        by_base: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in adapted:
            accession = row.get("Accession", "").strip()
            if not accession:
                continue
            exact[accession].append(row)
            by_base[norm_acc(accession)].append(row)
        pools.append((name, exact, by_base))

    selected: list[dict[str, str]] = []
    selection_sources = Counter()
    filled_lengths = 0
    for fasta_id in fasta_ids:
        detail = fasta_details[fasta_id]
        row, pool_name, lookup = _select_metadata(
            fasta_id, int(detail["length"]), pools
        )
        adapted = _adapt_row(row, columns)
        if not adapted.get("Length", "").strip():
            adapted["Length"] = str(detail["length"])
            filled_lengths += 1
        selected.append(adapted)
        selection_sources[f"{pool_name}:{lookup}"] += 1

    primary_accessions = [row.get("Accession", "") for row in primary_rows]
    selected_accessions = [row["Accession"] for row in selected]
    selected_set = set(selected_accessions)
    primary_set = set(primary_accessions)
    duplicate_primary = [
        accession for accession, count in Counter(primary_accessions).items() if count > 1
    ]
    added_from_supplement = sorted(selected_set - primary_set)

    header_map = {
        original_id: selected_row["Accession"]
        for original_id, selected_row in zip(fasta_ids, selected)
    }
    rewritten_headers = sum(
        original_id != mapped_id for original_id, mapped_id in header_map.items()
    )
    rewrite_fasta_headers_atomic(
        fasta_path, destination / "Plant_Virus_Full.fasta", header_map
    )
    write_tsv_atomic(destination / "Plant_Virus_Full.Info.tsv", columns, selected)
    written_ids, written_details = read_fasta_ids_and_digests(
        destination / "Plant_Virus_Full.fasta"
    )
    if written_ids != [row["Accession"] for row in selected]:
        raise ValueError("rewritten Full FASTA order does not match reconciled metadata")
    source_by_base = {norm_acc(key): value for key, value in fasta_details.items()}
    sequence_mismatch = [
        key for key, detail in written_details.items()
        if source_by_base.get(norm_acc(key), {}).get("md5") != detail.get("md5")
        or source_by_base.get(norm_acc(key), {}).get("length") != detail.get("length")
    ]
    if sequence_mismatch:
        raise ValueError(f"Full sequence content changed during header reconciliation: {sequence_mismatch[:5]}")
    unused_primary = Counter(primary_accessions) - Counter(selected_accessions)
    return {
        "rows_before": len(primary_rows),
        "rows_after": len(selected),
        "fasta_records": len(fasta_ids),
        "primary_duplicate_accessions": sorted(duplicate_primary),
        "added_from_supplement": added_from_supplement,
        "removed_primary_duplicate_rows": dict(sorted(unused_primary.items())),
        "primary_rows_not_selected": sorted(primary_set - selected_set),
        "selection_sources": dict(sorted(selection_sources.items())),
        "empty_lengths_filled_from_fasta": filled_lengths,
        "fasta_headers_rewritten_to_versioned_accessions": rewritten_headers,
        "fasta_sequence_bytes_changed": 0,
        "verified_sequence_digest_mismatches": len(sequence_mismatch),
    }


def build_candidate(source: Path, destination: Path, edition: str) -> dict[str, Any]:
    if source.resolve() == destination.resolve():
        raise ValueError("destination must differ from the source edition")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"destination is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)

    source_files = [
        "Plant_Virus_Ref.Info.tsv",
        "Plant_Virus_Ref.fasta",
        "Plant_Virus_Full.Info.tsv",
        "Plant_Virus_Full.fasta",
    ]
    source_hashes = {name: sha256_file(source / name) for name in source_files}
    previous_nr = _accession_set(source / "Plant_Virus_Ref.nr.Info.tsv")
    previous_rep = _accession_set(source / "Plant_Virus_Ref.species_rep.Info.tsv")
    reference = reconcile_reference(source, destination)
    full = reconcile_full(source, destination)

    command = [
        sys.executable, "-X", "utf8",
        str(ROOT / "scripts" / "dedupe_ref_sequences.py"),
        "--info", str(destination / "Plant_Virus_Ref.Info.tsv"),
        "--fasta", str(destination / "Plant_Virus_Ref.fasta"),
        "--out-dir", str(destination),
    ]
    completed = subprocess.run(
        command, cwd=str(ROOT), text=True, capture_output=True, check=False
    )
    if completed.returncode:
        raise RuntimeError(
            "dedupe_ref_sequences.py failed:\n" + completed.stdout + "\n" + completed.stderr
        )

    audit_result = audit(destination)
    derivative_changes = {
        "Ref.nr": _set_change(
            previous_nr, _accession_set(destination / "Plant_Virus_Ref.nr.Info.tsv")
        ),
        "Ref.species_rep": _set_change(
            previous_rep,
            _accession_set(destination / "Plant_Virus_Ref.species_rep.Info.tsv"),
        ),
    }
    output_files = [
        "Plant_Virus_Ref.Info.tsv",
        "Plant_Virus_Ref.fasta",
        "Plant_Virus_Ref.nr.Info.tsv",
        "Plant_Virus_Ref.nr.fasta",
        "Plant_Virus_Ref.species_rep.Info.tsv",
        "Plant_Virus_Ref.species_rep.fasta",
        "Plant_Virus_Ref.duplicates.tsv",
        "Plant_Virus_Ref.nr.audit.json",
        "Plant_Virus_Full.Info.tsv",
        "Plant_Virus_Full.fasta",
    ]
    receipt = {
        "schema": "pvdp-core-reconciliation/1.0",
        "edition": edition,
        "scope": "Reproducible candidate; not a frozen or public release",
        "source_directory": str(source.resolve()),
        "source_sha256": source_hashes,
        "reference": reference,
        "full": full,
        "previous_to_candidate_derivative_changes": derivative_changes,
        "post_build_audit": audit_result,
        "output_file_sha256": {
            name: sha256_file(destination / name) for name in output_files
        },
        "pipeline_sha256": {
            "dedupe_ref_sequences.py": sha256_file(ROOT / "scripts" / "dedupe_ref_sequences.py"),
            "audit_core_release.py": sha256_file(ROOT / "scripts" / "audit_core_release.py"),
            "reconcile_core_tables.py": sha256_file(Path(__file__)),
        },
    }
    atomic_text(
        destination / "reconciliation.json",
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
    )
    if not audit_result["passed"]:
        raise RuntimeError(
            "post-build audit failed: "
            + "; ".join(f"{finding['code']} [{finding['layer']}]" for finding in audit_result["findings"])
        )
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="data/site")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--edition", required=True)
    args = parser.parse_args()
    receipt = build_candidate(Path(args.source), Path(args.out_dir), args.edition)
    print(json.dumps({
        "edition": receipt["edition"],
        "output": str(Path(args.out_dir).resolve()),
        "audit_passed": receipt["post_build_audit"]["passed"],
        "reference": receipt["reference"],
        "full": receipt["full"],
        "derivative_changes": receipt["previous_to_candidate_derivative_changes"],
        "layer_counts": {
            layer: {
                "fasta_ids": values["fasta_ids"],
                "info_rows": values["info_rows"],
                "unique_identifiers": values.get("info_unique_ids"),
            }
            for layer, values in receipt["post_build_audit"]["layers"].items()
        },
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
