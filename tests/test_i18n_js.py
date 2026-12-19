# -*- coding: utf-8 -*-
"""Guard the site-wide language runtime.

``src/web/site/i18n.js`` is loaded on every page.  ``node --check`` only validates
syntax — a missing comma between two ``PATTERN_RULES`` entries still parses
(two adjacent array expressions become a property access) but throws at
runtime and disables the whole language switch.  Execute the file once with a
minimal DOM stub so that class of failure is caught here.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_i18n_js_executes_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    harness = r"""
    global.window = {};
    global.document = {
      readyState: 'loading',
      addEventListener: function () {},
      documentElement: {},
      querySelector: function () { return null; },
      querySelectorAll: function () { return []; },
      getElementById: function () { return null; },
      createElement: function () { return {style: {}, setAttribute: function () {}}; },
      head: {appendChild: function () {}},
      body: {}
    };
    require(process.argv[1]);
    if (!global.window.PVDB_i18n) throw new Error('PVDB_i18n not exported');
    """
    proc = subprocess.run(
        [node, "-e", harness, str(ROOT / "src/web/site" / "i18n.js")],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
