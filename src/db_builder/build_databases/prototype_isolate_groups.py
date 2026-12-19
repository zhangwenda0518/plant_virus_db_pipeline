#!/usr/bin/env python3
"""Prototype: group GenBank records into candidate isolate entities.

Read-only over data/site/Plant_Virus_Full.Info.tsv. Writes a candidate table to
out/isolate_prototype/. This does NOT mint PVDB-I ids or touch canonical data;
it only measures how far the existing metadata can carry an isolate layer.

Grouping key: (Species_ICTV, isolate/strain token parsed from GenBank_Title).
Records without a token are reported separately, not silently merged.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_INFO = ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv"
DEFAULT_OUT = ROOT / "out" / "isolate_prototype"

TOKEN_RE = re.compile(
    r"\b(?:isolate|strain)\s+((?:DSMZ\s+)?(?:PV[-\s]?\d{3,4})|[A-Za-z0-9][A-Za-z0-9._/\-]{1,30})",
    re.I,
)
PV_RE = re.compile(r"\bPV[-\s]?(\d{3,4})\b", re.I)
SEGMENT_RE = re.compile(r"\b(?:segment|rna)\s*([A-Za-z0-9]+)", re.I)

# Generic words that are not isolate designations. Kept explicit so the count of
# skipped records is reported instead of silently folded into a group.
STOP_TOKENS = {
    "plant", "plants", "isolate", "isolates", "strain", "strains", "virus", "viruses",
    "sample", "samples", "field", "host", "unknown", "infected", "positive", "the",
    "and", "from", "with", "sp", "spp", "spp.", "ncbi", "genbank",
}


def token_class(token: str) -> str:
    t = token.lower()
    if t.startswith("pv-") or re.fullmatch(r"pv[-\s]?\d{3,4}", t):
        return "dsmz_pv"
    if PV_RE.search(t):
        return "dsmz_pv"
    if t in {"china", "india", "japan", "korea", "brazil", "usa", "iran", "turkey", "italy"}:
        return "geo_name"
    return "isolate_code"


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--info", type=Path, default=DEFAULT_INFO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--min-accessions", type=int, default=2)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    rows = list(
        csv.DictReader(
            open(args.info, encoding="utf-8", errors="replace", newline=""), delimiter="\t"
        )
    )

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    no_token = 0
    generic_token = 0
    for r in rows:
        title = r.get("GenBank_Title") or ""
        m = TOKEN_RE.search(title)
        if not m:
            no_token += 1
            continue
        raw = m.group(1)
        if raw.lower().strip() == "dsmz":
            # "isolate DSMZ PV-0001": the designation follows the depositor code.
            pv = PV_RE.search(title[m.end(): m.end() + 24])
            raw = f"PV-{pv.group(1)}" if pv else raw
        token = norm(raw)
        if token in STOP_TOKENS or not token:
            generic_token += 1
            continue
        groups[(r.get("Species_ICTV") or "", token)].append(r)

    multi = {k: v for k, v in groups.items() if len(v) >= args.min_accessions}

    def summarize(key, recs):
        species, token = key
        segs = sorted({(x.get("Segment_std") or x.get("Segment") or "").strip() for x in recs} - {""})
        hosts = Counter(norm(x.get("Host")) for x in recs if x.get("Host"))
        geos = Counter(norm(x.get("Geo_Location")) for x in recs if x.get("Geo_Location"))
        dates = sorted({(x.get("Collection_Date") or "").strip() for x in recs} - {""})
        return {
            "species_ictv": species,
            "isolate_token": token,
            "token_class": token_class(token),
            "n_accessions": len(recs),
            "accessions": ",".join(sorted(x.get("Accession") or "" for x in recs)),
            "n_segments": len(segs),
            "segments": ",".join(segs[:12]),
            "hosts": "|".join(h for h, _ in hosts.most_common(3)),
            "n_hosts": len(hosts),
            "geo": "|".join(g for g, _ in geos.most_common(3)),
            "n_geo": len(geos),
            "collection_dates": "|".join(dates[:5]),
        }

    fields = [
        "species_ictv", "isolate_token", "token_class", "n_accessions", "accessions",
        "n_segments", "segments", "hosts", "n_hosts", "geo", "n_geo", "collection_dates",
    ]
    out_tsv = args.out / "candidate_isolates.tsv"
    with open(out_tsv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for key in sorted(multi, key=lambda k: -len(multi[k])):
            w.writerow(summarize(key, multi[key]))

    summary = {
        "input_records": len(rows),
        "records_with_isolate_or_strain_token": len(rows) - no_token - generic_token,
        "records_without_token": no_token,
        "records_with_generic_token": generic_token,
        "candidate_groups_all": len(groups),
        "candidate_groups_multi_accession": len(multi),
        "records_in_multi_accession_groups": sum(len(v) for v in multi.values()),
        "multi_accession_groups_with_multiple_segments": sum(
            1 for v in multi.values()
            if len({(x.get("Segment_std") or x.get("Segment") or "").strip() for x in v} - {""}) >= 2
        ),
        "groups_single_host": sum(
            1 for v in multi.values() if len({norm(x.get("Host")) for x in v if x.get("Host")}) == 1
        ),
        "groups_multi_country": sum(
            1 for v in multi.values() if len({norm(x.get("Geo_Location")) for x in v if x.get("Geo_Location")}) > 1
        ),
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"wrote {out_tsv}")


if __name__ == "__main__":
    main()
