"""Tests for tools/analyze_jobs (end_to_end engine + Flask job API).

Run with:
    python -m pytest tests/test_analyze_engine.py -q

The engine tests do not start a server and do not require Flask.  The API
tests use Flask's test client with a temporary jobs directory and a tiny
synthetic FASTA so the background worker completes quickly.
"""
from __future__ import annotations

import csv
import importlib.util
import hashlib
import io
import json
import os
import pathlib
import random
import sys
import time
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENGINE_DIR = ROOT / "src/web/tools" / "analyze_jobs"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import engine  # noqa: E402

FIXED_TS = "2026-12-17T00:00:00Z"


# ---------------------------------------------------------------------------
# helpers / fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tmv_fasta() -> str:
    fasta_path = ROOT / "data" / "site" / "Plant_Virus_Ref.fasta"
    if not fasta_path.is_file():
        pytest.skip("release reference FASTA is not included in the Git checkout")
    seq = engine.fetch_fasta_sequence(fasta_path, "NC_001367.1")
    assert len(seq) == 6395, "TMV NC_001367.1 length changed: %d" % len(seq)
    wrapped = "\n".join(seq[i:i + 70] for i in range(0, len(seq), 70))
    return ">NC_001367.1 Tobacco mosaic virus reference genome (TMV)\n" + wrapped + "\n"


@pytest.fixture(scope="module")
def tmv_run(tmp_path_factory, tmv_fasta):
    out = tmp_path_factory.mktemp("tmv_engine") / "out"
    result = engine.run_analysis(
        tmv_fasta, {}, str(out), title="TMV example (end_to_end)", generated_at=FIXED_TS
    )
    return {"result": result, "out": out, "fasta": tmv_fasta}


def _read_json(path: pathlib.Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _read_tsv(path: pathlib.Path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# ---------------------------------------------------------------------------
# engine tests
# ---------------------------------------------------------------------------

def test_engine_has_no_flask_dependency():
    src = (ENGINE_DIR / "engine.py").read_text(encoding="utf-8")
    assert "import flask" not in src.lower()
    assert "from flask" not in src.lower()
    assert callable(engine.run_analysis)


def test_tmv_engine_outputs_and_lookups(tmv_run):
    result = tmv_run["result"]
    out = tmv_run["out"]
    fasta = tmv_run["fasta"]

    # ---- files exist ----
    expected_files = [
        "summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv", "tree.newick",
        "manifest.json", "README.txt", "uncertain/reasons.json", "uncertain/README.txt",
    ]
    for rel in expected_files:
        assert (out / rel).is_file(), "missing output file: %s" % rel
    assert not (out / "uncertain" / "unclassified.fasta").exists()

    # ---- summary.tsv ----
    rows = _read_tsv(out / "summary.tsv")
    assert len(rows) == 1
    row = rows[0]
    expected_cols = [
        "query_id", "length", "status", "reason", "confidence", "best_accession",
        "species_ictv", "species_ncbi", "family", "genus", "kmer_containment",
        "aligned_identity_pct", "n_orfs", "n_hosts", "n_vectors", "n_diseases",
        "n_regulatory_rows", "n_primers", "n_evidence_records", "title",
    ]
    assert list(row.keys()) == expected_cols
    assert row["query_id"] == "NC_001367.1"
    assert int(row["length"]) == 6395
    assert row["status"] == "classified"
    assert row["reason"] == ""
    assert row["confidence"] == "high"
    assert row["best_accession"] == "NC_001367.1"
    assert row["species_ictv"] == "Tobamovirus tabaci"
    assert row["species_ncbi"] == "Tobacco mosaic virus"
    assert row["family"] == "Virgaviridae"
    assert row["genus"] == "Tobamovirus"
    assert float(row["kmer_containment"]) >= 0.8
    assert float(row["aligned_identity_pct"]) >= 95.0
    assert int(row["n_orfs"]) > 0
    assert int(row["n_hosts"]) >= 1
    assert int(row["n_vectors"]) >= 1
    assert int(row["n_diseases"]) >= 1
    assert int(row["n_regulatory_rows"]) == 7
    assert int(row["n_primers"]) >= 1
    assert int(row["n_evidence_records"]) == 0
    assert row["title"] == "TMV example (end_to_end)"

    # ---- blocks.json top-level ----
    blocks_obj = _read_json(out / "blocks.json")
    assert blocks_obj["schema"] == "pvdb-analyze/1"
    assert blocks_obj["generated"] == FIXED_TS
    assert blocks_obj["data_version"]
    assert blocks_obj["title"] == "TMV example (end_to_end)"
    assert blocks_obj["primary_query_id"] == "NC_001367.1"
    assert blocks_obj["params"]["min_len"] == 200
    assert blocks_obj["params"]["min_containment"] == 0.3
    assert blocks_obj["params"]["kmer_k"] == 21
    assert blocks_obj["params"]["tree_top_n"] == 5
    assert blocks_obj["summary"]["n_sequences"] == 1
    assert blocks_obj["summary"]["n_classified"] == 1
    assert blocks_obj["summary"]["n_uncertain"] == 0
    assert blocks_obj["summary"]["total_nt"] == 6395
    assert blocks_obj["summary"]["rows"][0]["query_id"] == "NC_001367.1"
    assert len(blocks_obj["sequences"]) == 1
    assert blocks_obj["sequences"][0]["status"] == "classified"

    blocks = blocks_obj["blocks"]
    for key in ("classification", "identity", "annotation", "host_vector", "symptoms",
                "quarantine", "primers", "phylogeny", "evidence"):
        assert key in blocks, "missing block: %s" % key

    # ---- classification ----
    cls = blocks["classification"]
    assert cls["query_id"] == "NC_001367.1"
    assert cls["length"] == 6395
    assert cls["status"] == "classified"
    assert cls["reason"] == ""
    assert cls["confidence"] == "high"
    best = cls["best_hit"]
    assert best["accession"] == "NC_001367.1"
    assert best["species_ictv"] == "Tobamovirus tabaci"
    assert best["species_ncbi"] == "Tobacco mosaic virus"
    assert best["family"] == "Virgaviridae"
    assert best["genus"] == "Tobamovirus"
    assert best["order"] == "Martellivirales"
    assert best["length"] == 6395
    assert best["kmer_containment"] >= 0.8
    assert best["aligned_identity_pct"] >= 95.0
    assert best["confidence"] == "high"
    assert best["status"] == "classified"
    assert "not a diagnosis" in cls["note"]
    assert 1 <= len(cls["hits"]) <= 20
    assert cls["hits"][0]["accession"] == "NC_001367.1"
    for h in cls["hits"]:
        for key in ("rank", "accession", "species_ictv", "species_ncbi", "family",
                    "genus", "length", "containment", "jaccard"):
            assert key in h

    # ---- identity ----
    ident = blocks["identity"]
    assert "k-mer" in ident["method"].lower() or "minhash" in ident["method"].lower()
    assert len(ident["top_hits"]) == 5
    assert ident["top_hits"][0]["accession"] == "NC_001367.1"
    assert ident["top_hits"][0]["aligned_identity_pct"] >= 95.0
    for h in ident["top_hits"]:
        for key in ("accession", "species", "containment", "jaccard", "aligned_identity_pct"):
            assert key in h

    # ---- annotation / ORFs ----
    ann = blocks["annotation"]
    assert ann["n_orfs"] >= 3
    assert ann["n_returned"] == len(ann["orfs"])
    assert ann["orfs"][0]["orf_id"] == "q_ORF1"
    lengths = [o["length_nt"] for o in ann["orfs"]]
    assert lengths == sorted(lengths, reverse=True)
    for o in ann["orfs"]:
        assert o["strand"] in ("+", "-")
        assert 1 <= o["start"] <= o["end"] <= 6395
        assert o["length_nt"] == o["end"] - o["start"] + 1
        assert o["length_nt"] >= 100
        assert o["length_aa"] > 0
        assert 0 < len(o["protein_preview"]) <= 20
        assert o["protein_preview"].isalpha()
    assert "Six-frame ORF prediction" in ann["note"]
    orf_rows = _read_tsv(out / "orfs.tsv")
    assert len(orf_rows) == ann["n_returned"] == min(ann["n_orfs"], 50)
    assert orf_rows[0]["query_id"] == "NC_001367.1"
    assert orf_rows[0]["orf_id"] == "q_ORF1"

    # ---- host_vector ----
    hv = blocks["host_vector"]
    host_map = {h["name"]: h["count"] for h in hv["hosts"]}
    assert "Nicotiana tabacum" in host_map
    assert host_map["Nicotiana tabacum"] == 624
    assert all(h["source"] == "virus_host_full" for h in hv["hosts"])
    assert 1 <= len(hv["hosts"]) <= 20
    assert hv["n_hosts"] >= len(hv["hosts"])
    assert "Myzus persicae" in hv["vectors"]
    assert hv["n_vectors"] == len(hv["vectors"]) == 3
    assert len(hv["transmission"]) >= 1
    assert hv["n_transmission"] == len(hv["transmission"])
    for t in hv["transmission"]:
        for key in ("host", "vector", "mode", "evidence_doi"):
            assert key in t
    assert hv["transmission"][0]["host"] == "Nicotiana tabacum"
    assert hv["transmission"][0]["evidence_doi"]

    # ---- symptoms ----
    sym = blocks["symptoms"]
    assert sym["matched_key"] == "tobamovirustabaci"
    assert sym["n_diseases"] == len(sym["diseases"]) == 6
    names = {d["name"] for d in sym["diseases"]}
    assert "Tobacco mosaic" in names
    tm = [d for d in sym["diseases"] if d["name"] == "Tobacco mosaic"][0]
    assert "Mosaic" in tm["symptoms"]
    assert tm["evidence_status"] == "supported"
    assert sym["photo_count"] == 66
    assert sym["control_count"] == 14
    assert sym["regulatory_count"] == 7
    assert sym["source"] == "disease_layers_index.json"

    # ---- quarantine ----
    qua = blocks["quarantine"]
    assert qua["match_mode"] == "ictv_name"
    assert qua["n_rows"] == 7
    assert len(qua["rows"]) == 7
    assert qua["n_jurisdictions"] == 6
    assert set(qua["jurisdictions"]) == {"IND", "JOR", "MEX", "NIC", "SDN", "STP"}
    for r in qua["rows"]:
        for key in ("iso3", "name", "status_group", "status_raw", "coverage", "source_url"):
            assert key in r
    assert "not curated" in qua["note"]

    # ---- primers ----
    pri = blocks["primers"]
    assert pri["species_key"] == "Tobamovirus tabaci"
    assert pri["n_rows"] == 22
    assert pri["n_pairs"] == 15
    assert len(pri["rows"]) == 10
    for r in pri["rows"]:
        for key in ("type", "fwd", "rev", "pair_id"):
            assert key in r
    assert "not_in_release" in pri["note"]

    # ---- phylogeny ----
    phy = blocks["phylogeny"]
    assert "Neighbor-joining" in phy["method"]
    assert phy["newick"].endswith(";")
    assert phy["n_tips"] == len(phy["tips"]) == 6
    assert "query_NC_001367.1" in phy["tips"]
    assert "ref_NC_001367.1" in phy["tips"]
    assert (out / "tree.newick").read_text(encoding="utf-8").strip() == phy["newick"]

    # ---- evidence + sources ----
    ev = blocks["evidence"]
    assert ev["count"] == 0
    assert ev["records"] == []
    assert "empty does not mean absence" in ev["note"].lower()
    assert len(ev["sources"]) == 8
    for s in ev["sources"]:
        for key in ("layer", "dataset", "version", "url", "n"):
            assert key in s
    src_by_layer = {s["layer"]: s for s in ev["sources"]}
    assert src_by_layer["screening_panel"]["n"] >= 1000
    assert src_by_layer["regulatory_status"]["n"] == 7
    assert src_by_layer["host_range"]["n"] == 104
    assert src_by_layer["primers"]["n"] == 22
    assert blocks_obj["sources"] == ev["sources"]

    # ---- closest_hits.tsv ----
    ch_rows = _read_tsv(out / "closest_hits.tsv")
    assert len(ch_rows) == 20
    ch_cols = list(ch_rows[0].keys())
    assert ch_cols == [
        "query_id", "rank", "accession", "species_ictv", "species_ncbi", "family",
        "genus", "containment", "jaccard", "aligned_identity_pct", "length",
    ]
    assert ch_rows[0]["accession"] == "NC_001367.1"
    assert ch_rows[0]["containment"] == "1.0000"
    assert ch_rows[0]["aligned_identity_pct"] == "100.00"

    # ---- uncertain outputs ----
    assert _read_json(out / "uncertain" / "reasons.json") == {}
    assert "too_short" in (out / "uncertain" / "README.txt").read_text(encoding="utf-8")

    # ---- README.txt ----
    readme = (out / "README.txt").read_text(encoding="utf-8")
    assert "summary.tsv" in readme
    assert "closest_hits.tsv" in readme
    assert "Six-frame ORF" in readme
    assert "neighbour-joining" in readme.lower()

    # ---- manifest.json ----
    man = _read_json(out / "manifest.json")
    assert man["schema"] == "pvdb-analyze-manifest/1"
    assert man["engine_version"] == engine.ENGINE_VERSION
    assert man["generated_at"] == FIXED_TS
    assert man["data_version"] == blocks_obj["data_version"]
    assert man["input"]["n_sequences"] == 1
    assert man["input"]["total_nt"] == 6395
    assert man["input"]["sha256"] == hashlib.sha256(fasta.encode("utf-8")).hexdigest()
    assert man["params"] == blocks_obj["params"]
    assert isinstance(man["datasets"], list) and len(man["datasets"]) >= 5
    for ds in man["datasets"]:
        assert "path" in ds and "role" in ds and "version" in ds
    assert isinstance(man["method_notes"], dict) and man["method_notes"]
    assert "manifest.json" not in man["files"]
    assert "summary.tsv" in man["files"]
    assert "uncertain/reasons.json" in man["files"]
    assert "uncertain/unclassified.fasta" not in man["files"]
    for rel, info in man["files"].items():
        p = out / rel
        assert p.is_file(), "manifest lists missing file %s" % rel
        assert info["bytes"] == p.stat().st_size
        assert info["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()

    # return dict exposes manifest too
    assert result["manifest"] == man


def test_engine_determinism(tmp_path, tmv_fasta):
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"
    engine.run_analysis(tmv_fasta, {}, str(out1), title="determinism", generated_at=FIXED_TS)
    engine.run_analysis(tmv_fasta, {}, str(out2), title="determinism", generated_at=FIXED_TS)
    compared = [
        "summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv", "tree.newick",
        "README.txt", "manifest.json", "uncertain/reasons.json", "uncertain/README.txt",
    ]
    for rel in compared:
        b1 = (out1 / rel).read_bytes()
        b2 = (out2 / rel).read_bytes()
        assert b1 == b2, "non-deterministic output: %s" % rel
    # re-running into the same directory must be clean/idempotent
    engine.run_analysis(tmv_fasta, {}, str(out1), title="determinism", generated_at=FIXED_TS)
    assert (out1 / "blocks.json").read_bytes() == (out2 / "blocks.json").read_bytes()


def test_uncertain_logic_and_multi_sequence(tmp_path, tmv_fasta):
    rng = random.Random(42)
    random_seq = "".join(rng.choice("ACGT") for _ in range(500))
    short_seq = "ACGT" * 25  # 100 nt < min_len 200
    fasta = ">short_record\n%s\n>random_record\n%s\n" % (short_seq, random_seq)
    out = tmp_path / "out"
    result = engine.run_analysis(
        fasta, {"min_containment": 0.99}, str(out), title="uncertain test",
        generated_at=FIXED_TS,
    )
    rows = result["summary"]["rows"]
    assert [r["query_id"] for r in rows] == ["short_record", "random_record"]
    assert result["summary"]["n_sequences"] == 2
    assert result["summary"]["n_classified"] == 0
    assert result["summary"]["n_uncertain"] == 2
    assert rows[0]["status"] == "uncertain" and rows[0]["reason"] == "too_short"
    assert rows[1]["status"] == "uncertain" and rows[1]["reason"] == "below_containment_threshold"
    assert rows[0]["confidence"] == "low" and rows[1]["confidence"] == "low"

    reasons = _read_json(out / "uncertain" / "reasons.json")
    assert set(reasons.keys()) == {"short_record", "random_record"}
    assert reasons["short_record"]["reason"] == "too_short"
    assert "best_containment" in reasons["short_record"]
    assert "best_accession" in reasons["short_record"]
    assert reasons["random_record"]["reason"] == "below_containment_threshold"
    assert reasons["random_record"]["best_containment"] < 0.99

    unc_fasta = (out / "uncertain" / "unclassified.fasta").read_text(encoding="utf-8")
    assert ">short_record" in unc_fasta
    assert ">random_record" in unc_fasta
    man = _read_json(out / "manifest.json")
    assert "uncertain/unclassified.fasta" in man["files"]

    blocks_obj = _read_json(out / "blocks.json")
    assert blocks_obj["primary_query_id"] == "short_record"
    assert blocks_obj["blocks"]["classification"]["status"] == "uncertain"
    assert blocks_obj["blocks"]["classification"]["reason"] == "too_short"
    # full block skeleton is still present for the primary (uncertain) sequence
    for key in ("classification", "identity", "annotation", "host_vector", "symptoms",
                "quarantine", "primers", "phylogeny", "evidence"):
        assert key in blocks_obj["blocks"]
    # summary.tsv has one row per sequence
    assert len(_read_tsv(out / "summary.tsv")) == 2

    # a classified-only run has no unclassified.fasta and reasons.json == {}
    # (use a 300 nt TMV fragment, which clears min_len and min_containment)
    clean_out = tmp_path / "clean"
    tmv_seq = "".join(line.strip() for line in tmv_fasta.splitlines() if not line.startswith(">"))
    engine.run_analysis(">only\n" + tmv_seq[:300] + "\n", {}, str(clean_out), generated_at=FIXED_TS)
    clean_blocks = _read_json(clean_out / "blocks.json")
    assert clean_blocks["summary"]["rows"][0]["status"] == "classified"
    assert not (clean_out / "uncertain" / "unclassified.fasta").exists()
    assert _read_json(clean_out / "uncertain" / "reasons.json") == {}


def test_parse_params_errors_and_tree_helpers(tmp_path):
    # params defaults + clamping
    defaults = engine.normalize_params({})
    assert defaults["min_len"] == 200
    assert defaults["min_containment"] == 0.3
    assert defaults["max_sequences"] == 20
    assert defaults["kmer_k"] == 21
    assert defaults["tree_top_n"] == 5
    assert defaults["title"] == ""

    clamped = engine.normalize_params({
        "min_len": -10, "min_containment": 5, "max_sequences": 999,
        "kmer_k": 30, "tree_top_n": 99, "title": "  a\x00b\tc  ",
    })
    assert clamped["min_len"] == 0
    assert clamped["min_containment"] == 1.0
    assert clamped["max_sequences"] == 100
    assert clamped["kmer_k"] == 31
    assert clamped["tree_top_n"] == 10
    assert clamped["title"] == "a b c"

    assert engine.normalize_params({"kmer_k": 16})["kmer_k"] == 17
    assert engine.normalize_params({"kmer_k": 5})["kmer_k"] == 15
    assert engine.normalize_params({"kmer_k": 99})["kmer_k"] == 31
    assert engine.normalize_params({"max_sequences": 0})["max_sequences"] == 1

    with pytest.raises(ValueError):
        engine.normalize_params([])
    with pytest.raises(ValueError):
        engine.normalize_params({"min_len": "abc"})
    with pytest.raises(ValueError):
        engine.normalize_params({"min_containment": float("nan")})

    # FASTA parsing: CRLF, duplicate ids, U -> T, IUPAC, raw sequence
    parsed = engine.parse_fasta_text(">dup desc\r\nACGU\r\n>dup\r\nACGTNNRY\r\n")
    assert [r["id"] for r in parsed] == ["dup", "dup_2"]
    assert parsed[0]["sequence"] == "ACGT"
    assert parsed[1]["sequence"] == "ACGTNNRY"
    assert engine.parse_fasta_text("acguacgu")[0]["id"] == "query_1"
    assert engine.parse_fasta_text("acguacgu")[0]["sequence"] == "ACGTACGT"

    with pytest.raises(ValueError):
        engine.parse_fasta_text("")
    with pytest.raises(ValueError):
        engine.parse_fasta_text(">bad\n" + "ACGT" * 10 + "!!!!" * 30)
    with pytest.raises(ValueError):
        engine.parse_fasta_text(">many\nACGT\n" * 101)
    with pytest.raises(ValueError) as excinfo:
        engine.parse_fasta_text(">many\nACGT\n" * 5, max_sequences=4)
    assert "max_sequences" in str(excinfo.value)
    with pytest.raises(ValueError):
        engine.parse_fasta_text(">big\n" + "A" * (2 * 1024 * 1024 + 1))

    # ORF finder: known start/stop coordinates on both strands
    orf = engine.find_orfs("ATGAAATAA", min_nt=6)
    assert orf["n_orfs"] == 1
    assert orf["orfs"][0]["strand"] == "+"
    assert orf["orfs"][0]["start"] == 1
    assert orf["orfs"][0]["end"] == 9
    assert orf["orfs"][0]["length_nt"] == 9
    assert orf["orfs"][0]["length_aa"] == 2
    assert orf["orfs"][0]["protein_preview"] == "MK"
    rev_orf = engine.find_orfs("TTATTTCAT", min_nt=6)
    assert rev_orf["n_orfs"] == 1
    assert rev_orf["orfs"][0]["strand"] == "-"
    assert rev_orf["orfs"][0]["start"] == 1
    assert rev_orf["orfs"][0]["end"] == 9

    # NJ helper edge cases
    assert engine.build_nj_tree(["q", "r"], {(0, 1): 0.5}) == "(q,r);"
    assert engine.build_nj_tree(["q"], {}) == "q;"
    tree3 = engine.build_nj_tree(["q", "r1", "r2"], {(0, 1): 0.2, (0, 2): 0.4, (1, 2): 0.4})
    assert tree3.endswith(";") and tree3.startswith("(")
    assert "q:" in tree3 and "r1:" in tree3 and "r2:" in tree3


# ---------------------------------------------------------------------------
# Flask API tests (test_client + temporary jobs dir + tiny synthetic FASTA)
# ---------------------------------------------------------------------------

def _write_synthetic_site(root: pathlib.Path, seq: str) -> None:
    """Write the small data contract used by the API fixture.

    Production FASTA and curated datasets are release artifacts and are not
    committed.  This API test checks routing, validation and job lifecycle,
    so it uses a compact synthetic panel instead of depending on them.
    """
    site = root / "data" / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "DATA_VERSION").write_text("VERSION=test-fixture\n", encoding="utf-8")
    (site / "Plant_Virus_Ref.fasta").write_text(">SYN00000001\n" + seq + "\n", encoding="utf-8")
    columns = [
        "Accession", "Taxid", "Species_NCBI", "Species_ICTV", "Segment", "Length",
        "Nuc_Completeness", "VMR_Family", "VMR_Genus", "VMR_Species",
        "Species_Canonical", "Host", "Country", "Sequence_MD5", "Accession_Versioned",
    ]
    row = [
        "SYN00000001", "", "Synthetic test virus", "Synthetic test virus", "", str(len(seq)),
        "Complete", "", "", "Synthetic test virus", "Synthetic test virus",
        "Synthetic host", "", "", "SYN00000001.1",
    ]
    (site / "Plant_Virus_Ref.Info.tsv").write_text(
        "\t".join(columns) + "\n" + "\t".join(row) + "\n", encoding="utf-8"
    )
    (site / "virus_host_full.json").write_text('{"vtax": {}, "pairs": []}\n', encoding="utf-8")
    (site / "relation_evidence.json").write_text('{"viruses": {}}\n', encoding="utf-8")
    (site / "disease_layers_index.json").write_text(
        '{"virus_index": {}, "diseases": {}, "name_map": {}}\n', encoding="utf-8"
    )
    (site / "virus_regulatory_status.json").write_text('[]\n', encoding="utf-8")
    (site / "evidence.json").write_text('[]\n', encoding="utf-8")
    (site / "virus_aliases.json").write_text('{"alias": {}, "canon": []}\n', encoding="utf-8")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    pytest.importorskip("flask")
    # API fixtures run against a compact synthetic dataset, independent of
    # release artifacts and of module order in the full test suite.
    base = tmp_path_factory.mktemp("analyze_api")
    seq = ("ACGT" * 80)
    _write_synthetic_site(base / "repo", seq)
    jobs_dir = base / "jobs"
    old = {k: os.environ.get(k) for k in ("PVDB_ROOT", "PVDB_ANALYZE_CACHE", "PVDB_ANALYZE_JOBS")}
    os.environ["PVDB_ROOT"] = str(base / "repo")
    os.environ["PVDB_ANALYZE_CACHE"] = str(base / "cache")
    os.environ["PVDB_ANALYZE_JOBS"] = str(jobs_dir)
    app_path = ENGINE_DIR / "app.py"
    spec = importlib.util.spec_from_file_location("_pvdb_analyze_jobs_app_test", app_path)
    assert spec and spec.loader
    analyze_app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = analyze_app
    spec.loader.exec_module(analyze_app)
    application = analyze_app.create_app(jobs_dir=str(jobs_dir))
    application.config["TESTING"] = True
    try:
        yield application.test_client(), jobs_dir
    finally:
        sys.modules.pop(spec.name, None)
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _poll_job(client, job_id, timeout=30.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get("/jobs/%s" % job_id)
        assert resp.status_code == 200
        last = resp.get_json()
        if last["status"] in ("complete", "error"):
            return last
        time.sleep(0.05)
    raise AssertionError("job did not finish within %.1fs: %r" % (timeout, last))


def test_api_validation_and_health(client):
    c, _jobs_dir = client

    h = c.get("/health")
    assert h.status_code == 200
    hd = h.get_json()
    assert hd["ok"] is True
    assert hd["service"] == "pvdb-analyze"
    assert hd["version"] == engine.ENGINE_VERSION
    assert isinstance(hd["queued"], int) and isinstance(hd["running"], int)

    q = c.get("/queue")
    assert q.status_code == 200
    assert q.get_json()["ok"] is True

    assert c.post("/jobs", data=b"not json", content_type="application/json").status_code == 400
    assert c.post("/jobs", json={}).status_code == 400
    assert c.post("/jobs", json={"fasta": "   "}).status_code == 400
    assert c.post("/jobs", json={"fasta": ">x\nACGT\n", "params": ["bad"]}).status_code == 400
    bad_res = c.post("/jobs", json={"fasta": ">x\n" + "ACGT" * 10 + "!!!!" * 30})
    assert bad_res.status_code == 400
    assert bad_res.get_json()["ok"] is False and "residues" in bad_res.get_json()["error"]
    bad_title = c.post("/jobs", json={"fasta": ">x\nACGT\n", "title": 123})
    assert bad_title.status_code == 400

    # multipart validation (bad params form field)
    mp = c.post("/jobs", data={"fasta": ">x\nACGT\n", "params": "not-json"},
                content_type="multipart/form-data")
    assert mp.status_code == 400

    assert c.get("/jobs/abc").status_code == 400
    assert c.get("/jobs/abc").get_json() == {"ok": False, "error": "invalid_job_id"}
    assert c.get("/jobs/anl_20261217_000000_deadbeef").status_code == 404
    assert c.get("/jobs/anl_20261217_000000_deadbeef/result").status_code == 404
    assert c.get("/jobs/anl_20261217_000000_deadbeef/files/summary.tsv").status_code == 404
    assert c.get("/jobs/anl_20261217_000000_deadbeef/download.zip").status_code == 404
    assert c.get("/jobs/bad/files/summary.tsv").status_code == 400


def test_api_job_lifecycle_and_files(client):
    c, jobs_dir = client
    rng = random.Random(7)
    seq = "".join(rng.choice("ACGT") for _ in range(320))
    fasta = ">tiny_test %s\n" % ("x" * 10) + seq + "\n"

    r = c.post("/jobs", json={
        "fasta": fasta,
        "params": {"min_len": 200, "tree_top_n": 2},
        "title": "API tiny job",
    })
    assert r.status_code == 202
    body = r.get_json()
    assert body["ok"] is True
    assert body["status"] == "queued"
    job_id = body["job_id"]
    assert job_id.startswith("anl_")
    assert len(job_id.rsplit("_", 1)[-1]) == 32  # 128-bit capability token
    assert body["status_url"] == "/analyze/api/jobs/%s" % job_id
    assert body["result_url"] == "/analyze/api/jobs/%s/result" % job_id
    assert body["download_url"] == "/analyze/api/jobs/%s/download.zip" % job_id
    assert body["result_page"] == "/analyze/?jobID=%s" % job_id
    assert (jobs_dir / job_id / "state.json").is_file()

    st = _poll_job(c, job_id)
    assert st["status"] == "complete", st
    assert st["progress"] == 100
    assert st["stage"] == "done"
    assert st["title"] == "API tiny job"
    assert st["params"]["min_len"] == 200
    assert st["params"]["tree_top_n"] == 2
    assert st["created"] and st["finished"]
    assert st["result_url"] == "/analyze/api/jobs/%s/result" % job_id
    assert st["download_url"] == "/analyze/api/jobs/%s/download.zip" % job_id
    assert st["result_page"] == "/analyze/?jobID=%s" % job_id

    res = c.get("/jobs/%s/result" % job_id)
    assert res.status_code == 200
    rd = res.get_json()
    assert rd["ok"] is True and rd["job_id"] == job_id and rd["status"] == "complete"
    assert "blocks" in rd and "summary" in rd and "manifest" in rd
    assert rd["primary_query_id"] == "tiny_test"
    assert rd["summary"]["rows"][0]["query_id"] == "tiny_test"
    assert len(rd["summary"]["rows"][0]["query_id"]) == 9
    for key in ("classification", "identity", "annotation", "host_vector", "symptoms",
                "quarantine", "primers", "phylogeny", "evidence"):
        assert key in rd["blocks"]
    assert rd["manifest"]["input"]["n_sequences"] == 1
    assert rd["manifest"]["input"]["total_nt"] == 320

    f1 = c.get("/jobs/%s/files/summary.tsv" % job_id)
    assert f1.status_code == 200
    assert f1.content_type.startswith("text/plain")
    text = f1.get_data(as_text=True)
    assert text.startswith("query_id\tlength\tstatus\t")
    assert "tiny_test\t320\t" in text
    f2 = c.get("/jobs/%s/files/blocks.json" % job_id)
    assert f2.status_code == 200
    assert f2.content_type.startswith("application/json")
    assert json.loads(f2.get_data(as_text=True))["primary_query_id"] == "tiny_test"
    f3 = c.get("/jobs/%s/files/uncertain/reasons.json" % job_id)
    assert f3.status_code == 200
    assert json.loads(f3.get_data(as_text=True))

    # path traversal / non-whitelisted files are rejected
    for bad in ("state.json", "../state.json", "uncertain/../blocks.json", "nope.txt"):
        rb = c.get("/jobs/%s/files/%s" % (job_id, bad))
        assert rb.status_code == 404, bad

    z = c.get("/jobs/%s/download.zip" % job_id)
    assert z.status_code == 200
    assert z.content_type.startswith("application/zip")
    assert "attachment" in z.headers.get("Content-Disposition", "")
    assert ("pvdb_analyze_%s.zip" % job_id) in z.headers.get("Content-Disposition", "")
    names = set(zipfile.ZipFile(io.BytesIO(z.data)).namelist())
    assert {"summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv", "tree.newick",
            "manifest.json", "README.txt", "uncertain/reasons.json", "uncertain/README.txt"} <= names


def test_api_multipart_upload(client):
    c, _jobs_dir = client
    rng = random.Random(11)
    seq = "".join(rng.choice("ACGT") for _ in range(280))
    fasta = ">upload_seq\n" + seq + "\n"
    r = c.post("/jobs", data={
        "files": (io.BytesIO(fasta.encode("utf-8")), "tiny.fasta"),
        "params": json.dumps({"tree_top_n": 1}),
        "title": "uploaded",
    }, content_type="multipart/form-data")
    assert r.status_code == 202
    job_id = r.get_json()["job_id"]
    st = _poll_job(c, job_id)
    assert st["status"] == "complete", st
    res = c.get("/jobs/%s/result" % job_id).get_json()
    assert res["primary_query_id"] == "upload_seq"
    assert res["params"]["tree_top_n"] == 1
    assert res["title"] == "uploaded"
