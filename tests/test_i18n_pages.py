# -*- coding: utf-8 -*-
"""Regression guard: visible CJK must be zero on English pages.

Runs the Playwright-based ``tools/i18n_check.py`` against a local static
server for a representative set of pages.  Skipped when Playwright/Chromium
is not installed, so the normal Python test suite stays lightweight.
"""
from __future__ import annotations

import functools
import http.server
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = "/,/features/,/taxa/,/control/,/photos/,/diseases/dossier.html"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def static_server():
    port = _free_port()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "src/web/site"))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)


def test_english_pages_have_no_visible_cjk(static_server):
    try:
        import playwright  # noqa: F401
    except Exception:
        pytest.skip("Playwright is not installed")
    cmd = [
        sys.executable, str(ROOT / "src/web/tools" / "i18n_check.py"),
        "--base", "http://127.0.0.1:%d" % static_server,
        "--pages", PAGES,
        "--quick",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=240)
    if proc.returncode == 2:
        pytest.skip("Playwright Chromium is not installed")
    assert proc.returncode == 0, proc.stdout[-4000:] + "\n" + proc.stderr[-2000:]
