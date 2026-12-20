"""The published worked example must use the same read-only result renderer as an ordinary job."""
from __future__ import annotations

import functools
import http.server
import socketserver
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "src/web/site"


def test_example_entry_links_to_the_workbench_viewer():
    text = (SITE / "examples/index.html").read_text(encoding="utf-8")
    assert 'href="/analyze/?example=end_to_end"' in text
    assert "Open interactive example" in text
    assert "same result renderer as a completed job" in text


def test_example_files_exist_and_are_public():
    base = SITE / "examples/output/end_to_end"
    for name in ("blocks.json", "manifest.json", "summary.tsv", "README.txt"):
        assert (base / name).is_file(), name
    assert (SITE / "examples/input/tmv_NC_001367.1.fasta").is_file()


def test_public_example_browser_contract():
    sync_api = pytest.importorskip("playwright.sync_api")
    if not (SITE / "analyze/app.js").is_file():
        pytest.skip("site source not present")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            return

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True

    handler = functools.partial(Handler, directory=str(SITE))
    server = Server(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_api.sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            requests = []
            page_errors = []
            page.on("request", lambda req: requests.append(req.url))
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(f"http://127.0.0.1:{port}/analyze/?example=end_to_end",
                      wait_until="domcontentloaded")
            page.wait_for_selector("#result-blocks section.wb-block", timeout=10000)
            result = page.evaluate("""() => ({
                badge: document.querySelector('#result-status-badge').textContent,
                chipHidden: document.querySelector('.wb-jobid-chip').hidden,
                meta: document.querySelector('#result-meta').textContent,
                blocks: [...document.querySelectorAll('#result-blocks section.wb-block')].map(x => x.dataset.block),
                tables: document.querySelectorAll('#result-panel table').length,
                details: document.querySelectorAll('#result-panel details').length,
                downloads: [...document.querySelectorAll('#result-downloads a')].map(a => a.getAttribute('href')),
                activeJob: localStorage.getItem('pvdb_analyze_active_job_v1'),
                taskCount: JSON.parse(localStorage.getItem('pvdb_tasks_v1') || '[]').length
            })""")
            assert result["badge"] == "saved"
            assert result["chipHidden"] is True
            assert "no job was submitted" in result["meta"]
            assert result["blocks"] == [
                "classification", "annotation", "host_vector", "symptoms", "quarantine",
                "primers", "identity", "phylogeny", "evidence",
            ]
            assert result["tables"] >= 8 and result["details"] >= 1
            assert result["activeJob"] is None and result["taskCount"] == 0
            assert result["downloads"] and all(
                href.startswith("/examples/") for href in result["downloads"])
            assert not [u for u in requests if "/analyze/api/jobs" in u or "/task-center/api/queue" in u]
            assert page_errors == []

            page.click("#run-another")
            page.wait_for_function("location.search === ''")
            assert page.url.rstrip("/").endswith("/analyze")
            assert page.locator("#result-panel").is_hidden()

            zh = browser.new_page(viewport={"width": 1440, "height": 1000})
            zh.add_init_script("localStorage.setItem('pvdb_lang','zh')")
            zh.goto(f"http://127.0.0.1:{port}/analyze/?example=end_to_end",
                    wait_until="domcontentloaded")
            zh.wait_for_selector("#result-blocks section.wb-block", timeout=10000)
            assert "公开存档示例" in zh.locator("#result-title").inner_text()
            assert "只读公开示例" in zh.locator("#result-meta").inner_text()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
