# -*- coding: utf-8 -*-
"""Tests for the curator override layer (data/overrides.json).

Run: python -m pytest tests/test_overrides.py -q

The unit tests build a tiny matrix + overrides in ``tmp_path`` and monkeypatch
``plant_scope.resolve``; they never load the real 5,098-species scope.  One
read-only smoke test checks the real matrix header when the file exists.
"""
import csv
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import apply_overrides as ao  # noqa: E402
import check_orphans as co  # noqa: E402

META = {
    "version": 1,
    "scope": "plant_virus",
    "updated_at": "2026-11-22T00:00:00Z",
}

# Deliberately no host_absence / host_confidence / vector_absence /
# vector_confidence / symptom_absence / symptom_confidence: those belong to WS2.
HEADER = [
    "ictv_name",
    "family",
    "genus",
    "n_hosts_metadata",
    "n_hosts_curated",
    "n_countries",
    "has_vector",
    "gap_host",
    "gap_vector",
    "gap_geo",
    "has_symptom",
    "host_domain",
    "vector_status",
    "has_vector_taxon",
    "gap_vector_taxon",
    "symptom_candidate",
    "symptom_candidate_confidence",
]

CANONICAL = ("Begomovirus coheni", "Tobamovirus tabaci", "Cucumovirus cucumber")
ALIASES = {
    "tylcv": "Begomovirus coheni",
    "tomato yellow leaf curl virus": "Begomovirus coheni",
    "tmv": "Tobamovirus tabaci",
}


def fake_resolve(name):
    if not isinstance(name, str):
        return ""
    key = " ".join(name.split()).casefold()
    for canonical in CANONICAL:
        if canonical.casefold() == key:
            return canonical
    return ALIASES.get(key, "")


@pytest.fixture
def patched_scope(monkeypatch):
    monkeypatch.setattr(ao.plant_scope, "resolve", fake_resolve)
    return fake_resolve


def _row(name, family="", genus="", n_hosts="0", gap_host="1", gap_vector="1",
         gap_geo="1", has_symptom="0", n_countries="0"):
    return {
        "ictv_name": name,
        "family": family,
        "genus": genus,
        "n_hosts_metadata": "0",
        "n_hosts_curated": n_hosts,
        "n_countries": n_countries,
        "has_vector": "0",
        "gap_host": gap_host,
        "gap_vector": gap_vector,
        "gap_geo": gap_geo,
        "has_symptom": has_symptom,
        "host_domain": "plant",
        "vector_status": "none",
        "has_vector_taxon": "0",
        "gap_vector_taxon": "1",
        "symptom_candidate": "0",
        "symptom_candidate_confidence": "",
    }


BASE_ROWS = [
    _row("Begomovirus coheni", family="Geminiviridae", genus="Begomovirus"),
    _row("Tobamovirus tabaci"),
    _row("Cucumovirus cucumber"),
]


def make_matrix(path, rows=None):
    rows = BASE_ROWS if rows is None else rows
    with open(str(path), "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        for row in rows:
            writer.writerow([row.get(col, "") for col in HEADER])
    return path


def make_overrides(path, overrides, meta=None):
    payload = {"_meta": META if meta is None else meta, "overrides": overrides}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def dim(value, confidence="established", why="curated", by="curator",
        at="2026-11-22T00:00:00Z", absence=None, was=None):
    body = {
        "value": value,
        "confidence": confidence,
        "absence_kind": absence,
        "why": why,
        "by": by,
        "at": at,
    }
    if was is not None:
        body["was"] = was
    return body


def taxonomy(family="Geminiviridae", genus="Begomovirus"):
    return {
        "family": family,
        "genus": genus,
        "why": "ICTV taxonomy",
        "by": "curator",
        "at": "2026-11-22T00:00:00Z",
    }


def read_tsv(path):
    with open(str(path), encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def full_override():
    return {
        "taxonomy": taxonomy(),
        "host": dim(
            ["Solanum lycopersicum"],
            was={"gap_host": 1, "n_hosts_curated": 0},
        ),
        "vector": dim(["Bemisia tabaci"], was={"gap_vector": 1}),
        "symptom": dim(
            ["leaf curl", "yellowing"],
            confidence="probable",
            was={"has_symptom": 0},
        ),
        "geo": dim(
            ["CN", "US"],
            confidence="probable",
            was={"gap_geo": 1, "n_countries": 0},
        ),
    }


# ── apply_overrides ──────────────────────────────────────────────────────────

def test_apply_valid(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    overrides = make_overrides(
        tmp_path / "overrides.json", {"Begomovirus coheni": full_override()}
    )
    report_path = tmp_path / "overrides_applied.json"

    rc = ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(report_path),
        "--apply",
    ])
    assert rc == 0

    rows = read_tsv(matrix)
    row = [r for r in rows if r["ictv_name"] == "Begomovirus coheni"][0]
    assert row["family"] == "Geminiviridae"
    assert row["genus"] == "Begomovirus"
    assert row["gap_host"] == "0"
    assert row["n_hosts_curated"] == "1"  # max(1, 0)
    assert row["host_domain"] == "plant"
    assert row["vector_status"] == "vector_taxon"
    assert row["has_vector"] == "1"
    assert row["has_vector_taxon"] == "1"
    assert row["gap_vector"] == "0"
    assert row["gap_vector_taxon"] == "0"
    assert row["has_symptom"] == "1"
    assert row["symptom_candidate"] == "1"
    assert row["symptom_candidate_confidence"] == "probable"
    assert row["gap_geo"] == "0"
    assert row["n_countries"] == "1"
    assert row["override_fields"] == "taxonomy,host,vector,symptom,geo"
    assert row["override_by"] == "curator"
    assert row["override_at"] == "2026-11-22T00:00:00Z"
    assert "host: curated" in row["override_note"]

    # untouched rows keep their values and get empty override metadata
    other = [r for r in rows if r["ictv_name"] == "Tobamovirus tabaci"][0]
    assert other["gap_host"] == "1"
    assert other["override_fields"] == ""

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["applied"] == 1
    assert report["rows_changed"] == 1
    assert report["field_counts"]["gap_host"] == 1
    assert report["unmatched"] == []
    # WS2-owned absence/confidence columns must not be created by this script
    assert "host_absence" not in HEADER
    assert set(report["skipped_columns"]) == {
        "host_absence", "host_confidence",
        "vector_absence", "vector_confidence",
        "symptom_absence", "symptom_confidence",
    }
    assert report["missing_columns"] == report["skipped_columns"]


def test_alias_key_applies_to_canonical_row(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    overrides = make_overrides(
        tmp_path / "overrides.json",
        {"TYLCV": {"host": dim(["Solanum lycopersicum"])}},
    )
    report_path = tmp_path / "report.json"

    rc = ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(report_path),
        "--apply",
    ])
    assert rc == 0

    row = [r for r in read_tsv(matrix) if r["ictv_name"] == "Begomovirus coheni"][0]
    assert row["gap_host"] == "0"
    assert row["override_fields"] == "host"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["applied"] == 1
    assert report["unmatched"] == []


def test_invalid_confidence_is_rejected(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    before = matrix.read_bytes()
    overrides = make_overrides(
        tmp_path / "overrides.json",
        {"Begomovirus coheni": {"host": dim(["x"], confidence="certain")}},
    )
    report_path = tmp_path / "report.json"

    rc = ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(report_path),
        "--apply",
    ])
    assert rc == 2
    assert matrix.read_bytes() == before
    assert not report_path.exists()


def test_dry_run_does_not_write(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    before = matrix.read_bytes()
    overrides = make_overrides(
        tmp_path / "overrides.json", {"Begomovirus coheni": full_override()}
    )
    report_path = tmp_path / "report.json"

    rc = ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(report_path),
        "--dry-run",
    ])
    assert rc == 0
    assert matrix.read_bytes() == before
    assert not report_path.exists()
    assert not list(tmp_path.glob("coverage_matrix.tsv.bak_overrides_*"))
    assert not list(tmp_path.glob("*.tmp"))


def test_apply_is_atomic_and_keeps_backup(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    before = matrix.read_bytes()
    overrides = make_overrides(
        tmp_path / "overrides.json", {"Begomovirus coheni": full_override()}
    )

    rc = ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(tmp_path / "report.json"),
        "--apply",
    ])
    assert rc == 0

    backups = list(tmp_path.glob("coverage_matrix.tsv.bak_overrides_*"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))

    with open(str(matrix), encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh, delimiter="\t"))
    assert header[: len(HEADER)] == HEADER
    assert header[-4:] == list(ao.OVERRIDE_COLUMNS)


def test_empty_overrides_exits_zero(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    before = matrix.read_bytes()
    overrides = make_overrides(tmp_path / "overrides.json", {})
    report_path = tmp_path / "report.json"

    assert ao.main(["--matrix", str(matrix), "--overrides", str(overrides), "--dry-run"]) == 0
    assert ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(report_path),
        "--apply",
    ]) == 0
    assert matrix.read_bytes() == before
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["applied"] == 0
    assert report["entries"] == 0

    assert co.main(["--matrix", str(matrix), "--overrides", str(overrides)]) == 0


# ── check_orphans ────────────────────────────────────────────────────────────

def test_orphan_key_is_reported(tmp_path, patched_scope, monkeypatch, capsys):
    monkeypatch.setattr(ao, "nonplant_keys", lambda: set())
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    overrides = make_overrides(
        tmp_path / "overrides.json",
        {"Renamed virus": {"host": dim(["Solanum lycopersicum"])}},
    )

    rc = co.main(["--matrix", str(matrix), "--overrides", str(overrides)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[orphan]" in out
    assert "Renamed virus" in out


def test_non_plant_key_is_reported(tmp_path, patched_scope, monkeypatch, capsys):
    monkeypatch.setattr(
        ao, "nonplant_keys", lambda: {"human immunodeficiency virus 1"}
    )
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    overrides = make_overrides(
        tmp_path / "overrides.json",
        {"Human immunodeficiency virus 1": {"host": dim(["Homo sapiens"])}},
    )

    rc = co.main(["--matrix", str(matrix), "--overrides", str(overrides)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[non_plant]" in out
    assert "[orphan]" not in out


def test_stale_was_snapshot(tmp_path, patched_scope, monkeypatch, capsys):
    monkeypatch.setattr(ao, "nonplant_keys", lambda: set())
    rows = [_row("Begomovirus coheni", n_hosts="5", gap_host="0")]
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv", rows)
    overrides = make_overrides(
        tmp_path / "overrides.json",
        {
            "Begomovirus coheni": {
                "host": dim(
                    ["Solanum lycopersicum"],
                    was={"gap_host": 1, "n_hosts_curated": 0},
                )
            }
        },
    )

    assert co.main(["--matrix", str(matrix), "--overrides", str(overrides)]) == 0
    out = capsys.readouterr().out
    assert "[stale]" in out
    assert "gap_host" in out

    assert co.main(
        ["--matrix", str(matrix), "--overrides", str(overrides), "--strict"]
    ) == 1
    capsys.readouterr()  # drain the strict-run output before the post-apply check

    # Once the override itself has been applied, the difference from `was` is
    # expected and must not be reported as stale.
    assert ao.main([
        "--matrix", str(matrix),
        "--overrides", str(overrides),
        "--report", str(tmp_path / "report.json"),
        "--apply",
    ]) == 0
    assert co.main(
        ["--matrix", str(matrix), "--overrides", str(overrides), "--strict"]
    ) == 0
    out = capsys.readouterr().out
    assert "[stale]" not in out


def test_check_orphans_bad_overrides_file(tmp_path, patched_scope):
    matrix = make_matrix(tmp_path / "coverage_matrix.tsv")
    bad = tmp_path / "overrides.json"
    bad.write_text("{not json", encoding="utf-8")
    assert co.main(["--matrix", str(matrix), "--overrides", str(bad)]) == 2
    assert co.main([
        "--matrix", str(matrix),
        "--overrides", str(tmp_path / "missing.json"),
    ]) == 2


# ── real-data smoke (read-only, header only) ─────────────────────────────────

def test_real_matrix_header_smoke():
    path = ao.DEFAULT_MATRIX
    if not path.exists():
        pytest.skip("real coverage_matrix.tsv not present")
    with open(str(path), encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh, delimiter="\t"))
    assert "ictv_name" in header
    assert len(header) >= 70
