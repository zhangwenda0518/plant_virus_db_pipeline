from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from audit_core_release import audit  # noqa: E402
from reconcile_core_tables import build_candidate  # noqa: E402


def md5(sequence: str) -> str:
    return hashlib.md5(sequence.encode("ascii")).hexdigest()


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def row(accession: str, sequence: str, *, category: str, species: str) -> dict[str, str]:
    return {
        "Accession": accession,
        "Taxid": species,
        "Species_NCBI": species,
        "Species_ICTV": species,
        "Family": "Testviridae",
        "Segment": "",
        "Segment_std": "",
        "Sequence_Type": "GenBank",
        "Category": category,
        "Length": str(len(sequence)),
        "Sequence_MD5": md5(sequence),
        "Release_Date": "2024-01-01",
        "Species_Canonical": species,
        "Species_Canonical_Source": "vmr_test",
        "VMR_Species": species,
    }


def tsv(columns: list[str], rows: list[dict[str, str]]) -> str:
    lines = ["\t".join(columns)]
    lines += ["\t".join(row.get(column, "") for column in columns) for row in rows]
    return "\n".join(lines) + "\n"


def test_reconciliation_repairs_record_sets_and_rebuilds_derivatives(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "candidate"
    columns = [
        "Accession", "Taxid", "Species_NCBI", "Species_ICTV", "Family",
        "Segment", "Segment_std", "Sequence_Type", "Category", "Length",
        "Sequence_MD5", "Release_Date", "Species_Canonical",
        "Species_Canonical_Source", "VMR_Species",
    ]
    ref_rows = [
        row("B0002.1", "TGCA", category="NonSegmented_Complete", species="Species beta"),
        row("A0001.1", "ACGT", category="NonSegmented_Complete", species="Species alpha"),
        row("C0003.1", "ACGT", category="NonSegmented_Partial", species="Species gamma"),
    ]
    # Deliberately reversed order and one versionless FASTA header.
    write(
        source / "Plant_Virus_Ref.Info.tsv",
        tsv(columns, ref_rows),
    )
    write(
        source / "Plant_Virus_Ref.fasta",
        ">A0001\nACGT\n>C0003.1\nACGT\n>B0002.1\nTGCA\n",
    )

    full_rows = [
        row("K0001.1", "AAAA", category="NonSegmented_CDS_Fragment", species="Species k"),
        row("K0001.1", "AAAA", category="Segmented_Complete", species="Species k"),
    ]
    full_rows[1]["Length"] = ""
    write(source / "Plant_Virus_Full.Info.tsv", tsv(columns, full_rows))
    write(
        source / "Plant_Virus_Full.NonSegmented.Info.tsv",
        tsv(columns, [row("Q0002.1", "CCCC", category="NonSegmented_Other_Partial", species="Species q")]),
    )
    write(
        source / "Plant_Virus_Info.full.tsv",
        tsv(columns, [row("S0003.1", "GGGG", category="NonSegmented_Partial", species="Species s")]),
    )
    # Q0002 is versionless in FASTA; S0003 has no row in the primary Full table.
    write(
        source / "Plant_Virus_Full.fasta",
        ">K0001.1\nAAAA\n>Q0002\nCCCC\n>S0003.1\nGGGG\n",
    )

    baseline = audit(source)
    codes = {(finding["code"], finding["layer"]) for finding in baseline["findings"]}
    assert not baseline["passed"]
    assert ("record_set_mismatch", "Full") in codes
    assert ("ordered_or_version_mismatch", "Ref") in codes

    receipt = build_candidate(source, destination, "fixture-rc")
    assert receipt["post_build_audit"]["passed"] is True
    assert receipt["reference"]["fasta_header_spelling_changes"] == 1
    assert receipt["full"]["rows_before"] == 2
    assert receipt["full"]["rows_after"] == 3
    assert receipt["full"]["removed_primary_duplicate_rows"] == {"K0001.1": 1}
    assert receipt["full"]["added_from_supplement"] == ["Q0002.1", "S0003.1"]
    assert receipt["full"]["fasta_headers_rewritten_to_versioned_accessions"] == 1

    reconciled = audit(destination)
    assert reconciled["passed"] is True
    layers = reconciled["layers"]
    assert layers["Ref"]["exact_ordered_match"] is True
    assert layers["Full"]["exact_ordered_match"] is True
    assert layers["Ref.nr"]["info_rows"] == 2
    assert layers["Ref.species_rep"]["info_rows"] == 2
    assert reconciled["relationships"]["nr_exact_dedupe_cardinality_ok"] is True
    assert reconciled["relationships"]["rep_subset_of_ref"] is True

    saved = json.loads((destination / "reconciliation.json").read_text(encoding="utf-8"))
    assert saved["edition"] == "fixture-rc"
    assert saved["post_build_audit"]["passed"] is True
