# -*- coding: utf-8 -*-
"""Guards for the download-centre dataset cards and the componentized citation page.

Covers:
* ``scripts/build_download_manifest.py`` (parser, sizes, hashes, --check,
  determinism, unresolved-route handling);
* ``src/web/site/download.html`` (manifest chips hook, card count, structure, i18n);
* ``src/web/site/citation.html`` (layers, preserved citation formats, copy buttons,
  required head tags, internal links).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
SCRIPTS = ROOT / "scripts"
DOWNLOAD_HTML = DOCS / "download.html"
CITATION_HTML = DOCS / "citation.html"
DATA = ROOT / "data" / "site"
MANIFEST_PATH = DATA / "download_manifest.json"
BUILDER_PATH = SCRIPTS / "build_download_manifest.py"

sys.path.insert(0, str(SCRIPTS))
import site_pages  # noqa: E402
import check_site_quality  # noqa: E402

_spec = importlib.util.spec_from_file_location("build_download_manifest", BUILDER_PATH)
bdm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bdm)

UNCLOSED_I18N = re.compile(r'data-i18n(?:-[a-z]+)?="[^"\n]*<')
COPY_IDS = (
    "cite-recommended",
    "cite-apa",
    "cite-gbt",
    "cite-bibtex",
    "cite-ris",
    "cite-data-layer",
)


@pytest.fixture(scope="module")
def manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Part 1 — manifest generator and download centre
# ---------------------------------------------------------------------------
def test_manifest_cli_output_is_current_and_deterministic(tmp_path: Path) -> None:
    fresh = tmp_path / "manifest.json"
    proc = subprocess.run(
        [sys.executable, str(BUILDER_PATH), "--output", str(fresh)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr

    # Release binaries are intentionally absent from the source checkout.
    # Rebuilding in that condition would replace recorded sizes with nulls,
    # so compare checked-in freshness only when those artifacts exist.
    saved = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    missing_release = False
    for res in saved["resources"]:
        for entry in res["files"]:
            if entry.get("size_bytes") is None:
                continue
            local = bdm.resolve_local(entry["href"], DOCS)
            if local is None or not local.is_file():
                missing_release = True
                break
        if missing_release:
            break
    if missing_release:
        second = tmp_path / "manifest-2.json"
        proc2 = subprocess.run(
            [sys.executable, str(BUILDER_PATH), "--output", str(second)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert proc2.returncode == 0, proc2.stdout + "\n" + proc2.stderr
        assert fresh.read_bytes() == second.read_bytes()
        return

    assert fresh.read_bytes() == MANIFEST_PATH.read_bytes()
    check = subprocess.run(
        [sys.executable, str(BUILDER_PATH), "--check"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
    )
    assert check.returncode == 0, check.stdout + "\n" + check.stderr


def test_manifest_structure_hashes_and_local_paths(manifest: dict) -> None:
    assert manifest["schema"] == "pvdb-download-manifest/1.0"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", manifest["generated"])
    assert manifest["count"] == len(manifest["resources"]) >= 40
    assert sum(manifest["categories"].values()) == manifest["count"]
    assert manifest["data_version"]["candidate_edition"]
    assert manifest["data_version"]["version"]

    required = {
        "title", "cat", "href", "format", "size_bytes", "sha256", "version",
        "license", "citation", "file_count", "files",
    }
    for res in manifest["resources"]:
        assert required <= set(res), res.get("title")
        assert res["title"], res
        assert res["cat"], res["title"]
        assert res["format"], res["title"]
        assert res["citation"] == "/citation.html"
        assert isinstance(res["license"], str) and res["license"]
        assert "downloads" not in res  # no fabricated download counters
        assert res["file_count"] == len(res["files"]), res["title"]
        for entry in res["files"]:
            assert "href" in entry
            if entry["size_bytes"] is None:
                continue
            local = bdm.resolve_local(entry["href"], DOCS)
            if local is None or not local.is_file():
                # Gitignored release artifacts retain their recorded sizes in
                # the published manifest.  Full release CI validates them;
                # a source checkout validates every file that is present.
                href = entry["href"].split("?", 1)[0].split("#", 1)[0]
                assert href.startswith(("data/", "/data/", "/downloads/", "/reference/data/")), (res["title"], entry["href"])
                continue
            assert local.stat().st_size == entry["size_bytes"], (res["title"], entry["href"])
            if entry["sha256"] is not None:
                assert re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]), entry["href"]
                assert entry["size_bytes"] <= bdm.SHA256_MAX_BYTES, entry["href"]
            else:
                assert entry["size_bytes"] > bdm.SHA256_MAX_BYTES, entry["href"]

    ref = next(r for r in manifest["resources"] if r["title"] == "Plant_Virus_Ref.nr.fasta")
    assert ref["cat"] == "reference"
    assert ref["format"] == "FASTA"
    assert ref["href"] == "data/Plant_Virus_Ref.nr.fasta"
    # Release FASTA files are intentionally ignored by source control.  A
    # checkout without those release artifacts still validates the manifest
    # schema above; artifact-dependent measurements run where they exist.
    ref_path = DATA / "Plant_Virus_Ref.nr.fasta"
    if not ref_path.is_file():
        pytest.skip("release FASTA artifacts are not present in this source checkout")
    assert isinstance(ref["size_bytes"], int) and ref["size_bytes"] > 0
    assert ref["size_bytes"] == ref_path.stat().st_size
    assert ref["sha256"] == hashlib.sha256(ref_path.read_bytes()).hexdigest()
    assert ref["version"]
    assert ref["license"]

    # Files above the hashing threshold keep size only.
    full = next(r for r in manifest["resources"] if r["title"] == "Plant_Virus_Full.fasta")
    assert full["size_bytes"] and full["size_bytes"] > bdm.SHA256_MAX_BYTES
    assert full["sha256"] is None


def test_manifest_parser_and_check_on_fixture(tmp_path: Path) -> None:
    docs = tmp_path / "src/web/site"
    data = docs / "data"
    data.mkdir(parents=True)
    (data / "DATA_VERSION").write_text(
        "VERSION=2026-12-07\nCANDIDATE_EDITION=2026-12-17-rc9\n", encoding="utf-8"
    )
    (data / "a.txt").write_text("hello", encoding="utf-8")
    html = """
    <article class="card" data-cat="reference" data-search="demo">
      <div class="card-top"><span class="fmt fa">FASTA</span></div>
      <h3>Demo &amp; file</h3>
      <div class="metrics"><span>1 seq</span></div>
      <div class="acts"><a class="btn primary" href="data/a.txt" download>Download</a><a class="btn ghost" href="/api/v1">API</a></div>
    </article>
    <article class="card" data-cat="api" data-search="portal">
      <div class="card-top"><span class="fmt api">REST</span></div>
      <h3>Portal</h3>
      <div class="acts"><a class="btn primary" href="/api/v1">Open</a></div>
    </article>
    """
    (docs / "download.html").write_text(html, encoding="utf-8")
    out = data / "download_manifest.json"

    assert bdm.main(["--docs-root", str(docs), "--check"]) == 1
    assert bdm.main(["--docs-root", str(docs)]) == 0
    first = out.read_text(encoding="utf-8")
    parsed = json.loads(first)

    assert parsed["count"] == 2
    assert parsed["generated"] == "2026-12-17"
    assert parsed["data_version"]["candidate_edition"] == "2026-12-17-rc9"
    res_demo, res_portal = parsed["resources"]
    assert res_demo["title"] == "Demo & file"
    assert res_demo["format"] == "FASTA"
    assert res_demo["href"] == "data/a.txt"
    assert res_demo["size_bytes"] == 5
    assert res_demo["sha256"] == hashlib.sha256(b"hello").hexdigest()
    assert res_demo["license"] == "See /license.html"
    assert res_demo["version"] == "2026-12-17-rc9"
    assert res_demo["file_count"] == 1
    assert res_portal["href"] == "/api/v1"
    assert res_portal["size_bytes"] is None
    assert res_portal["sha256"] is None
    assert res_portal["license"] == "MIT"
    assert res_portal["version"] is None
    assert res_portal["file_count"] == 0

    # Deterministic re-run and --check behaviour after HTML changes.
    assert bdm.main(["--docs-root", str(docs), "--check"]) == 0
    assert bdm.main(["--docs-root", str(docs)]) == 0
    assert out.read_text(encoding="utf-8") == first
    (docs / "download.html").write_text(html.replace("Demo &amp; file", "Changed"), encoding="utf-8")
    assert bdm.main(["--docs-root", str(docs), "--check"]) == 1


def test_download_page_manifest_hooks_and_structure(manifest: dict) -> None:
    html = DOWNLOAD_HTML.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    assert "download_manifest.json" in html
    assert "data/download_manifest.json" in html
    assert ".meta-chips" in html and ".meta-chips .chip" in html
    assert "meta-chips" in html and "cache: 'no-store'" in html
    assert "createElement" in html and "textContent" in html
    # The injected metadata must use safe DOM APIs only.
    inline_scripts = "\n".join(
        s.get_text() for s in soup.find_all("script") if not s.get("src")
    )
    assert "innerHTML" not in inline_scripts
    assert "navigator.clipboard" in inline_scripts

    cards = soup.select("article.card")
    assert len(cards) >= 40
    assert len(cards) == manifest["count"]
    assert not [c for c in cards if c.find_parent(class_="card")]

    # Existing search/filter wiring and representative download links stay intact.
    assert soup.find(id="dlq") is not None
    assert soup.find(id="dlclear") is not None
    assert soup.find(id="dlcount") is not None
    hrefs = {a.get("href") for a in soup.find_all("a", href=True)}
    for expected in (
        "data/Plant_Virus_Ref.nr.fasta",
        "/genes/data/plant_antiviral_genes_master.tsv",
        "/downloads/qpd_regulation_files.zip",
        "/citation.html",
        "/license.html",
        "/data/download_manifest.json",
    ):
        assert expected in hrefs, expected

    # Structural sanity: balanced divs and no swallowed data-i18n quotes.
    assert len(re.findall(r"<div\b", html)) == len(re.findall(r"</div>", html))
    assert not UNCLOSED_I18N.findall(html)


# ---------------------------------------------------------------------------
# Part 2 — citation page componentization
# ---------------------------------------------------------------------------
def test_citation_page_layers_and_preserved_formats() -> None:
    html = CITATION_HTML.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    for section_id in ("main", "modules", "third-party", "versioning"):
        section = soup.find(id=section_id)
        assert section is not None, section_id
        assert section.find(["h2", "h3"]) is not None, section_id
    # Three citation layers plus the preserved versioning section.
    assert soup.find(id="modules").find("table") is not None
    assert len(soup.select("#modules tbody tr")) >= 8
    assert soup.find(id="third-party").select(".tool-card")

    for target_id in COPY_IDS:
        pre = soup.find(id=target_id)
        assert pre is not None and pre.name == "pre", target_id

    recommended = soup.find(id="cite-recommended").get_text()
    assert "Institute of Medicinal Plant Development" in recommended
    assert "https://plantvirusdb.top/" in recommended
    # Visit dates are user-selected; a fixed access date must not ship in the template.
    assert "Accessed " not in recommended
    assert soup.select_one("input#visit-date[required]") is not None
    assert "dateField.value = dateField.max;" in html
    assert "var iso = dateField.value;" in html
    assert "update('cite-recommended'," in html and " + ' Accessed ' + iso + '.'" in html
    assert "dateField.addEventListener('input', refreshCitations)" in html

    apa = soup.find(id="cite-apa").get_text()
    assert "2026-12-17-rc2" in apa and "https://plantvirusdb.top/numbers.html" in apa

    gbt = soup.find(id="cite-gbt").get_text()
    assert "中国医学科学院药用植物研究所" in gbt and "https://plantvirusdb.top/" in gbt

    bibtex = soup.find(id="cite-bibtex").get_text()
    assert "@misc{pvdb2026" in bibtex
    assert "Plant Virus Database Platform (inventory 2026-12-17-rc2)" in bibtex
    assert "\\url{https://plantvirusdb.top/}" in bibtex

    ris = soup.find(id="cite-ris").get_text()
    assert "TY  - ELEC" in ris and "UR  - https://plantvirusdb.top/" in ris

    # Existing facts and links are preserved; /methods.html is replaced by /help/#methods.
    hrefs = {a.get("href") for a in soup.find_all("a", href=True)}
    for expected in (
        "/numbers.html",
        "/release/2026-12-17-rc2/manifest.json",
        "/data/download_manifest.json",
        "/license.html",
        "/about.html",
        "/help/#methods",
    ):
        assert expected in hrefs, expected
    assert "/methods.html" not in html
    assert "No DOI has been assigned" in html
    assert "2026-12-17-rc2" in html


def test_citation_copy_buttons_and_head_tags() -> None:
    html = CITATION_HTML.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    buttons = soup.select("button[data-copy-target]")
    assert len(buttons) >= 5
    for btn in buttons:
        assert btn.get("type") == "button"
        assert btn.get("aria-label")
        target_id = btn.get("data-copy-target")
        target = soup.find(id=target_id)
        assert target is not None and target.name == "pre", target_id

    scripts = [s.get_text() for s in soup.find_all("script") if not s.get("src")]
    js = "\n".join(scripts)
    assert "data-copy-target" in js
    assert "function copyText" in js
    assert "navigator.clipboard" in js
    assert "execCommand" in js
    assert "Copied" in js and "已复制" in js

    # Required head bits (exactly one of each).
    head = html[: html.index("</head>")]
    assert len(re.findall(r"<meta\s+charset", head, re.I)) == 1
    assert len(re.findall(r'name=["\']viewport', head)) == 1
    assert len(re.findall(r'rel="(?:shortcut )?icon"', head)) == 1
    assert "<title" in head and "</title>" in head
    assert len(re.findall(r'name="description"', head)) == 1
    canonical = soup.find("link", rel="canonical")
    assert canonical is not None and canonical.get("href") == "https://plantvirusdb.top/citation.html"
    for prop in ("og:title", "og:description", "og:url"):
        assert len(soup.select(f'meta[property="{prop}"]')) == 1, prop
    assert soup.find("script", src=re.compile(r"/lib/site-nav\.js")) is not None
    assert soup.find("script", src=re.compile(r"/i18n\.js")) is not None
    assert not UNCLOSED_I18N.findall(html)


def test_citation_and_download_internal_links_resolve() -> None:
    for page in (DOWNLOAD_HTML, CITATION_HTML):
        src = page.read_text(encoding="utf-8")
        rel = page.name
        for match in re.finditer(r'(?:href|src)="([^"]+)"', src):
            url = match.group(1)
            if url.startswith(("http://", "https://", "mailto:", "javascript:", "data:", "#")):
                continue
            path = url.split("#", 1)[0].split("?", 1)[0]
            if not path:
                continue
            target, how = check_site_quality.resolve_internal(path, rel)
            # Large release downloads are generated outside source control.
            # Skip only these declared artifacts when this checkout lacks them;
            # every ordinary site link still has to resolve.
            release_artifacts = {
                "/data/genome_maps/catalog.tsv", "/data/genome_maps/index.json",
                "/downloads/auto_found_docs.zip", "/downloads/auto_full_list_docs.zip",
                "/downloads/country_regulations_all.zip",
                "/downloads/qpd_regulation_files.zip", "/downloads/wto_sps_docs.zip",
            }
            if how == "missing" and path in release_artifacts:
                local = (DOCS / path.lstrip("/")) if path.startswith("/downloads/") else (DATA / path[len("/data/"):])
                if not local.is_file():
                    continue
            assert how in ("file", "dir-index", "dynamic", "external"), (rel, url, how)


def test_inline_scripts_parse_with_node() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    for page in (DOWNLOAD_HTML, CITATION_HTML):
        soup = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
        for idx, script in enumerate(soup.find_all("script")):
            if script.get("src"):
                continue
            code = script.get_text()
            if not code.strip():
                continue
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
                fh.write(code)
                tmp_path = fh.name
            try:
                proc = subprocess.run(
                    [node, "--check", tmp_path], capture_output=True, text=True, timeout=30
                )
            finally:
                Path(tmp_path).unlink(missing_ok=True)
            assert proc.returncode == 0, "%s script #%d: %s" % (page.name, idx, proc.stderr[-1500:])
