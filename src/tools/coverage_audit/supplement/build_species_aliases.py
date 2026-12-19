#!/usr/bin/env python
"""Build data/site/species_aliases.tsv: ICTV 名 → NCBI 名 / 缩写 / GenBank 隔离株名。

背景：同一病毒在 ICTV 用双名法（Begomovirus stanleyi），在 NCBI/EPPO/文献里
仍用旧的双名式俗名（Sri Lankan cassava mosaic virus），文献里还常只写缩写
（SLCMV）。只拿 ICTV 名去搜会大面积漏检，所以先建一张别名表，检索时逐个别名
各发一条 query。

输出列：ictv_name / ncbi_names / abbreviations / isolate_tags / n_records
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
DATA = ROOT / "data" / "site"
INFO = DATA / "Plant_Virus_Full.Info.tsv"
NAME_MAP = DATA / "name_mapping.tsv"
OUT = DATA / "species_aliases.tsv"

ISOLATE = re.compile(r"\s*[-\u2013]?\s*\[[^\]]*\]\s*$")
DASH_TAIL = re.compile(r"\s*[-\u2013]\s*$")
ABBREV_OK = re.compile(r"^[A-Z][A-Za-z0-9]{2,9}$")


def clean(name: str) -> str:
    n = (name or "").strip()
    n = ISOLATE.sub("", n)
    n = DASH_TAIL.sub("", n)
    return re.sub(r"\s+", " ", n).strip()


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    if not INFO.exists():
        raise SystemExit(f"missing {INFO}")

    ncbi: dict[str, set[str]] = defaultdict(set)
    tags: dict[str, set[str]] = defaultdict(set)
    n_rec: dict[str, int] = defaultdict(int)
    for row in csv.DictReader(open(INFO, encoding="utf-8", errors="replace", newline=""),
                              delimiter="\t"):
        ictv = (row.get("Species_ICTV") or "").strip()
        if not ictv:
            continue
        n_rec[ictv] += 1
        for n in (row.get("Species_NCBI") or "").split(";"):
            c = clean(n)
            if c and len(c) > 6 and c.lower() != ictv.lower():
                ncbi[ictv].add(c)
        title = row.get("GenBank_Title") or ""
        m = re.search(r"\[([^\]]{3,40})\]", title)
        if m:
            tag = m.group(1).strip()
            if re.match(r"^[A-Za-z0-9 :_.\-/]+$", tag):
                tags[ictv].add(tag)

    abbrev: dict[str, set[str]] = defaultdict(set)
    if NAME_MAP.exists():
        for row in csv.DictReader(open(NAME_MAP, encoding="utf-8", errors="replace", newline=""),
                                  delimiter="\t"):
            ictv = (row.get("ICTV_Name") or "").strip()
            ab = (row.get("Abbreviation") or "").strip()
            if ictv and ab and ABBREV_OK.match(ab) and ab.upper() != ab.lower():
                abbrev[ictv].add(ab)

    def rank(name: str) -> tuple:
        # 越像正式双名式俗名越靠前：无括号、词数 3–6、首字母大写
        return ("[" in name, abs(len(name.split()) - 4), len(name))

    rows = []
    for ictv in sorted(n_rec):
        names = sorted(ncbi.get(ictv, set()), key=rank)
        abs_ = sorted(abbrev.get(ictv, set()), key=len)
        rows.append({
            "ictv_name": ictv,
            "ncbi_names": "; ".join(names[:8]),
            "abbreviations": "; ".join(abs_[:6]),
            "isolate_tags": "; ".join(sorted(tags.get(ictv, set()))[:6]),
            "n_records": n_rec[ictv],
        })

    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["ictv_name", "ncbi_names", "abbreviations",
                                           "isolate_tags", "n_records"], delimiter="\t")
        w.writeheader()
        w.writerows(rows)

    multi = sum(1 for r in rows if ";" in r["ncbi_names"])
    with_ab = sum(1 for r in rows if r["abbreviations"])
    print(f"[write] {OUT}")
    print(f"  species={len(rows)}  with_NCBI_alias={sum(1 for r in rows if r['ncbi_names'])}  "
          f"multi_alias={multi}  with_abbrev={with_ab}")


if __name__ == "__main__":
    main()
