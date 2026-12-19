#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/data_fingerprint.py

Content fingerprint for the files the site serves, plus a diff against the last
frozen baseline. Size/mtime alone kept lying to us: a file could be "newer"
and still carry fewer records (symptom_table: 5,598 -> 4,411), or be a byte
different only because of key order.

For every file we store:
    size   bytes
    sha    sha256 of the raw bytes
    count  records: len(list) / len(dict) / data rows for a TSV

Diff classes:
    identical      same sha
    format-only    different sha, same record count  -> ignore
    content        different record count            -> look at it
    added/removed  only one side has the file

    python3 scripts/data_fingerprint.py            # write latest + print diff
    python3 scripts/data_fingerprint.py --freeze   # accept current state as baseline
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
OUT = ROOT / "src/tools/coverage_audit" / "out"
LATEST = OUT / "fingerprint_latest.json"
BASE = OUT / "fingerprint_baseline.json"

TARGETS = [f for f in sorted(os.listdir(D))
           if f.endswith((".json", ".tsv")) and ".bak" not in f and os.path.isfile(D / f)]
TARGETS += ["primers/primer_reference.tsv", "primers/primer_summary.tsv",
            "taxa/index.json", "taxa/species_index.json"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count_records(path: Path):
    try:
        if path.suffix == ".tsv":
            with open(path, encoding="utf-8", errors="ignore", newline="") as f:
                return max(0, sum(1 for _ in csv.reader(f, delimiter="\t")) - 1)
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
        return len(obj) if isinstance(obj, (list, dict)) else None
    except Exception:
        return None


def scan() -> dict:
    files = {}
    for rel in TARGETS:
        p = D / rel
        if not p.is_file():
            continue
        files[rel] = {"size": p.stat().st_size, "sha": sha256(p),
                      "count": count_records(p)}
    return files


def diff(base: dict, latest: dict) -> dict:
    out = {"content": [], "format_only": [], "added": [], "removed": []}
    for rel in sorted(set(base) | set(latest)):
        a, b = base.get(rel), latest.get(rel)
        if a is None:
            out["added"].append(rel)
        elif b is None:
            out["removed"].append(rel)
        elif a["sha"] == b["sha"]:
            continue
        elif a["count"] == b["count"]:
            out["format_only"].append(rel)
        else:
            out["content"].append({"p": rel, "base": a["count"], "now": b["count"]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true",
                    help="overwrite the baseline with the current state")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    latest = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "files": scan()}
    LATEST.write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.freeze:
        BASE.write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"baseline frozen: {len(latest['files'])} files")
        return 0

    if not BASE.exists():
        BASE.write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")
        print("no baseline; wrote one")
        return 0

    base = json.loads(BASE.read_text(encoding="utf-8"))
    d = diff(base["files"], latest["files"])
    print(f"files {len(latest['files'])} · content {len(d['content'])} · "
          f"format-only {len(d['format_only'])} · added {len(d['added'])} · "
          f"removed {len(d['removed'])}")
    for x in d["content"]:
        print(f"  CONTENT {x['p']}: {x['base']} -> {x['now']}")
    return 1 if d["content"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
