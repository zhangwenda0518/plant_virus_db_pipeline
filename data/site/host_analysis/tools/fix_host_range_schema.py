#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fix the column-label shift / truncation in docs/data/host_analysis/virus_host_range.tsv.

WHY
---
Analysis 2026-10-27 (analysis/audit_20261027/coverage.md §2.2) found that the host
table was still the 2026-06-30 snapshot and that it carries two schema defects:

    observed header : Species | Family | Host_Range | Num_Hosts | Host_List
    col3 "Host_Range": integer host count            -> semantically a COUNT, correctly valued
    col4 "Num_Hosts" : comma separated host list     -> labelled as a number, AND truncated
                                                        to the first 10 hosts (lost 3,713 slots)
    col5 "Host_List" : semicolon separated list      -> complete (sum == col3 on all 4,729 rows)

So the count column is fine, the "number" column actually holds a truncated list, and the
list column is complete.  Downstream readers (20.coverage_audit/audit_coverage.py,
3.virus_explorer/app.py, 20.coverage_audit/supplement/*, 19.api_gateway/registry.py)
depend on all three names, so the fix keeps them and only re-labels / re-populates:

    after header: Species | Family | Num_Hosts | Host_List | Host_Range | Origin |
                  Evidence_DOI | Lit_Edge_Count

    Num_Hosts      -> integer, always == number of entries in Host_List
    Host_List      -> semicolon separated FULL host list (authoritative)
    Host_Range     -> integer legacy alias of Num_Hosts (kept: audit_coverage.py:310,
                      19.api_gateway/registry.py filter column)
    Origin         -> 'metadata' (pre-existing rows) / 'metadata+lit_edges' / 'lit_edges'
    Evidence_DOI   -> ';' separated DOIs backing literature-added hosts (empty for metadata)
    Lit_Edge_Count -> number of literature edges behind the row (0 for metadata-only rows)

The script is idempotent: an already-fixed table is re-validated and its count columns are
recomputed from Host_List, nothing is duplicated and no row is removed.

USAGE
    python docs/data/host_analysis/tools/fix_host_range_schema.py            # apply
    python docs/data/host_analysis/tools/fix_host_range_schema.py --dry-run  # report only
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TABLE = ROOT / "docs" / "data" / "host_analysis" / "virus_host_range.tsv"
BACKUP_SUFFIX = ".bak_before_hostfix"
REPORT = ROOT / "_probe" / "host_fix" / "schema_report.json"

LEGACY_HEADER = ["Species", "Family", "Host_Range", "Num_Hosts", "Host_List"]
NEW_HEADER = [
    "Species",
    "Family",
    "Num_Hosts",
    "Host_List",
    "Host_Range",
    "Origin",
    "Evidence_DOI",
    "Lit_Edge_Count",
]


def split_hosts(cell: str) -> list[str]:
    """Split a host cell on ';' (authoritative) or ',' (legacy truncated column)."""
    cell = (cell or "").strip()
    if not cell:
        return []
    sep = ";" if ";" in cell else ","
    return [p.strip() for p in cell.split(sep) if p.strip()]


def read_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        rows = [r for r in reader if any(c.strip() for c in r)]
    return rows[0], rows[1:]


def stats(header: list[str], rows: list[list[str]]) -> dict:
    """Describe a table under either layout."""
    idx = {name: i for i, name in enumerate(header)}

    def cell(row: list[str], name: str) -> str:
        i = idx.get(name)
        return row[i] if i is not None and i < len(row) else ""

    n = len(rows)
    rows_ok = sum(1 for r in rows if len(r) == len(header))
    counts = {"Host_Range": [], "Num_Hosts": [], "Host_List": []}
    for r in rows:
        counts["Host_Range"].append(split_hosts(cell(r, "Host_Range")))
        counts["Num_Hosts"].append(split_hosts(cell(r, "Num_Hosts")))
        counts["Host_List"].append(split_hosts(cell(r, "Host_List")))

    numeric_only = sum(
        1 for r in rows if cell(r, "Host_Range").strip().replace(".", "", 1).isdigit()
    )
    full_list_len = sum(len(v) for v in counts["Host_List"])
    legacy_list_len = sum(len(v) for v in counts["Num_Hosts"])
    truncated = sum(
        1
        for a, b in zip(counts["Num_Hosts"], counts["Host_List"], strict=True)
        if len(a) < len(b)
    )
    mismatch_count_vs_full = sum(
        1
        for r, v in zip(rows, counts["Host_List"], strict=True)
        if cell(r, "Host_Range").strip().replace(".", "", 1).isdigit()
        and int(float(cell(r, "Host_Range"))) != len(v)
    )
    return {
        "header": header,
        "columns": len(header),
        "data_rows": n,
        "rows_with_all_columns": rows_ok,
        "col3_numeric_rows": numeric_only,
        "rows_where_col3_ne_count_of_Host_List": mismatch_count_vs_full,
        "sum_entries_col3_as_list": sum(len(v) for v in counts["Host_Range"]),
        "sum_entries_col4_as_list": legacy_list_len,
        "sum_entries_col5_Host_List": full_list_len,
        "rows_truncated_col4_lt_col5": truncated,
        "rows_hitting_10_cap_in_col4": sum(1 for v in counts["Num_Hosts"] if len(v) == 10),
        "max_entries_Host_List": max((len(v) for v in counts["Host_List"]), default=0),
        "rows_with_more_than_10_hosts": sum(
            1 for v in counts["Host_List"] if len(v) > 10
        ),
        "mean_hosts_per_row": round(full_list_len / n, 3) if n else 0.0,
    }


def merge_dedup(hosts: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for h in hosts:
        key = " ".join(h.split()).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(" ".join(h.split()))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--table", default=str(TABLE))
    ap.add_argument("--report", default=str(REPORT))
    ap.add_argument("--dry-run", action="store_true", help="report only, do not write")
    args = ap.parse_args()

    table = Path(args.table)
    header, rows = read_rows(table)
    before = stats(header, rows)
    backup = table.with_name(table.name + BACKUP_SUFFIX)
    legacy = None
    if backup.exists():
        # the pristine pre-fix snapshot: keeps the "before" numbers reproducible
        # even when the script is re-run on an already-fixed table
        legacy = stats(*read_rows(backup))
        print("=== LEGACY SNAPSHOT (backup)")
        print(f"header : {'\\t'.join(legacy['header'])}")
        for k in (
            "data_rows",
            "sum_entries_col5_Host_List",
            "sum_entries_col4_as_list",
            "rows_truncated_col4_lt_col5",
            "rows_hitting_10_cap_in_col4",
            "max_entries_Host_List",
            "mean_hosts_per_row",
        ):
            print(f"  {k:44s} {legacy[k]}")
    print("=== BEFORE")
    print(f"header : {'\\t'.join(header)}")
    for k in (
        "data_rows",
        "rows_with_all_columns",
        "col3_numeric_rows",
        "rows_where_col3_ne_count_of_Host_List",
        "sum_entries_col5_Host_List",
        "sum_entries_col4_as_list",
        "rows_truncated_col4_lt_col5",
        "rows_hitting_10_cap_in_col4",
        "rows_with_more_than_10_hosts",
        "max_entries_Host_List",
        "mean_hosts_per_row",
    ):
        print(f"  {k:44s} {before[k]}")

    already_fixed = header[: len(NEW_HEADER)] == NEW_HEADER
    idx = {name: i for i, name in enumerate(header)}

    def cell(row: list[str], name: str) -> str:
        i = idx.get(name)
        return row[i] if i is not None and i < len(row) else ""

    out_rows: list[dict] = []
    for row in rows:
        species = cell(row, "Species").strip()
        if not species:
            continue
        family = cell(row, "Family").strip()
        if already_fixed:
            hosts = split_hosts(cell(row, "Host_List"))
            origin = cell(row, "Origin").strip() or "metadata"
            doi = cell(row, "Evidence_DOI").strip()
            lit = cell(row, "Lit_Edge_Count").strip() or "0"
        else:
            # col5 (Host_List) is the complete list; col4 is the truncated one.
            hosts = split_hosts(cell(row, "Host_List")) or split_hosts(cell(row, "Num_Hosts"))
            origin = "metadata"
            doi = ""
            lit = "0"
        hosts = merge_dedup(hosts)
        n = len(hosts)
        out_rows.append(
            {
                "Species": species,
                "Family": family,
                "Num_Hosts": str(n),
                "Host_List": "; ".join(hosts),
                "Host_Range": str(n),  # legacy numeric alias, same value
                "Origin": origin,
                "Evidence_DOI": doi,
                "Lit_Edge_Count": lit,
            }
        )

    after = stats(NEW_HEADER, [[r[h] for h in NEW_HEADER] for r in out_rows])
    # post-fix invariants (the legacy col4<col5 metric is meaningless once col4 is a number)
    checks = {
        "rows_where_Num_Hosts_ne_count_of_Host_List": sum(
            1 for r in out_rows if int(r["Num_Hosts"]) != len(split_hosts(r["Host_List"]))
        ),
        "rows_where_Host_Range_ne_count_of_Host_List": sum(
            1 for r in out_rows if int(r["Host_Range"]) != len(split_hosts(r["Host_List"]))
        ),
        "rows_with_duplicate_hosts": sum(
            1
            for r in out_rows
            if len({h.lower() for h in split_hosts(r["Host_List"])})
            != len(split_hosts(r["Host_List"]))
        ),
        "rows_with_empty_Host_List": sum(1 for r in out_rows if not r["Host_List"]),
    }
    after.update(checks)
    after.pop("rows_truncated_col4_lt_col5", None)
    after.pop("rows_where_col3_ne_count_of_Host_List", None)
    after.pop("rows_hitting_10_cap_in_col4", None)
    after.pop("sum_entries_col4_as_list", None)
    print("=== AFTER")
    print(f"header : {'\\t'.join(NEW_HEADER)}")
    for k in (
        "data_rows",
        "rows_with_all_columns",
        "sum_entries_col5_Host_List",
        "rows_with_more_than_10_hosts",
        "max_entries_Host_List",
        "mean_hosts_per_row",
        "rows_where_Num_Hosts_ne_count_of_Host_List",
        "rows_where_Host_Range_ne_count_of_Host_List",
        "rows_with_duplicate_hosts",
        "rows_with_empty_Host_List",
    ):
        print(f"  {k:44s} {after[k]}")
    if checks["rows_where_Num_Hosts_ne_count_of_Host_List"] or checks[
        "rows_where_Host_Range_ne_count_of_Host_List"
    ]:
        raise SystemExit("post-fix validation failed: count columns disagree with Host_List")

    if already_fixed:
        print("!! table already uses the fixed header - counts revalidated")
    if args.dry_run:
        print("dry-run: nothing written")
        return 0

    backup = table.with_name(table.name + BACKUP_SUFFIX)
    if not backup.exists():
        shutil.copy2(table, backup)
        print(f"backup written: {backup}")
    else:
        print(f"backup kept (already existed): {backup}")

    tmp = table.with_name(table.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh, fieldnames=NEW_HEADER, delimiter="\t", lineterminator="\n",
            quoting=csv.QUOTE_MINIMAL, extrasaction="ignore",
        )
        w.writeheader()
        for r in out_rows:
            w.writerow(r)
    tmp.replace(table)
    print(f"written: {table} ({len(out_rows)} rows)")

    rep = Path(args.report)
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(
        json.dumps(
            {
                "table": str(table.relative_to(ROOT)),
                "backup": str(backup.relative_to(ROOT)),
                "already_fixed_before_run": already_fixed,
                "legacy_before_fix": legacy,
                "table_at_run_start": before,
                "after": after,
                "recovered_host_slots": after["sum_entries_col5_Host_List"]
                - (legacy or before)["sum_entries_col4_as_list"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"report: {rep}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
