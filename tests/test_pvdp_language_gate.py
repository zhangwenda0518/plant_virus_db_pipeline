"""Offline language regression test. Requires Chrome and Playwright."""
import importlib.util,subprocess,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.skipif(importlib.util.find_spec('playwright') is None, reason='playwright and Chrome are required for the rendered language gate')
def test_language_candidates():
    subprocess.run([sys.executable, '-B', str(ROOT/'publication/pvdp-language-review-20261218/language_gate.py')],cwd=ROOT,check=True)
