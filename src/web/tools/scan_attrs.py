#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Scan HTML pages for CJK placeholder/title/aria-label values lacking i18n helper attrs.

Skips <script> / <style> / comment content (never edited by this task).

Usage:
    python tools/scan_attrs.py            # full report
    python tools/scan_attrs.py --unique   # unique strings only
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DOCS = ROOT / "src/web/site"

ATTRS = ("placeholder", "title", "aria-label")

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# Vertical bar in literal or entity form -> cannot be used in "En|Zh" payload.
PIPE = re.compile(r"\|&#124;|&#x0*7c;?|&vert;|&VerticalLine;|&brvbar;", re.I)

ICP = re.compile(r"ICP|备案")

HELPER_FOR = {"placeholder": "data-i18n-ph", "title": "data-i18n-title"}

SINGLES = [
    "docking", "help", "genes",  # dirs (recursive)
]
SINGLE_FILES = [
    "qpd/index.html", "taxa/index.html", "viralzone/index.html", "mirna/index.html",
    "features/index.html", "alerts/index.html", "virus360/index.html", "network/index.html",
    "resources.html", "download.html", "reference_index.html", "segmented.html",
    "nonsegmented.html", "index.html",
]


def scope_files() -> list[Path]:
    files: list[Path] = []
    for d in SINGLES:
        files += sorted((DOCS / d).rglob("*.html"))
    for s in SINGLE_FILES:
        p = DOCS / s
        if p.exists():
            files.append(p)
    out, seen = [], set()
    for f in files:
        if ".bak" in f.name:
            continue
        rp = str(f.resolve())
        if rp in seen:
            continue
        seen.add(rp)
        out.append(f)
    return out


ATTR_RE = re.compile(
    r"""([:\w-]+)\s*(?:=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?"""
)

TAGNAME = re.compile(r"<([A-Za-z][A-Za-z0-9:-]*)")


def iter_tags(text: str):
    """Yield (offset, tagname, raw_attr_text) for start tags in real markup."""
    i = 0
    n = len(text)
    lower = text.lower()
    while True:
        lt = text.find("<", i)
        if lt < 0:
            return
        if text.startswith("<!--", lt):
            end = text.find("-->", lt + 4)
            i = n if end < 0 else end + 3
            continue
        if text.startswith("<!", lt) or text.startswith("<?", lt):
            end = text.find(">", lt)
            i = n if end < 0 else end + 1
            continue
        m = TAGNAME.match(text, lt)
        if not m:
            i = lt + 1
            continue
        tagname = m.group(1).lower()
        j = m.end()
        quote = None
        while j < n:
            c = text[j]
            if quote:
                if c == quote:
                    quote = None
            elif c in ("'", '"'):
                quote = c
            elif c == ">":
                break
            j += 1
        raw = text[m.end(): j]
        yield lt, tagname, raw
        i = j + 1
        if tagname in ("script", "style"):
            # skip element body entirely
            close = lower.find("</" + tagname, i)
            i = n if close < 0 else close


def parse_attrs(raw: str):
    attrs = {}
    for m in ATTR_RE.finditer(raw):
        name = m.group(1).lower()
        val = m.group(2)
        if val is None:
            val = m.group(3)
        if val is None:
            val = m.group(4)
        if name not in attrs:
            attrs[name] = val if val is not None else ""
    return attrs


def main() -> int:
    unique_only = "--unique" in sys.argv
    files = scope_files()
    print(f"scanned files: {len(files)}")
    print()

    todo = []
    aria = []
    skipped_pipe = []
    skipped_icp = []
    skipped_have = 0
    occ_by_file: dict[str, list[int]] = {}

    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        for off, tag, raw in iter_tags(text):
            attrs = parse_attrs(raw)
            line = text.count("\n", 0, off) + 1
            for a in ATTRS:
                v = attrs.get(a)
                if not v or not CJK.search(v):
                    continue
                if a == "aria-label":
                    aria.append((f, line, tag, v))
                    continue
                if HELPER_FOR[a] in attrs:
                    skipped_have += 1
                    continue
                if PIPE.search(v):
                    skipped_pipe.append((f, line, tag, a, v))
                    continue
                if ICP.search(v):
                    skipped_icp.append((f, line, tag, a, v))
                    continue
                todo.append((f, line, tag, a, v))
                occ_by_file.setdefault(f.relative_to(ROOT).as_posix(), []).append(line)

    seen = set()
    print("=== TODO: CJK value, no helper attr (first occurrence per unique string) ===")
    shown = 0
    for f, line, tag, a, v in todo:
        k = (a, v)
        if k in seen:
            continue
        seen.add(k)
        shown += 1
        print(f"{f.relative_to(ROOT).as_posix()}:{line}  <{tag}> {a}={v!r}")
    print(f"UNIQUE STRINGS: {shown}   TOTAL INSTANCES: {len(todo)}")
    print()

    print("=== PER-FILE INSTANCES ===")
    for p, lines in occ_by_file.items():
        print(f"{p}: {len(lines)}  {lines}")
    print()

    print("=== ARIA-LABEL (legacy, skipped by design) ===")
    for f, line, tag, v in aria:
        print(f"{f.relative_to(ROOT).as_posix()}:{line}  <{tag}> aria-label={v!r}")
    print(f"TOTAL ARIA-LABEL: {len(aria)}")
    print()

    if not unique_only:
        print("=== SKIPPED for '|' ===")
        for f, line, tag, a, v in skipped_pipe:
            print(f"{f.relative_to(ROOT).as_posix()}:{line}  <{tag}> {a}={v!r}")
        print(f"TOTAL PIPE-SKIPPED: {len(skipped_pipe)}")
        print()
        print("=== SKIPPED for ICP ===")
        for f, line, tag, a, v in skipped_icp:
            print(f"{f.relative_to(ROOT).as_posix()}:{line}  <{tag}> {a}={v!r}")
        print(f"TOTAL ICP-SKIPPED: {len(skipped_icp)}")
        print()

    print(f"already had helper attr: {skipped_have} (informational)")

    if "--strict" in sys.argv:
        return 1 if todo else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
