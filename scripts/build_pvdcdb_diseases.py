#!/usr/bin/env python3
"""Import PVDCDB disease names that our curated layer does not have.

Why: /diseases/ covers 379 manually curated disease entities; PVDCDB publishes
~4,800 virus-related disease names. This script keeps the curated layer intact
and produces a separate, clearly-labelled list for the remaining names.

Inputs (snapshots, see scripts/data/):
  pvd_diseases.json            disease list (public_id, display_name, host_count...)
  pvd_virus_disease.json       virus -> [disease names] (from virus-disease relations)
  pvd_disease_symptom.json     disease -> symptom relations (symptom_source_id slugs)

Output: data/site/pvdcdb_diseases.json
  [{ "id", "name", "v": [virus names], "s": [symptom labels], "nh": host_count }]
  Only diseases whose normalized name does NOT match our 379 curated names.
  Virus/symptom lists are capped so the file stays small (~0.4 MB raw).
"""
import json
import os
import re
import collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")
RAW = os.path.join(ROOT, "scripts", "data")


def norm(s):
    s = re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()
    return re.sub(r"\s+(disease|virus disease)$", "", s).strip()


def main():
    diseases = json.load(open(os.path.join(RAW, "pvd_diseases.json"), encoding="utf-8"))
    v2d = json.load(open(os.path.join(RAW, "pvd_virus_disease.json"), encoding="utf-8"))
    rel = json.load(open(os.path.join(RAW, "pvd_disease_symptom.json"), encoding="utf-8"))
    ours = json.load(open(os.path.join(DATA, "disease_index_curated_v5.json"), encoding="utf-8"))["diseases"]
    our_keys = {norm(d["name"]) for d in ours}

    d2v = collections.defaultdict(list)
    for virus, names in v2d.items():
        for dn in names:
            k = norm(dn)
            if virus not in d2v[k]:
                d2v[k].append(virus)
    d2s = collections.defaultdict(list)
    for r in rel:
        pid = r.get("disease_public_id")
        slug = (r.get("symptom_source_id") or "").replace("symptom_", "").replace("_", " ").strip()
        if pid and slug and slug not in d2s[pid]:
            d2s[pid].append(slug)

    # Names that are only a symptom ("Mosaic disease", "Leaf curl disease") or a
    # fragment of one of our curated names ("Yellow vein mosaic" under an
    # "Okra yellow vein mosaic" entity) add no entity information. Drop them and
    # merge same-name duplicates inside PVDCDB.
    SYM = set(("mosaic mottle mottling yellowing yellow vein leaf curl streak spot spotting "
               "necrosis necrotic chlorosis chlorotic dwarf stunting stunt ringspot bunchy top "
               "wilt blight rot distortion wrinkling puckering clearing banding fleck flecking "
               "stripe decline dieback malformation enation gall tumor pitting cracking blister "
               "bark woodiness symptom symptoms infection infected virus disease").split())
    our_norm = [norm(d["name"]) for d in ours]
    kept = {}
    n_generic = n_fragment = n_dup = 0
    for d in diseases:
        k = norm(d.get("display_name"))
        if k in our_keys:
            continue
        toks = k.split()
        if len(toks) <= 2 and all(t in SYM for t in toks):
            n_generic += 1
            continue
        if any(len(k) < len(c) and k in c for c in our_norm):
            n_fragment += 1
            continue
        vs = d2v.get(k) or []
        ss = d2s.get(d.get("public_id")) or []
        if not vs and not ss:
            continue
        if k in kept:  # same normalized name twice inside PVDCDB -> merge
            n_dup += 1
            cur = kept[k]
            for x in vs:
                if x not in cur["v"] and len(cur["v"]) < 4:
                    cur["v"].append(x)
            for x in ss:
                if x not in cur["s"] and len(cur["s"]) < 4:
                    cur["s"].append(x)
            cur["nh"] = max(cur["nh"], int(d.get("host_count") or 0))
            cur["nv"] = max(cur.get("nv", 0), int(d.get("virus_count") or 0))
            continue
        kept[k] = {
            "id": d["public_id"],
            "name": d["display_name"],
            "v": vs[:4],
            "s": ss[:4],
            "nh": int(d.get("host_count") or 0),
            # 2026-12-02: PVDCDB 声明的关联病毒总数（v 仅保留前 4 个做展示）。
            # 前端用它区分「病毒特异病名」与「寄主-症状通名」。
            "nv": int(d.get("virus_count") or 0),
        }
    out = list(kept.values())

    # --- 2026-11-25: merge regional variants -------------------------------
    # "Ugandan cassava brown streak" and "cassava brown streak" denote the same
    # disease name with a geography qualifier. Group by the name with geography
    # tokens removed, keep one canonical row and carry the other names in `alt`.
    GEO = set(("ugandan kenyan nigerian indian chinese japanese korean thai vietnamese "
               "taiwanese indonesian malaysian filipino pakistani bangladeshi australian "
               "american brazilian argentinian mexican peruvian colombian ecuadorian "
               "bolivian chilean venezuelan european mediterranean african egyptian moroccan "
               "tunisian algerian israeli turkish iranian iraqi saudi yemeni omani emirati "
               "russian ukrainian polish german french spanish italian greek dutch belgian "
               "british english scottish irish portuguese hungarian romanian bulgarian "
               "serbian croatian slovak czech austrian swiss swedish norwegian danish "
               "finnish canadian florida california texas hawaii asian southern northern "
               "eastern western central south north east west tropical subtropical").split())

    def base_tokens(name):
        t = norm(name).split()
        b = [x for x in t if x not in GEO]
        return tuple(b or t)

    groups = {}
    for row in out:
        groups.setdefault(base_tokens(row["name"]), []).append(row)

    merged_rows = []
    n_variant = 0
    for b, rows in groups.items():
        if len(rows) == 1:
            merged_rows.append(rows[0])
            continue
        # canonical: a name without geography tokens, else the shortest name
        rows.sort(key=lambda r: (len(set(norm(r["name"]).split()) & GEO), len(r["name"])))
        keep = dict(rows[0])
        alt = []
        for other in rows[1:]:
            n_variant += 1
            if other["name"] not in alt and other["name"] != keep["name"]:
                alt.append(other["name"])
            for v in other["v"]:
                if v not in keep["v"] and len(keep["v"]) < 6:
                    keep["v"].append(v)
            for sym in other["s"]:
                if sym not in keep["s"] and len(keep["s"]) < 6:
                    keep["s"].append(sym)
            keep["nh"] = max(keep["nh"], other["nh"])
            keep["nv"] = max(keep.get("nv", 0), other.get("nv", 0))
        if alt:
            keep["alt"] = alt[:4]
        merged_rows.append(keep)
    out = merged_rows

    # --- merge regional variants into curated rows -------------------------
    # A PVDCDB name whose geography-stripped base equals one of our curated
    # disease names is the same entity; drop the PVDCDB row and record the
    # variant name so the curated row can show "+N variants".
    cur_base = {}
    for d in ours:
        cur_base.setdefault(base_tokens(d["name"]), d["name"])
    variants = {}
    still = []
    n_into_cur = 0
    for row in out:
        cb = cur_base.get(base_tokens(row["name"]))
        if cb and cb != row["name"]:
            variants.setdefault(cb, [])
            if row["name"] not in variants[cb]:
                variants[cb].append(row["name"])
            n_into_cur += 1
        else:
            still.append(row)
    out = still
    vp = os.path.join(DATA, "pvdcdb_variants.json")
    json.dump(variants, open(vp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    p = os.path.join(DATA, "pvdcdb_diseases.json")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("PVDCDB diseases: %d | matched ours: %d | added: %d" % (len(diseases), len(our_keys), len(out)))
    print("dropped: generic %d | fragment-of-curated %d | internal duplicates %d" % (n_generic, n_fragment, n_dup))
    print("regional variants merged into canonical rows: %d -> %d rows" % (n_variant, len(out)))
    print("variants merged into curated rows: %d (over %d curated diseases)" % (n_into_cur, len(variants)))
    print("wrote %s (%.0f KB)" % (p, os.path.getsize(p) / 1024))


if __name__ == "__main__":
    main()
