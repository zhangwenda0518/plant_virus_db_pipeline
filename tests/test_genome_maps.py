# -*- coding: utf-8 -*-
"""src/tools/genome_maps 的分组/排序/代表记录回归测试。

纯逻辑测试不依赖本地数据；带 `real_genome_annotations` 标记的用例在
`data/data/genome_annotations/` 不存在时跳过（服务器构建机上有数据，CI 上通常没有）。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "src/tools/genome_maps" / "build_genome_maps.py"
spec = importlib.util.spec_from_file_location("build_genome_maps", MOD)
B = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = B
spec.loader.exec_module(B)


# ── segment labels ───────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("DNA A", "DNA-A"),
    ("DNA-A", "DNA-A"),
    ("DNA M", "DNA-M"),
    ("RNA 1", "RNA1"),
    ("RNA-3", "RNA3"),
    ("RNA3a", "RNA3a"),
    ("S10", "S10"),
    ("Segment 4", "4"),
    ("component B", "B"),
    ("unknown", ""),
    ("None", ""),
    ("DNA-Beta", "DNA-BETA"),
    ("betasatellite", "DNA-BETA"),
])
def test_normalize_segment(raw, expected):
    mol = "DNA" if "DNA" in raw.upper() or "satellite" in raw.lower() else "RNA"
    assert B.normalize_segment(raw, mol) == expected


def test_single_letter_is_dna_component_only_for_dna():
    assert B.normalize_segment("A", "DNA") == "DNA-A"
    assert B.normalize_segment("A", "RNA") == "A"


def test_segment_from_definition():
    assert B.segment_from_definition(
        "Cucumber mosaic virus RNA 3, complete sequence.", "RNA") == "RNA3"
    assert B.segment_from_definition(
        "Tomato leaf curl virus segment DNA-A, complete sequence.", "DNA") == "DNA-A"
    assert B.segment_from_definition(
        "Rice stripe virus segment 1, complete sequence.", "RNA") == "1"


def test_segment_order():
    labels = ["RNA10", "RNA2", "RNA1", "S10", "S2", "S1",
              "DNA-B", "DNA-A", "DNA-R", "DNA-S", "L", "M"]
    got = sorted(labels, key=B.segment_sort_key)
    assert got.index("RNA1") < got.index("RNA2") < got.index("RNA10")
    assert got.index("S1") < got.index("S2") < got.index("S10")
    assert got.index("DNA-A") < got.index("DNA-B")
    assert got.index("DNA-R") < got.index("DNA-S")
    assert got.index("L") < got.index("M")


# ── representative selection ─────────────────────────────────────────

def _rec(**kw):
    base = dict(path=Path("x.gb"), accession="X1", length=3000, topology="circular",
                n_cds=0, category="Segmented_Complete", refseq=False, complete=True)
    base.update(kw)
    return B.Record(**base)


def test_complete_annotated_record_beats_bare_refseq():
    bare = _rec(accession="NC_000001", refseq=True, n_cds=0)
    annotated = _rec(accession="JN000001", refseq=False, n_cds=7)
    assert B.pick_representative([bare, annotated], "circular").accession == "JN000001"


def test_partial_annotated_record_loses_to_complete_refseq():
    bare = _rec(accession="NC_000001", refseq=True, n_cds=0,
                category="Segmented_Complete")
    partial = _rec(accession="JN000001", refseq=False, n_cds=6,
                   category="Segmented_CDS_Fragment", complete=False)
    assert B.pick_representative([bare, partial], "circular").accession == "NC_000001"


def test_representative_prefers_species_topology():
    linear = _rec(accession="LN1", topology="linear", refseq=True, n_cds=5)
    circular = _rec(accession="CR1", topology="circular", refseq=False, n_cds=5)
    assert B.pick_representative([linear, circular], "circular").accession == "CR1"


# ── real annotation set ──────────────────────────────────────────────

ANN = ROOT / "data/genome_annotations"


@pytest.mark.skipif(not (ANN / "Cucumovirus CMV").is_dir(),
                    reason="genome_annotations not present")
def test_cmv_plan_has_three_linear_segments():
    info = B.load_info(B.DEFAULT_INFO)
    p = ANN / "Cucumovirus CMV"
    recs = [r for g in sorted(p.glob("*.gb")) if (r := B.parse_genbank(g, info))]
    entry = B.plan_species("Cucumovirus CMV", recs, info, "cucumovirus-cmv", None)["entry"]
    assert entry["segmented"] is True
    assert [s["segment"] for s in entry["segments"]] == ["RNA1", "RNA2", "RNA3"]
    assert {s["mode"] for s in entry["segments"]} == {"linear"}
    assert entry["panel"] == "svg/cucumovirus-cmv/panel.svg"


@pytest.mark.skipif(not (ANN / "Nanovirus sophorae").is_dir(),
                    reason="genome_annotations not present")
def test_nanovirus_eight_circular_segments_in_component_order():
    info = B.load_info(B.DEFAULT_INFO)
    p = ANN / "Nanovirus sophorae"
    recs = [r for g in sorted(p.glob("*.gb")) if (r := B.parse_genbank(g, info))]
    entry = B.plan_species("Nanovirus sophorae", recs, info, "nanovirus-sophorae", None)["entry"]
    segs = [s["segment"] for s in entry["segments"]]
    assert segs == ["DNA-R", "DNA-S", "DNA-C", "DNA-M", "DNA-N",
                    "DNA-U1", "DNA-U2", "DNA-U4"]
    assert {s["mode"] for s in entry["segments"]} == {"circular"}


# ── topology conflicts ───────────────────────────────────────────────

def test_mixed_dna_topology_defaults_to_circular():
    a = _rec(accession="A1", topology="linear", molecule="DNA", complete=True)
    b = _rec(accession="B1", topology="circular", molecule="DNA", complete=True)
    assert B.majority_topology([a, b]) == "circular"


def test_mixed_rna_topology_defaults_to_linear():
    a = _rec(accession="A1", topology="circular", molecule="RNA", complete=True)
    b = _rec(accession="B1", topology="linear", molecule="RNA", complete=True)
    assert B.majority_topology([a, b]) == "linear"


@pytest.mark.skipif(not (ANN / "Begomovirus catharticae").is_dir(),
                    reason="genome_annotations not present")
def test_conflicting_begomovirus_component_is_drawn_with_species_topology():
    info = B.load_info(B.DEFAULT_INFO)
    p = ANN / "Begomovirus catharticae"
    recs = [r for g in sorted(p.glob("*.gb")) if (r := B.parse_genbank(g, info))]
    entry = B.plan_species("Begomovirus catharticae", recs, info,
                           "begomovirus-catharticae", None)["entry"]
    assert entry["topology"] == "circular"
    assert entry["panel"]
    by_seg = {s["segment"]: s for s in entry["segments"]}
    # one component is annotated linear in GenBank but drawn circular
    assert any(s["topology_override"] for s in by_seg.values())
    assert all(s["mode"] == "circular" for s in by_seg.values())
