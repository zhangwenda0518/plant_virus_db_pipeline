#!/usr/bin/env python3
"""Audit the referential integrity of PVDP's core sequence tables.

The audit is read-only.  It checks FASTA/TSV identifier pairing, record
uniqueness, sequence-derived checksums and the derivation relationships between
Ref, Ref.nr and Ref.species_rep.  It deliberately does not judge taxonomic or
biological correctness.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable


LAYERS = ("Ref", "Ref.nr", "Ref.species_rep", "Full")
VERSION_RE = re.compile(r"\.\d+$")


def norm_acc(value: str) -> str:
    return VERSION_RE.sub("", (value or "").strip()).upper()


def _duplicates(values: Iterable[str]) -> list[str]:
    return sorted(key for key, count in Counter(values).items() if count > 1)


def read_fasta_ids_and_digests(path: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return ordered identifiers and, for unique identifiers, length/MD5."""
    ids: list[str] = []
    details: dict[str, dict[str, Any]] = {}
    current = ""
    digest = hashlib.md5()
    length = 0
    seen_current = False

    def finish() -> None:
        nonlocal current, digest, length, seen_current
        if not seen_current:
            return
        if current in details:
            details[current]["duplicate"] = True
            return
        details[current] = {"length": length, "md5": digest.hexdigest(), "duplicate": False}

    with path.open("rb") as handle:
        for line in handle:
            if line.startswith(b">"):
                finish()
                parts = line[1:].strip().split()
                current = parts[0].decode("utf-8", "replace") if parts else ""
                ids.append(current)
                digest = hashlib.md5()
                length = 0
                seen_current = True
            elif seen_current:
                sequence = b"".join(line.split()).upper()
                digest.update(sequence)
                length += len(sequence)
    finish()
    return ids, details


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def read_info_ids(path: Path) -> tuple[list[str], list[dict[str, str]], list[str]]:
    columns, rows = read_tsv(path)
    if "Accession" not in columns:
        raise ValueError(f"{path}: missing Accession column")
    return [row.get("Accession", "") for row in rows], rows, columns


def _layer_audit(directory: Path, layer: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    stem = directory / f"Plant_Virus_{layer}"
    fasta = Path(str(stem) + ".fasta")
    info = directory / f"Plant_Virus_{layer}.Info.tsv"
    errors: list[dict[str, str]] = []
    result: dict[str, Any] = {
        "fasta": fasta.name,
        "info": info.name,
        "files_exist": fasta.is_file() and info.is_file(),
    }
    if not result["files_exist"]:
        errors.append({"code": "missing_pair", "layer": layer, "detail": "FASTA or Info is missing"})
        return result, errors

    fasta_ids, fasta_details = read_fasta_ids_and_digests(fasta)
    meta_ids, rows, _ = read_info_ids(info)
    fasta_duplicates = _duplicates(fasta_ids)
    meta_duplicates = _duplicates(meta_ids)
    fasta_set, meta_set = set(fasta_ids), set(meta_ids)
    base_fasta = Counter(norm_acc(value) for value in fasta_ids if value)
    base_meta = Counter(norm_acc(value) for value in meta_ids if value)
    base_fasta_keys: dict[str, set[str]] = defaultdict(set)
    base_meta_keys: dict[str, set[str]] = defaultdict(set)
    for value in fasta_set:
        base_fasta_keys[norm_acc(value)].add(value)
    for value in meta_set:
        base_meta_keys[norm_acc(value)].add(value)
    ambiguous = sorted(
        key for key in base_fasta_keys.keys() | base_meta_keys.keys()
        if len(base_fasta_keys[key]) > 1 or len(base_meta_keys[key]) > 1
    )
    exact_from_base = (
        not ambiguous
        and base_fasta == base_meta
        and all(len(base_fasta_keys[key]) == len(base_meta_keys[key]) == 1
                for key in base_fasta_keys.keys() & base_meta_keys.keys())
    )

    result.update({
        "fasta_ids": len(fasta_ids),
        "info_rows": len(rows),
        "fasta_unique_ids": len(fasta_set),
        "info_unique_ids": len(meta_set),
        "fasta_duplicate_ids": fasta_duplicates[:20],
        "info_duplicate_ids": meta_duplicates[:20],
        "blank_fasta_ids": sum(not value for value in fasta_ids),
        "blank_info_ids": sum(not value for value in meta_ids),
        "exact_ordered_match": bool(fasta_ids) and fasta_ids == meta_ids and not fasta_duplicates,
        "exact_set_match": fasta_set == meta_set and bool(fasta_ids),
        "versionless_one_to_one_match": exact_from_base,
        "fasta_only_ids": sorted(fasta_set - meta_set)[:30],
        "info_only_ids": sorted(meta_set - fasta_set)[:30],
        "fasta_only_count": len(fasta_set - meta_set),
        "info_only_count": len(meta_set - fasta_set),
        "versionless_ambiguous_keys": ambiguous[:20],
        "versionless_ambiguous_count": len(ambiguous),
        "versionless_only_in_fasta": sum((base_fasta - base_meta).values()),
        "versionless_only_in_info": sum((base_meta - base_fasta).values()),
    })

    if not result["exact_ordered_match"]:
        errors.append({
            "code": "ordered_or_version_mismatch",
            "layer": layer,
            "detail": "FASTA and metadata identifiers are not identical, ordered and unique",
        })
    if not result["versionless_one_to_one_match"]:
        errors.append({
            "code": "record_set_mismatch",
            "layer": layer,
            "detail": "No bijection exists after stripping only the accession version suffix",
        })

    # Sequence content checks are possible only through a one-to-one mapping.
    if exact_from_base and not ambiguous:
        meta_by_base = {norm_acc(row.get("Accession", "")): row for row in rows}
        fasta_by_base = {norm_acc(identifier): identifier for identifier in fasta_ids}
        length_mismatch: list[str] = []
        md5_mismatch: list[str] = []
        for key, row in meta_by_base.items():
            fasta_id = fasta_by_base.get(key, "")
            detail = fasta_details.get(fasta_id, {})
            expected_length = str(row.get("Length", "")).strip()
            if expected_length.isdigit() and int(expected_length) != detail.get("length"):
                length_mismatch.append(row.get("Accession", key))
            expected_md5 = str(row.get("Sequence_MD5", "")).strip().lower()
            if expected_md5 and expected_md5 != detail.get("md5"):
                md5_mismatch.append(row.get("Accession", key))
        result["metadata_length_mismatch_count"] = len(length_mismatch)
        result["metadata_length_mismatch_ids"] = length_mismatch[:20]
        result["metadata_md5_mismatch_count"] = len(md5_mismatch)
        result["metadata_md5_mismatch_ids"] = md5_mismatch[:20]
        if length_mismatch:
            errors.append({
                "code": "length_mismatch",
                "layer": layer,
                "detail": f"{len(length_mismatch)} metadata Length values disagree with FASTA",
            })
        if md5_mismatch:
            errors.append({
                "code": "sequence_md5_mismatch",
                "layer": layer,
                "detail": f"{len(md5_mismatch)} metadata Sequence_MD5 values disagree with FASTA",
            })

    result["_rows"] = rows
    result["_fasta_by_base"] = {
        norm_acc(identifier): identifier for identifier in fasta_ids if identifier
    } if exact_from_base and not ambiguous else {}
    result["_fasta_details"] = fasta_details
    return result, errors


def audit(directory: Path) -> dict[str, Any]:
    layers: dict[str, dict[str, Any]] = {}
    findings: list[dict[str, str]] = []
    for layer in LAYERS:
        result, errors = _layer_audit(directory, layer)
        layers[layer] = result
        findings.extend(errors)

    ref = layers["Ref"]
    nr = layers["Ref.nr"]
    rep = layers["Ref.species_rep"]
    relationships: dict[str, Any] = {}

    if ref.get("files_exist") and nr.get("files_exist"):
        ref_accessions = {row.get("Accession", "") for row in ref.get("_rows", [])}
        nr_accessions = {row.get("Accession", "") for row in nr.get("_rows", [])}
        relationships["nr_only_outside_ref"] = sorted(nr_accessions - ref_accessions)
        relationships["ref_missing_from_nr"] = sorted(ref_accessions - nr_accessions)
        relationships["nr_subset_of_ref"] = nr_accessions <= ref_accessions

        if ref.get("versionless_one_to_one_match") and nr.get("versionless_one_to_one_match"):
            ref_hashes = {
                detail["md5"]
                for identifier, detail in ref.get("_fasta_details", {}).items()
                if identifier and not detail.get("duplicate")
            }
            nr_records = []
            for key, fasta_id in nr.get("_fasta_by_base", {}).items():
                detail = nr.get("_fasta_details", {}).get(fasta_id, {})
                nr_records.append((key, detail.get("md5", ""), detail.get("length", 0)))
            nr_hashes = [item[1] for item in nr_records]
            relationships["ref_unique_sequences"] = len(ref_hashes)
            relationships["nr_records"] = len(nr_records)
            relationships["nr_unique_sequences"] = len(set(nr_hashes))
            relationships["nr_duplicate_sequence_records"] = len(nr_hashes) - len(set(nr_hashes))
            relationships["nr_exact_dedupe_cardinality_ok"] = (
                len(nr_records) == len(set(nr_hashes)) == len(ref_hashes)
                and set(nr_hashes) == ref_hashes
                and nr.get("exact_ordered_match", False)
            )
            if relationships["nr_only_outside_ref"]:
                findings.append({
                    "code": "derived_layer_from_other_edition",
                    "layer": "Ref.nr",
                    "detail": f"{len(relationships['nr_only_outside_ref'])} NR accessions are absent from the parent",
                })
            if not relationships["nr_exact_dedupe_cardinality_ok"]:
                findings.append({
                    "code": "nr_not_exact_dedup_of_parent",
                    "layer": "Ref.nr",
                    "detail": (
                        f"parent unique sequences={len(ref_hashes)}, NR records={len(nr_records)}, "
                        f"NR unique sequences={len(set(nr_hashes))}"
                    ),
                })

    if nr.get("files_exist") and rep.get("files_exist"):
        nr_accessions = {row.get("Accession", "") for row in nr.get("_rows", [])}
        rep_accessions = {row.get("Accession", "") for row in rep.get("_rows", [])}
        relationships["rep_only_outside_nr"] = sorted(rep_accessions - nr_accessions)
        relationships["nr_missing_from_rep"] = sorted(nr_accessions - rep_accessions)
        relationships["rep_subset_of_nr"] = rep_accessions <= nr_accessions
        if relationships["rep_only_outside_nr"]:
            findings.append({
                "code": "derived_layer_from_other_edition",
                "layer": "Ref.species_rep",
                "detail": f"{len(relationships['rep_only_outside_nr'])} representative accessions are absent from NR",
            })

    if ref.get("files_exist") and rep.get("files_exist"):
        ref_accessions = {row.get("Accession", "") for row in ref.get("_rows", [])}
        rep_accessions = {row.get("Accession", "") for row in rep.get("_rows", [])}
        relationships["rep_only_outside_ref"] = sorted(rep_accessions - ref_accessions)
        relationships["rep_subset_of_ref"] = rep_accessions <= ref_accessions
        if relationships["rep_only_outside_ref"]:
            findings.append({
                "code": "derived_layer_from_other_edition",
                "layer": "Ref.species_rep",
                "detail": f"{len(relationships['rep_only_outside_ref'])} representative accessions are absent from the parent edition",
            })

    for layer in layers.values():
        for hidden in ("_rows", "_fasta_by_base", "_fasta_details"):
            layer.pop(hidden, None)

    return {
        "schema": "pvdp-core-release-audit/1.0",
        "directory": str(directory.resolve()),
        "layers": layers,
        "relationships": relationships,
        "finding_count": len(findings),
        "findings": findings,
        "passed": not findings,
        "scope_limit": (
            "Checks record identity, sequence checksums and layer derivation only; "
            "it does not establish taxonomic, biological or bibliographic correctness."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", default="data/site")
    parser.add_argument("--output", help="write the JSON result to this path")
    args = parser.parse_args()
    result = audit(Path(args.directory))
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
