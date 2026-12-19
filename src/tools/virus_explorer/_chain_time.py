# -*- coding: utf-8 -*-
"""Deprecated end-to-end timing harness.

The original callback payload was truncated in the 2026-11-29 checkpoint and
could not run.  The supported way to time the Explorer is the browser
performance panel or ``src/web/site/relations/work/`` scripts.  This stub keeps the
file importable so repository-wide compile checks stay green.
"""
from __future__ import annotations

import sys


def main() -> int:
    print("_chain_time.py is deprecated; use browser devtools or src/web/site/relations/work/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
