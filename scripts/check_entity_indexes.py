# -*- coding: utf-8 -*-
"""Validate the generated entity indexes used by /reference/ and /viruses/.

Checks:
  1. source freshness  — lookup/filter/directory carry the same coverage-matrix sha256
                          as the file on disk (catches "updated matrix, forgot rebuild").
  2. internal shape    — counts agree, filter rows have 6 fields, alias indices in range.
  3. reference join    — how many species in Plant_Virus_Ref.Info.tsv resolve to a card
                          (exact / normalized / alias). Low coverage is a warning.

Exit code 1 on structural errors or stale source; 0 otherwise.
Usage: python scripts/check_entity_indexes.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COVERAGE = os.path.join(ROOT, "data/modules/coverage_audit", "out", "coverage_matrix.tsv")
REF_TSV = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
LOOKUP = os.path.join(ROOT, "data", "site", "virus_entity_lookup.json")
FILTER = os.path.join(ROOT, "data", "site", "virus_filter_index.json")
DIRECTORY = os.path.join(ROOT, "data", "site", "virus_directory.json")
CSV_OUT = os.path.join(ROOT, "data", "site", "virus_entity_index.csv")

ERRORS: list[str] = []
WARNINGS: list[str] = []


def norm(value):
    s = unicodedata.normalize("NFKD", (value or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            # 与 build_virus_directory.py 一致：CRLF 归一为 LF
            h.update(chunk.replace(b"\r\n", b"\n"))
    return h.hexdigest()


def load_json(path):
    if not os.path.exists(path):
        ERRORS.append("missing %s" % os.path.relpath(path, ROOT))
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    if not os.path.exists(COVERAGE):
        print("FATAL: coverage matrix missing:", COVERAGE)
        return 1
    source_sha = sha256_file(COVERAGE)

    lookup = load_json(LOOKUP)
    filt = load_json(FILTER)
    directory = load_json(DIRECTORY)
    if not lookup or not filt or not directory:
        print("\n".join(ERRORS))
        return 1

    # 1) freshness
    for label, payload in (("lookup", lookup), ("filter", filt), ("directory", directory)):
        got = (payload.get("source") or {}).get("sha256")
        if got != source_sha:
            ERRORS.append(
                "%s source sha mismatch: %s != %s (rerun scripts/build_virus_directory.py)"
                % (label, got, source_sha)
            )

    # 2) shape
    n_lookup = len(lookup.get("entities") or {})
    n_filter = len(filt.get("rows") or [])
    n_dir = len(directory.get("species") or [])
    if not (n_lookup == n_filter == n_dir):
        ERRORS.append("row counts differ: lookup=%d filter=%d directory=%d" % (n_lookup, n_filter, n_dir))

    bad_fields = 0
    bad_alias = 0
    for row in filt.get("rows") or []:
        if not isinstance(row, list) or len(row) != 6:
            bad_fields += 1
    for key, idx in (filt.get("alias") or {}).items():
        if not isinstance(idx, int) or idx < 0 or idx >= n_filter:
            bad_alias += 1
    if bad_fields:
        ERRORS.append("filter rows with !=6 fields: %d" % bad_fields)
    if bad_alias:
        ERRORS.append("filter alias entries pointing outside rows: %d" % bad_alias)

    empty_names = sum(1 for e in (lookup.get("entities") or {}).values() if not e.get("n"))
    if empty_names:
        ERRORS.append("lookup entities without a display name: %d" % empty_names)
    entities_map = lookup.get("entities") or {}
    exact_map = lookup.get("exact") or {}
    bad_exact = sum(1 for key in exact_map.values() if key not in entities_map)
    if bad_exact:
        ERRORS.append("lookup exact-name entries pointing outside entities: %d" % bad_exact)
    if len(exact_map) != len(entities_map):
        WARNINGS.append("exact-name entries %d != entities %d (duplicate display names?)"
                        % (len(exact_map), len(entities_map)))

    # 3) reference join — 只对 coverage matrix 的 plant-scope 物种要求卡片；
    #    参考库里还有昆虫/真菌病毒、卫星 RNA 等非植物范围记录，不应计为缺口。
    plant_scope = set()
    if os.path.exists(COVERAGE):
        with open(COVERAGE, encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                if (row.get("plant_scope") or "").strip() != "1":
                    continue
                name = (row.get("ictv_name") or "").strip()
                if name:
                    plant_scope.add(norm(name))

    resolved = 0
    plant_seen = set()
    plant_missing = []
    out_scope = 0
    entities = lookup.get("entities") or {}
    aliases = lookup.get("alias") or {}
    exact = lookup.get("exact") or {}

    def has_card(name):
        raw = (name or "").strip().lower()
        if raw and raw in exact:
            return True
        key = norm(name)
        if key and (key in entities or key in aliases):
            return True
        key2 = norm(re.sub(r"\([^)]*\)", "", name or ""))
        return bool(key2 and (key2 in entities or key2 in aliases))

    if os.path.exists(REF_TSV):
        with open(REF_TSV, encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                names = [
                    (row.get("Species_ICTV") or "").strip(),
                    (row.get("Species_Canonical") or "").strip(),
                    (row.get("Species_NCBI") or "").strip(),
                ]
                names = [n for n in names if n]
                if not names:
                    continue
                target = next((n for n in names if norm(n) in plant_scope), None)
                if target is None:
                    out_scope += 1
                    continue
                key = norm(target)
                if key in plant_seen:
                    continue
                plant_seen.add(key)
                if has_card(target):
                    resolved += 1
                else:
                    plant_missing.append(target)
    else:
        WARNINGS.append("reference TSV missing; skipped join check")

    plant_total = len(plant_seen)
    rate = (resolved / plant_total * 100.0) if plant_total else 0.0
    if plant_total and rate < 99.0:
        WARNINGS.append("plant-scope card coverage %.1f%% (<99%%): %d unresolved"
                        % (rate, len(plant_missing)))
    if plant_total and rate < 95.0:
        ERRORS.append("plant-scope card coverage %.1f%% (<95%%)" % rate)

    # 4) species CSV
    if not os.path.exists(CSV_OUT):
        ERRORS.append("missing %s" % os.path.relpath(CSV_OUT, ROOT))
    else:
        with open(CSV_OUT, encoding="utf-8", newline="") as fh:
            csv_rows = sum(1 for _ in csv.reader(fh)) - 1
        if csv_rows != n_dir:
            ERRORS.append("entity CSV rows %d != directory rows %d" % (csv_rows, n_dir))

    print("source sha256:", source_sha)
    print("rows: lookup=%d filter=%d directory=%d csv=%s"
          % (n_lookup, n_filter, n_dir, "?" if not os.path.exists(CSV_OUT) else "ok"))
    print("reference join: plant-scope %d total, %d resolved, %d unresolved (%.1f%%); out-of-scope records (no card expected) %d"
          % (plant_total, resolved, len(plant_missing), rate, out_scope))
    if plant_missing:
        print("unresolved plant-scope species:")
        for name in plant_missing[:15]:
            print("  -", name)
    for w in WARNINGS:
        print("WARN:", w)
    for e in ERRORS:
        print("ERROR:", e)
    print("OK" if not ERRORS else "FAILED")
    return 1 if ERRORS else 0


if __name__ == "__main__":
    sys.exit(main())
