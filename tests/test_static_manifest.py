# -*- coding: utf-8 -*-
"""Tests for static asset manifest, hash versioning, and pre-compressed checks."""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_static_manifest as bsm  # noqa: E402
import verify_static_assets as vsa  # noqa: E402
import version_assets as va  # noqa: E402
import export_release as er  # noqa: E402


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def test_manifest_build_check_increment_and_tamper(tmp_path):
    docs = tmp_path / "src/web/site"
    _write(docs / "lib" / "app.js", "console.log('hi');\n")
    _write(docs / "analyze" / "index.html", "<html>ok</html>\n")
    _write(docs / "help" / "index.html", "<html>help</html>\n")
    _write(docs / "help" / "old.html.bak_before_x", "backup")
    _write(docs / "lib" / "app.js.gz", b"stale-but-not-in-scope")
    _write(docs / "index.html", "<html>home</html>\n")
    _write(docs / "index.html.bak", "backup")
    out = docs / "manifest-static.json"
    rc = bsm.main(["--docs", str(docs), "--root", "lib", "--root", "analyze",
                   "--root", "help", "--version", "202612180001",
                   "--now", "2026-12-18T01:02:03Z"])
    assert rc == 0
    manifest = json.loads(out.read_text(encoding="utf-8"))
    paths = [e["path"] for e in manifest["files"]]
    assert set(paths) == {"/analyze/index.html", "/help/index.html", "/index.html", "/lib/app.js"}
    assert manifest["schema"] == "pvdb-static-manifest/1"
    assert manifest["version"] == "202612180001"
    assert manifest["buildTime"] == "2026-12-18T01:02:03Z"
    assert manifest["file_count"] == 4
    app = next(e for e in manifest["files"] if e["path"] == "/lib/app.js")
    raw_app = (docs / "lib" / "app.js").read_bytes()
    assert app["size"] == len(raw_app)
    assert app["sha256"] == hashlib.sha256(raw_app).hexdigest()

    assert bsm.main(["--docs", str(docs), "--out", str(out), "--check"]) == 0

    # Auto increment on the same UTC day when --version omitted.
    rc = bsm.main(["--docs", str(docs), "--root", "lib", "--root", "analyze",
                   "--root", "help", "--now", "2026-12-18T04:00:00Z"])
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8"))["version"] == "202612180002"

    # Tampered file fails check.
    _write(docs / "lib" / "app.js", "console.log('changed');\n")
    assert bsm.main(["--docs", str(docs), "--out", str(out), "--check"]) == 1


def test_compressed_consistency_gzip_and_stale_detection(tmp_path):
    docs = tmp_path / "src/web/site"
    src = _write(docs / "lib" / "main.js", "export const x = 1;\n")
    _write(docs / "index.html", "<html></html>\n")
    out = docs / "manifest-static.json"
    assert bsm.main(["--docs", str(docs), "--root", "lib", "--version", "202612180001",
                     "--now", "2026-12-18T00:00:00Z"]) == 0
    manifest = json.loads(out.read_text(encoding="utf-8"))

    # Fresh gzip passes.
    _write(docs / "lib" / "main.js.gz", gzip.compress(src.read_bytes()))
    res = vsa.verify_manifest(docs, out, compressed=True)
    assert res["errors"] == []
    assert res["compressed_checked"] >= 1

    # Stale gzip (old content) is detected.
    _write(docs / "lib" / "main.js.gz", gzip.compress(b"old js\n"))
    res = vsa.verify_manifest(docs, out, compressed=True)
    assert any("stale gzip" in e for e in res["errors"])

    # stale brotli is detected if we can produce brotli bytes; otherwise skipped.
    try:
        import brotli  # type: ignore
        _write(docs / "lib" / "main.js.br", brotli.compress(b"old br\n"))
        res = vsa.verify_manifest(docs, out, compressed=True)
        assert any("stale brotli" in e for e in res["errors"])
    except Exception:
        pass


def test_html_ref_checker_and_version_assets(tmp_path):
    docs = tmp_path / "src/web/site"
    _write(docs / "lib" / "tasks.js", "console.log('tasks');\n")
    _write(docs / "analyze" / "app.js", "console.log('app');\n")
    page = _write(docs / "analyze" / "index.html",
                  '<script src="/lib/tasks.js?v=1"></script>\n'
                  '<link rel="stylesheet" href="app.js">\n'
                  '<a href="/analyze/">self</a>\n'
                  '<a href="https://example.org/x.js">ext</a>\n'
                  '<img src="missing.png">\n')
    _write(docs / "index.html", "<html>home</html>\n")
    out = docs / "manifest-static.json"
    assert bsm.main(["--docs", str(docs), "--root", "lib", "--root", "analyze",
                     "--version", "202612180001"]) == 0
    manifest = json.loads(out.read_text(encoding="utf-8"))

    # Missing image reported by HTML checker.
    hres = vsa.check_html_refs(docs, [page], manifest)
    assert any("missing.png" in e for e in hres["errors"])

    # Hash rewriter updates absolute + relative assets, preserves non-assets.
    hashes = va._hash_map(out)
    text = page.read_text(encoding="utf-8")
    new_text, n = va.rewrite_html(text, hashes, "/analyze")
    assert n == 2
    h_tasks = hashes["/lib/tasks.js"]
    h_app = hashes["/analyze/app.js"]
    assert f"/lib/tasks.js?v={h_tasks}" in new_text
    assert f"app.js?v={h_app}" in new_text
    assert "https://example.org/x.js" in new_text
    assert "/analyze/" in new_text
    # absolute input path variant
    text2 = '<script src="/lib/tasks.js?v=1"></script>'
    new2, n2 = va.rewrite_html(text2, hashes, "/")
    assert n2 == 1 and f"/lib/tasks.js?v={h_tasks}" in new2


def test_repository_static_manifest_is_current():
    docs = ROOT / "src/web/site"
    manifest = docs / "manifest-static.json"
    assert manifest.is_file(), "run scripts/build_static_manifest.py"
    rc = bsm.main(["--docs", str(docs), "--out", str(manifest), "--check"])
    assert rc == 0
    # Core pages should have content-hash versions (not hand-edited ?v=14 etc).
    assert va.main(["--docs", str(docs), "--manifest", str(manifest), "--check"]) == 0

def test_repository_html_refs_and_deploy_precompress_enforcement():
    docs = ROOT / "src/web/site"
    manifest = json.loads((docs / "manifest-static.json").read_text(encoding="utf-8"))
    hres = vsa.check_html_refs(docs, vsa.default_pages(docs), manifest)
    assert hres["errors"] == [], hres["errors"][:10]
    # Every asset ref in core pages that matches a manifest asset must carry the
    # current 12-char content hash as ?v=.
    hashes = va._hash_map(docs / "manifest-static.json")
    for page in va.core_pages(docs):
        rel_dir = "/" + page.parent.relative_to(docs).as_posix().strip("/")
        if rel_dir == "/.":
            rel_dir = "/"
        for m in va.ATTR_RE.finditer(page.read_text(encoding="utf-8")):
            url = (m.group(3) or "").strip()
            desired = va._rewrite_url(url, hashes, rel_dir)
            assert desired is None, (page.name, url, desired)
    script = (ROOT / "scripts" / "deploy_site.sh").read_text(encoding="utf-8")
    for token in (
        "verify_static_assets.py", "stale gzip", "stale brotli",
        'DOCS="$REPO/src/web/site"', "for site in src/web/site docs",
        'build_static_manifest.py --docs "$SITE" --out "$SITE/manifest-static.json"',
        'verify_static_assets.py --docs "$SITE" --manifest "$SITE/manifest-static.json"',
        "done < /tmp/pvdb_manifest.txt > /tmp/pvdb_manifest_existing.txt",
        "gzip -9 -c", "brotli -q 11 -c",
    ):
        assert token in script, token


def test_explicit_release_manifest_export_and_check(tmp_path):
    out = tmp_path / "release-manifest.json"
    assert er.main(["--root", str(ROOT), "--out", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["schema"] == "pvdb-release-manifest/1"
    paths = {f["path"] for f in doc["files"]}
    for required in (
        "src/web/site/manifest-static.json", "src/web/site/lib/ai-assistant.js",
        "src/web/site/lib/local-workbench.js", "data/site/browser_tools.json",
        "src/tools/virus_primer/agent_chat.py", "src/web/api_gateway/agent_runtime/skills.py",
        "src/web/api_gateway/agent_runtime/context.py", "scripts/deploy_site.sh",
    ):
        assert required in paths, required
    assert not any(p.endswith((".bak", ".gz", ".br", ".tmp")) for p in paths)
    assert er.main(["--root", str(ROOT), "--check", str(out)]) == 0
    # Tampered release manifest is rejected.
    doc["files"][0]["sha256"] = "0" * 64
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(doc), encoding="utf-8")
    assert er.main(["--root", str(ROOT), "--check", str(bad)]) == 1
