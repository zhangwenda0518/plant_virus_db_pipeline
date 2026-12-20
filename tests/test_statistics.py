# -*- coding: utf-8 -*-
"""Tests for the /statistics/ generator, snapshot and page markup."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_statistics.py"
PAGE = ROOT / "src/web/site" / "statistics" / "index.html"
APP_JS = ROOT / "src/web/site" / "statistics" / "app.js"
SNAPSHOT = ROOT / "data" / "site" / "statistics.json"


def _load_module():
    spec = importlib.util.spec_from_file_location("pvdb_build_statistics", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bs = _load_module()


def _ts(day: str, hour: int = 12) -> float:
    return datetime.fromisoformat(day + "T%02d:00:00+00:00" % hour).timestamp()


def _make_registry(path: Path, rows) -> Path:
    """rows: iterable of (service, status, created_epoch)."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE jobs ("
            "service TEXT NOT NULL, job_id TEXT NOT NULL,"
            "status TEXT DEFAULT 'queued', created REAL NOT NULL,"
            "updated REAL NOT NULL, PRIMARY KEY (service, job_id))")
        for idx, (service, status, created) in enumerate(rows):
            conn.execute(
                "INSERT INTO jobs(service,job_id,status,created,updated) "
                "VALUES(?,?,?,?,?)",
                (service, "job-%d" % idx, status, created, created))
        conn.commit()
    finally:
        conn.close()
    return path


# ---------------------------------------------------------------------------
# NUMBERS.md / DATA_VERSION parsing
# ---------------------------------------------------------------------------
def test_parse_numbers_md_basic():
    text = "\n".join([
        "# title",
        "| 键 | 值 | 来源 | 产物时间 |",
        "|---|---|---|---|",
        "| `ref_records` | 8,798 | `data/site/Plant_Virus_Ref.Info.tsv` | 2026-12-17 |",
        "| `ref_nr_records` | 8567 | x | 2026-12-17 |",
        "| `ref_strict_plant_cover_pct` | 96.7% | 2689 / 2782 | 2026-12-17 |",
        "| `not_a_key` |  | x | 2026-12-17 |",
        "| `bad key!` | 123 | x | 2026-12-17 |",
        "not a table row",
        "| `extra` | 1,234,567 | x | 2026-12-17 |",
    ])
    parsed = bs.parse_numbers_md(text)
    assert parsed["ref_records"] == 8798
    assert parsed["ref_nr_records"] == 8567
    assert parsed["ref_strict_plant_cover_pct"] == "96.7%"
    assert parsed["extra"] == 1234567
    assert "not_a_key" not in parsed
    assert "bad key!" not in parsed
    assert "键" not in parsed


def test_real_numbers_md_expected_values():
    text = (ROOT / "data" / "site" / "NUMBERS.md").read_text(encoding="utf-8")
    numbers = bs.parse_numbers_md(text)
    assert numbers["ref_records"] == 8798
    assert numbers["ref_nr_records"] == 8567
    assert numbers["full_records"] == 213194
    assert numbers["coverage_entries"] == 5058
    assert numbers["evidence_entries"] == 793
    assert numbers["photos"] == 7820
    assert numbers["primer_pairs"] == 83830
    assert numbers["compounds"] == 1697

    scale = bs.build_data_scale(numbers)
    assert 12 <= len(scale) <= 24
    by_key = {item["key"]: item for item in scale}
    assert by_key["ref_records"]["value"] == 8798
    assert by_key["ref_nr_records"]["value"] == 8567
    assert by_key["full_records"]["value"] == 213194
    for item in scale:
        assert set(item) == {"key", "label", "label_zh", "value",
                             "unit", "source", "page"}
        assert isinstance(item["value"], int)
        assert item["source"] == "data/site/NUMBERS.md"
        assert item["page"].startswith("/")
    # Curated cards never include keys absent from the parsed table.
    assert all(item["key"] in numbers for item in scale)


def test_parse_data_version_and_candidate():
    kv = bs.parse_data_version(
        "# comment\nVERSION=2026-12-07\nCANDIDATE_EDITION=2026-12-17-rc2\n"
        "CANDIDATE_STATUS=HOLD\nCANDIDATE_REF_HEADERS=8798\n")
    assert kv["VERSION"] == "2026-12-07"
    cand = bs.parse_candidate_edition(kv)
    assert cand["edition"] == "2026-12-17-rc2"
    assert cand["status"] == "HOLD"
    assert cand["counts"] == {"ref_headers": 8798}

    assert bs.parse_candidate_edition(bs.parse_data_version("VERSION=2026-12-07\n")) is None

    real = bs.parse_data_version(
        (ROOT / "data" / "site" / "DATA_VERSION").read_text(encoding="utf-8"))
    assert real.get("VERSION")
    assert bs.parse_candidate_edition(real) is not None


def test_parse_now_is_utc_and_deterministic():
    assert bs.parse_now("2026-12-17").strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-12-17T00:00:00Z"
    assert bs.parse_now("2026-12-17T08:30:00+08:00").strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-12-17T00:30:00Z"
    dt = bs.parse_now(datetime(2026, 12, 17, 23, 59, tzinfo=timezone.utc))
    assert dt.date().isoformat() == "2026-12-17"


# ---------------------------------------------------------------------------
# Usage aggregation
# ---------------------------------------------------------------------------
def test_collect_usage_aggregates_aliases_and_last7(tmp_path):
    db = _make_registry(tmp_path / "jobs.sqlite", [
        ("taxablast", "finished", _ts("2026-12-17")),
        ("taxablast", "failed", _ts("2026-12-16")),
        ("taxablast", "pending", _ts("2026-12-11")),
        ("evolution", "running", _ts("2026-12-17")),
        ("evolution", "canceled", _ts("2026-12-15")),
        ("docking", "done", _ts("2026-12-17")),
        ("docking", "completed", _ts("2026-12-10")),  # outside 7-day window
        ("mystery", "weird", _ts("2026-12-14")),
    ])
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    usage = bs.collect_usage(db, now)

    assert usage["available"] is True
    assert usage["reason"] == ""
    assert usage["source"] == "pvdb_jobs registry"
    assert usage["totals"] == {
        "all": 8, "active": 3, "done": 3, "error": 1, "cancelled": 1,
    }
    assert list(usage["totals"]) == ["all", "active", "done", "error", "cancelled"]

    services = [s["service"] for s in usage["by_service"]]
    assert services == ["taxablast", "docking", "evolution", "mystery"]
    by = {s["service"]: s for s in usage["by_service"]}
    assert by["taxablast"]["label"] == "TaxaBLAST"
    assert by["docking"]["label"] == "Molecular Docking"
    assert by["docking"]["label_zh"] == "分子对接"
    assert by["mystery"]["label"] == "mystery"
    assert set(by["taxablast"]) == {
        "service", "label", "label_zh", "total", "done", "active", "error"}
    assert by["taxablast"]["total"] == 3
    assert by["taxablast"]["done"] == 1
    assert by["taxablast"]["active"] == 1
    assert by["taxablast"]["error"] == 1
    assert by["docking"]["total"] == 2 and by["docking"]["done"] == 2
    assert by["evolution"]["total"] == 2 and by["evolution"]["active"] == 1
    assert by["mystery"]["total"] == 1 and by["mystery"]["active"] == 1
    assert "cancelled" not in by["evolution"]

    last7 = usage["last7"]
    assert last7["dates"] == [
        "2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14",
        "2026-12-15", "2026-12-16", "2026-12-17",
    ]
    assert len(last7["total"]) == 7
    assert last7["total"] == [1, 0, 0, 1, 1, 1, 3]
    series = {s["service"]: s["values"] for s in last7["series"]}
    assert list(series) == ["taxablast", "evolution", "docking", "mystery"]
    assert series["taxablast"] == [1, 0, 0, 0, 0, 1, 1]
    assert series["evolution"] == [0, 0, 0, 0, 1, 0, 1]
    assert series["docking"] == [0, 0, 0, 0, 0, 0, 1]
    assert series["mystery"] == [0, 0, 0, 1, 0, 0, 0]
    assert usage["top_last7"] == [
        {"service": "taxablast", "count": 3},
        {"service": "evolution", "count": 2},
        {"service": "docking", "count": 1},
        {"service": "mystery", "count": 1},
    ]


def test_collect_usage_series_limit_and_missing_days(tmp_path):
    rows = []
    for idx in range(6):
        rows.append(("svc%02d" % idx, "done", _ts("2026-12-17")))
    rows.append(("svc00", "error", _ts("2026-12-17")))
    db = _make_registry(tmp_path / "jobs.sqlite", rows)
    usage = bs.collect_usage(db, "2026-12-17")
    assert usage["available"] is True
    assert len(usage["last7"]["series"]) == 4
    assert len(usage["top_last7"]) == 5
    for item in usage["last7"]["series"]:
        assert len(item["values"]) == 7
        assert item["values"][-1] >= 1
    assert usage["last7"]["total"] == [0, 0, 0, 0, 0, 0, 7]
    assert usage["top_last7"][0] == {"service": "svc00", "count": 2}


def test_collect_usage_missing_registry(tmp_path):
    usage = bs.collect_usage(tmp_path / "does-not-exist.sqlite", "2026-12-17")
    assert usage["available"] is False
    assert "no job registry found" in usage["reason"]
    assert usage["totals"] == {
        "all": 0, "active": 0, "done": 0, "error": 0, "cancelled": 0,
    }
    assert usage["by_service"] == []
    assert usage["top_last7"] == []
    assert len(usage["last7"]["dates"]) == 7
    assert usage["last7"]["series"] == []
    assert usage["last7"]["total"] == [0] * 7
    assert usage["source"] == "pvdb_jobs registry"


def test_collect_usage_corrupt_registry(tmp_path):
    bad = tmp_path / "jobs.sqlite"
    bad.write_bytes(b"this is not a sqlite database")
    usage = bs.collect_usage(bad, "2026-12-17")
    assert usage["available"] is False
    assert "unreadable" in usage["reason"]
    assert usage["totals"]["all"] == 0


def test_collect_usage_handles_empty_registry(tmp_path):
    db = _make_registry(tmp_path / "jobs.sqlite", [])
    usage = bs.collect_usage(db, "2026-12-17")
    assert usage["available"] is True
    assert usage["totals"]["all"] == 0
    assert usage["by_service"] == []
    assert usage["last7"]["total"] == [0] * 7


# ---------------------------------------------------------------------------
# Visitors / document assembly
# ---------------------------------------------------------------------------
def test_collect_visitors_missing_and_present(tmp_path):
    missing = bs.collect_visitors(tmp_path)
    assert missing["available"] is False
    assert "reason" in missing

    data_dir = tmp_path / "data" / "site"
    data_dir.mkdir(parents=True)
    raw = {
        "generated_at": "2026-12-01 10:00:00 +0800",
        "unique_visitors": 7,
        "countries": 3,
        "total_views": 99,
        "today_views": 5,
        "data": [
            {"name": "China", "value": 4},
            {"name": "France", "value": 2},
            {"name": "Japan", "value": 1},
        ],
    }
    (data_dir / "visitor_map.json").write_text(
        json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    got = bs.collect_visitors(tmp_path)
    assert got["available"] is True
    assert got["generated_at"] == raw["generated_at"]
    assert got["unique_visitors"] == 7
    assert got["countries"] == 3
    assert got["total_views"] == 99 and got["today_views"] == 5
    assert got["top"] == [
        {"name": "China", "value": 4},
        {"name": "France", "value": 2},
        {"name": "Japan", "value": 1},
    ]


def test_build_document_real_repo_is_consistent_and_serializable():
    now = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    doc = bs.build_document(ROOT, now, "/definitely/not/a/registry.sqlite")

    assert doc["schema"] == "pvdb-statistics/1.0"
    assert doc["generated_at"] == "2026-12-17T00:00:00Z"
    assert doc["as_of_date"] == "2026-12-17"

    kv = bs.parse_data_version(
        (ROOT / "data" / "site" / "DATA_VERSION").read_text(encoding="utf-8"))
    cand = bs.parse_candidate_edition(kv)
    expected_version = (cand or {}).get("edition") or kv.get("VERSION")
    assert doc["data_version"] == expected_version
    assert doc["candidate_edition"] == cand

    numbers = bs.parse_numbers_md(
        (ROOT / "data" / "site" / "NUMBERS.md").read_text(encoding="utf-8"))
    scale_by_key = {item["key"]: item for item in doc["data_scale"]}
    assert scale_by_key["ref_records"]["value"] == 8798
    assert scale_by_key["ref_nr_records"]["value"] == 8567
    for key, value in doc["number_highlights"].items():
        assert numbers[key] == value
        assert isinstance(value, int)
    assert doc["number_highlights"]["ref_records"] == 8798
    assert doc["number_highlights"]["ref_nr_records"] == 8567

    assert doc["usage"]["available"] is False
    assert doc["visitors"]["available"] is True
    visitors_raw = json.loads(
        (ROOT / "data" / "site" / "visitor_map.json").read_text(encoding="utf-8"))
    assert doc["visitors"]["unique_visitors"] == visitors_raw["unique_visitors"]
    assert doc["visitors"]["top"]

    # Must be JSON serializable and survive a round trip.
    encoded = json.dumps(doc, ensure_ascii=False)
    assert json.loads(encoded)["schema"] == "pvdb-statistics/1.0"


def test_build_document_temp_root_with_registry(tmp_path):
    data_dir = tmp_path / "data" / "site"
    data_dir.mkdir(parents=True)
    (data_dir / "NUMBERS.md").write_text(
        "| 键 | 值 | 来源 | 产物时间 |\n|---|---|---|---|\n"
        "| `ref_records` | 1,234 | x | 2026-12-17 |\n"
        "| `ref_nr_records` | 1000 | x | 2026-12-17 |\n"
        "| `photos` | 42 | x | 2026-12-17 |\n",
        encoding="utf-8")
    (data_dir / "DATA_VERSION").write_text(
        "# frozen\nVERSION=2026-12-01\n", encoding="utf-8")
    (data_dir / "visitor_map.json").write_text(
        json.dumps({"generated_at": "g", "unique_visitors": 3, "countries": 1,
                    "data": [{"name": "Chile", "value": 3}]}),
        encoding="utf-8")
    db = _make_registry(tmp_path / "jobs.sqlite", [
        ("taxablast", "done", _ts("2026-12-17")),
        ("primer", "queued", _ts("2026-12-16")),
    ])

    doc = bs.build_document(tmp_path, "2026-12-17T03:04:05Z", db)
    assert doc["data_version"] == "2026-12-01"
    assert doc["candidate_edition"] is None
    assert doc["generated_at"] == "2026-12-17T03:04:05Z"
    assert [item["key"] for item in doc["data_scale"]] == [
        "ref_records", "ref_nr_records", "photos"]
    scale = {item["key"]: item for item in doc["data_scale"]}
    assert scale["ref_records"]["value"] == 1234
    assert scale["ref_nr_records"]["value"] == 1000
    assert doc["number_highlights"] == {"ref_records": 1234, "ref_nr_records": 1000, "photos": 42}
    assert doc["usage"]["available"] is True
    assert doc["usage"]["totals"]["all"] == 2
    assert doc["usage"]["totals"]["done"] == 1
    assert doc["usage"]["totals"]["active"] == 1
    assert doc["visitors"] == {
        "available": True, "source": "data/site/visitor_map.json",
        "generated_at": "g", "unique_visitors": 3, "countries": 1,
        "top": [{"name": "Chile", "value": 3}],
    }


def test_cli_writes_deterministic_json(tmp_path):
    out1 = tmp_path / "stats1.json"
    out2 = tmp_path / "stats2.json"
    cmd = [
        sys.executable, str(SCRIPT),
        "--now", "2026-12-17T00:00:00Z",
        "--job-registry", str(tmp_path / "missing.sqlite"),
        "--out", str(out1),
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    cmd[cmd.index(str(out1))] = str(out2)
    proc2 = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc2.returncode == 0, proc2.stderr

    b1 = out1.read_bytes()
    b2 = out2.read_bytes()
    assert b1 == b2
    doc = json.loads(b1.decode("utf-8"))
    assert doc["schema"] == "pvdb-statistics/1.0"
    assert doc["as_of_date"] == "2026-12-17"
    assert doc["usage"]["available"] is False
    assert "ref_records" in {x["key"] for x in doc["data_scale"]}
    assert b1.endswith(b"\n")


# ---------------------------------------------------------------------------
# Page markup / script guards
# ---------------------------------------------------------------------------
def test_statistics_page_head_contract():
    html = PAGE.read_text(encoding="utf-8")
    head = html[:html.find("</head>")]
    assert len(re.findall(r"<meta\s+charset", head, re.I)) == 1
    assert len(re.findall(r'name=["\']viewport', head)) == 1
    favicons = re.findall(r'rel="(?:shortcut )?icon"[^>]*href="([^"]+)"', head)
    assert favicons == ["/favicon.svg"]
    assert "<title" in head and "</title>" in head
    assert 'name="description"' in head
    assert 'rel="canonical" href="https://plantvirusdb.top/statistics/"' in head
    for prop in ("og:title", "og:description", "og:url"):
        assert 'property="%s"' % prop in head
    assert 'property="og:url" content="https://plantvirusdb.top/statistics/"' in head
    assert re.search(r'<script src="/lib/site-nav\.js\?v=[0-9a-f]{8,}"></script>', head)
    assert re.search(r'<script src="/i18n\.js\?v=[0-9a-zA-Z._-]+"></script>', head)
    # no external CDN scripts
    assert "cdn." not in html and "https://cdn" not in html


def test_statistics_page_i18n_and_placeholders():
    html = PAGE.read_text(encoding="utf-8")
    assert not re.findall(r'data-i18n(?:-html|-aria|-title)?="[^"\n]*<', html)
    assert "{{" not in html and "}}" not in html and "${" not in html
    assert 'id="data-scale"' in html
    assert 'id="coverage"' not in html
    assert 'id="coverage-stats"' not in html
    assert 'id="service-usage"' in html
    assert 'id="visitors"' in html
    assert 'id="methodology"' in html
    assert 'id="scale-grid"' in html
    assert 'id="usage-chart"' in html
    assert 'id="usage-chart-fallback"' in html
    assert 'id="visitor-map"' in html
    assert 'id="load-error"' in html


def test_statistics_page_internal_links_resolve():
    html = PAGE.read_text(encoding="utf-8")
    dynamic = {"/task-center/", "/analyze/", "/primers/",
               "/structures3d/", "/pamirdb/"}

    def resolves(url: str) -> bool:
        path = url.split("#", 1)[0].split("?", 1)[0]
        if path in dynamic or any(p.endswith("/") and path.startswith(p) for p in dynamic):
            return True
        if path == "/reference/":
            return (ROOT / "src/web/site" / "reference_index.html").is_file()
        rel = path.lstrip("/")
        target = ROOT / "src/web/site" / rel
        if path.endswith("/"):
            target = target / "index.html"
        return target.is_file()

    urls = re.findall(r'(?:href|src)="([^"]+)"', html)
    internal = [u for u in urls if u.startswith("/") and not u.startswith("//")]
    assert internal
    broken = [u for u in internal if not resolves(u)]
    assert not broken, broken
    assert "/numbers.html" in internal


def test_statistics_coverage_unified_tabs_and_public_entry():
    pages = {
        "statistics/index.html": "/statistics/",
        "statistics/coverage/index.html": "/statistics/coverage/",
        "statistics/charts/index.html": "/statistics/charts/",
        "statistics/overview/index.html": "/statistics/overview/",
        "statistics/atlas/index.html": "/statistics/atlas/",
    }
    expected = [
        "/statistics/",
        "/statistics/coverage/",
        "/statistics/charts/",
        "/statistics/overview/",
        "/statistics/atlas/",
    ]
    for rel, active in pages.items():
        html = (ROOT / "src/web/site" / rel).read_text(encoding="utf-8")
        match = re.search(r'<nav class="subtabs"[^>]*>(.*?)</nav>', html, re.S)
        assert match, rel
        nav = match.group(1)
        hrefs = re.findall(r'<a href="([^"]+)"', nav)
        assert hrefs == expected, (rel, hrefs)
        active_re = r'<a href="%s"[^>]*class="on"[^>]*aria-current="page"' % re.escape(active)
        assert re.search(active_re, nav), (rel, active)

    nav_src = (ROOT / "src/web/site" / "lib" / "site-nav.js").read_text(encoding="utf-8")
    stats = re.search(r"t: 'Statistics', h: '/statistics/'.*?\]\},", nav_src, re.S)
    assert stats
    for route in expected:
        assert route in stats.group(0), route
    assert "h: '/coverage/'" not in stats.group(0)
    admin = re.search(r"var ADMIN_GROUP = \{.*?\n  \};", nav_src, re.S)
    assert admin and "/coverage/" not in admin.group(0)

    home = (ROOT / "src/web/site" / "index.html").read_text(encoding="utf-8")
    # The redesigned homepage uses metric cards; the old /coverage/ entry must
    # not survive there or in the admin section.
    assert 'href="/coverage/"' not in home
    admin_section = re.search(r'id="adminSection".*?</section>', home, re.S)
    assert admin_section and 'href="/coverage/"' not in admin_section.group(0)

    # Old /coverage/* URLs are redirect stubs only.
    for old, target in (
        ("coverage/index.html", "/statistics/coverage/"),
        ("coverage/charts/index.html", "/statistics/charts/"),
        ("coverage/overview/index.html", "/statistics/overview/"),
    ):
        stub = (ROOT / "src/web/site" / old).read_text(encoding="utf-8")
        assert 'name="robots" content="noindex, follow"' in stub
        assert "location.replace('%s'" % target in stub
        assert 'url=%s' % target in stub


def test_suite_pages_have_single_owner_for_each_dataset():
    """Coverage quality and platform scale must not be repeated across tabs."""
    charts_html = (ROOT / "src/web/site" / "statistics" / "charts" / "index.html").read_text(encoding="utf-8")
    for chart_id in ("ch-layers", "ch-missing", "ch-completeness", "ch-curation",
                     "ch-confidence", "ch-buckets", "ch-scatter"):
        assert 'id="%s"' % chart_id in charts_html, chart_id
    assert 'id="ch-coverage"' not in charts_html
    charts_js = (ROOT / "src/web/site" / "statistics" / "charts" / "app.js").read_text(encoding="utf-8")
    assert "drawCoverage" not in charts_js
    assert "core_completeness_distribution" in charts_js
    assert "curation_density_distribution" in charts_js

    overview = json.loads((ROOT / "data" / "site" / "overview.json").read_text(encoding="utf-8"))
    assert overview["total"] == len(overview["panels"]) == 42
    assert len(overview["sections"]) == 7
    old_ids = {p.get("old_id") for p in overview["panels"]}
    assert not ({"I", "Y", "Z", "AA", "S"} & old_ids)
    titles = {p["title"] for p in overview["panels"]}
    for removed in ("Species resource coverage", "Species missing each dimension",
                    "Core completeness", "Curation density", "Platform scale"):
        assert removed not in titles, removed

    atlas = (ROOT / "src/web/site" / "statistics" / "atlas" / "index.html").read_text(encoding="utf-8")
    atlas_js = (ROOT / "src/web/site" / "statistics" / "atlas" / "app.js").read_text(encoding="utf-8")
    assert 'id="ch-radar"' not in atlas
    assert 'id="kpi-strip"' not in atlas
    assert "radarOption" not in atlas_js
    assert "renderKpis" not in atlas_js

    coverage = (ROOT / "src/web/site" / "statistics" / "coverage" / "index.html").read_text(encoding="utf-8")
    assert "Moved to its own tab" not in coverage
    assert "Open the six interactive plots" not in coverage


def test_statistics_app_js_safe_and_uses_snapshot():
    js = APP_JS.read_text(encoding="utf-8")
    assert "innerHTML" not in js
    assert "/data/statistics.json" in js
    assert "/data/coverage_summary.json" not in js
    assert "/data/visitor_map.json" in js
    assert "/data/visitor_world_paths.json" in js
    assert "textContent" in js
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(APP_JS)],
                              capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
    else:
        pytest.skip("node not installed; syntax check skipped")


def test_committed_snapshot_shape_if_present():
    if not SNAPSHOT.is_file():
        pytest.skip("data/site/statistics.json has not been generated")
    doc = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert doc["schema"] == "pvdb-statistics/1.0"
    assert re.match(r"^\d{4}-\d{2}-\d{2}$", doc["as_of_date"])
    assert doc["generated_at"].endswith("Z")
    assert isinstance(doc["data_scale"], list)
    assert isinstance(doc["usage"], dict)
    assert "available" in doc["usage"]
    assert isinstance(doc["visitors"], dict)
