# -*- coding: utf-8 -*-
"""curated_v3: merge EPPO datasheet common names (official) into the disease layer.

Input : data/site/disease_index_curated_v2.json     (211 links / 114 diseases)
        data/site/disease_eppo_datasheet.json       (260 official entries)
Output : data/site/disease_index_curated_v3.json    (published layer)
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
V2 = os.path.join(ROOT, "data", "site", "disease_index_curated_v2.json")
EPPO = os.path.join(ROOT, "data", "site", "disease_eppo_datasheet.json")
OUT_DIR = os.path.join(ROOT, "src/knowledge/disease_entities", "data")
OUT_PATH = os.path.join(OUT_DIR, "disease_index_curated_v3.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "disease_index_curated_v3.json")
TSV = os.path.join(OUT_DIR, "curated_v3_merge.tsv")


def norm(s: str) -> str:
    s = str(s or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def main() -> int:
    base = json.load(open(V2, encoding="utf-8"))
    eppo = json.load(open(EPPO, encoding="utf-8"))

    diseases = base["diseases"]
    by_norm = {norm(d["name"]): d for d in diseases}
    pairs = {(norm(d["name"]), norm(v.get("virus"))) for d in diseases for v in d.get("viruses") or []}
    max_id = max(int(d["disease_id"].split("D")[-1]) for d in diseases)

    added, skipped = [], []

    for e in eppo.get("entries") or []:
        dname = str(e.get("disease_name") or "").strip()
        virus = str(e.get("virus") or "").strip()
        if not dname or not virus:
            skipped.append((dname, virus, "missing_fields"))
            continue
        dn, vn = norm(dname), norm(virus)
        if (dn, vn) in pairs:
            skipped.append((dname, virus, "duplicate_pair"))
            continue
        d = by_norm.get(dn)
        link = {
            "virus": virus,
            "source": "EPPO",
            "match": "datasheet_common_name",
            "doi": None,
            "pmid": None,
            "ref": e.get("eppo_code"),
            "snippet": f"EPPO datasheet common names in English ({e.get('basis')})",
            "evidence_sentence": e.get("first_seen_context") or f"EPPO datasheet: common name '{dname}' of {virus}",
            "evidence_status": "curated",
            "gate_reasons": [],
            "evidence_basis": "eppo_official_common_name",
            "ictv_species": virus,
            "family": None,
            "virus_scope": "plant",
            "curation_round": 4,
            "curation_note": "EPPO datasheet 'Common names in English' — official disease name, pathogen listed on the same datasheet",
            "eppo_code": e.get("eppo_code"),
            "eppo_url": e.get("eppo_url"),
        }
        if d is None:
            max_id += 1
            d = {
                "disease_id": f"PVDB-D{max_id:05d}",
                "name": dname[0].upper() + dname[1:],
                "confidence": "confident",
                "first_seen": {"source": "EPPO", "doi": None, "pmid": None,
                               "snippet": f"EPPO datasheet common name '{dname}'"},
                "viruses": [],
                "n_plant": 0, "n_nonplant": 0, "n_unknown": 0,
                "all_nonplant": False,
                "viruses_supported": [], "viruses_candidate": [],
                "n_supported": 0, "n_candidate": 0, "n_rejected": 0,
                "viruses_curated": [], "n_curated": 0,
            }
            diseases.append(d)
            by_norm[dn] = d
        d["viruses"].append(link)
        d["n_curated"] = len(d["viruses"])
        d["viruses_curated"] = sorted({v["virus"] for v in d["viruses"]})
        pairs.add((dn, vn))
        added.append((d["disease_id"], d["name"], virus, e.get("eppo_code")))

    diseases.sort(key=lambda d: d["disease_id"])
    stats = {
        "base_links": base["stats"]["curated_links"],
        "base_diseases": base["stats"]["diseases"],
        "added_eppo_common_names": len(added),
        "skipped": len(skipped),
        "curated_links": sum(len(d.get("viruses") or []) for d in diseases),
        "diseases": len(diseases),
        "viruses": len({v["virus"] for d in diseases for v in d.get("viruses") or []}),
    }
    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {"base": "data/site/disease_index_curated_v2.json",
                    "eppo_datasheet": "data/site/disease_eppo_datasheet.json"},
        "provenance": ("v2 + EPPO datasheet 'Common names in English' (official disease names, "
                       "pathogen from the same datasheet; of_phrase names kept, virus-named entries rejected upstream)"),
        "stats": stats,
        "diseases": diseases,
    }
    for path, compact in ((OUT_PATH, False), (PUB_PATH, True)):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None)
        os.replace(tmp, path)

    with open(TSV, "w", encoding="utf-8", newline="") as fh:
        w = __import__("csv").writer(fh, delimiter="\t")
        w.writerow(["status", "disease_id", "disease", "virus", "eppo_code"])
        for a in added:
            w.writerow(["added", *a])
        for s in skipped:
            w.writerow(["skipped", "", s[0], s[1], s[2]])

    print(json.dumps(stats, ensure_ascii=False))
    for a in added[:10]:
        print(" ", a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
