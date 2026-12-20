# -*- coding: utf-8 -*-
"""Regression tests for the virus-page module-count formula."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from virus_counts import db_counts, module_counts, number_qc  # noqa: E402


def load(slug: str) -> dict:
    return json.loads((ROOT / "data" / "site" / "virus_pages" / f"{slug}.json").read_text(encoding="utf-8"))


def test_tylcv_module_counts_match_page_contract():
    # virus_pages data refreshed 2026-12-16:
    # dossier = diseases 2 + hosts 137 + vectors 2 + symptoms 23 + photos 88
    # regulation = regulations 18 + outbreaks 3
    counts = module_counts(load("begomovirus-coheni"))
    assert counts == {
        "overview": 1,
        "sequence": 3445,
        "dossier": 252,
        "regulation": 21,
        "control": 32,
    }


def test_cmv_dossier_includes_diseases():
    # 2026-12-16 page counts: diseases 12 + hosts 464 + vectors 4 + symptoms 32 + photos 203
    counts = module_counts(load("cucumovirus-cmv"))
    assert counts["sequence"] == 5561
    assert counts["dossier"] == 715


def test_viroid_dossier_includes_diseases():
    # 2026-12-16 page counts: diseases 1 + hosts 18 + vectors 0 + symptoms 2 + photos 7
    counts = module_counts(load("pelamoviroid-latenspruni"))
    assert counts["dossier"] == 28


def test_number_qc_flags_legacy_counts():
    bundle = load("begomovirus-coheni")
    sections = [{"markdown": "The platform sequence database contains 2780 accessions covering 58 countries."}]
    result = number_qc(sections, bundle)
    assert result["status"] == "mismatch"
    assert any(item.startswith("accessions") for item in result["issues"])
    assert any(item.startswith("countries") for item in result["issues"])


def test_number_qc_ignores_germplasm_accessions():
    bundle = load("begomovirus-coheni")
    sections = [{"markdown": "A virome study tested 174 accessions from grape germplasm."}]
    assert number_qc(sections, bundle)["status"] == "ok"


def test_number_qc_accepts_canonical_counts():
    bundle = load("begomovirus-coheni")
    db = db_counts(bundle)
    sections = [{"markdown": f"The platform sequence database contains {db['sequences']} accessions across {db['countries']} countries."}]
    assert number_qc(sections, bundle)["status"] == "ok"
