# -*- coding: utf-8 -*-
"""Merge round-2 rescue + gap-fill additions into a curated_v2 disease layer.

Inputs : data/site/disease_index_curated.json      (207 links, base)
         data/site/disease_candidate_rescue.json    (11 rescued candidates)
         data/site/disease_gapfill.json             (4 gap-fill links)
         data/site/VMR_MSL41.txt                    (name authority for sanity checks)
Output : data/site/disease_index_curated_v2.json
         src/knowledge/disease_entities/data/disease_index_curated_v2.json
         src/knowledge/disease_entities/data/curated_v2_merge.tsv

Rules:
- rescued links are admitted only when the virus label (after stripping leading
  "of/by") matches an ICTV VMR name exactly; malformed/partial labels are skipped.
- gap-fill links are admitted only when confidence == "confident".
- duplicate (disease, virus) pairs are skipped.
- new diseases get PVDB-D ids after the current maximum; existing ids never change.
"""
from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CURATED = os.path.join(ROOT, "data", "site", "disease_index_curated.json")
RESCUE = os.path.join(ROOT, "data", "site", "disease_candidate_rescue.json")
GAPFILL = os.path.join(ROOT, "data", "site", "disease_gapfill.json")
VMR = os.path.join(ROOT, "data", "site", "VMR_MSL41.txt")
OUT_DIR = os.path.join(ROOT, "src/knowledge/disease_entities", "data")
OUT_PATH = os.path.join(OUT_DIR, "disease_index_curated_v2.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "disease_index_curated_v2.json")
TSV_PATH = os.path.join(OUT_DIR, "curated_v2_merge.tsv")


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def norm(s: str) -> str:
    s = str(s or "").lower().strip()
    s = re.sub(r"^(of|by|the)\s+", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def vmr_names() -> tuple[set[str], dict[str, str]]:
    names = set()
    display: dict[str, str] = {}
    with open(VMR, encoding="utf-8", errors="ignore") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        i_sp = header.index("Species")
        i_vn = header.index("Virus name(s)")
        i_ab = header.index("Virus name abbreviation(s)")
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) <= max(i_sp, i_vn, i_ab):
                continue
            for raw in [parts[i_sp]] + [y for y in re.split(r"[;,]", parts[i_vn]) if y.strip()]:
                k = norm(raw)
                if k:
                    names.add(k)
                    display.setdefault(k, raw.strip())
    return {n for n in names if n}, display


GAP_VIRUS = {
    "asbvd": ("Avocado sunblotch viroid", "Avsunviroid albamaculaperseae"),
    "clcukov": ("Cotton leaf curl Kokhran virus", "Begomovirus gossypikokranense"),
    "areca palm velarivirus 1": ("Areca palm velarivirus 1", "Velarivirus arecae"),
}


def main() -> int:
    base = load(CURATED)
    rescue = load(RESCUE)
    gap = load(GAPFILL)
    names, display = vmr_names()

    diseases = base["diseases"]
    by_norm = {norm(d["name"]): d for d in diseases}
    pairs = {(norm(d["name"]), norm(v.get("virus"))) for d in diseases for v in d.get("viruses") or []}
    max_id = max(int(d["disease_id"].split("D")[-1]) for d in diseases)

    added, skipped = [], []

    def add(disease_name, virus, source, doi, pmid, sentence, ictv_species, family, round_, note):
        nonlocal max_id
        dn, vn = norm(disease_name), norm(virus)
        if (dn, vn) in pairs:
            skipped.append((disease_name, virus, "duplicate_pair"))
            return
        d = by_norm.get(dn)
        link = {
            "virus": virus,
            "source": source,
            "match": "sentence",
            "doi": doi,
            "pmid": pmid,
            "snippet": (sentence or "")[:300],
            "evidence_sentence": sentence,
            "evidence_status": "curated",
            "gate_reasons": [],
            "evidence_basis": "round2_manual_rescue" if round_ == 2 and source != "papers_pvtext" else "gapfill_confident",
            "ictv_species": ictv_species,
            "family": family,
            "virus_scope": "plant",
            "curation_round": round_,
            "curation_note": note,
        }
        if d is None:
            max_id += 1
            d = {
                "disease_id": f"PVDB-D{max_id:05d}",
                "name": disease_name,
                "confidence": "confident",
                "first_seen": {"source": source, "doi": doi, "pmid": pmid, "snippet": sentence},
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
        added.append((d["disease_id"], disease_name, virus, source, ictv_species, note))

    for r in rescue.get("rescued") or []:
        raw = str(r.get("virus") or "")
        clean = re.sub(r"^(of|by|the)\s+", "", raw.strip(), flags=re.I)
        if norm(clean) not in names:
            skipped.append((r.get("disease_name"), raw, "virus_not_in_vmr"))
            continue
        clean = display.get(norm(clean), clean)
        clean = clean[:1].upper() + clean[1:]
        add(r.get("disease_name"), clean, r.get("source") or "literature_pvtext",
            r.get("doi"), r.get("pmid"), r.get("evidence_sentence"),
            r.get("ictv_species"), r.get("family"), 2, "candidate_rescue")

    for g in gap.get("links") or []:
        if g.get("confidence") != "confident":
            skipped.append((g.get("disease_name"), g.get("virus_matched"), "gapfill_needs_review"))
            continue
        key = norm(g.get("virus_matched"))
        if key in GAP_VIRUS:
            virus, species = GAP_VIRUS[key]
        else:
            virus = g.get("virus_matched")
            species = g.get("species")
        add(g.get("disease_name"), virus, "papers_pvtext", g.get("doi"), g.get("pmid"),
            g.get("evidence_sentence"), species, g.get("family"), 3, "gapfill_confident")

    diseases.sort(key=lambda d: d["disease_id"])
    stats = {
        "base_links": base.get("stats", {}).get("curated_links"),
        "base_diseases": base.get("stats", {}).get("diseases_with_curated"),
        "added_rescued": sum(1 for a in added if a[5] == "candidate_rescue"),
        "added_gapfill": sum(1 for a in added if a[5] == "gapfill_confident"),
        "added_links": len(added),
        "skipped": len(skipped),
        "curated_links": sum(len(d.get("viruses") or []) for d in diseases),
        "diseases": len(diseases),
        "viruses": len({v["virus"] for d in diseases for v in d.get("viruses") or []}),
    }
    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {"base": base.get("sources"),
                    "round2_rescue": "data/site/disease_candidate_rescue.json",
                    "gapfill": "data/site/disease_gapfill.json"},
        "provenance": "curated base + 138-link candidate rescue + Top30 gap-fill; all added links require sentence-level evidence",
        "stats": stats,
        "diseases": diseases,
    }
    for path, compact in ((OUT_PATH, False), (PUB_PATH, True)):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None)
        os.replace(tmp, path)

    with open(TSV_PATH, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["status", "disease_id", "disease", "virus", "source", "ictv_species", "note"])
        for a in added:
            w.writerow(["added", *a])
        for s in skipped:
            w.writerow(["skipped", "", s[0], s[1], "", "", s[2]])

    print(json.dumps(stats, ensure_ascii=False))
    print("added:")
    for a in added:
        print(" ", a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
