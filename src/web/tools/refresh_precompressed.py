# -*- coding: utf-8 -*-
"""Regenerate stale .gz / .br siblings so nginx gzip_static / brotli_static
serve the current file.

nginx serves ``app.js.gz`` / ``app.js.br`` whenever they exist, even if the
plain ``app.js`` was updated later.  Run this after deploying any static
asset that already has a precompressed sibling:

    python tools/refresh_precompressed.py --root docs
    ssh server 'python3 -' < tools/refresh_precompressed.py --root /path/docs

Or on the server:

    python3 tools/refresh_precompressed.py --root /opt/.../docs
"""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path


def refresh(root: Path, dry_run: bool = False) -> list[str]:
    fixed: list[str] = []
    for dirpath, _dirnames, files in os.walk(root):
        for name in files:
            if not (name.endswith(".gz") or name.endswith(".br")):
                continue
            comp = Path(dirpath) / name
            src = comp.with_suffix("")
            if not src.exists():
                continue
            if src.stat().st_mtime <= comp.stat().st_mtime + 1:
                continue
            rel = str(comp.relative_to(root))
            fixed.append(rel)
            if dry_run:
                continue
            cmd = (["gzip", "-9", "-c", str(src)] if name.endswith(".gz")
                   else ["brotli", "-q", "9", "-c", str(src)])
            fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".tmp_comp_")
            os.close(fd)
            try:
                with open(tmp, "wb") as out:
                    subprocess.run(cmd, stdout=out, check=True)
                os.chmod(tmp, 0o644)
                os.replace(tmp, comp)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
    return fixed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default="src/web/site", help="static root (default: docs)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    fixed = refresh(Path(args.root), args.dry_run)
    verb = "would refresh" if args.dry_run else "refreshed"
    print("%s %d file(s)" % (verb, len(fixed)))
    for x in fixed:
        print(x)


if __name__ == "__main__":
    main()
