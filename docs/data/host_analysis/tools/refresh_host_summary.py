"""Refresh docs/data/host_analysis/virus_host_range_summary.tsv from virus_host_range.tsv.

The summary is a derived, family-level roll-up:

    Family  Num_Species  Total_Hosts  Host_List

with `Total_Hosts` = number of distinct host names in the family and `Host_List`
truncated to the first 20 names (alphabetical) to keep the file small - the same
convention the file already used before this refresh.

The existing family order is preserved so the diff stays reviewable; families that
appear in the table but not in the summary are appended by decreasing Num_Species.

Usage:
    python refresh_host_summary.py --check   # prove the rule reproduces the current file
    python refresh_host_summary.py           # rewrite (keeps a .bak_before_refresh copy)
"""

from __future__ import annotations

import argparse
import csv
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DATA = ROOT / "docs" / "data" / "host_analysis"
TABLE = DATA / "virus_host_range.tsv"
SUMMARY = DATA / "virus_host_range_summary.tsv"
BACKUP_SUFFIX = ".bak_before_refresh"
HEADER = ["Family", "Num_Species", "Total_Hosts", "Host_List"]
MAX_LISTED_HOSTS = 20


def split_hosts(cell: str) -> list[str]:
    return [h.strip() for h in (cell or "").split(";") if h.strip()]


def read_summary(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def build(table_path: Path, order: list[str]) -> list[dict]:
    fam_rows: dict[str, int] = defaultdict(int)
    fam_hosts: dict[str, set[str]] = defaultdict(set)
    with open(table_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            fam = (row.get("Family") or "").strip() or "Unknown"
            fam_rows[fam] += 1
            fam_hosts[fam].update(split_hosts(row.get("Host_List", "")))

    def sort_key(fam: str) -> tuple[int, int, str]:  # kept for reference only
        return (fam_rows[fam], -1, fam)

    known = [f for f in order if f in fam_rows]
    extra = sorted((f for f in fam_rows if f not in order), key=lambda f: (-fam_rows[f], f))
    # keep the file's existing order; extra families follow the old ranking rule
    extra.sort(key=lambda f: -fam_rows[f])
    rows = []
    for fam in known + extra:
        hosts = sorted(fam_hosts[fam])
        rows.append({
            "Family": fam,
            "Num_Species": str(fam_rows[fam]),
            "Total_Hosts": str(len(hosts)),
            "Host_List": "; ".join(hosts[:MAX_LISTED_HOSTS]),
        })
    return rows


def write_summary(path: Path, rows: list[dict]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="recompute from a pre-refresh snapshot and diff against a reference file")
    ap.add_argument("--from", dest="src", default="",
                    help="table snapshot to recompute from (default: virus_host_range.tsv.bak_before_lit)")
    ap.add_argument("--against", default="",
                    help="reference summary to diff against (default: .bak_before_refresh if present)")
    args = ap.parse_args()

    ref_path = Path(args.against) if args.against else SUMMARY.with_name(SUMMARY.name + BACKUP_SUFFIX)
    if not ref_path.exists():
        ref_path = SUMMARY
    current = read_summary(ref_path)
    order = [r["Family"] for r in current]

    source = TABLE
    if args.check:
        source = Path(args.src) if args.src else TABLE.with_name(TABLE.name + ".bak_before_lit")
        if not source.exists():
            raise SystemExit(f"missing pre-refresh snapshot: {source}")
        print(f"check mode: recomputing from {source.name} and diffing against {ref_path.name}")

    rows = build(source, order)

    if args.check:
        got = {(r["Family"], r["Num_Species"], r["Total_Hosts"], r["Host_List"]) for r in rows}
        want = {(r["Family"], r["Num_Species"], r["Total_Hosts"], r["Host_List"]) for r in current}
        print(f"rows computed={len(rows)} current={len(current)}")
        print(f"exact match: {got == want}")
        for name in ("Num_Species", "Total_Hosts"):
            same = sum(1 for a, b in zip(rows, current) if a[name] == b[name])
            print(f"  {name}: {same}/{len(current)} identical")
        same_list = sum(1 for a, b in zip(rows, current) if a["Host_List"] == b["Host_List"])
        print(f"  Host_List: {same_list}/{len(current)} identical")
        if got != want:
            print("  differences (first 10):")
            for a, b in zip(rows, current):
                if a != b:
                    print("   ", {k: a[k] for k in ("Family", "Num_Species", "Total_Hosts")},
                          "vs", {k: b[k] for k in ("Family", "Num_Species", "Total_Hosts")})
                    break
        return 0 if got == want else 1

    backup = SUMMARY.with_name(SUMMARY.name + BACKUP_SUFFIX)
    if not backup.exists():
        shutil.copy2(SUMMARY, backup)
        print(f"backup: {backup}")
    write_summary(SUMMARY, rows)
    old_total = sum(int(r["Num_Species"]) for r in current if r["Num_Species"].isdigit())
    new_total = sum(int(r["Num_Species"]) for r in rows)
    print(f"written: {SUMMARY} ({len(rows)} families)")
    print(f"Num_Species total: {old_total} -> {new_total}")
    for a, b in zip(rows, current):
        if (a["Num_Species"], a["Total_Hosts"]) != (b["Num_Species"], b["Total_Hosts"]):
            print(f"  {a['Family']}: species {b['Num_Species']}->{a['Num_Species']}, "
                  f"hosts {b['Total_Hosts']}->{a['Total_Hosts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
