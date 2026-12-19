# -*- coding: utf-8 -*-
"""MaxEnt pilot: priority selection + dependency/data preflight.

This script does NOT fake a model. It selects 20-50 priority plant viruses
from the regulatory registry and checks the inputs a MaxEnt run needs
(occurrence coordinates, climate rasters, elapid/rasterio/geopandas).
If inputs are missing it writes a clear status file and exits successfully.

Run:
  python src/knowledge/quarantine_registry/maxent_pilot.py --select-only
  python src/knowledge/quarantine_registry/maxent_pilot.py --occurrences occ.csv --rasters env/
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
STATUS = os.path.join(HERE, "out", "maxent_status.txt")
PRIORITY = os.path.join(HERE, "out", "maxent_priority.tsv")


def load_status_rows():
    p = os.path.join(ROOT, "data", "site", "virus_regulatory_status.json")
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def select_priority(limit=30):
    rows = load_status_rows()
    by_virus = defaultdict(lambda: {"j": set(), "countries": set(), "reports": 0, "family": "",
                                     "statuses": set(), "raw": ""})
    for r in rows:
        key = r.get("virus_ictv_name") or r.get("virus_name_raw")
        if not key:
            continue
        rec = by_virus[key]
        rec["j"].add(r.get("jurisdiction_id"))
        rec["countries"].update(r.get("applies_to") or [])
        rec["reports"] = max(rec["reports"], r.get("report_total") or 0)
        rec["family"] = rec["family"] or r.get("family") or ""
        rec["statuses"].add(r.get("status_group") or "")
        rec["raw"] = rec["raw"] or r.get("virus_name_raw") or ""
    ranked = sorted(by_virus.items(), key=lambda kv: (-len(kv[1]["j"]), -len(kv[1]["countries"]), -kv[1]["reports"]))
    out = []
    for virus, rec in ranked[:limit]:
        out.append({
            "virus": virus,
            "raw_name": rec["raw"],
            "family": rec["family"],
            "jurisdictions": len(rec["j"]),
            "countries": len(rec["countries"]),
            "report_records": rec["reports"],
            "status_groups": "|".join(sorted(x for x in rec["statuses"] if x)),
        })
    os.makedirs(os.path.dirname(PRIORITY), exist_ok=True)
    with open(PRIORITY, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(out)
    print("wrote %s (%d viruses)" % (os.path.relpath(PRIORITY, ROOT), len(out)))
    return out


def preflight(occurrences, rasters):
    missing = []
    for mod in ("elapid", "rasterio", "geopandas"):
        try:
            __import__(mod)
        except Exception:
            missing.append("python:" + mod)
    if not occurrences or not os.path.exists(occurrences):
        missing.append("occurrences.csv (species,lat,lon)")
    if not rasters or not os.path.isdir(rasters):
        missing.append("climate raster directory (WorldClim/BCC .tif)")
    os.makedirs(os.path.dirname(STATUS), exist_ok=True)
    text = []
    if missing:
        text.append("MAXENT_PILOT_BLOCKED")
        text.append("Missing inputs:")
        text.extend(" - " + x for x in missing)
        text.append("")
        text.append("This is a deliberate block: no model was run and no suitability map was produced.")
        text.append("Prepare occurrences (species,lat,lon) and climate rasters, install elapid/rasterio/geopandas,")
        text.append("then run: python src/knowledge/quarantine_registry/maxent_pilot.py --occurrences occ.csv --rasters env/")
    else:
        text.append("MAXENT_PILOT_READY")
        text.append("Inputs present. Add the MaxEnt fit/predict step for the selected priority species.")
        text.append("Use one climate scenario first (e.g. BCC-CSM2-MR ssp245) and report uncertainty/occurrence bias.")
    with open(STATUS, "w", encoding="utf-8") as fh:
        fh.write("\n".join(text) + "\n")
    print("status:", text[0])
    for line in text[1:]:
        print(line)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--select-only", action="store_true")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--occurrences", default="")
    ap.add_argument("--rasters", default="")
    args = ap.parse_args()
    select_priority(args.limit)
    if args.select_only:
        return 0
    return preflight(args.occurrences, args.rasters)


if __name__ == "__main__":
    raise SystemExit(main())
