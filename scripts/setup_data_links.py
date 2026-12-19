#!/usr/bin/env python3
"""Create/remove local compatibility links for the PVDP data layer.

The data layer lives under ``data/`` (see data/README.md).  Module code may
still address its datasets through module-relative paths (``<module>/data``,
``<module>/webapp/structures`` ...).  ``data/link_manifest.json`` records each
such link -> target pair.

    python scripts/setup_data_links.py            # create missing links
    python scripts/setup_data_links.py --status   # show link status
    python scripts/setup_data_links.py --remove   # remove only these links

On Windows the links are NTFS junctions (no admin required); on Linux/macOS
they are relative symlinks.  Links are local-only and git-ignored: a fresh
clone should run this script once before starting services.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "data", "link_manifest.json")


def is_link(path: str) -> bool:
    try:
        return os.path.islink(path) or os.path.isjunction(path)
    except (AttributeError, OSError):
        return os.path.islink(path)


def create_link(link: str, target: str) -> tuple[bool, str]:
    link_abs = os.path.abspath(link)
    target_abs = os.path.abspath(target)
    if not os.path.isdir(target_abs):
        return False, f"target missing: {target}"
    if is_link(link_abs):
        if os.path.exists(link_abs):
            return True, "exists"
        return False, "broken link"
    if os.path.exists(link_abs):
        return False, "path exists (not a link)"
    os.makedirs(os.path.dirname(link_abs), exist_ok=True)
    if os.name == "nt":
        r = subprocess.run(
            ["cmd", "/c", "mklink", "/J", link_abs, target_abs],
            capture_output=True, text=True, errors="replace",
        )
        return r.returncode == 0, (r.stdout + r.stderr).strip()[:120]
    rel = os.path.relpath(target_abs, os.path.dirname(link_abs))
    os.symlink(rel, link_abs, target_is_directory=True)
    return True, "symlink"


def remove_link(link: str) -> tuple[bool, str]:
    link_abs = os.path.join(ROOT, link.replace("/", os.sep))
    if not is_link(link_abs):
        return False, "not a link"
    if os.name == "nt":
        os.rmdir(link_abs)  # removes junction, not target
    else:
        os.unlink(link_abs)
    return True, "removed"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args()
    if not os.path.isfile(MANIFEST):
        print(f"manifest not found: {MANIFEST}")
        return 2
    data = json.load(open(MANIFEST, encoding="utf-8"))
    links = data.get("links", [])
    ok = fail = 0
    for item in links:
        link = os.path.join(ROOT, item["link"].replace("/", os.sep))
        target = os.path.join(ROOT, item["target"].replace("/", os.sep))
        if args.status:
            state = "ok" if (is_link(link) and os.path.exists(link)) else "missing"
            if state != "ok":
                fail += 1
            print(f"[{state}] {item['link']} -> {item['target']}")
            continue
        if args.remove:
            res, msg = remove_link(item["link"])
        else:
            res, msg = create_link(link, target)
        if res:
            ok += 1
        else:
            fail += 1
            print(f"[FAIL] {item['link']}: {msg}")
    if not args.status:
        print(f"{'removed' if args.remove else 'ready'}: {ok}, failed: {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
