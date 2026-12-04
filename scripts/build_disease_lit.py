#!/usr/bin/env python3
"""Build per-disease literature counts + claim lookup for /diseases/.

Sources (published LIT-AUDIT layers):
  docs/data/impact_literature.json       economic-impact claims (virus x crop x value)
  docs/data/resistance_literature.json   resistance / susceptibility claims (virus x host)
  docs/data/vector_literature.json       vector / transmission statements (virus x vector)

Outputs:
  docs/data/disease_lit_counts.json   { disease_id: {i,r,v, k:[virus keys]} }   (small, loaded with the table)
  docs/data/disease_lit_claims.json   { virus_key: {i:[...], r:[...], v:[...]} } (loaded on first popup)

Matching is done here once: both disease viruses and claim viruses are resolved
through docs/data/virus_aliases.json to the canonical name and reduced to an
alphanumeric key. The counts file carries the matched keys so the browser never
has to re-canonicalize.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "docs", "data")


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def key(s):
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def main():
    aliases = json.load(open(os.path.join(DATA, "virus_aliases.json"), encoding="utf-8"))
    canon = aliases["canon"]
    canon_idx = {norm(x): i for i, x in enumerate(canon)}
    alias = {norm(k): v for k, v in aliases["alias"].items()}

    def resolve(name):
        n = norm(name)
        if n in canon_idx:
            return canon[canon_idx[n]]
        i = alias.get(n)
        if isinstance(i, int) and 0 <= i < len(canon):
            return canon[i]
        if isinstance(i, list) and i:
            return canon[i[0]]
        return str(name or "")

    diseases = json.load(open(os.path.join(DATA, "disease_index_curated_v5.json"), encoding="utf-8"))["diseases"]

    KINDS = [
        ("i", "impact_literature.json", "claims", ["virus", "crop", "value_raw", "value_type",
                                                   "evidence_status", "sentence", "doi", "pmid"]),
        ("r", "resistance_literature.json", "claims", ["virus", "host_latin", "host_common", "claim_type",
                                                       "source_note", "evidence_status", "sentence", "doi", "pmid"]),
        ("v", "vector_literature.json", "edges", ["virus", "vector_term", "vector_genus", "vector_type",
                                                  "evidence_class", "evidence_status", "sentence", "doi", "pmid"]),
    ]

    claims_by_virus = {}
    kind_stats = {}
    for code, fname, field, keep in KINDS:
        doc = json.load(open(os.path.join(DATA, fname), encoding="utf-8"))
        rows = doc.get(field) or []
        kept = 0
        for row in rows:
            vk = key(resolve(row.get("virus")))
            if not vk:
                continue
            slim = {k: row.get(k) for k in keep if row.get(k) not in (None, "")}
            claims_by_virus.setdefault(vk, {}).setdefault(code, []).append(slim)
            kept += 1
        kind_stats[code] = kept

    out_diseases = {}
    for d in diseases:
        names = list(d.get("viruses_curated") or [])
        if not names:
            names = [x.get("virus") for x in (d.get("viruses_supported") or d.get("viruses") or [])]
        keys = []
        for n in names:
            if not n:
                continue
            k = key(resolve(n))
            if k and k not in keys:
                keys.append(k)
        cnt = {"i": 0, "r": 0, "v": 0}
        for k in keys:
            for code in cnt:
                cnt[code] += len(claims_by_virus.get(k, {}).get(code, []))
        if any(cnt.values()):
            cnt["k"] = keys
            out_diseases[d["disease_id"]] = cnt

    # PVDCDB names imported as a separate layer: count their literature too,
    # keyed by the same public_id used in the table.
    pvd_path = os.path.join(DATA, "pvdcdb_diseases.json")
    if os.path.exists(pvd_path):
        for d in json.load(open(pvd_path, encoding="utf-8")):
            keys = []
            for n in (d.get("v") or []):
                k = key(resolve(n))
                if k and k not in keys:
                    keys.append(k)
            cnt = {"i": 0, "r": 0, "v": 0}
            for k in keys:
                for code in cnt:
                    cnt[code] += len(claims_by_virus.get(k, {}).get(code, []))
            if any(cnt.values()):
                cnt["k"] = keys
                out_diseases[d["id"]] = cnt

    counts = {
        "generated": __import__("datetime").datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": dict(kind_stats, diseases_with_claims=len(out_diseases)),
        "diseases": out_diseases,
    }
    p1 = os.path.join(DATA, "disease_lit_counts.json")
    json.dump(counts, open(p1, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    p2 = os.path.join(DATA, "disease_lit_claims.json")
    json.dump({"generated": counts["generated"], "claims": claims_by_virus},
              open(p2, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("impact %d | resistance %d | vector %d claims kept" % (kind_stats["i"], kind_stats["r"], kind_stats["v"]))
    print("diseases with >=1 claim: %d / %d" % (len(out_diseases), len(diseases)))
    print("wrote %s (%.0f KB) and %s (%.0f KB)" % (
        p1, os.path.getsize(p1) / 1024, p2, os.path.getsize(p2) / 1024))


if __name__ == "__main__":
    main()
