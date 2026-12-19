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
import posixpath
import urllib.parse
import subprocess
import sys
import threading
from pathlib import Path
import pathlib

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = "/,/features/,/taxa/,/control/,/photos/,/diseases/dossier.html,/help/output-formats.html,/help/parameter-wiki.html,/help/api-tools.html"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _SiteHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the static site plus its separately stored public data tree."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "src/web/site"), **kwargs)

    def translate_path(self, path):
        raw = urllib.parse.urlsplit(path).path
        if raw == "/data" or raw.startswith("/data/"):
            tail = urllib.parse.unquote(raw[5:].lstrip("/"))
            parts = [p for p in posixpath.normpath(tail).split("/") if p not in ("", ".", "..")]
            return str(ROOT / "data/site" / pathlib.Path(*parts))
        return super().translate_path(path)


class _QuietHandler(_SiteHandler):
    def log_message(self, fmt, *args):
        return


@pytest.fixture()
def static_server():
    port = _free_port()
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), _QuietHandler)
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
