#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the PVDCDB symptom layer and merge it into the disease index (v4 -> v5).

What PVDCDB actually provides
-----------------------------
* 4,831 disease records (name, public id, image URLs, virus/host/symptom counts)
* 4,870 disease -> symptom links, **all** ``disease_name_rule_mapping``
  (i.e. inferred from the disease name by PVDCDB's own rules, not observed)
* 15 standardized symptom classes (``AVD-S000xx``); no symptom entity endpoint
  and no prose description exists in the API
* 12,937 virus -> disease links (kept for audit/cross-reference, not merged)

So "症状描述" in the prose sense does not exist in PVDCDB; what exists is a
standardized symptom vocabulary plus rule-derived assignments.  This builder
stores exactly that, keeps the assignment method on every link, and maps the
classes onto this platform's bilingual symptom vocabulary where an equivalent
exists.

Matching policy
---------------
A PVDCDB disease is attached to a PVDB-D entity only on a **unique exact**
core-name match (generic words removed, case/punctuation normalised).  The 581
virus-name-based candidates are deliberately not used: PVDCDB virus strings
carry isolate/strain suffixes ("watermelon mosaic virus 2 (isolate australia)")
and one virus maps to many diseases, so that join over-connects.

Input  : src/knowledge/disease_entities/data/pvdcdb/raw/{diseases,disease_symptom,virus_disease}.json
         data/site/disease_index_curated_v4.json
Output : data/site/pvdcdb_symptom_index.json
         data/site/disease_index_curated_v5.json
         src/knowledge/disease_entities/data/pvdcdb_{diseases,disease_symptom,symptoms}.tsv
         src/knowledge/disease_entities/data/pvdcdb_merge.tsv
         src/knowledge/disease_entities/data/pvdcdb_audit.json

Usage
-----
    python src/knowledge/disease_entities/build_pvdcdb_symptoms.py
    python src/knowledge/disease_entities/build_pvdcdb_symptoms.py --report
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
RAW = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb" / "raw"
V4 = ROOT / "data" / "site" / "disease_index_curated_v4.json"

OUT_INDEX = ROOT / "data" / "site" / "pvdcdb_symptom_index.json"
OUT_V5 = ROOT / "data" / "site" / "disease_index_curated_v5.json"
OUT_V5_DATA = ROOT / "src/knowledge/disease_entities" / "data" / "disease_index_curated_v5.json"
OUT_DIS_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb_diseases.tsv"
OUT_LINK_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb_disease_symptom.tsv"
OUT_SYM_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb_symptoms.tsv"
OUT_MERGE_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb_merge.tsv"
OUT_AUDIT = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb_audit.json"

BASE = "https://dpai.ccnu.edu.cn/PVDCDB"
SOURCE_NAME = "PlantVirDisConDB (PVDCDB)"
DOI = "10.1093/nar/gkag1094"

GENERIC = {"disease", "diseases", "virus", "viruses", "viral", "infection",
           "of", "the", "a", "an", "syndrome"}

# PVDCDB symptom class -> Chinese label + equivalents in this platform's
# symptom_table.json vocabulary (exact strings, "zh en" form).  None means the
# class has no counterpart and stays PVDCDB-only.
SYMPTOM_META: dict[str, dict] = {
    "symptom_mosaic": {"zh": "花叶", "std_terms": ["花叶 mosaic"]},
    "symptom_leaf_curl": {"zh": "卷叶", "std_terms": ["卷叶 leaf curl"]},
    "symptom_yellowing": {"zh": "黄化", "std_terms": ["黄化 yellowing"]},
    "symptom_mottle": {"zh": "斑驳", "std_terms": ["斑驳 mottle"]},
    "symptom_streak_stripe": {"zh": "条纹/条斑", "std_terms": ["条纹 streak", "条斑 stripe"]},
    "symptom_dwarf_stunting": {"zh": "矮缩/矮化", "std_terms": ["矮缩 stunting", "矮化 stunting"]},
    "symptom_ringspot": {"zh": "环斑", "std_terms": ["环斑 ringspot"]},
    "symptom_chlorosis": {"zh": "褪绿", "std_terms": ["褪绿 chlorosis"]},
    "symptom_necrosis": {"zh": "坏死", "std_terms": ["坏死 necrosis"]},
    "symptom_spot_blotch": {"zh": "斑点/病斑", "std_terms": ["病斑 lesion", "斑点 spot"]},
    "symptom_leaf_deformation": {"zh": "叶片畸形", "std_terms": ["畸形 distortion"]},
    "symptom_bunchy_top": {"zh": "束顶", "std_terms": []},
    "symptom_yield_or_fruit_loss": {"zh": "产量/果实损失", "std_terms": []},
    "symptom_wilt": {"zh": "萎蔫", "std_terms": ["萎蔫 wilt"]},
    "symptom_unspecified": {"zh": "未指明", "std_terms": []},
}
_LABEL_EN = {k: k.replace("symptom_", "").replace("_", " ").capitalize()
             for k in SYMPTOM_META}
_LABEL_EN.update({
    "symptom_streak_stripe": "Streak / stripe",
    "symptom_dwarf_stunting": "Dwarf / stunting",
    "symptom_ringspot": "Ringspot",
    "symptom_spot_blotch": "Spot / blotch",
    "symptom_leaf_deformation": "Leaf deformation",
    "symptom_bunchy_top": "Bunchy top",
    "symptom_yield_or_fruit_loss": "Yield / fruit loss",
    "symptom_unspecified": "Unspecified",
})


def norm_tokens(s: str) -> list[str]:
    s = str(s or "").lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return [t for t in s.split() if t]


def core(name: str) -> frozenset[str]:
    return frozenset(t for t in norm_tokens(name) if t not in GENERIC)


def load(name: str) -> list[dict]:
    p = RAW / f"{name}.json"
    if not p.exists():
        raise SystemExit(f"missing {p}; run fetch_pvdcdb.py first")
    return json.loads(p.read_text(encoding="utf-8"))


def build(report_only: bool = False) -> dict:
    diseases = load("diseases")
    links = load("disease_symptom")
    virus_links = load("virus_disease")
    v4 = json.loads(V4.read_text(encoding="utf-8"))

    # ---- symptom vocabulary -------------------------------------------------
    counts = collections.Counter()
    for r in links:
        counts[r["symptom_source_id"]] += 1
    classes = []
    for key in sorted(counts):
        meta = SYMPTOM_META.get(key, {"zh": None, "std_terms": []})
        classes.append({
            "key": key,
            "public_id": next((r["symptom_public_id"] for r in links
                               if r["symptom_source_id"] == key), None),
            "label_en": _LABEL_EN.get(key, key.replace("symptom_", "").replace("_", " ")),
            "label_zh": meta["zh"],
            "std_terms": meta["std_terms"],
            "std_mapped": bool(meta["std_terms"]),
            "disease_links": counts[key],
        })

    # ---- disease -> symptoms ------------------------------------------------
    by_disease: dict[str, list[dict]] = collections.defaultdict(list)
    for r in links:
        key = r["symptom_source_id"]
        by_disease[r["disease_public_id"]].append({
            "public_id": r["symptom_public_id"],
            "key": key,
            "label_en": _LABEL_EN.get(key, key),
            "label_zh": SYMPTOM_META.get(key, {}).get("zh"),
            "std_terms": SYMPTOM_META.get(key, {}).get("std_terms", []),
            "assignment_method": r.get("symptom_assignment_method"),
        })

    # ---- virus cross-reference (audit only) ---------------------------------
    virus_by_disease: dict[str, set[str]] = collections.defaultdict(set)
    for r in virus_links:
        virus_by_disease[r["disease_public_id"]].add(r["virus_display_name"])

    records = []
    for d in diseases:
        pid = d["public_id"]
        syms = by_disease.get(pid) or []
        records.append({
            "public_id": pid,
            "name": d.get("display_name"),
            "normalized_name": d.get("normalized_name"),
            "scope": d.get("scope"),
            "images": d.get("images") or [],
            "virus_count": int(d.get("virus_count") or 0),
            "host_count": int(d.get("host_count") or 0),
            "symptom_count": int(d.get("symptom_count") or 0),
            "symptoms": syms,
            "viruses": sorted(virus_by_disease.get(pid) or []),
            "url": f"{BASE}/detail.html?type=disease&id={pid}",
        })

    # ---- match to PVDB-D on unique exact core name --------------------------
    index: dict[frozenset, list[dict]] = collections.defaultdict(list)
    for e in v4["diseases"]:
        index[core(e["name"])].append(e)

    matched, ambiguous, rows = [], [], []
    for rec in records:
        c = core(rec["name"])
        cands = index.get(c) if c else None
        if not cands:
            continue
        if len(cands) > 1:
            ambiguous.append({"pvdcdb": rec["public_id"], "name": rec["name"],
                              "candidates": [x["name"] for x in cands]})
            continue
        target = cands[0]
        block = {
            "public_id": rec["public_id"],
            "name": rec["name"],
            "url": rec["url"],
            "symptoms": rec["symptoms"],
            "symptom_assignment": "disease_name_rule_mapping",
            "images": rec["images"],
            "virus_count": rec["virus_count"],
            "host_count": rec["host_count"],
            "evidence_note": ("PVDCDB assigns these symptom classes from the disease "
                              "name by rule; they are not field observations."),
        }
        target["pvdcdb"] = block
        matched.append((rec["public_id"], target["disease_id"], target["name"],
                        len(rec["symptoms"])))
        rows.append({"pvdcdb_id": rec["public_id"], "pvdcdb_name": rec["name"],
                     "action": "merged", "disease_id": target["disease_id"],
                     "disease_name": target["name"],
                     "n_symptoms": len(rec["symptoms"])})

    # ---- stats --------------------------------------------------------------
    method_counts = collections.Counter(r.get("symptom_assignment_method") for r in links)
    unspecified = sum(1 for r in links if r["symptom_source_id"] == "symptom_unspecified")
    stats = {
        "pvdcdb_diseases": len(records),
        "pvdcdb_disease_symptom_relations": len(links),
        "pvdcdb_virus_disease_relations": len(virus_links),
        "pvdcdb_symptom_classes": len(classes),
        # the site's own entity_counts declares 16; AVD-S00001 has no relations
        "pvdcdb_declared_symptom_classes": 16,
        "pvdcdb_symptom_class_note": ("site declares 16 symptom classes; 15 appear in "
                                      "disease-symptom relations (AVD-S00001 is absent)"),
        "pvdcdb_symptom_classes_mapped_to_std": sum(1 for c in classes if c["std_mapped"]),
        "assignment_methods": dict(method_counts),
        "unspecified_links": unspecified,
        "unspecified_share": round(unspecified / len(links), 4) if links else 0,
        "matched_to_pvdb": len(matched),
        "matched_entities_with_symptoms": sum(1 for _, _, _, n in matched if n),
        "ambiguous_name_matches": len(ambiguous),
        "unmatched": len(records) - len(matched) - len(ambiguous),
        "pvdcdb_diseases_with_images": sum(1 for r in records if r["images"]),
        "pvdcdb_image_urls": sum(len(r["images"]) for r in records),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": BASE,
        "source_name": SOURCE_NAME,
        "doi": DOI,
    }

    index_doc = {
        "generated": stats["generated"],
        "sources": {
            "pvdcdb": {
                "name": SOURCE_NAME,
                "url": BASE,
                "doi": DOI,
                "api": [f"{BASE}/api/integrated_disease_full/get_public_data_list",
                        f"{BASE}/api/integrated_disease_symptom_relations/get_public_data_list",
                        f"{BASE}/api/integrated_virus_disease_relations/get_public_data_list"],
                "license_note": "Public API; cite PVDCDB (NAR 2026) when reused.",
            }
        },
        "provenance": ("harvested from the PVDCDB public JSON API by "
                       "src/knowledge/disease_entities/fetch_pvdcdb.py"),
        "quality": {
            "symptom_descriptions_available": False,
            "note": ("PVDCDB has no symptom entity endpoint and no prose symptom "
                     "description. The layer is 15 standardized classes plus "
                     "disease-name-rule assignments."),
            "assignment_methods_seen": dict(method_counts),
            "unspecified_share": stats["unspecified_share"],
        },
        "stats": stats,
        "symptoms": classes,
        "diseases": records,
    }

    # ---- v5 = v4 + pvdcdb blocks -------------------------------------------
    v5 = json.loads(json.dumps(v4))
    v5["generated"] = stats["generated"]
    v5["sources"] = dict(v5.get("sources") or {})
    v5["sources"]["pvdcdb"] = {
        "name": SOURCE_NAME,
        "url": BASE,
        "doi": DOI,
        "merge": f"{len(matched)} diseases merged on exact name; "
                 f"{len(records) - len(matched) - len(ambiguous)} stay PVDCDB-only",
    }
    v5["provenance"] = (v5.get("provenance") or "") + \
        "; v5 adds the PVDCDB standardized symptom layer (15 classes, name-rule assignments)"
    st5 = dict(v5.get("stats") or {})
    st5.update({
        "pvdcdb_diseases": stats["pvdcdb_diseases"],
        "pvdcdb_disease_symptom_relations": stats["pvdcdb_disease_symptom_relations"],
        "pvdcdb_symptom_classes": stats["pvdcdb_symptom_classes"],
        "pvdcdb_matched": stats["matched_to_pvdb"],
        "pvdcdb_ambiguous": stats["ambiguous_name_matches"],
        "pvdcdb_unmatched": stats["unmatched"],
        "pvdcdb_unspecified_links": stats["unspecified_links"],
        "pvdcdb_assignment_methods": stats["assignment_methods"],
    })
    v5["stats"] = st5

    audit = {
        "generated": stats["generated"],
        "stats": stats,
        "matched": [{"pvdcdb_id": a, "disease_id": b, "disease_name": c,
                     "n_symptoms": d} for a, b, c, d in matched],
        "ambiguous": ambiguous,
    }
    return {"index": index_doc, "v5": v5, "audit": audit, "rows": rows,
            "classes": classes, "records": records, "links": links}


def _write_tsv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    os.replace(tmp, path)


def _write_json(path: Path, doc) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build PVDCDB symptom layer")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args(argv)

    built = build()
    stats = built["index"]["stats"]
    print(json.dumps({k: stats[k] for k in
                      ("pvdcdb_diseases", "pvdcdb_disease_symptom_relations",
                       "pvdcdb_symptom_classes", "matched_to_pvdb",
                       "ambiguous_name_matches", "unmatched",
                       "unspecified_links", "pvdcdb_image_urls")},
                     ensure_ascii=False, indent=2))
    print("\nsymptom classes:")
    for c in built["classes"]:
        print(f"  {c['public_id']} {c['key']:30} {c['label_zh'] or '':6} "
              f"links={c['disease_links']:4} std={c['std_terms']}")
    if args.report:
        return 0

    _write_json(OUT_INDEX, built["index"])
    _write_json(OUT_V5, built["v5"])
    _write_json(OUT_V5_DATA, built["v5"])

    _write_tsv(OUT_SYM_TSV, built["classes"],
               ["public_id", "key", "label_en", "label_zh", "disease_links",
                "std_terms", "std_mapped"])
    _write_tsv(OUT_DIS_TSV, [
        {"public_id": r["public_id"], "name": r["name"], "scope": r["scope"],
         "virus_count": r["virus_count"], "host_count": r["host_count"],
         "symptom_count": r["symptom_count"],
         "symptoms": ";".join(s["key"] for s in r["symptoms"]),
         "images": ";".join(r["images"]), "url": r["url"]}
        for r in built["records"]
    ], ["public_id", "name", "scope", "virus_count", "host_count",
        "symptom_count", "symptoms", "images", "url"])
    _write_tsv(OUT_LINK_TSV, [{
        "disease_public_id": r["disease_public_id"],
        "symptom_public_id": r["symptom_public_id"],
        "symptom_key": r["symptom_source_id"],
        "assignment_method": r.get("symptom_assignment_method"),
    } for r in built["links"]],
        ["disease_public_id", "symptom_public_id", "symptom_key", "assignment_method"])
    _write_tsv(OUT_MERGE_TSV, built["rows"],
               ["pvdcdb_id", "pvdcdb_name", "action", "disease_id",
                "disease_name", "n_symptoms"])
    _write_json(OUT_AUDIT, built["audit"])

    print(f"\nwrote {OUT_INDEX.relative_to(ROOT)} ({OUT_INDEX.stat().st_size/1024:.0f} KB)")
    print(f"wrote {OUT_V5.relative_to(ROOT)} ({OUT_V5.stat().st_size/1024:.0f} KB)")
    print(f"wrote {OUT_DIS_TSV.name}, {OUT_LINK_TSV.name}, {OUT_SYM_TSV.name}, "
          f"{OUT_MERGE_TSV.name}, {OUT_AUDIT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
