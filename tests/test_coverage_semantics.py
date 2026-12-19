# -*- coding: utf-8 -*-
"""Invariants for the 20261122 coverage semantics v3 columns.

These tests read the real audit output; they skip when the audit has not been
run yet. They intentionally assert only semantics/invariants (legal values,
consistent counts, structure applicability), not exact per-species labels.
"""
from __future__ import annotations

import csv
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/modules/coverage_audit" / "out"
MATRIX = OUT / "coverage_matrix.tsv"
SUMMARY = OUT / "coverage_summary.json"
DOC_MATRIX = ROOT / "data" / "site" / "coverage_matrix.json"
DOC_SUMMARY = ROOT / "data" / "site" / "coverage_summary.json"

DIMS = ("host", "vector", "symptom", "structure")
NEW_COLUMNS = ["%s_%s" % (dim, suffix)
               for dim in DIMS for suffix in ("absence", "confidence", "scope")]
ABSENCE_VALUES = {"", "not_curated", "not_characterised", "not_applicable"}
CONFIDENCE_VALUES = {"", "established", "probable", "contested", "unknown"}
SCOPE_VALUES = {"", "species", "genus", "family", "unknown"}
# Pinned export validated in tests/test_no_silent_truncation.py.
EXPECTED_ROWS = 5058

pytestmark = pytest.mark.skipif(
    not (MATRIX.exists() and SUMMARY.exists()),
    reason="coverage audit outputs missing; run python src/tools/coverage_audit/audit_coverage.py",
)


@pytest.fixture(scope="module")
def matrix():
    with open(MATRIX, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        rows = list(reader)
        header = list(reader.fieldnames or [])
    return header, rows


@pytest.fixture(scope="module")
def summary():
    with open(SUMMARY, encoding="utf-8") as fh:
        return json.load(fh)


def _audit_module():
    path = ROOT / "src/tools/coverage_audit" / "audit_coverage.py"
    spec = importlib.util.spec_from_file_location("audit_coverage_under_test", str(path))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_header_appends_12_new_columns(matrix):
    header, _ = matrix
    for column in NEW_COLUMNS:
        assert column in header, "missing new column: %s" % column
    # v3 is a contiguous extension followed by four later export columns.
    trailer = ["vector_resolution", "core_completeness", "curation_density", "ictv_status"]
    assert len(header) == 94 and len(set(header)) == len(header)
    assert header[78:] == NEW_COLUMNS + trailer


def test_row_count_matches_published_edition(matrix):
    _, rows = matrix
    assert len(rows) == EXPECTED_ROWS, "expected %d species rows, got %d" % (
        EXPECTED_ROWS, len(rows))


def test_absence_kind_values_are_legal(matrix):
    _, rows = matrix
    for dim in DIMS:
        observed = {row[dim + "_absence"] for row in rows}
        illegal = observed - ABSENCE_VALUES
        assert not illegal, "%s_absence has illegal values: %r" % (dim, sorted(illegal))
        if dim != "structure":
            assert "not_applicable" not in observed, (
                "not_applicable is reserved for the structure dimension")


def test_confidence_and_scope_values_are_legal(matrix):
    _, rows = matrix
    for dim in DIMS:
        observed_conf = {row[dim + "_confidence"] for row in rows}
        illegal_conf = observed_conf - CONFIDENCE_VALUES
        assert not illegal_conf, "%s_confidence has illegal values: %r" % (
            dim, sorted(illegal_conf))
        observed_scope = {row[dim + "_scope"] for row in rows}
        illegal_scope = observed_scope - SCOPE_VALUES
        assert not illegal_scope, "%s_scope has illegal values: %r" % (
            dim, sorted(illegal_scope))


def test_structure_not_applicable_only_for_non_structure_families(matrix):
    _, rows = matrix
    allowed = {family.lower()
               for family in _audit_module().NON_STRUCTURE_FAMILIES}
    bad = []
    for row in rows:
        if row["structure_absence"] != "not_applicable":
            continue
        family = (row.get("family") or "").strip().lower()
        if family not in allowed:
            bad.append((row.get("ictv_name"), family))
    assert not bad, (
        "structure_absence=not_applicable outside NON_STRUCTURE_FAMILIES: %r"
        % bad[:10])


def test_absence_counts_sum_to_dimension_rows(matrix, summary):
    _, rows = matrix
    counts = summary.get("absence_kind_counts")
    assert isinstance(counts, dict) and counts, "summary missing absence_kind_counts"
    for dim in DIMS:
        assert dim in counts, "absence_kind_counts missing dimension: %s" % dim
        assert sum(counts[dim].values()) == len(rows), (
            "%s absence counts sum to %d, expected %d"
            % (dim, sum(counts[dim].values()), len(rows)))
        expected = Counter(row[dim + "_absence"] for row in rows)
        for value in ABSENCE_VALUES:
            assert counts[dim].get(value, 0) == expected.get(value, 0), (
                "%s absence[%r] count mismatch" % (dim, value))


def test_confidence_counts_sum_to_dimension_rows(matrix, summary):
    _, rows = matrix
    counts = summary.get("confidence_counts")
    assert isinstance(counts, dict) and counts, "summary missing confidence_counts"
    for dim in DIMS:
        assert dim in counts, "confidence_counts missing dimension: %s" % dim
        assert sum(counts[dim].values()) == len(rows), (
            "%s confidence counts sum to %d, expected %d"
            % (dim, sum(counts[dim].values()), len(rows)))
        expected = Counter(row[dim + "_confidence"] for row in rows)
        for value in CONFIDENCE_VALUES:
            assert counts[dim].get(value, 0) == expected.get(value, 0), (
                "%s confidence[%r] count mismatch" % (dim, value))


def test_summary_has_semantics_v3_contract(summary):
    for key in ("absence_kind_counts", "confidence_counts", "semantics_v3"):
        assert key in summary, "summary missing %s" % key
    semantics = summary["semantics_v3"]
    assert semantics.get("version") == "20261122"
    scope_note = semantics.get("scope_note") or ""
    for token in ("not_curated", "not_characterised", "not_applicable"):
        assert token in scope_note, "scope_note must define %s" % token
    assert "缺口" in scope_note and "不适用" in scope_note
    for dim in DIMS:
        assert dim in semantics.get("dimensions", {}), (
            "semantics_v3 missing dimension: %s" % dim)
        definition = semantics["dimensions"][dim]
        assert definition.get("columns") == [
            "%s_absence" % dim, "%s_confidence" % dim, "%s_scope" % dim]
        assert definition.get("decision_order"), (
            "semantics_v3.%s missing decision_order" % dim)
        assert definition.get("conservative_default"), (
            "semantics_v3.%s missing conservative_default" % dim)
        assert definition.get("legacy_relation"), (
            "semantics_v3.%s missing legacy_relation" % dim)


def test_docs_data_matrix_exposes_new_string_fields():
    if not DOC_MATRIX.exists():
        pytest.skip("data/site/coverage_matrix.json not built")
    with open(DOC_MATRIX, encoding="utf-8") as fh:
        rows = json.load(fh)
    assert len(rows) == EXPECTED_ROWS
    sample = rows[0]
    for column in NEW_COLUMNS:
        assert column in sample, "docs matrix missing %s" % column
        assert isinstance(sample[column], str), (
            "docs matrix %s must stay a string field" % column)


def test_docs_data_summary_passes_semantics_through():
    if not DOC_SUMMARY.exists():
        pytest.skip("data/site/coverage_summary.json not built")
    with open(DOC_SUMMARY, encoding="utf-8") as fh:
        payload = json.load(fh)
    for key in ("absence_kind_counts", "confidence_counts", "semantics_v3"):
        assert key in payload, "docs summary missing %s" % key
    assert payload["semantics_v3"].get("scope_note")
