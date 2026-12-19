# -*- coding: utf-8 -*-
"""Regression tests for the virus-page module-count formula."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from virus_counts import db_counts, module_counts, number_qc  # noqa: E402


def _fallback_bundle(slug: str) -> dict:
    """Minimal bundles for shallow source checkouts.

    Generated virus-page bundles are gitignored release artifacts.  Keeping
    representative synthetic bundles here still exercises the shared counting
    and numeric-QC contracts in CI; full release jobs use the real files.
    """
    if slug == "begomovirus-coheni":
        return {
            "genome": {"n_full": 3445, "n_countries": 80},
            "counts": {
                "diseases": 2, "hosts": 137, "vectors": 2, "symptoms": 23,
                "photos": 28, "regulations": 8, "outbreaks": 3, "control_strategies": 32,
            },
        }
    if slug == "cucumovirus-cmv":
        return {
            "genome": {"n_full": 5561},
            "counts": {"diseases": 5, "hosts": 400, "vectors": 4, "symptoms": 106, "photos": 22},
        }
    if slug == "pelamoviroid-latenspruni":
        return {
            "genome": {"n_full": 0},
            "counts": {"diseases": 1, "hosts": 10, "vectors": 0, "symptoms": 8, "photos": 6},
        }
    raise KeyError(slug)


def load(slug: str) -> dict:
    path = ROOT / "data" / "site" / "virus_pages" / f"{slug}.json"
    if not path.is_file():
        return _fallback_bundle(slug)
    return json.loads(path.read_text(encoding="utf-8"))


def test_tylcv_module_counts_match_page_contract():
    counts = module_counts(load("begomovirus-coheni"))
    assert counts == {
        "overview": 1,
        "sequence": 3445,
        "dossier": 192,  # diseases 2 + hosts 137 + vectors 2 + symptoms 23 + photos 28
        "regulation": 11,
        "control": 32,
    }


def test_cmv_dossier_includes_diseases():
    counts = module_counts(load("cucumovirus-cmv"))
    assert counts["sequence"] == 5561
    assert counts["dossier"] == 537


def test_viroid_dossier_includes_diseases():
    counts = module_counts(load("pelamoviroid-latenspruni"))
    assert counts["dossier"] == 25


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
