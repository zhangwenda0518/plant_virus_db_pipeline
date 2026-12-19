#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge the PlantPAD module layer into the published disease index (v3 -> v4).

Input  : data/site/disease_index_curated_v3.json   (351 diseases / 459 links)
         data/site/plantpad_diseases.json          (46 harvested records)
Output : data/site/disease_index_curated_v4.json
         src/knowledge/disease_entities/data/disease_index_curated_v4.json
         src/knowledge/disease_entities/data/plantpad_merge.tsv
         src/knowledge/disease_entities/data/plantpad_merge_audit.json

Matching policy (deliberately conservative)
--------------------------------------------
A PlantPAD record is merged into an existing disease only when the two names
agree after normalisation, host-token removal and removal of the generic words
``disease`` / ``virus`` (with host taken from PlantPAD's own ``crop`` field).
Everything else becomes a **new** disease entity, and all virus-sharing
existing entities are recorded as cross-references instead.  Nothing is merged
on a fuzzy hunch: an over-merge silently corrupts a curated entity, while a new
entity is visibly a new entity.

Virus mentions are resolved against two local dictionaries only
(``disease_index_curated_v3`` links and ``Plant_Virus_Ref.Info.tsv``), longest
match wins and substrings of a longer match are dropped.  No name is generated.

Usage
-----
    python src/knowledge/disease_entities/merge_plantpad_v4.py
    python src/knowledge/disease_entities/merge_plantpad_v4.py --report
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
V3 = ROOT / "data" / "site" / "disease_index_curated_v3.json"
PLANTPAD = ROOT / "data" / "site" / "plantpad_diseases.json"
REF_INFO = ROOT / "data" / "site" / "Plant_Virus_Ref.Info.tsv"

OUT_DATA = ROOT / "src/knowledge/disease_entities" / "data" / "disease_index_curated_v4.json"
OUT_PUB = ROOT / "data" / "site" / "disease_index_curated_v4.json"
OUT_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_merge.tsv"
OUT_AUDIT = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad_merge_audit.json"

GENERIC = {"disease", "diseases", "virus", "viruses", "viral", "infection",
           "of", "the", "a", "an"}
_EVIDENCE_TIER = "plantpad"


def norm(s: str) -> str:
    s = str(s or "").lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def toks(s: str) -> list[str]:
    return norm(s).split()


def strip_phrase(ts: list[str], phrase: str) -> list[str]:
    """Remove one occurrence of ``phrase`` (a token sequence) from ``ts``."""
    pt = toks(phrase)
    if not pt or len(pt) > len(ts):
        return list(ts)
    for i in range(len(ts) - len(pt) + 1):
        if ts[i:i + len(pt)] == pt:
            return ts[:i] + ts[i + len(pt):]
    return list(ts)


def core_tokens(name: str, host: str | None) -> set[str]:
    ts = [t for t in toks(name) if t not in GENERIC]
    if host:
        ts = strip_phrase(ts, host)
        ts = [t for t in ts if t not in GENERIC]
    return set(ts)


def load_virus_dictionary() -> tuple[list[tuple[str, dict]], dict[str, dict]]:
    """(name_lower, meta) list for longest-match scanning, plus a name->meta map."""
    meta: dict[str, dict] = {}

    def add(name: str, **kwargs) -> None:
        n = str(name or "").strip()
        if len(n) < 6 or len(n) > 70:
            return
        low = n.lower()
        if not re.match(r"^[a-z]", low):
            return
        # Virus names do not always end in "virus": strain forms such as
        # "Potato virus Y" / "Tomato yellow leaf curl China virus" are common.
        if not re.search(r"\b(?:virus|viroid|satellite)\b", low):
            return
        cur = meta.setdefault(low, {"virus": n, "ictv_species": None,
                                    "family": None, "genus": None})
        for k, v in kwargs.items():
            if v and not cur.get(k):
                cur[k] = v

    if V3.exists():
        for d in json.loads(V3.read_text(encoding="utf-8")).get("diseases") or []:
            for v in d.get("viruses") or []:
                if v.get("virus"):
                    add(v["virus"], ictv_species=v.get("ictv_species"),
                        family=v.get("family"), genus=v.get("genus"))

    if REF_INFO.exists():
        with REF_INFO.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("VMR_Species") or "").strip() or None
                fam = (row.get("VMR_Family") or "").strip() or None
                gen = (row.get("VMR_Genus") or "").strip() or None
                for key in ("Species_NCBI", "Species_ICTV", "Virus name(s)"):
                    add(row.get(key), ictv_species=ictv, family=fam, genus=gen)

    ordered = sorted(meta.items(), key=lambda kv: -len(kv[0]))
    return ordered, meta


def scan_viruses(text: str, ordered: list[tuple[str, dict]], limit: int = 12) -> list[dict]:
    """Longest-first scan; drop matches contained in an already-accepted name."""
    low = " " + re.sub(r"\s+", " ", text.lower()) + " "
    found: list[dict] = []
    occupied: list[tuple[int, int]] = []
    for name_low, m in ordered:
        start = low.find(name_low)
        while start != -1:
            end = start + len(name_low)
            # word-boundary check
            if low[start - 1] == " " and (end >= len(low) or low[end] in " .,;:()[]/\"'"):
                if not any(s <= start and end <= e for s, e in occupied):
                    occupied.append((start, end))
                    found.append({
                        "virus": m["virus"],
                        "ictv_species": m.get("ictv_species"),
                        "family": m.get("family"),
                        "genus": m.get("genus"),
                        "matched_text": low[start:end].strip(),
                    })
                    break
            start = low.find(name_low, start + 1)
        if len(found) >= limit:
            break
    return found


def build_virus_index(diseases: list[dict]) -> dict[str, list[str]]:
    """normalised virus name -> existing disease names that carry it."""
    idx: dict[str, list[str]] = collections.defaultdict(list)
    for d in diseases:
        for v in d.get("viruses") or []:
            for key in ("virus", "ictv_species"):
                if v.get(key):
                    idx[norm(v[key])].append(d["name"])
    return idx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Merge PlantPAD modules into the disease index")
    ap.add_argument("--report", action="store_true", help="match report only, no files written")
    args = ap.parse_args(argv)

    if not V3.exists():
        raise SystemExit(f"missing {V3}")
    if not PLANTPAD.exists():
        raise SystemExit(f"missing {PLANTPAD}; run build_plantpad.py first")

    base = json.loads(V3.read_text(encoding="utf-8"))
    pp = json.loads(PLANTPAD.read_text(encoding="utf-8"))
    diseases = base["diseases"]

    def find_target(rec_core: set[str], host: str | None) -> tuple[dict | None, list[str]]:
        """Name match only; ambiguous names are reported, never merged."""
        if not rec_core:
            return None, []
        exact, hosted = [], []
        for d in diseases:
            ts = toks(d["name"])
            ec = {t for t in ts if t not in GENERIC}
            if ec == rec_core:
                exact.append(d)
                continue
            if host:
                hc = {t for t in strip_phrase(ts, host) if t not in GENERIC}
                if hc == rec_core:
                    hosted.append(d)
        cands = exact or hosted
        if len(cands) == 1:
            return cands[0], []
        return None, [d["name"] for d in cands]

    ordered, meta = load_virus_dictionary()
    virus_refs = build_virus_index(diseases)

    max_id = max(int(str(d["disease_id"]).split("D")[-1]) for d in diseases)
    next_id = max_id + 1

    merged, created, rows = [], [], []
    ambiguous: list[dict] = []
    offscope: list[dict] = []
    quarantine: list[dict] = []
    for rec in pp.get("diseases") or []:
        host = (rec.get("host") or {}).get("crop")
        core = core_tokens(rec.get("slug") or rec.get("name") or "", host)
        target, amb = find_target(core, host)
        if amb:
            ambiguous.append({"plantpad_id": rec["plantpad_id"], "slug": rec["slug"],
                              "candidates": amb})

        resolved = ((rec.get("taxon") or {}).get("resolved") or "unknown")
        in_scope = resolved in ("virus", "viroid", "unknown")
        check = rec.get("content_check") or {}

        text = "\n".join(m.get("text") or "" for m in (rec.get("modules") or {}).values())
        viruses = scan_viruses(text, ordered)
        shared = sorted({dn for v in viruses for dn in virus_refs.get(norm(v["virus"]), [])
                         if dn})

        block = {
            "plantpad_id": rec["plantpad_id"],
            "slug": rec["slug"],
            "name": rec["name"],
            "url": rec["source"]["url"],
            "host": rec.get("host"),
            "taxon": rec.get("taxon"),
            "modules": rec.get("modules"),
            "references": rec.get("references"),
            "phenotype": rec.get("phenotype"),
            "image_count": len(rec.get("images") or []),
            "record_endpoint": f"/api/v1/plantpad/{rec['plantpad_id']}",
            "images_endpoint": f"/api/v1/plantpad/{rec['plantpad_id']}/images",
        }

        if check.get("mismatch"):
            quarantine.append({
                "reason": "record body names a different disease",
                "record": block,
                "content_check": check,
            })
            rows.append({"plantpad_id": rec["plantpad_id"], "slug": rec["slug"],
                         "action": "quarantined", "disease_id": "",
                         "disease_name": rec["name"],
                         "shared_virus_diseases": ";".join(shared)})
            continue

        if not in_scope:
            # PlantPAD files these under type=virus but its own text names a
            # fungus or bacterium.  Keep the material, but never present it as a
            # plant-virus disease entity.
            offscope.append({
                "reason": f"PlantPAD type=virus but record text names a {resolved}",
                "record": block,
                "viruses_mentioned": viruses,
            })
            rows.append({"plantpad_id": rec["plantpad_id"], "slug": rec["slug"],
                         "action": "offscope", "disease_id": "",
                         "disease_name": rec["name"],
                         "shared_virus_diseases": ";".join(shared)})
            continue

        if target is not None:
            target["plantpad"] = block
            target["plantpad_cross_refs"] = shared[:20]
            merged.append((rec["plantpad_id"], target["disease_id"], target["name"], core))
            rows.append({"plantpad_id": rec["plantpad_id"], "slug": rec["slug"],
                         "action": "merged", "disease_id": target["disease_id"],
                         "disease_name": target["name"],
                         "shared_virus_diseases": ";".join(shared)})
            continue

        did = f"PVDB-D{next_id:05d}"
        next_id += 1
        links = []
        for v in viruses:
            links.append({
                "virus": v["virus"],
                "source": "PlantPAD",
                "match": "record_text",
                "ref": f"plantpad:{rec['plantpad_id']}",
                "snippet": v["matched_text"],
                "ictv_species": v.get("ictv_species"),
                "family": v.get("family"),
                "genus": v.get("genus"),
                "virus_scope": "plant" if v.get("ictv_species") else None,
                "scope_basis": "PlantPAD record text" if v.get("ictv_species") else None,
                "evidence_status": _EVIDENCE_TIER,
                "plantpad_id": rec["plantpad_id"],
                "host": host,
            })
        n_plant = sum(1 for v in links if v.get("virus_scope") == "plant")
        new = {
            "disease_id": did,
            "name": rec["name"],
            "confidence": "plantpad_record",
            "first_seen": {
                "source": "PlantPAD",
                "ref": f"plantpad:{rec['plantpad_id']}",
                "snippet": (rec["modules"].get("definition_types") or {}).get("text", "")[:200],
            },
            "viruses": links,
            "n_plant": n_plant,
            "n_nonplant": 0,
            "n_unknown": len(links) - n_plant,
            "all_nonplant": False,
            "viruses_supported": [],
            "viruses_candidate": [],
            "n_supported": 0,
            "n_candidate": 0,
            "n_rejected": 0,
            "viruses_curated": [],
            "n_curated": 0,
            "plantpad": block,
            "plantpad_cross_refs": shared,
        }
        diseases.append(new)
        created.append((rec["plantpad_id"], did, rec["name"], core, len(links)))
        rows.append({"plantpad_id": rec["plantpad_id"], "slug": rec["slug"],
                     "action": "created", "disease_id": did, "disease_name": rec["name"],
                     "shared_virus_diseases": ";".join(shared)})

    stats = dict(base.get("stats") or {})
    stats.update({
        "plantpad_records": len(pp.get("diseases") or []),
        "plantpad_merged": len(merged),
        "plantpad_created": len(created),
        "plantpad_ambiguous": len(ambiguous),
        "plantpad_offscope": len(offscope),
        "plantpad_quarantined": len(quarantine),
        "plantpad_modules": len(pp.get("modules") or []),
        "plantpad_images": (pp.get("stats") or {}).get("images"),
        "plantpad_references": (pp.get("stats") or {}).get("references"),
        "diseases": len(diseases),
        "curated_links": sum(len(d.get("viruses") or []) for d in diseases),
    })

    sources = dict(base.get("sources") or {})
    sources["plantpad"] = {
        "name": "PlantPAD",
        "url": "https://plantpad.samlab.cn",
        "merge": f"{len(merged)} records merged into existing entities, "
                 f"{len(created)} new disease entities",
        "modules": [m["key"] for m in pp.get("modules") or []],
    }

    audit = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base": str(V3.relative_to(ROOT)),
        "plantpad": str(PLANTPAD.relative_to(ROOT)),
        "stats": stats,
        "merged": [{"plantpad_id": a, "disease_id": b, "disease_name": c,
                    "core_tokens": sorted(d)} for a, b, c, d in merged],
        "created": [{"plantpad_id": a, "disease_id": b, "name": c,
                     "core_tokens": sorted(d), "n_virus_links": e}
                    for a, b, c, d, e in created],
        "ambiguous": ambiguous,
        "offscope": [{"plantpad_id": o["record"]["plantpad_id"],
                      "name": o["record"]["name"],
                      "resolved_taxon": (o["record"].get("taxon") or {}).get("resolved"),
                      "reason": o["reason"]} for o in offscope],
        "quarantine": [{"plantpad_id": q["record"]["plantpad_id"],
                        "name": q["record"]["name"],
                        "reason": q["reason"],
                        "missing_tokens": (q.get("content_check") or {}).get("missing")}
                       for q in quarantine],
    }

    print(json.dumps({k: stats[k] for k in
                      ("plantpad_records", "plantpad_merged", "plantpad_created",
                       "diseases", "curated_links")}, ensure_ascii=False, indent=2))
    print("\nmerged into existing entities:")
    for a, b, c, d in merged:
        print(f"  {a} -> {b} {c}  (core={sorted(d)})")
    print("\nnew entities (first 15):")
    for a, b, c, d, e in created[:15]:
        print(f"  {a} -> {b} {c}  links={e}")

    if args.report:
        return 0

    doc = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": sources,
        "provenance": (base.get("provenance") or "") +
                      "; v4 adds the PlantPAD module layer (18 modules, images, references)",
        "stats": stats,
        "diseases": diseases,
        "plantpad_offscope": offscope,
        "plantpad_quarantine": quarantine,
    }
    OUT_DATA.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_DATA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_DATA)
    tmp = OUT_PUB.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_PUB)

    tmp = OUT_TSV.with_suffix(".tsv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["plantpad_id", "slug", "action", "disease_id",
                                           "disease_name", "shared_virus_diseases"],
                           delimiter="\t")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.replace(tmp, OUT_TSV)

    tmp = OUT_AUDIT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, OUT_AUDIT)

    print(f"\nwrote {OUT_PUB.relative_to(ROOT)} ({OUT_PUB.stat().st_size/1024:.0f} KB)")
    print(f"wrote {OUT_DATA.relative_to(ROOT)}, {OUT_TSV.relative_to(ROOT)}, {OUT_AUDIT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
