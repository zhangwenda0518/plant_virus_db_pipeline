# -*- coding: utf-8 -*-
"""Guardrails against silent data loss / silent truncation.

Scope is the plant-virus species base defined by ``scripts/plant_scope.py``
(edition-specific count; see the pinned export below).  The tests are read-only: they never rewrite data files.

Run::

    python -m pytest tests/test_no_silent_truncation.py -q

Design notes
------------
* Every file is existence-checked first; when a data snapshot is not present in
  the checkout (e.g. ``data/site/virus_directory.json`` is git-ignored) the test
  skips instead of erroring.
* Internal counters are recomputed from the raw rows/records rather than
  trusting the published ``meta``/``n_*`` fields.
* Any slice/``head``/``most_common`` cap in the builder sources must be listed
  in ``CAP_ALLOWLIST`` with a reason.  A new unlisted cap fails the run.
* Known pre-existing drift is frozen in ``KNOWN_INDEX_MISSING`` so regressions
  (new missing species) fail while the documented stale-index gap is reported.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import warnings
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
import plant_scope  # noqa: E402

# bd4a0cf7a8 had 5,098 rows. Both site exports below are from b102dd7b71,
# before the directory move. Never infer the expected size from the input.
EXPECTED_SPECIES = 5058
SITE_EXPORT_DIGESTS = {
    # 2026-12-26: additive virus_id foreign-key column added (same row set/count).
    "species_crosswalk.tsv": "3012d003edf3292153114f19a8b1737b8ff628d882394148b9b31e1e81631af5",
    "coverage_summary.json": "618c976007cf4166a616e415ce6de89716e56c25406c7394ece357605f528d57",
}
EXPECTED_TAXONOMY_ROWS = 3632
MAX_UNINDEXED_SPECIES = 20

CROSSWALK = DATA / "species_crosswalk.tsv"
TAXONOMY_CROSSWALK = DATA / "plant_virus_taxonomy_crosswalk.tsv"
SEARCH_INDEX = DATA / "global_search_index.json"
VIRUS_DIRECTORY = DATA / "virus_directory.json"
COVERAGE_SUMMARY = DATA / "coverage_summary.json"

# The task names data/site/coverage_audit/out/; the snapshot in this checkout
# lives under data/modules/coverage_audit/out/.  Probe both, first hit wins.
MATRIX_CANDIDATES = (
    DATA / "coverage_audit" / "out" / "coverage_matrix.tsv",
    ROOT / "data/modules/coverage_audit" / "out" / "coverage_matrix.tsv",
)

GAP_COLUMNS = (
    "gap_seq",
    "gap_host",
    "gap_vector",
    "gap_structure",
    "gap_symptom",
    "gap_geo",
    "gap_primer",
    "gap_photo",
    "gap_dpv",
    "gap_literature",
    "gap_meta",
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _skip_missing(*paths: Path) -> None:
    """Skip rather than error when a snapshot is not in the checkout."""
    for path in paths:
        if not Path(path).exists():
            pytest.skip("data file not present in this checkout: %s" % path)


def _matrix_path() -> Path:
    for path in MATRIX_CANDIDATES:
        if path.exists():
            return path
    pytest.skip(
        "coverage matrix not found; probed: %s"
        % ", ".join(str(p) for p in MATRIX_CANDIDATES)
    )


def _read_tsv(path: Path) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).casefold()


def _names(values: Iterable[str]) -> List[str]:
    return [(value or "").strip() for value in values]


def _preview(items: Sequence[str], limit: int = 10) -> str:
    head = list(items)[:limit]
    suffix = " ..." if len(items) > limit else ""
    return ", ".join(head) + suffix


def _record_kind(record: dict) -> str:
    """The index schema uses ``t``; tolerate the documented ``type``/``kind``."""
    return str(record.get("t") or record.get("type") or record.get("kind") or "")


def _report(title: str, lines: Sequence[str]) -> None:
    """Print a loud, non-blocking report and surface it in pytest warnings."""
    if not lines:
        return
    banner = "=" * 78
    print("\n%s\n[SILENT-TRUNCATION REPORT] %s\n%s" % (banner, title, banner))
    for line in lines:
        print("  - " + line)
    warnings.warn(
        "%s: %s" % (title, " | ".join(lines)), UserWarning, stacklevel=2
    )


def _split_names(value: Optional[str]) -> List[str]:
    return [
        part.strip()
        for part in re.split(r"[;|\u3001]", value or "")
        if part.strip()
    ]


# ---------------------------------------------------------------------------
# 1. base species set
# ---------------------------------------------------------------------------


def _assert_pinned_export(path: Path) -> None:
    # Git may check out text files with CRLF on Windows.
    canonical = path.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(canonical).hexdigest()
    assert digest == SITE_EXPORT_DIGESTS[path.name], (
        f"{path.name} is not the b102dd7b71 edition; review provenance before updating its baseline"
    )


@pytest.mark.parametrize("name", sorted(SITE_EXPORT_DIGESTS))
def test_site_export_version(name: str) -> None:
    _assert_pinned_export(DATA / name)


def test_reject_same_count_different_export(tmp_path: Path) -> None:
    other = tmp_path / COVERAGE_SUMMARY.name
    other.write_text(json.dumps({"species_total": EXPECTED_SPECIES}), encoding="utf8")
    with pytest.raises(AssertionError, match="review provenance"):
        _assert_pinned_export(other)


def test_species_crosswalk_is_unique_and_matches_plant_scope() -> None:
    _skip_missing(CROSSWALK)

    rows = _read_tsv(CROSSWALK)
    names = _names(row.get("ictv_name", "") for row in rows)

    assert len(rows) == EXPECTED_SPECIES, (
        "species_crosswalk.tsv has %d data rows, expected %d (plant-scope baseline)"
        % (len(rows), EXPECTED_SPECIES)
    )
    assert all(names), "species_crosswalk.tsv has empty ictv_name at rows: %s" % (
        _preview([str(i + 2) for i, name in enumerate(names) if not name])
    )

    duplicates = sorted(name for name, count in Counter(names).items() if count > 1)
    assert not duplicates, (
        "%d duplicate ictv_name values in species_crosswalk.tsv: %s"
        % (len(duplicates), _preview(duplicates))
    )

    scope = plant_scope.load_scope(force=True)
    counts = scope["counts"]

    assert counts["species"] == EXPECTED_SPECIES, (
        "plant_scope reports %d species, crosswalk has %d rows"
        % (counts["species"], len(rows))
    )
    assert counts["base_crosswalk"] == EXPECTED_SPECIES, (
        "plant_scope base_crosswalk=%d, expected %d"
        % (counts["base_crosswalk"], EXPECTED_SPECIES)
    )
    assert len(scope["species"]) == EXPECTED_SPECIES
    assert counts["excluded_nonplant"] == 0, (
        "plant_scope excluded %d crosswalk names as non-plant: %s"
        % (counts["excluded_nonplant"], _preview(scope["excluded_nonplant"]))
    )

    # internal counters must add up: resolved families + missing taxonomy
    resolved = sum(scope["families"].values())
    missing = counts["taxonomy_missing"]
    assert resolved + missing == EXPECTED_SPECIES, (
        "plant_scope families(%d) + taxonomy_missing(%d) != %d species"
        % (resolved, missing, EXPECTED_SPECIES)
    )
    assert len(scope["families"]) == counts["families"]
    assert len(scope["missing_taxonomy"]) == missing


def test_coverage_matrix_has_exact_crosswalk_species_set() -> None:
    _skip_missing(CROSSWALK)
    matrix_path = _matrix_path()

    crosswalk = _names(
        row.get("ictv_name", "") for row in _read_tsv(CROSSWALK)
    )
    matrix_rows = _read_tsv(matrix_path)
    matrix = _names(row.get("ictv_name", "") for row in matrix_rows)

    duplicates = sorted(name for name, count in Counter(matrix).items() if count > 1)
    assert not duplicates, (
        "coverage_matrix.tsv has %d duplicated ictv_name values: %s"
        % (len(duplicates), _preview(duplicates))
    )

    missing = sorted(set(crosswalk) - set(matrix))
    extra = sorted(set(matrix) - set(crosswalk))

    assert not missing, (
        "%d crosswalk species are missing from %s: %s"
        % (len(missing), matrix_path.relative_to(ROOT).as_posix(), _preview(missing))
    )
    assert not extra, (
        "%d matrix species are not in the crosswalk: %s"
        % (len(extra), _preview(extra))
    )
    assert len(matrix_rows) == len(crosswalk), (
        "coverage_matrix.tsv rows=%d, crosswalk rows=%d"
        % (len(matrix_rows), len(crosswalk))
    )


def test_taxonomy_crosswalk_rows_unique_and_complete() -> None:
    _skip_missing(TAXONOMY_CROSSWALK)

    rows = _read_tsv(TAXONOMY_CROSSWALK)
    species = _names(row.get("Species_ICTV", "") for row in rows)

    assert len(rows) == EXPECTED_TAXONOMY_ROWS, (
        "plant_virus_taxonomy_crosswalk.tsv has %d rows, expected %d"
        % (len(rows), EXPECTED_TAXONOMY_ROWS)
    )
    assert all(species), "empty Species_ICTV at data rows: %s" % _preview(
        [str(i + 2) for i, name in enumerate(species) if not name]
    )

    duplicates = sorted(name for name, count in Counter(species).items() if count > 1)
    assert not duplicates, (
        "%d duplicate Species_ICTV values: %s"
        % (len(duplicates), _preview(duplicates))
    )

    for column in ("Family", "Genus"):
        empty = [
            str(i + 2)
            for i, row in enumerate(rows)
            if not (row.get(column) or "").strip()
        ]
        assert not empty, (
            "%d rows have empty %s (data rows): %s"
            % (len(empty), column, _preview(empty))
        )

    # plant_scope parses the same file; its internal count must match.
    parsed = plant_scope._taxonomy_from_crosswalk()  # noqa: SLF001 - read-only probe
    assert len(parsed) == EXPECTED_TAXONOMY_ROWS, (
        "plant_scope._taxonomy_from_crosswalk() parsed %d rows, file has %d"
        % (len(parsed), len(rows))
    )
    assert set(parsed) == set(species), (
        "plant_scope taxonomy keys differ from Species_ICTV column: %s"
        % _preview(sorted(set(species) - set(parsed)))
    )


# ---------------------------------------------------------------------------
# 2. index self-consistency
# ---------------------------------------------------------------------------


def test_global_search_index_meta_counts_are_self_consistent() -> None:
    _skip_missing(SEARCH_INDEX)

    payload = _load_json(SEARCH_INDEX)
    records = payload["records"]
    meta = payload["meta"]

    assert meta["total"] == len(records), (
        "meta.total=%d but len(records)=%d" % (meta["total"], len(records))
    )

    recomputed = Counter(_record_kind(record) for record in records)
    reported = meta["counts"]

    assert sum(reported.values()) == meta["total"], (
        "sum(meta.counts)=%d != meta.total=%d"
        % (sum(reported.values()), meta["total"])
    )
    assert sum(recomputed.values()) == len(records)

    bad = {
        kind: (count, recomputed.get(kind, 0))
        for kind, count in reported.items()
        if recomputed.get(kind, 0) != count
    }
    assert not bad, (
        "meta.counts disagree with records (reported, recomputed): %s" % bad
    )

    unknown = sorted(set(recomputed) - set(reported))
    assert not unknown, (
        "record kinds present but absent from meta.counts: %s"
        % _preview(unknown)
    )
    assert recomputed.get("virus", 0) == reported.get("virus"), (
        "virus record count %d != meta.counts.virus %d"
        % (recomputed.get("virus", 0), reported.get("virus", 0))
    )

    virus_labels = Counter(
        _norm(str(record.get("n") or ""))
        for record in records
        if _record_kind(record) == "virus"
    )
    duplicate_labels = sorted(
        label for label, count in virus_labels.items() if count > 1 and label
    )
    if duplicate_labels:
        _report(
            "duplicate virus labels",
            [
                "%d labels appear on more than one virus record; search shows "
                "duplicate hits and label-based identity is ambiguous: %s"
                % (len(duplicate_labels), _preview(duplicate_labels, 8))
            ],
        )


def _index_virus_identity() -> Tuple[Set[str], Set[str]]:
    payload = _load_json(SEARCH_INDEX)
    labels: Set[str] = set()
    aliases: Set[str] = set()
    for record in payload["records"]:
        if _record_kind(record) != "virus":
            continue
        labels.add(_norm(str(record.get("n") or "")))
        for alias in record.get("a") or []:
            aliases.add(_norm(str(alias)))
    return labels, aliases


def _crosswalk_missing_from_index() -> List[str]:
    labels, aliases = _index_virus_identity()
    missing: List[str] = []
    for row in _read_tsv(CROSSWALK):
        canonical = (row.get("ictv_name") or "").strip()
        candidates = [canonical] + _split_names(row.get("ncbi_names"))
        if not any(
            (candidate and (_norm(candidate) in labels or _norm(candidate) in aliases))
            for candidate in candidates
        ):
            missing.append(canonical)
    return sorted(missing)


# The 2026-12-16 site export resolves all crosswalk species in the
# search index. Keep the explicit set empty so any future regression fails.
KNOWN_INDEX_MISSING = frozenset()


def test_crosswalk_species_present_in_global_search_index() -> None:
    _skip_missing(CROSSWALK, SEARCH_INDEX)

    missing = _crosswalk_missing_from_index()
    unexpected = sorted(set(missing) - KNOWN_INDEX_MISSING)

    assert not unexpected, (
        "%d crosswalk species are absent from data/site/global_search_index.json "
        "and are NOT in the frozen baseline (silent index loss). First 20: %s"
        % (len(unexpected), _preview(unexpected, 20))
    )

    fixed = sorted(KNOWN_INDEX_MISSING - set(missing))
    if fixed:
        warnings.warn(
            "%d names frozen in KNOWN_INDEX_MISSING now resolve in the index; "
            "please shrink the baseline: %s" % (len(fixed), _preview(fixed, 5)),
            UserWarning,
            stacklevel=2,
        )

    _report(
        "global_search_index coverage",
        [
            "%d/%d crosswalk species have no name/alias match in the index "
            "(frozen baseline: %d)"
            % (len(missing), EXPECTED_SPECIES, len(KNOWN_INDEX_MISSING))
        ],
    )


def test_crosswalk_species_missing_from_index_within_budget() -> None:
    _skip_missing(CROSSWALK, SEARCH_INDEX)

    missing = _crosswalk_missing_from_index()
    assert len(missing) <= MAX_UNINDEXED_SPECIES, (
        "%d crosswalk species are absent from the search index (budget %d). "
        "First 10: %s"
        % (len(missing), MAX_UNINDEXED_SPECIES, _preview(missing))
    )


def test_virus_directory_counts_and_species_resolution() -> None:
    _skip_missing(VIRUS_DIRECTORY)

    payload = _load_json(VIRUS_DIRECTORY)
    species = payload["species"]
    names = _names(record.get("name", "") for record in species)

    assert payload["n_species"] == len(species), (
        "virus_directory n_species=%d but len(species)=%d"
        % (payload["n_species"], len(species))
    )
    assert len(set(names)) == len(names), (
        "virus_directory has %d duplicate species names"
        % (len(names) - len(set(names)))
    )
    assert all(names), "virus_directory has an empty species name"

    distinct_families = len(
        {(record.get("family") or "").strip() for record in species}
        - {""}
    )
    assert payload["n_families"] == distinct_families, (
        "virus_directory n_families=%d but %d distinct non-empty families"
        % (payload["n_families"], distinct_families)
    )

    if "n_genera" in payload:
        distinct_genera = len(
            {(record.get("genus") or "").strip() for record in species} - {""}
        )
        assert payload["n_genera"] == distinct_genera, (
            "virus_directory n_genera=%d but %d distinct non-empty genera"
            % (payload["n_genera"], distinct_genera)
        )

    scope = plant_scope.plant_species()
    unresolved = [name for name in names if name not in scope]
    assert not unresolved, (
        "%d virus_directory species do not resolve to the plant crosswalk "
        "(taxonomy_missing is allowed, out-of-scope names are not). First 10: %s"
        % (len(unresolved), _preview(unresolved))
    )
    assert len(names) <= EXPECTED_SPECIES

    if COVERAGE_SUMMARY.exists():
        summary = _load_json(COVERAGE_SUMMARY)
        if "plant_scope_true" in summary:
            assert summary["plant_scope_true"] == payload["n_species"], (
                "coverage_summary plant_scope_true=%d but virus_directory "
                "n_species=%d" % (summary["plant_scope_true"], payload["n_species"])
            )


def test_coverage_summary_gap_counts_recompute_from_matrix() -> None:
    _skip_missing(COVERAGE_SUMMARY)
    matrix_path = _matrix_path()

    summary = _load_json(COVERAGE_SUMMARY)
    rows = _read_tsv(matrix_path)
    columns = set(rows[0]) if rows else set()

    assert summary["species_total"] == EXPECTED_SPECIES, (
        "coverage_summary species_total=%d, expected %d"
        % (summary["species_total"], EXPECTED_SPECIES)
    )
    assert summary["species_total"] == len(rows), (
        "coverage_summary species_total=%d but matrix rows=%d"
        % (summary["species_total"], len(rows))
    )
    if "matrix_rows" in summary:
        assert summary["matrix_rows"] == len(rows), (
            "coverage_summary matrix_rows=%d but matrix rows=%d"
            % (summary["matrix_rows"], len(rows))
        )

    mismatches: List[str] = []
    reported_gaps = summary.get("gap_counts") or {}
    for column in GAP_COLUMNS:
        if column not in columns:
            continue
        recomputed = sum(
            1 for row in rows if (row.get(column) or "").strip() == "1"
        )
        reported = reported_gaps.get(column)
        if reported is None:
            mismatches.append("%s: reported=<missing>, recomputed=%d" % (column, recomputed))
        elif reported != recomputed:
            mismatches.append(
                "%s: reported=%d, recomputed=%d" % (column, reported, recomputed)
            )
    assert not mismatches, (
        "coverage_summary.json gap counts disagree with %s: %s"
        % (matrix_path.relative_to(ROOT).as_posix(), "; ".join(mismatches))
    )

    # Every published gap_* key that is materialised in the matrix must match.
    for column, reported in reported_gaps.items():
        if column not in columns:
            continue
        recomputed = sum(
            1 for row in rows if (row.get(column) or "").strip() == "1"
        )
        assert reported == recomputed, (
            "%s: summary=%d, matrix recomputed=%d"
            % (column, reported, recomputed)
        )

    # gap_symptom is requested by the integrity spec but not published as a
    # gap_counts key; derive it from has_symptom and report the omission.
    has_symptom = sum(
        1 for row in rows if (row.get("has_symptom") or "").strip() == "1"
    )
    if "has_symptom" in summary:
        assert summary["has_symptom"] == has_symptom, (
            "coverage_summary has_symptom=%d, matrix has_symptom=1 rows=%d"
            % (summary["has_symptom"], has_symptom)
        )
    derived_gap_symptom = len(rows) - has_symptom
    if "gap_symptom" in columns:
        recomputed = sum(
            1 for row in rows if (row.get("gap_symptom") or "").strip() == "1"
        )
        assert derived_gap_symptom == recomputed
    if "gap_symptom" not in reported_gaps:
        _report(
            "coverage_summary gap_symptom",
            [
                "gap_counts has no gap_symptom key; derived from matrix "
                "has_symptom=0 -> %d species. Consumers cannot read this gap "
                "from coverage_summary.json." % derived_gap_symptom
            ],
        )


# ---------------------------------------------------------------------------
# 3. site pages / sitemaps (probe first, never hard-code absent paths)
# ---------------------------------------------------------------------------

PAGE_DIR_NAMES = frozenset({"species", "virus", "viruses", "viroids"})
# Slugs that are explicitly allowed to have no per-species page.
PAGE_EXCEPTIONS = frozenset({"unassigned"})


def _page_dirs(max_depth: int = 2) -> List[Path]:
    docs = ROOT / "src/web/site"
    if not docs.is_dir():
        return []
    found: List[Path] = []
    for dirpath, dirnames, _filenames in os.walk(docs):
        current = Path(dirpath)
        rel = current.relative_to(docs)
        if len(rel.parts) >= max_depth:
            dirnames[:] = []
        if rel.parts and rel.parts[-1].lower() in PAGE_DIR_NAMES:
            found.append(current)
    return found


def test_site_pages_cover_crosswalk_when_present() -> None:
    docs = ROOT / "src/web/site"
    if not docs.is_dir():
        pytest.skip("src/web/site/ not present in this checkout")

    page_dirs = _page_dirs()
    if not page_dirs:
        pytest.skip(
            "no species/virus page directory under src/web/site/ (maxdepth 2); "
            "site renders virus records client-side from data JSON"
        )

    # A directory whose only HTML is an index stub/redirect is not a page set.
    real_page_dirs = []
    for directory in page_dirs:
        pages = [
            path
            for path in directory.rglob("*.html")
            if path.name.lower() != "index.html"
        ]
        if pages:
            real_page_dirs.append((directory, pages))

    if not real_page_dirs:
        listing = ", ".join(
            "%s (only index.html)" % d.relative_to(ROOT).as_posix()
            for d in page_dirs
        )
        pytest.skip(
            "no per-species static pages found; probed: %s. "
            "src/web/site/viruses/index.html is a redirect stub to /reference/." % listing
        )

    _skip_missing(CROSSWALK)
    expected = {
        plant_scope.slugify(row.get("ictv_name", ""))
        for row in _read_tsv(CROSSWALK)
        if (row.get("ictv_name") or "").strip()
    }

    page_ids: Set[str] = set()
    for directory, pages in real_page_dirs:
        for path in pages:
            rel = path.relative_to(directory)
            if path.name.lower() == "index.html" and len(rel.parts) > 1:
                page_ids.add(rel.parts[0])
            else:
                page_ids.add(path.stem)

    missing = sorted(expected - page_ids - PAGE_EXCEPTIONS)
    assert not missing, (
        "%d crosswalk species have no static page under %s. First 10: %s"
        % (
            len(missing),
            ", ".join(d.relative_to(ROOT).as_posix() for d, _ in real_page_dirs),
            _preview(missing),
        )
    )


def test_sitemaps_parse_and_have_unique_urls() -> None:
    sitemaps = [
        path
        for path in (ROOT / "src/web/site" / "sitemap.xml", ROOT / "src/web/site" / "relations" / "sitemap-entities.xml")
        if path.exists()
    ]
    if not sitemaps:
        pytest.skip("no sitemap files under src/web/site/")

    lines: List[str] = []
    for path in sitemaps:
        root = ET.parse(path).getroot()
        locs = [
            (element.text or "").strip()
            for element in root.iter()
            if element.tag.endswith("loc")
        ]
        assert locs, "%s contains no <loc> entries" % path.relative_to(ROOT).as_posix()

        duplicates = sorted(loc for loc, count in Counter(locs).items() if count > 1)
        assert not duplicates, (
            "%s has %d duplicate <loc> entries: %s"
            % (path.relative_to(ROOT).as_posix(), len(duplicates), _preview(duplicates))
        )

        virus_urls = [
            loc for loc in locs if re.search(r"/(?:virus|viruses|species)/", loc)
        ]
        lines.append(
            "%s: %d urls, %d virus/species urls"
            % (path.relative_to(ROOT).as_posix(), len(locs), len(virus_urls))
        )
        if not virus_urls:
            warnings.warn(
                "%s enumerates no per-species URLs (site is client-rendered); "
                "sitemap cannot prove page coverage"
                % path.relative_to(ROOT).as_posix(),
                UserWarning,
                stacklevel=2,
            )

    print("\nSITEMAP REPORT: " + "; ".join(lines))


# ---------------------------------------------------------------------------
# 4. silent truncation caps in builder sources
# ---------------------------------------------------------------------------

CAP_PATTERN = re.compile(
    r"\[\s*:\s*(?P<slice>\d+)\s*\]"
    r"|head\(\s*(?P<head>\d+)\s*\)"
    r"|most_common\(\s*(?P<most>\d+)\s*\)"
    r"|iloc\[\s*:\s*(?P<iloc>\d+)\s*\]"
    r"|nlargest\(\s*(?P<nlargest>\d+)"
)

# Every cap that has been reviewed.  Format: "repo/relative/path.py:line".
# New caps MUST be added here with a reason or the test fails.
CAP_ALLOWLIST: Dict[str, str] = {
    "scripts/build_agent_regression_pack.py:238": "Markdown table preview rows only; full records stay in the pack JSONL",
    "scripts/build_home_showcase.py:521": "Slug/asset filename shortening only; path collision guarded by hash",
    "scripts/build_home_showcase.py:522": "8-hex filename hash fragment only; not data truncation",
    "scripts/build_data_atlas.py:310": "Atlas chart head; remaining categories retained in tail",
    "scripts/build_data_atlas.py:564": "Atlas chart head; remaining categories retained in tail",
    "scripts/build_overview.py:50": "Single-byte marker check, not a row limit",
    "scripts/build_overview.py:503": "Ranked overview panel only; not a source collection",
    "scripts/build_overview.py:758": "Ranked overview panel only; not a source collection",
    "scripts/build_overview.py:883": "Ranked overview panel only; not a source collection",
    "scripts/build_overview.py:1178": "Ranked overview panel only; not a source collection",
    "scripts/build_protein_accounting.py:42": "Single-byte marker check, not a row limit",
    "scripts/build_static_manifest.py:195": "Diagnostic preview, not the error count",
    "scripts/build_statistics.py:481": "Ranked usage chart or top-list only, not raw event totals",
    "scripts/build_statistics.py:493": "Ranked usage chart or top-list only, not raw event totals",
    "scripts/build_statistics.py:543": "Ranked usage chart or top-list only, not raw event totals",
    "scripts/build_symptom_tasklist.py:118": "Console preview after writing the full report",
    "scripts/build_symptom_tasklist.py:119": "Console preview after writing the full report",
    "src/web/api_gateway/app.py:483": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "src/web/api_gateway/app.py:695": "structure summary diagnostic alias preview; counts cover all matches",
    "src/web/api_gateway/app.py:721": "structure summary diagnostic alias preview; counts cover all matches",
    "src/web/api_gateway/app.py:723": "structure summary species preview; counts cover all matches",
    "src/web/api_gateway/app.py:568": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "src/web/api_gateway/app.py:2879": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "src/web/api_gateway/mcp_server.py:97": "MCP error detail trimmed to 300 chars; diagnostic text only",
    "src/web/api_gateway/mcp_server.py:115": "MCP error detail trimmed to 300 chars; diagnostic text only",
    "src/web/api_gateway/mcp_server.py:147": "MCP error detail trimmed to 300 chars; diagnostic text only",
    "src/web/api_gateway/mcp_test.py:58": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/mcp_test.py:72": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/mcp_test.py:86": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/mcp_test.py:98": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/mcp_test.py:109": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/mcp_test.py:115": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/openapi.py:111": "OpenAPI summary trimmed to 150 chars; the full description is kept in the same operation",
    "src/web/api_gateway/openapi.py:144": "OpenAPI summary trimmed to 150 chars; the full description is kept in the same operation",
    "src/web/api_gateway/openapi.py:167": "OpenAPI summary trimmed to 150 chars; the full description is kept in the same operation",
    "src/web/api_gateway/smoke_test.py:71": "test harness diagnostic output; no data emitted",
    "src/web/api_gateway/store.py:67": "search query tokens capped at 8; extra tokens are silently dropped (query side, reported)",
    "src/web/api_gateway/test_virus360.py:43": "test-only failure-message preview str(sib[:3]); diagnostic text, no collection emitted",
    "src/web/api_gateway/test_virus360.py:69": "test log preview trimmed to 80 chars",
    "src/web/api_gateway/test_virus360.py:90": "test result print trimmed to 60 chars; console output only",
    "src/web/api_gateway/virus360.py:414": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:417": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:421": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:451": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:526": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:533": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:534": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:535": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:545": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:579": "virus profile preview capped for display; the underlying count stays in the payload",
    "src/web/api_gateway/virus360.py:583": "virus profile preview capped for display; the underlying count stays in the payload",
    "scripts/build_content_history.py:63": "hash/identifier prefix; fixed-length key, not a data collection",
    "scripts/build_differential_lexicon.py:58": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:166": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:264": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:271": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:272": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:307": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:309": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:352": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:353": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:354": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:358": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_gap_supplement.py:360": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_global_index.py:448": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:715": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:717": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:784": "modal value via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:788": "modal value via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:789": "modal value via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:802": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:833": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:889": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:924": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:932": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:947": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:949": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:958": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:979": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:1058": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:1073": "portal alias list capped for display; records[].a has no total field (reported by the index audit)",
    "scripts/build_global_index.py:1350": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_global_index.py:1383": "portal index display cap; no data collection emitted without a total field",
    "scripts/build_home_showcase.py:76": "home showcase display cap; the source JSON keeps the full series",
    "scripts/build_home_showcase.py:161": "home showcase display cap; the source JSON keeps the full series",
    "scripts/build_home_showcase.py:400": "home showcase display cap; the source JSON keeps the full series",
    "scripts/build_insight_pages.py:264": "evidence value/quote trimmed to 240 chars for page display; source JSON keeps full text",
    "scripts/build_insight_pages.py:305": "10-char evidence id prefix; identifier, not truncation",
    "scripts/build_literature_backfill.py:230": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:364": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:399": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:783": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:825": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:882": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:883": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:948": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_literature_backfill.py:950": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_pvdcdb_diseases.py:95": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_pvdcdb_diseases.py:96": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_pvdcdb_diseases.py:151": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_rag_supplement.py:83": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_rag_supplement.py:84": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_rag_supplement.py:85": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_rag_supplement.py:89": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_rag_supplement.py:91": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_reference_taxonomy.py:135": "modal VMR path per species via most_common(1); aggregation, not truncation",
    "scripts/build_reference_taxonomy.py:156": "modal VMR path per unclassified family via most_common(1); aggregation",
    "scripts/build_reference_taxonomy.py:163": "modal VMR path per family via most_common(1); aggregation",
    "scripts/build_static_api.py:408": "SystemExit message lists first 5 matrix-missing species; diagnostic text only",
    "scripts/build_static_api.py:726": "console build report prints top-5 families; console output only",
    "scripts/build_symptom_records.py:184": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:191": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:206": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:215": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:226": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:505": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_symptom_records.py:558": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_kb.py:270": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:294": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:313": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:317": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:435": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:439": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:717": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:754": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:826": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:827": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:847": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:854": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:869": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:892": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:1002": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:1006": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_kb.py:1010": "taxonomy KB display/identifier cap; no data collection emitted without totals",
    "scripts/build_taxa_species.py:192": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:225": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:237": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:238": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:763": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:810": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_taxa_species.py:811": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virion_svg.py:394": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virion_svg.py:690": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virion_svg.py:706": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virion_svg.py:719": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virion_svg.py:734": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:165": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:190": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:191": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:219": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:220": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:222": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:309": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_ai_guide.py:422": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_directory.py:154": "host examples per species capped at 3; host_count is published as the total",
    "scripts/build_virus_directory.py:208": "modal molecule type via most_common(1); aggregation",
    "scripts/build_virus_directory.py:209": "modal topology via most_common(1); aggregation",
    "scripts/build_virus_directory.py:316": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_directory.py:331": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_directory.py:335": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:582": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:588": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:597": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:622": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:636": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:648": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:672": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:1527": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:1636": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
    "scripts/build_virus_evidence.py:1912": "display/aggregation cap reviewed 2026-12-09; no collection emitted without totals",
}

# Fingerprint of every registered cap line, used only to survive line-number
# drift (concurrent edits / reformatting).  A cap whose code text is not in
# this map is new and fails the test.  Keep in sync with CAP_ALLOWLIST.
CAP_LINE_SNIPPETS: Dict[str, str] = {
    "scripts/build_agent_regression_pack.py:238": "for i, row in enumerate(picked[:8], start=1):",
    "scripts/build_home_showcase.py:521": "stem = re.sub(r\"[^A-Za-z0-9._-]+\", \"_\", src.stem)[:60]",
    "scripts/build_home_showcase.py:522": "digest = hashlib.sha1(src_rel.encode(\"utf-8\")).hexdigest()[:8]",
    "scripts/build_data_atlas.py:310": "top = items[:11]",
    "scripts/build_data_atlas.py:564": "keep = rose_items[:5]",
    "scripts/build_overview.py:50": "if line[:1] == b\">\":",
    "scripts/build_overview.py:503": "items = agg.most_common(12)",
    "scripts/build_overview.py:758": "top = sorted(rows, key=lambda r: -(r.get(\"n_entries\") or 0))[:12]",
    "scripts/build_overview.py:883": "items = c.most_common(12)",
    "scripts/build_overview.py:1178": "top = [s for s, _ in totals.most_common(10)]",
    "scripts/build_protein_accounting.py:42": "return sum(1 for ln in f if ln[:1] == b\">\")",
    "scripts/build_static_manifest.py:195": "for e in errors[:50]:",
    "scripts/build_statistics.py:481": "for service in ranked[:4]:",
    "scripts/build_statistics.py:493": "for service in ranked[:5]",
    "scripts/build_statistics.py:543": "top = top[:10]",
    "scripts/build_symptom_tasklist.py:118": "for q in queue[:10]:",
    "scripts/build_symptom_tasklist.py:119": "print(f\" {q['virus'][:40]:40s} mentions={q['mentions']:3d} {Path(q['body_path']).name[:52]}\")",
    "src/web/api_gateway/app.py:483": "return _err(500, 'virus360 module unavailable: %s' % str(e)[:80])",
    "src/web/api_gateway/app.py:695": "query=qname, aliases=sorted(aliases)[:20])",
    "src/web/api_gateway/app.py:721": "'data': {'query': qname, 'aliases': sorted(aliases)[:20],",
    "src/web/api_gateway/app.py:723": "'species': entries[:40], 'proteins': rows}})",
    "src/web/api_gateway/app.py:568": "return _err(404, 'family not found: %s' % family, suggestions=matches[:10])",
    "src/web/api_gateway/app.py:2879": "'hosts': hosts[:500],",
    "src/web/api_gateway/mcp_server.py:97": "raise RuntimeError('HTTP %s from %s: %s' % (r.status_code, url, r.text[:300]))",
    "src/web/api_gateway/mcp_server.py:115": "raise RuntimeError('HTTP %s from %s: %s' % (r.status_code, url, r.text[:300]))",
    "src/web/api_gateway/mcp_server.py:147": "detail = ' '.join(str(detail).split())[:300]",
    "src/web/api_gateway/mcp_test.py:58": "print('%-4s %-34s %s' % ('ok' if ok else 'FAIL', label, detail[:120].replace('\\n', ' ')))",
    "src/web/api_gateway/mcp_test.py:72": "print('instructions:', info.instructions.splitlines()[0][:100])",
    "src/web/api_gateway/mcp_test.py:86": "_check(name, len(text) > 20 and not res.isError, text[:120])",
    "src/web/api_gateway/mcp_test.py:98": "_check(uri, len(text) > 20, text[:120])",
    "src/web/api_gateway/mcp_test.py:109": "_check('prompt:' + name, len(text) > 40, text[:120])",
    "src/web/api_gateway/mcp_test.py:115": "_check('error-path', res.isError, res.content[0].text[:100])",
    "src/web/api_gateway/openapi.py:111": "'summary': (ds.get('description') or '')[:150],",
    "src/web/api_gateway/openapi.py:144": "'summary': desc[:150],",
    "src/web/api_gateway/openapi.py:167": "'summary': desc[:150],",
    "src/web/api_gateway/smoke_test.py:71": "detail = body[:160].decode('utf-8', 'replace')",
    "src/web/api_gateway/store.py:67": "return terms[:8]",
    "src/web/api_gateway/test_virus360.py:43": "check(\"no sibling species in species needles\", not sib, str(sib[:3]))",
    "src/web/api_gateway/test_virus360.py:69": "str(prof.get(\"satellites_excluded\"))[:80])",
    "src/web/api_gateway/test_virus360.py:90": "print(\"%-4s %s %s\" % (\"PASS\" if ok else \"FAIL\", name, detail[:60]))",
    "src/web/api_gateway/virus360.py:414": "\"answer\": (kd.get(\"answer\") or \"\")[:1600],",
    "src/web/api_gateway/virus360.py:417": "for s0 in (kd.get(\"sources\") or [])[:8]],",
    "src/web/api_gateway/virus360.py:421": "knowledge_box[\"err\"] = str(e)[:100]",
    "src/web/api_gateway/virus360.py:451": "\"host_list\": (hr.get(\"Host_List\") or \"\")[:600],",
    "src/web/api_gateway/virus360.py:526": "for r in vs[:5]]}",
    "src/web/api_gateway/virus360.py:533": "\"symptoms\": (r.get(\"symptoms\") or \"\")[:120]}",
    "src/web/api_gateway/virus360.py:534": "for r in sym[:6]]}",
    "src/web/api_gateway/virus360.py:535": "for r in sym[:60]:",
    "src/web/api_gateway/virus360.py:545": "for r in ph[:5]]}",
    "src/web/api_gateway/virus360.py:579": "S[\"papers\"] = {\"mentions\": len(pap), \"titles\": pap[:8]}",
    "src/web/api_gateway/virus360.py:583": "for k in related_n[:60]:",
    "scripts/build_content_history.py:63": "\"short\": sha[:8],",
    "scripts/build_differential_lexicon.py:58": "\"hosts\": (src.get(\"hosts\") or [])[:500],",
    "scripts/build_gap_supplement.py:166": "s = s[:257] + \"...\"",
    "scripts/build_gap_supplement.py:264": "hosts = extract_hosts(host_text, host_set, host_genera)[:12]",
    "scripts/build_gap_supplement.py:271": "\"symptoms\": sym[:12],",
    "scripts/build_gap_supplement.py:272": "\"parts\": tis[:8],",
    "scripts/build_gap_supplement.py:307": "return {\"error\": str(last_exc)[:160]}",
    "scripts/build_gap_supplement.py:309": "return {\"error\": str(exc)[:160]}",
    "scripts/build_gap_supplement.py:352": "\"hosts\": hosts[:8],",
    "scripts/build_gap_supplement.py:353": "\"symptoms\": sym[:10],",
    "scripts/build_gap_supplement.py:354": "\"parts\": tis[:6],",
    "scripts/build_gap_supplement.py:358": "\"urls\": urls[:3],",
    "scripts/build_gap_supplement.py:360": "\"quotes\": quotes[:2],",
    "scripts/build_global_index.py:448": "top = \"; \".join(f\"{k}({v})\" for k, v in miss.most_common(8))",
    "scripts/build_global_index.py:715": "year = r.get(\"year\") or (r.get(\"pub_date\") or \"\")[:4]",
    "scripts/build_global_index.py:717": "self.records.append({\"t\": \"paper\", \"n\": title[:150], \"s\": sub, \"u\": \"/literature/\"})",
    "scripts/build_global_index.py:784": "ncbi_full = info[\"ncbi\"].most_common(1)[0][0] if info[\"ncbi\"] else \"\"",
    "scripts/build_global_index.py:788": "fam = info[\"fam\"].most_common(1)[0][0] if info[\"fam\"] else \"\"",
    "scripts/build_global_index.py:789": "gen = info[\"gen\"].most_common(1)[0][0] if info[\"gen\"] else \"\"",
    "scripts/build_global_index.py:802": "hosts = sorted(info[\"hosts\"], key=len)[:2]",
    "scripts/build_global_index.py:833": "rec[\"a\"] = aliases[:8]",
    "scripts/build_global_index.py:889": "rec[\"a\"] = aliases[:8]",
    "scripts/build_global_index.py:924": "sub.append(\"symptoms: \" + \", \".join(symptoms[:4]))",
    "scripts/build_global_index.py:932": "rec[\"a\"] = viruses[:10]",
    "scripts/build_global_index.py:947": "url = f\"/alerts/?q={quote(virus or title[:80])}\"",
    "scripts/build_global_index.py:949": "\"t\": \"outbreak\", \"n\": title[:180],",
    "scripts/build_global_index.py:958": "rec[\"a\"] = aliases[:6]",
    "scripts/build_global_index.py:979": "rec[\"a\"] = aliases[:4]",
    "scripts/build_global_index.py:1058": "srcs.append(\"PDB \" + \",\".join(pdb[:3]))",
    "scripts/build_global_index.py:1073": "rec[\"a\"] = aliases[:6]",
    "scripts/build_global_index.py:1350": "\"warnings\": self.warnings[:40],",
    "scripts/build_global_index.py:1383": "for w in self.warnings[:40]:",
    "scripts/build_home_showcase.py:76": "cut = text[:140]",
    "scripts/build_home_showcase.py:161": "head = path.read_text(encoding=\"utf-8\", errors=\"replace\")[:20000]",
    "scripts/build_home_showcase.py:400": "\"top\": [[p[\"label\"], p[\"count\"]] for p in points[:5]],",
    "scripts/build_insight_pages.py:264": "norm(rec.get(\"value\"))[:240], norm(rec.get(\"source_url\")), norm(rec.get(\"quote\"))[:240],",
    "scripts/build_insight_pages.py:305": "rec[\"id\"] = \"PVE-\" + evidence_key(rec)[:10].upper()",
    "scripts/build_literature_backfill.py:230": "return names[:8]",
    "scripts/build_literature_backfill.py:364": "key = hashlib.sha1(\"\\n\".join(sorted(accessions)).encode()).hexdigest()[:16]",
    "scripts/build_literature_backfill.py:399": "key = hashlib.sha1(\"\\n\".join(sorted(slugs)).encode()).hexdigest()[:16]",
    "scripts/build_literature_backfill.py:783": "for r in rows[:50]],",
    "scripts/build_literature_backfill.py:825": "\"ambiguous_ref_rows\": skipped_rows[:50],",
    "scripts/build_literature_backfill.py:882": "\"pmids\": [x[\"pmid\"] for x in rows if x.get(\"pmid\")][:50],",
    "scripts/build_literature_backfill.py:883": "\"dois\": [x[\"doi\"] for x in rows if x.get(\"doi\")][:50],",
    "scripts/build_literature_backfill.py:948": "key=lambda kv: -kv[1][\"counts\"][\"merged\"])[:30]:",
    "scripts/build_literature_backfill.py:950": "title = (top.get(\"title\") or \"\").replace(\"|\", \"\\\\|\")[:90]",
    "scripts/build_pvdcdb_diseases.py:95": "\"v\": vs[:4],",
    "scripts/build_pvdcdb_diseases.py:96": "\"s\": ss[:4],",
    "scripts/build_pvdcdb_diseases.py:151": "keep[\"alt\"] = alt[:4]",
    "scripts/build_rag_supplement.py:83": "\"hosts\": hosts[:8],",
    "scripts/build_rag_supplement.py:84": "\"symptoms\": sym[:10],",
    "scripts/build_rag_supplement.py:85": "\"parts\": tis[:6],",
    "scripts/build_rag_supplement.py:89": "\"urls\": urls[:3],",
    "scripts/build_rag_supplement.py:91": "\"quotes\": quotes[:2],",
    "scripts/build_reference_taxonomy.py:135": "species_paths[species] = counter.most_common(1)[0][0]",
    "scripts/build_reference_taxonomy.py:156": "path = list(base.most_common(1)[0][0])",
    "scripts/build_reference_taxonomy.py:163": "return base.most_common(1)[0][0]",
    "scripts/build_static_api.py:408": "% (len(missing_matrix), sorted(missing_matrix)[:5])",
    "scripts/build_static_api.py:726": "top = sorted(scope[\"families\"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]",
    "scripts/build_symptom_records.py:184": "\"q\": (r.get(\"quote\") or \"\").strip()[:120],",
    "scripts/build_symptom_records.py:191": "\"q\": (r.get(\"caption\") or \"\").strip()[:120]})",
    "scripts/build_symptom_records.py:206": "\"q\": (e.get(\"sentence\") or \"\").strip()[:120],",
    "scripts/build_symptom_records.py:215": "\"q\": (r.get(\"caption\") or \"\").strip()[:120]})",
    "scripts/build_symptom_records.py:226": "\"q\": (r.get(\"caption\") or \"\").strip()[:120]}",
    "scripts/build_symptom_records.py:505": "key=lambda h: (-host_pop.get(h.lower(), 0), h.lower()))[:12]",
    "scripts/build_symptom_records.py:558": "base[\"refs\"] = refs[:3]",
    "scripts/build_taxa_kb.py:270": "for sibling in list(node.parent.next_siblings)[:4] + list(node.parent.previous_siblings)[:4]:",
    "scripts/build_taxa_kb.py:294": "\"caption\": caption[:1200],",
    "scripts/build_taxa_kb.py:313": "posted = match.group(1).strip()[:160]",
    "scripts/build_taxa_kb.py:317": "edited = match.group(1).strip()[:200]",
    "scripts/build_taxa_kb.py:435": "posted = match.group(1).strip()[:160]",
    "scripts/build_taxa_kb.py:439": "edited = match.group(1).strip()[:200]",
    "scripts/build_taxa_kb.py:717": "top = [{\"name\": name, \"count\": count} for name, count in counter.most_common(12)]",
    "scripts/build_taxa_kb.py:754": "top = [{\"iso3\": iso, \"count\": count} for iso, count in counter.most_common(12)]",
    "scripts/build_taxa_kb.py:826": "Path(urllib.parse.urlparse(url).path).stem)[:60] or \"fig\"",
    "scripts/build_taxa_kb.py:827": "cached_target = out_dir / (stem + \"_\" + digest[:8] + \".webp\")",
    "scripts/build_taxa_kb.py:847": "fig[\"error\"] = str(exc)[:160]",
    "scripts/build_taxa_kb.py:854": "Path(urllib.parse.urlparse(url).path).stem)[:60] or \"fig\"",
    "scripts/build_taxa_kb.py:869": "target = out_dir / (stem + \"_\" + digest[:8] + \".webp\")",
    "scripts/build_taxa_kb.py:892": "target = out_dir / (stem + \"_\" + digest[:8] + suffix)",
    "scripts/build_taxa_kb.py:1002": "(i, len(bases), base[:36]))",
    "scripts/build_taxa_kb.py:1006": "(i, len(bases), base[:36], len(parsed[\"sections\"]),",
    "scripts/build_taxa_kb.py:1010": "print(\"[%2d/%d] family %-36s unavailable\" % (i, len(bases), base[:36]))",
    "scripts/build_taxa_species.py:192": "return parts[1][:1].islower()",
    "scripts/build_taxa_species.py:225": "1 if name[:1].isupper() else 0,",
    "scripts/build_taxa_species.py:237": "if name[:1].islower():",
    "scripts/build_taxa_species.py:238": "return name[:1].upper() + name[1:]",
    "scripts/build_taxa_species.py:763": "\"other_names\": list(eppo_entry.get(\"other_names\") or [])[:20],",
    "scripts/build_taxa_species.py:810": "\"ictv_all\": ictv_all[:8],",
    "scripts/build_taxa_species.py:811": "\"ncbi_all\": ncbi_all[:8],",
    "scripts/build_virion_svg.py:394": "return present.most_common(1)[0][0] if present else \"RNA\"",
    "scripts/build_virion_svg.py:690": "for key, count in counter.most_common(10)]",
    "scripts/build_virion_svg.py:706": "\"count\": count} for key, count in unassigned_routes.most_common(10)",
    "scripts/build_virion_svg.py:719": "for iso, count in counter.most_common(10)]",
    "scripts/build_virion_svg.py:734": "for iso, count in unassigned_countries.most_common(10)],",
    "scripts/build_virus_ai_guide.py:165": "for item in countries[:5]:",
    "scripts/build_virus_ai_guide.py:190": "\", \".join((vectors.get(\"modes\") or [])[:4]) or \"—\",",
    "scripts/build_virus_ai_guide.py:191": "\", \".join((vectors.get(\"routes\") or [])[:4]) or \"—\"),",
    "scripts/build_virus_ai_guide.py:219": "\"、\".join((vectors.get(\"modes\") or [])[:4]) or \"—\",",
    "scripts/build_virus_ai_guide.py:220": "\"、\".join((vectors.get(\"routes\") or [])[:4]) or \"—\")",
    "scripts/build_virus_ai_guide.py:222": "for item in countries[:5]:",
    "scripts/build_virus_ai_guide.py:309": "\"text\": (source.get(\"text\") or \"\")[:600],",
    "scripts/build_virus_ai_guide.py:422": "\"data_version\": (ai or {}).get(\"data_version\") or b.get(\"generated\", \"\")[:10],",
    "scripts/build_virus_directory.py:154": "rec = {\"host_range\": (r.get(\"Host_Range\") or \"\").strip(), \"examples\": hosts[:3]}",
    "scripts/build_virus_directory.py:208": "\"molecule\": mol[key].most_common(1)[0][0] if mol[key] else \"\",",
    "scripts/build_virus_directory.py:209": "\"topology\": topo[key].most_common(1)[0][0] if topo[key] else \"\",",
    "scripts/build_virus_directory.py:316": "aliases = aliases[:6]",
    "scripts/build_virus_directory.py:331": "\"countries_top\": [{\"iso3\": k, \"count\": v} for k, v in country_top.get(key, Counter()).most_common(5)],",
    "scripts/build_virus_directory.py:335": "\"host_examples\": (h.get(\"examples\") or [])[:3],",
    "scripts/build_virus_evidence.py:582": "for row in host_rows[:15]",
    "scripts/build_virus_evidence.py:588": "for row in (vectors_raw.get(\"rows\") or [])[:15]:",
    "scripts/build_virus_evidence.py:597": "item[\"example_hosts\"] = list(row.get(\"hosts\") or [])[:8]",
    "scripts/build_virus_evidence.py:622": "for row in symptom_rows[:12]",
    "scripts/build_virus_evidence.py:636": "for item in (control_raw.get(\"strategies\") or [])[:12]:",
    "scripts/build_virus_evidence.py:648": "for item in (control_raw.get(\"records\") or [])[:8]:",
    "scripts/build_virus_evidence.py:672": "for item in (detection_raw.get(\"records\") or [])[:8]:",
    "scripts/build_virus_evidence.py:1527": "+ \", \".join(related_vmr_species[:8])",
    "scripts/build_virus_evidence.py:1636": "f\"{len(ambiguous_names)} claim row(s) were skipped because the virus name is not unique to this slug: {', '.join(list(ambiguous_names)[:8])}.\",",
    "scripts/build_virus_evidence.py:1912": "\"ambiguous_names_skipped\": ambiguous[:25],",
}


def _code_key(line: str) -> str:
    return re.sub(r"\s+", " ", (line or "").strip())


def _registered_cap_keys(
    found: Dict[str, str]
) -> Tuple[Set[str], List[str], Set[str]]:
    """Match found caps to the allowlist, tolerating pure line-number drift.

    A cap is considered registered when its ``path:line`` key is in
    ``CAP_ALLOWLIST``, and the snippet matches, or when the same path registered the exact same
    code text at a different line (edit above/below it).  Anything else is a
    new cap and must be reviewed.

    Returns ``(registered_keys, shift_notes, consumed_allowlist_keys)``.
    """
    registered = {key for key in found if key in CAP_ALLOWLIST
                  and _code_key(found[key]) == CAP_LINE_SNIPPETS[key]}
    exact = registered.copy()
    shifted: List[str] = []

    by_path: Dict[str, Dict[str, List[str]]] = {}
    for key, snippet in CAP_LINE_SNIPPETS.items():
        path = key.rsplit(":", 1)[0]
        by_path.setdefault(path, {}).setdefault(snippet, []).append(key)

    consumed: Set[str] = set()
    for key in sorted(found):
        if key in registered:
            continue
        path = key.rsplit(":", 1)[0]
        snippet = _code_key(found[key])
        candidates = [
            old
            for old in by_path.get(path, {}).get(snippet, [])
            if old not in exact and old not in consumed
        ]
        if candidates:
            old = candidates[0]
            consumed.add(old)
            registered.add(key)
            shifted.append("%s re-anchored from %s (same code, line moved)" % (key, old))
    return registered, shifted, consumed


def _scan_targets() -> List[Path]:
    targets: List[Path] = []
    if SCRIPTS.is_dir():
        targets.extend(sorted(SCRIPTS.glob("build_*.py")))
    gateway = ROOT / "src/web/api_gateway"
    if gateway.is_dir():
        targets.extend(sorted(gateway.glob("*.py")))
    return targets


def _scan_caps() -> Dict[str, str]:
    found: Dict[str, str] = {}
    for path in _scan_targets():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for lineno, line in enumerate(lines, 1):
            if CAP_PATTERN.search(line):
                key = "%s:%d" % (path.relative_to(ROOT).as_posix(), lineno)
                found[key] = line.strip()
    return found


def test_no_unregistered_truncation_caps() -> None:
    targets = _scan_targets()
    if not targets:
        pytest.skip("no build_*.py / src/web/api_gateway/*.py sources in this checkout")

    assert set(CAP_ALLOWLIST) == set(CAP_LINE_SNIPPETS), (
        "CAP_ALLOWLIST and CAP_LINE_SNIPPETS are out of sync: %s"
        % _preview(sorted(set(CAP_ALLOWLIST) ^ set(CAP_LINE_SNIPPETS)))
    )
    assert all(reason.strip() for reason in CAP_ALLOWLIST.values()), (
        "CAP_ALLOWLIST contains an empty reason"
    )

    found = _scan_caps()
    registered, shifted, consumed = _registered_cap_keys(found)
    unregistered = sorted(set(found) - registered)

    if unregistered:
        detail = "\n".join(
            "  %s  ->  %s" % (key, found[key]) for key in unregistered
        )
        pytest.fail(
            "%d unregistered truncation cap(s) found. Add each to CAP_ALLOWLIST "
            "with a reason, or remove the cap:\n%s" % (len(unregistered), detail)
        )

    if shifted:
        warnings.warn(
            "%d registered cap(s) moved to a new line number; update the keys: %s"
            % (len(shifted), _preview(shifted, 6)),
            UserWarning,
            stacklevel=2,
        )

    gone = sorted(set(CAP_ALLOWLIST) - set(found) - consumed)
    if gone:
        warnings.warn(
            "%d CAP_ALLOWLIST entries no longer match any source line (update or "
            "drop them): %s" % (len(gone), _preview(gone, 8)),
            UserWarning,
            stacklevel=2,
        )


def test_truncated_json_outputs_declare_metadata() -> None:
    """Report truncated JSON fields that do not declare total/truncated."""
    if not SEARCH_INDEX.exists() and not VIRUS_DIRECTORY.exists():
        pytest.skip("no known truncated JSON outputs in this checkout")

    findings: List[str] = []

    if SEARCH_INDEX.exists():
        payload = _load_json(SEARCH_INDEX)
        records = payload.get("records") or []
        # build_global_index.py caps aliases at 10 (virus) and 6 (structure).
        for kind, cap in (("virus", 10), ("structure", 6)):
            typed = [r for r in records if _record_kind(r) == kind]
            capped = [
                r for r in typed
                if len(r.get("a") or []) >= cap
                and not any(k in r for k in ("n_aliases", "aliases_total", "before_cap", "truncated"))
            ]
            if capped:
                findings.append(
                    "global_search_index.json: records[].a capped at %d for %s; "
                    "%d/%d records sit at the cap and none declare "
                    "n_aliases/aliases_total/before_cap/truncated"
                    % (cap, kind, len(capped), len(typed))
                )
        meta_warnings = payload.get("meta", {}).get("warnings") or []
        if len(meta_warnings) >= 40:
            findings.append(
                "global_search_index.json: meta.warnings capped at 40 with no "
                "warning_count/total field"
            )

    if VIRUS_DIRECTORY.exists():
        payload = _load_json(VIRUS_DIRECTORY)
        species = payload.get("species") or []
        capped = [
            r for r in species
            if len(r.get("aliases") or []) >= 6
            and not any(k in r for k in ("n_aliases", "aliases_total", "before_cap", "truncated"))
        ]
        if capped:
            findings.append(
                "virus_directory.json: species[].aliases capped at 6; %d records "
                "sit at the cap with no aliases_total/truncated field"
                % len(capped)
            )
        countries = [
            r for r in species
            if len(r.get("countries_top") or []) >= 5 and "n_countries" not in r
        ]
        if countries:
            findings.append(
                "virus_directory.json: countries_top capped at 5 without n_countries "
                "in %d records" % len(countries)
            )
        hosts = [
            r for r in species
            if len(r.get("host_examples") or []) >= 3 and "host_count" not in r
        ]
        if hosts:
            findings.append(
                "virus_directory.json: host_examples capped at 3 without host_count "
                "in %d records" % len(hosts)
            )

    if findings:
        _report("truncated JSON fields without totals", findings)
    else:
        print("\n[SILENT-TRUNCATION REPORT] all known capped JSON fields carry totals")


def test_cap_registration_tracks_content_not_line_number() -> None:
    key, snippet = next(iter(CAP_LINE_SNIPPETS.items()))
    path = key.rsplit(":", 1)[0]
    matched, _, _ = _registered_cap_keys({key: "changed[:999999]", path + ":999999": snippet, path + ":999998": snippet})
    assert key not in matched and len(matched) == 1
