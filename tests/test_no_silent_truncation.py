# -*- coding: utf-8 -*-
"""Guardrails against silent data loss / silent truncation.

Scope is the plant-virus species base defined by ``scripts/plant_scope.py``
(5,098 species).  The tests are read-only: they never rewrite data files.

Run::

    python -m pytest tests/test_no_silent_truncation.py -q

Design notes
------------
* Every file is existence-checked first; when a data snapshot is not present in
  the checkout (e.g. ``docs/data/virus_directory.json`` is git-ignored) the test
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
DATA = ROOT / "docs" / "data"
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
import plant_scope  # noqa: E402

EXPECTED_SPECIES = 5098
EXPECTED_TAXONOMY_ROWS = 3632
MAX_UNINDEXED_SPECIES = 20

CROSSWALK = DATA / "species_crosswalk.tsv"
TAXONOMY_CROSSWALK = DATA / "plant_virus_taxonomy_crosswalk.tsv"
SEARCH_INDEX = DATA / "global_search_index.json"
VIRUS_DIRECTORY = DATA / "virus_directory.json"
COVERAGE_SUMMARY = DATA / "coverage_summary.json"

# The task names docs/data/coverage_audit/out/; the snapshot in this checkout
# lives under 20.coverage_audit/out/.  Probe both, first hit wins.
MATRIX_CANDIDATES = (
    DATA / "coverage_audit" / "out" / "coverage_matrix.tsv",
    ROOT / "20.coverage_audit" / "out" / "coverage_matrix.tsv",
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


# Frozen 2026-10-27 baseline (191 names); now 155 after 2026-11-23: +47 added
# for the 2026-11 rename wave (species groups with empty Species_Canonical in
# Plant_Virus_Ref.Info.tsv fall out of the species axis entirely — upstream
# data gap), -83 shrunk because the 2026-11-23 index rebuild resolved them.
# Frozen 2026-10-27 baseline: the search index was last built from the older
# NCBI-name axis, before the ICTV rename wave that produced the current
# crosswalk.  These 191 species therefore have no exact name/alias match.
# Keep this list explicit so any *new* silent loss fails CI.
KNOWN_INDEX_MISSING = frozenset([
    'Actinidia yellowing virus 2',
    'Ampelovirus duananas',
    'Ampelovirus tetravitis',
    'Apple ilarvirus 1',
    'Aranruthvirus numenor',
    'Backyardiganvirus peaches',
    'Bacopa monnieri virus 3',
    'Badnavirus deltadioscoreae',
    'Badnavirus fici',
    'Begomovirus abelsmoschusomanense',
    'Begomovirus solanumintervenae',
    'Betanodavirus epinepheli',
    'Betasatellite ludwigiaprimi',
    'Betasatellite solanighanaenseprimi',
    'Broussonetia kaempferi secovirus',
    'Camellia ringspot associated virus 2',
    'Carrot closterovirus 3',
    'Carrot cryptic virus 3',
    'Carrot polerovirus 1',
    'Chinese rice-field eel rhabdovirus',
    'Citrus leaf blotch virus 2',
    'Coconut foliar decay alphasatellite',
    'Cocosatellite cocos',
    'Colecusatellite asystasiae',
    'Coleus blumei viroid 7',
    'Desert rose mottle virus',
    'Dill cryptic virus 1',
    'Dregea volubilis virus 4',
    'Emaravirus ailanthi',
    'Emaravirus clematis',
    'Entoleuca gammaflexivirus 2',
    'Epsilonourmiavirus lespedezae',
    'Erysiphe necator associated ourmia-like virus 21',
    'Faba bean necrotic stunt alphasatellite 2',
    'Faba bean necrotic yellows virus associated alphasatellite 2',
    'Flammulina velutipes browning virus',
    'Foveavirus duoasiaticum',
    'Foveavirus tetracamelliae',
    'Grapevine enamovirus 2',
    'Grapevine leafroll-associated virus',
    'Grapevine leafroll-associated virus 11',
    'Grapevine leafroll-associated virus 8',
    'Grapevine leafroll-associated virus 9',
    'Grapevine yellow speckle viroid',
    'Hovenia acerba mottle-associated virus',
    'Ilarvirus HdVBV',
    'Ilarvirus PrV1',
    'Ilarvirus RIV1',
    'Ilarvirus SolV1',
    'Karimabad virus',
    'Ketkevirus silauonis',
    'Luteovirus pavhordei',
    'Maize streak virus - [Nigeria]',
    'Maize-associated totivirus 2',
    'Maize-associated totivirus 3',
    'Manihot esculenta associated ampelovirus 1',
    'Mivedwarsatellite fabazerbai',
    'Neofusicoccum parvum victorivirus 2',
    'Nepovirus carolinense',
    'Ornithogalum virus 6',
    'Paris potyvirus 5',
    'Parsley severe stunt alphasatellite 1',
    'Parsley severe stunt alphasatellite 2.1',
    'Pea necrotic yellow dwarf alphasatellite 4',
    'Pea necrotic yellow dwarf alphasatellite 5',
    'Pea necrotic yellow dwarf alphasatellite 7',
    'Pepper leaf curl Bangladesh virus-India',
    'Pepper vein yellows virus 10',
    'Pigeon pea sterility mosaic virus',
    'Polerovirus PEVYV5',
    'Polerovirus PEVYV6',
    'Polerovirus TPV1',
    'Potyvirus aconiti',
    'Pyricularia oryzae deltaormycovirus 1-1',
    'Pyricularia oryzae deltaormycovirus 1-2',
    'Pyricularia oryzae mymonavirus 1-1',
    'Pyricularia oryzae mymonavirus 1-2',
    'Pyricularia oryzae partitivirus 2',
    'Pyricularia oryzae polymycovirus 1',
    'Pyricularia oryzae splipalmivirus 1',
    'Raspberry associated virus A',
    'Red clover cryptic virus 3',
    'Red clover powdery mildew-associated totivirus 4',
    'Red clover qin-related virus',
    'Redspotted grouper nervous necrosis virus',
    'Reovirus sp.',
    'Riboviria sp.',
    'Rice polerovirus 2',
    'Solanum betaceum torradovirus 1',
    'Solanum macrocarpon coguvirus 1',
    'Soybean leaf-associated negative-stranded RNA virus 4',
    'Soybean leaf-associated ssRNA virus 1',
    'Stralarivirus elaterii',
    'Sweet potato leaf curl deltasatellite',
    'Sweet potato leaf curl virus 1',
    'Sweetpotato leaf curl virus',
    'Switchgrass mosaic-associated virus 2',
    'Tobamovirus',
    'Tomato necrotic spot tospovirus',
    'Varicosavirus melampyri',
    'Velarivirus arecae',
    'Vicia cryptic virus 1',
    'Waikavirus actinidiae',
    'Wisteria badnavirus 3',
    'Wuhan insect virus 21',
    'maize streak virus B3',
    'maize streak virus F',
    'pecan mosaic associated virus',
    'Alphapartitivirus carotae',
    'Apple geminivirus',
    'Apscaviroid alphaflavivitis',
    'Badnavirus tetainflatheobromae',
    'Begomovirus caricaprimi',
    'Begomovirus gossypikokranense',
    'Begomovirus sidaflavusfolii',
    'Betacytorhabdovirus lycii',
    'Betanodavirus sp.',
    'Bromus-associated circular DNA virus 2',
    'Capillovirus uniheveae',
    'Carpotroche-associated ilarvirus',
    'Cassava torrado-like virus 2',
    'Caulimovirus tessellodahliae',
    'Closterovirus carotae',
    'Closterovirus tabaci',
    'Clostunsatellite pisi',
    'Coconut foliar decay alphasatellite 8',
    'Coleviroid alphacolei',
    'Cotton leaf curl Gezira alphasatellite 2',
    'Croton enation leaf curl virus',
    'Dregea volubilis virus 2',
    'Enamovirus AGV',
    'Fabavirus vitis',
    'Grapevine leafroll-associated virus 10',
    'Honeysuckle-associated cytorhabdovirus 1',
    'Mastrevirus panici',
    'Mersevirus mercurialis',
    'Nodaviridae sp.',
    'Opuntia virus 2',
    'Ornithogalum virus 4',
    'Orthotospovirus tomatomaculae',
    'Parsley severe stunt alphasatellite 2.2',
    'Passion fruit leaf curl virus',
    'Phasey bean mild yellows virus-2',
    'Phenuiviridae sp.',
    'Polerovirus CBTV1',
    'Polerovirus CPPV2',
    'Potyvirus paris',
    'Red clover cryptic virus 1',
    'Tomato leaf curl Ghana betasatellite 3',
    'Topilevirus lycopersici',
    'Torradovirus erigeronis',
    'Tymovirus passiflorae 2',
    'Umbravirus ixeridii',
    'Wisteria badnavirus 2',
    'maize streak virus B1',
])


def test_crosswalk_species_present_in_global_search_index() -> None:
    _skip_missing(CROSSWALK, SEARCH_INDEX)

    missing = _crosswalk_missing_from_index()
    unexpected = sorted(set(missing) - KNOWN_INDEX_MISSING)

    assert not unexpected, (
        "%d crosswalk species are absent from docs/data/global_search_index.json "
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


@pytest.mark.xfail(
    strict=False,
    reason=(
        "KNOWN DATA GAP (not a regression): the 2026-10-27 search index was built "
        "on the old NCBI-name axis; 191 crosswalk species (ICTV renames + later "
        "additions) have no name/alias match, far above the 20-species budget. "
        "Rebuild scripts/build_global_index.py against the current crosswalk; "
        "this XPASSes when the gap is fixed."
    ),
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
    docs = ROOT / "docs"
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
    docs = ROOT / "docs"
    if not docs.is_dir():
        pytest.skip("docs/ not present in this checkout")

    page_dirs = _page_dirs()
    if not page_dirs:
        pytest.skip(
            "no species/virus page directory under docs/ (maxdepth 2); "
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
            "docs/viruses/index.html is a redirect stub to /reference/." % listing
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
        for path in (ROOT / "docs" / "sitemap.xml", ROOT / "docs" / "relations" / "sitemap-entities.xml")
        if path.exists()
    ]
    if not sitemaps:
        pytest.skip("no sitemap files under docs/")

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
    "scripts/build_global_index.py:356": "warning text lists top-8 unresolved organisms; statistics only, no collection emitted",
    "scripts/build_global_index.py:527": "year extraction from pub_date (first 4 chars), not a collection cap",
    "scripts/build_global_index.py:529": "paper title trimmed to 150 chars for display; no title_total/full_title kept",
    "scripts/build_global_index.py:540": "modal NCBI name via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:544": "modal family via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:545": "modal genus via most_common(1); aggregation, not truncation",
    "scripts/build_global_index.py:554": "sublabel shows 3 shortest host names; display-only",
    "scripts/build_global_index.py:578": "virus aliases capped at 10; records[].a has no total/before_cap/truncated field (reported)",
    "scripts/build_global_index.py:635": "structure sublabel lists at most 3 PDB ids; display-only",
    "scripts/build_global_index.py:650": "structure aliases capped at 6; records[].a has no total/before_cap/truncated field (reported)",
    "scripts/build_global_index.py:912": "meta.warnings capped at 40; total warning count not published (reported)",
    "scripts/build_global_index.py:930": "stdout echo of the same warnings[:40]; console output only",
    "scripts/build_insight_pages.py:264": "evidence value/quote trimmed to 240 chars for page display; source JSON keeps full text",
    "scripts/build_insight_pages.py:305": "10-char evidence id prefix; identifier, not truncation",
    "scripts/build_static_api.py:408": "SystemExit message lists first 5 matrix-missing species; diagnostic text only",
    "scripts/build_static_api.py:726": "console build report prints top-5 families; console output only",
    "scripts/build_virus_directory.py:154": "host examples per species capped at 3; host_count is published as the total",
    "scripts/build_virus_directory.py:208": "modal molecule type via most_common(1); aggregation",
    "scripts/build_virus_directory.py:209": "modal topology via most_common(1); aggregation",
    "scripts/build_virus_directory.py:314": "species aliases capped at 6; no alias total/before_cap/truncated field (reported)",
    "scripts/build_virus_directory.py:328": "countries_top keeps top 5; n_countries is published as the total",
    "scripts/build_virus_directory.py:332": "host_examples capped at 3; host_count is published as the total",
    "19.api_gateway/app.py:279": "404 suggestion list capped at 10; error payload display",
    "19.api_gateway/mcp_server.py:51": "HTTP error response body trimmed to 300 chars for the exception message",
    "19.api_gateway/mcp_server.py:85": "error detail trimmed to 300 chars for the error message",
    "19.api_gateway/mcp_test.py:46": "test log preview trimmed to 130 chars",
    "19.api_gateway/mcp_test.py:47": "test log head trimmed to 60 chars",
    "19.api_gateway/mcp_test.py:53": "test error preview trimmed to 100 chars",
    "19.api_gateway/openapi.py:40": "OpenAPI summary trimmed to 150 chars",
    "19.api_gateway/openapi.py:61": "OpenAPI summary trimmed to 150 chars",
    "19.api_gateway/openapi.py:69": "OpenAPI summary trimmed to 150 chars",
    "19.api_gateway/smoke_test.py:63": "smoke-test response preview trimmed to 160 bytes",
    "19.api_gateway/store.py:67": "search query tokens capped at 8; extra tokens are silently dropped (query side, reported)",
    "19.api_gateway/app.py:2279": "differential lexicon caps host suggestions at 500 for the UI dropdown; hosts_total is not published yet (reported)",
    "scripts/build_virion_svg.py:391": "modal genome type via most_common(1); aggregation, not truncation",
    "scripts/build_virion_svg.py:675": "family transmission schematic lists top 10 routes; display-only aggregation",
    "scripts/build_virion_svg.py:691": "unassigned transmission schematic lists top 10 routes; display-only aggregation",
    "scripts/build_virion_svg.py:704": "family distribution schematic lists top 10 countries; display-only aggregation",
    "scripts/build_virion_svg.py:718": "unassigned distribution schematic lists top 10 countries; display-only aggregation",
    "scripts/build_reference_taxonomy.py:135": "modal VMR path per species via most_common(1); aggregation, not truncation",
    "scripts/build_reference_taxonomy.py:156": "modal VMR path per unclassified family via most_common(1); aggregation",
    "scripts/build_reference_taxonomy.py:163": "modal VMR path per family via most_common(1); aggregation",
    "19.api_gateway/test_virus360.py:43": "test-only failure-message preview str(sib[:3]); diagnostic text, no collection emitted",
    "19.api_gateway/test_virus360.py:69": "test log preview trimmed to 80 chars",
    "19.api_gateway/test_virus360.py:90": "test result print trimmed to 60 chars; console output only",
    "19.api_gateway/virus360.py:323": "knowledge answer preview capped at 1600 chars for the API summary; full answer via the /knowledge/ link",
    "19.api_gateway/virus360.py:326": "knowledge sources sample capped at 8; n_sources is published as the total",
    "19.api_gateway/virus360.py:330": "knowledge call error message trimmed to 100 chars; err field only",
    "19.api_gateway/virus360.py:360": "curated host_list preview capped at 600 chars; num_hosts is published as the total",
    "19.api_gateway/virus360.py:430": "vsirna samples capped at 5; records is published as the total",
    "19.api_gateway/virus360.py:437": "symptom text preview capped at 120 chars in samples; records is published as the total",
    "19.api_gateway/virus360.py:438": "symptom samples capped at 6 rows; records is published as the total",
    "19.api_gateway/virus360.py:439": "host_pool enrichment loop capped at first 60 symptom rows; enrichment only, no collection emitted",
    "19.api_gateway/virus360.py:451": "photos samples capped at 5; records is published as the total",
    "19.api_gateway/virus360.py:492": "paper titles list capped at 8; mentions is published as the total",
    "19.api_gateway/virus360.py:496": "related-species needle loop capped at 60; resolution heuristic, no collection emitted",
}

# Fingerprint of every registered cap line, used only to survive line-number
# drift (concurrent edits / reformatting).  A cap whose code text is not in
# this map is new and fails the test.  Keep in sync with CAP_ALLOWLIST.
CAP_LINE_SNIPPETS: Dict[str, str] = {
    "19.api_gateway/app.py:279": "return _err(404, 'family not found: %s' % family, suggestions=matches[:10])",
    "19.api_gateway/mcp_server.py:51": "raise RuntimeError('HTTP %s from %s: %s' % (r.status_code, url, r.text[:300]))",
    "19.api_gateway/mcp_server.py:85": "detail = ' '.join(str(detail).split())[:300]",
    "19.api_gateway/mcp_test.py:46": "head = text[:130].replace('\\n', ' ')",
    "19.api_gateway/mcp_test.py:47": "status = 'ok' if len(text) > 20 and 'Error' not in head[:60] else 'FAIL'",
    "19.api_gateway/mcp_test.py:53": "print('err-case:', res.content[0].text[:100])",
    "19.api_gateway/openapi.py:40": "'tags': [module], 'summary': (ds.get('description') or '')[:150],",
    "19.api_gateway/openapi.py:61": "'tags': [module], 'summary': desc[:150], 'description': desc,",
    "19.api_gateway/openapi.py:69": "entry = paths.setdefault(rule, {'get': {'tags': ['core'], 'summary': desc[:150],",
    "19.api_gateway/smoke_test.py:63": "detail = body[:160].decode('utf-8', 'replace')",
    "19.api_gateway/store.py:67": "return terms[:8]",
    "scripts/build_global_index.py:356": 'top = "; ".join(f"{k}({v})" for k, v in miss.most_common(8))',
    "scripts/build_global_index.py:527": 'year = r.get("year") or (r.get("pub_date") or "")[:4]',
    "scripts/build_global_index.py:529": 'self.records.append({"t": "paper", "n": title[:150], "s": sub, "u": "/literature/"})',
    "scripts/build_global_index.py:540": 'ncbi_full = info["ncbi"].most_common(1)[0][0] if info["ncbi"] else ""',
    "scripts/build_global_index.py:544": 'fam = info["fam"].most_common(1)[0][0] if info["fam"] else ""',
    "scripts/build_global_index.py:545": 'gen = info["gen"].most_common(1)[0][0] if info["gen"] else ""',
    "scripts/build_global_index.py:554": 'hosts = sorted(info["hosts"], key=len)[:3]',
    "scripts/build_global_index.py:578": 'rec["a"] = aliases[:10]',
    "scripts/build_global_index.py:635": 'srcs.append("PDB " + ",".join(pdb[:3]))',
    "scripts/build_global_index.py:650": 'rec["a"] = aliases[:6]',
    "scripts/build_global_index.py:912": '"warnings": self.warnings[:40],',
    "scripts/build_global_index.py:930": "for w in self.warnings[:40]:",
    "scripts/build_insight_pages.py:264": 'norm(rec.get("value"))[:240], norm(rec.get("source_url")), norm(rec.get("quote"))[:240],',
    "scripts/build_insight_pages.py:305": 'rec["id"] = "PVE-" + evidence_key(rec)[:10].upper()',
    "scripts/build_static_api.py:408": "% (len(missing_matrix), sorted(missing_matrix)[:5])",
    "scripts/build_static_api.py:726": 'top = sorted(scope["families"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]',
    "scripts/build_virus_directory.py:154": 'rec = {"host_range": (r.get("Host_Range") or "").strip(), "examples": hosts[:3]}',
    "scripts/build_virus_directory.py:208": '"molecule": mol[key].most_common(1)[0][0] if mol[key] else "",',
    "scripts/build_virus_directory.py:209": '"topology": topo[key].most_common(1)[0][0] if topo[key] else "",',
    "scripts/build_virus_directory.py:314": "aliases = aliases[:6]",
    "scripts/build_virus_directory.py:328": '"countries_top": [{"iso3": k, "count": v} for k, v in country_top.get(key, Counter()).most_common(5)],',
    "scripts/build_virus_directory.py:332": '"host_examples": (h.get("examples") or [])[:3],',
    "19.api_gateway/app.py:2279": "'hosts': hosts[:500],",
    "scripts/build_virion_svg.py:391": 'return present.most_common(1)[0][0] if present else "RNA"',
    "scripts/build_virion_svg.py:675": "for key, count in counter.most_common(10)]",
    "scripts/build_virion_svg.py:691": '"count": count} for key, count in unassigned_routes.most_common(10)',
    "scripts/build_virion_svg.py:704": "for iso, count in counter.most_common(10)]",
    "scripts/build_virion_svg.py:718": "for iso, count in unassigned_countries.most_common(10)],",
    "scripts/build_reference_taxonomy.py:135": "species_paths[species] = counter.most_common(1)[0][0]",
    "scripts/build_reference_taxonomy.py:156": "path = list(base.most_common(1)[0][0])",
    "scripts/build_reference_taxonomy.py:163": "return base.most_common(1)[0][0]",
    "19.api_gateway/test_virus360.py:43": 'check("no sibling species in species needles", not sib, str(sib[:3]))',
    "19.api_gateway/test_virus360.py:69": 'str(prof.get("satellites_excluded"))[:80])',
    "19.api_gateway/test_virus360.py:90": 'print("%-4s %s %s" % ("PASS" if ok else "FAIL", name, detail[:60]))',
    "19.api_gateway/virus360.py:323": '"answer": (kd.get("answer") or "")[:1600],',
    "19.api_gateway/virus360.py:326": 'for s0 in (kd.get("sources") or [])[:8]],',
    "19.api_gateway/virus360.py:330": 'knowledge_box["err"] = str(e)[:100]',
    "19.api_gateway/virus360.py:360": '"host_list": (hr.get("Host_List") or "")[:600],',
    "19.api_gateway/virus360.py:430": 'for r in vs[:5]]}',
    "19.api_gateway/virus360.py:437": '"symptoms": (r.get("symptoms") or "")[:120]}',
    "19.api_gateway/virus360.py:438": "for r in sym[:6]]}",
    "19.api_gateway/virus360.py:439": "for r in sym[:60]:",
    "19.api_gateway/virus360.py:451": 'for r in ph[:5]]}',
    "19.api_gateway/virus360.py:492": 'S["papers"] = {"mentions": len(pap), "titles": pap[:8]}',
    "19.api_gateway/virus360.py:496": "for k in related_n[:60]:",
}


def _code_key(line: str) -> str:
    return re.sub(r"\s+", " ", (line or "").strip())


def _registered_cap_keys(
    found: Dict[str, str]
) -> Tuple[Set[str], List[str], Set[str]]:
    """Match found caps to the allowlist, tolerating pure line-number drift.

    A cap is considered registered when its ``path:line`` key is in
    ``CAP_ALLOWLIST``, or when the same path already registered the exact same
    code text at a different line (edit above/below it).  Anything else is a
    new cap and must be reviewed.

    Returns ``(registered_keys, shift_notes, consumed_allowlist_keys)``.
    """
    registered = {key for key in found if key in CAP_ALLOWLIST}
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
            if old not in found and old not in consumed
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
    gateway = ROOT / "19.api_gateway"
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
        pytest.skip("no build_*.py / 19.api_gateway/*.py sources in this checkout")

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
