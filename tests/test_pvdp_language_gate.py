"""Offline language regression test. Requires Chrome and Playwright."""
import subprocess,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def test_language_candidates():
    subprocess.run([sys.executable, '-B', str(ROOT/'publication/pvdp-language-review-20261218/language_gate.py')],cwd=ROOT,check=True)
