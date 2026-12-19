# -*- coding: utf-8 -*-
"""Contract tests for the PVDB-I isolate layer.

Covers the designation parser, id stability, the index/accession tables, the
rendered pages and sitemap, the JSON registry and the REST endpoints.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
PAGES = ROOT / "src/web/site" / "i"
# Entity pages and the generated sitemap are gitignored release artifacts.
requires_rendered_pages = pytest.mark.skipif(
    not PAGES.is_dir(), reason="generated PVDB-I isolate pages are not present in this checkout"
)


def _load_builder():
    path = ROOT / "src/db_builder/build_databases" / "build_isolate_index.py"
    spec = importlib.util.spec_from_file_location("build_isolate_index", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILDER = _load_builder()


def _read_tsv(name: str) -> list[dict]:
    with open(DATA / name, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


@pytest.fixture(scope="module")
def index_rows():
    return _read_tsv("isolate_index.tsv")


@pytest.fixture(scope="module")
def accession_rows():
    return _read_tsv("isolate_accessions.tsv")


@pytest.fixture(scope="module")
def api_client():
    """Import the gateway app without letting another module named ``app`` /
    ``store`` / ``registry`` (e.g. tools/vgv_jobs) shadow it, then restore
    ``sys.modules`` so later test modules see their own copies."""
    import os

    api_dir = os.path.normpath(str(ROOT / "src/web/api_gateway"))
    names = ["app", "registry", "store", "openapi", "sequences"]
    saved_modules = {n: sys.modules[n] for n in names if n in sys.modules}
    saved_path = list(sys.path)
    for name in names:
        mod = sys.modules.get(name)
        mod_file = os.path.normpath(getattr(mod, "__file__", "") or "")
        if mod is not None and api_dir not in mod_file:
            del sys.modules[name]
    sys.path.insert(0, api_dir)
    try:
        from app import app

        app.config["TESTING"] = True
        yield app.test_client()
    finally:
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path


# --- designation parser ----------------------------------------------------

def test_parser_keeps_multiword_designation():
    title = ("Tomato ringspot virus isolate pawpaw 1-13 coat protein (CP) gene, "
             "partial cds")
    assert BUILDER.designation_from_title(title) == "pawpaw 1-13"


def test_parser_keeps_colon_parts():
    title = "Begomovirus manihotis isolate ACMV_GH:AK8A:13, complete genome"
    assert BUILDER.designation_from_title(title) == "ACMV_GH:AK8A:13"


def test_parser_prefers_isolate_over_strain():
    title = "Plum pox virus strain Marcus complete genome, isolate SK-111pl"
    assert BUILDER.designation_from_title(title) == "SK-111pl"


def test_parser_drops_trailing_gene_words():
    title = "X virus isolate BR 1 coat protein gene, complete cds"
    assert BUILDER.designation_from_title(title) == "BR 1"


# --- id stability ----------------------------------------------------------

def test_mint_id_is_deterministic_and_prefixed():
    a = BUILDER.mint_id("species\x1ftoken")
    b = BUILDER.mint_id("species\x1ftoken")
    assert a == b
    assert a.startswith("PVDB-I")
    assert len(a) == len("PVDB-I") + 10
    assert BUILDER.mint_id("species\x1fother") != a


# --- tables ----------------------------------------------------------------

def test_index_ids_are_unique(index_rows):
    ids = [r["isolate_id"] for r in index_rows]
    assert len(ids) == len(set(ids))


def test_accessions_all_belong_to_an_entity(index_rows, accession_rows):
    ids = {r["isolate_id"] for r in index_rows}
    orphans = {r["isolate_id"] for r in accession_rows} - ids
    assert not orphans


def test_accession_counts_match(index_rows, accession_rows):
    counts: dict[str, int] = {}
    for r in accession_rows:
        counts[r["isolate_id"]] = counts.get(r["isolate_id"], 0) + 1
    for r in index_rows:
        assert counts.get(r["isolate_id"], 0) == int(r["n_accessions"])


def test_status_values(index_rows):
    statuses = {r["status"] for r in index_rows}
    assert statuses <= {"active", "review"}
    for r in index_rows:
        if r["status"] == "review":
            assert r["review_reason"] in {"multi_country", "geo_soft"}
        else:
            assert r["review_reason"] == ""
            assert int(r["n_countries"]) <= 1


def test_every_entity_has_at_least_two_accessions(index_rows):
    assert min(int(r["n_accessions"]) for r in index_rows) >= 2


def test_evidence_level_is_declared(index_rows):
    assert {r["evidence_level"] for r in index_rows} == {"sequence_derived"}


# --- pages and sitemap -----------------------------------------------------

@requires_rendered_pages
def test_page_set_matches_active_entities(index_rows):
    active = {r["isolate_id"] for r in index_rows if r["status"] == "active"}
    rendered = {p.name for p in PAGES.iterdir() if p.is_dir() and p.name.startswith("PVDB-I")}
    assert rendered == active


@requires_rendered_pages
def test_review_entities_have_no_page(index_rows):
    review = {r["isolate_id"] for r in index_rows if r["status"] == "review"}
    rendered = {p.name for p in PAGES.iterdir() if p.is_dir() and p.name.startswith("PVDB-I")}
    assert not (review & rendered)


@requires_rendered_pages
def test_sitemap_covers_active_entities(index_rows):
    active = sum(1 for r in index_rows if r["status"] == "active")
    text = (PAGES / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>(.*?)</loc>", text)
    assert len(locs) == active + 1  # + landing page
    assert all("/i/PVDB-I" in u or u.endswith("/i/") for u in locs)


def test_registry_is_append_only(index_rows):
    reg = json.loads((DATA / "isolate_registry.json").read_text(encoding="utf-8"))
    entries = reg["entities"]
    for r in index_rows:
        assert r["isolate_id"] in entries
    assert {e["status"] for e in entries.values()} <= {"active", "review", "retired"}


# --- API -------------------------------------------------------------------

def test_api_list_matches_index(api_client, index_rows):
    r = api_client.get("/api/v1/isolates?page_size=1")
    assert r.status_code == 200
    assert r.get_json()["meta"]["total"] == len(index_rows)


def test_api_detail_roundtrip(api_client, index_rows):
    sample = next(r for r in index_rows if r["status"] == "active")
    r = api_client.get(f"/api/v1/isolates/{sample['isolate_id']}")
    assert r.status_code == 200
    body = r.get_json()["data"]
    assert body["isolate_id"] == sample["isolate_id"]
    assert body["species_ictv"] == sample["species_ictv"]


def test_api_accessions_match_table(api_client, index_rows, accession_rows):
    sample = max(index_rows, key=lambda r: int(r["n_accessions"]))
    expected = sum(1 for a in accession_rows if a["isolate_id"] == sample["isolate_id"])
    r = api_client.get(f"/api/v1/isolates/{sample['isolate_id']}/accessions?page_size=1")
    assert r.status_code == 200
    assert r.get_json()["meta"]["total"] == expected


def test_api_review_filter(api_client, index_rows):
    expected = sum(1 for r in index_rows if r["status"] == "review")
    r = api_client.get("/api/v1/isolates?status=review&page_size=1")
    assert r.status_code == 200
    assert r.get_json()["meta"]["total"] == expected


def test_api_unknown_id_is_404(api_client):
    assert api_client.get("/api/v1/isolates/PVDB-INOTREAL00").status_code == 404


def test_openapi_documents_isolate_routes(api_client):
    spec = api_client.get("/api/v1/openapi.json").get_json()
    paths = spec["paths"]
    assert "/api/v1/isolates" in paths
    assert "/api/v1/isolates/{isolate_id}" in paths
    assert "/api/v1/isolate/entities" in paths
