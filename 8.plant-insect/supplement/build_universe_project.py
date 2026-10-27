# -*- coding: utf-8 -*-
"""Build the supplement universe from the project's OWN plant virus canon.

Universe = species already curated in this project (docs/data/species_crosswalk.tsv,
built by deploy/audit_species_crosswalk.py from Plant_Virus_Ref.Info.tsv), NOT from
an external ICTV/NCBI catalogue.

For every project species we record how well the current /vector/ data covers it:
  real_rel   : >=1 structured relationship (virus-vector-host-mode) in
               virus_vector_merged.json with sources containing 'VH'
  wur_only   : only WUR coarse coverage (vector_label / free-text notes, no taxid)
  nothing    : matched to nothing at all
  unstudied  : WUR explicitly says no vector/transmission studies -> not a target
"""
from __future__ import annotations

import collections
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "data"
OUT = Path(__file__).resolve().parent

# taxa that are not vector-borne by insects/mites/nematodes/fungi: no point mining
NONVECTOR_FAMILIES = {"Tolecusatellitidae", "Alphasatellitidae", "Fiersviridae",
                      "Pospiviroidae", "Avsunviroidae", "Genomoviridae",
                      "Pseudoviridae", "Metaviridae", "Endornaviridae",
                      "Partitiviridae", "Amalgaviridae", "Mitoviridae",
                      "Chrysoviridae", "Botourmiaviridae", "Phycodnaviridae",
                      "Picornaviridae", "Marnaviridae", "Microviridae",
                      "Inoviridae", "Cystoviridae", "Leviviridae"}
UNSTUDIED_RE = re.compile(
    r"no (vector|transmission)[a-z ]*(stud|data|report|made|found|known)|"
    r"not (known|reported|studied)|unknown", re.I)


def load(fn: str) -> list[dict]:
    with (DATA / fn).open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_vmr_taxonomy() -> dict[str, tuple[str, str]]:
    """ICTV VMR MSL41 -> {species: (family, genus)}.

    Used ONLY to annotate family/genus of species the project already curates;
    it is never the source of which species belong in the universe.
    """
    p = DATA / "VMR_MSL41.txt"
    if not p.exists():
        return {}
    raw = p.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for r in csv.DictReader(text.splitlines(), delimiter="\t"):
        sp = (r.get("Species") or "").strip()
        fam = (r.get("Family") or "").strip()
        gen = (r.get("Genus") or "").strip()
        if sp and (fam or gen) and sp not in out:
            out[sp] = (fam, gen)
    return out


def main() -> None:
    cross = load("species_crosswalk.tsv")
    info = load("Plant_Virus_Ref.Info.tsv")
    full = load("Plant_Virus_Info.full.tsv")
    merged = json.loads((ROOT / "8.plant-insect" / "virus_vector_merged.json")
                        .read_text(encoding="utf-8"))
    aliases = {r["ictv_name"]: r for r in load("species_aliases.tsv")}
    vmr = read_vmr_taxonomy()
    # ICTV binomial -> the common name the literature actually uses
    common: dict[str, set[str]] = {}
    named: dict[str, set[str]] = {}
    for r in load("name_mapping.tsv"):
        ictv = (r.get("ICTV_Name") or "").strip()
        if not ictv:
            continue
        cn = (r.get("Common_Name") or "").strip()
        ab = (r.get("Abbreviation") or "").strip()
        if cn and cn.lower() != ictv.lower():
            common.setdefault(ictv, set()).add(cn)
        if ab:
            named.setdefault(ictv, set()).add(ab)

    # species -> family/genus/taxid/virus-names, from the project's own reference layer
    meta: dict[str, dict] = {}

    def slot(key: str) -> dict:
        return meta.setdefault(key, {"family": "", "genus": "", "taxid": "",
                                     "names": set(), "abbrevs": set()})

    for r in info:
        keys = [(r.get("Species_Canonical") or "").strip(),
                (r.get("Species_ICTV") or "").strip()]
        names = {(r.get(k) or "").strip() for k in
                 ("Species_NCBI", "Species_ICTV", "Virus name(s)")} - {""}
        for sp in filter(None, keys):
            m = slot(sp)
            m["family"] = m["family"] or (r.get("VMR_Family") or "").strip()
            m["genus"] = m["genus"] or (r.get("VMR_Genus") or "").strip()
            m["taxid"] = m["taxid"] or (r.get("Taxid") or "").strip()
            m["names"] |= names
    # Plant_Virus_Ref.Info.tsv leaves VMR_Family blank for ~4k rows; fill from the
    # project's full annotation table, then from the VMR family/genus lookup.
    for r in full:
        fam = (r.get("Family") or "").strip()
        if not fam:
            continue
        for sp in ((r.get("Species_ICTV") or "").strip(),
                   (r.get("Species_NCBI") or "").strip()):
            # fill only; never widen the universe beyond the project's own canon
            if sp and sp in meta and not meta[sp]["family"]:
                meta[sp]["family"] = fam
    for sp, (fam, gen) in vmr.items():
        if sp in meta:
            m = meta[sp]
            m["family"] = m["family"] or fam
            m["genus"] = m["genus"] or gen
    for r in cross:
        m = slot(r["ictv_name"])
        for n in (r.get("ncbi_names") or "").split(";"):
            if n.strip():
                m["names"].add(n.strip())
        if not m["taxid"] and r.get("taxids"):
            m["taxid"] = r["taxids"].split(";")[0]
        a = aliases.get(r["ictv_name"]) or {}
        for n in (a.get("ncbi_names") or "").split(";"):
            if n.strip():
                m["names"].add(n.strip())
        for n in (a.get("abbreviations") or "").split(";"):
            if n.strip():
                m["abbrevs"].add(n.strip())
        # crosswalk keys are the project's canonical species names
        if not m["family"]:
            fam, gen = vmr.get(r["ictv_name"], ("", ""))
            m["family"], m["genus"] = fam, gen or m["genus"]

    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()

    # index merged.json viruses by every name we can reach
    by_name: dict[str, dict] = {}
    for v in merged["viruses"]:
        keys = [v.get("canonical_name"), v.get("ictv_name")]
        keys += list(v.get("matched_names") or [])
        keys += list(((v.get("wur") or {}).get("merged_wur_names")) or [])
        for k in keys:
            if k and norm(k):
                by_name.setdefault(norm(k), v)

    rows, stat = [], collections.Counter()
    for sp in sorted(meta):
        m = meta[sp]
        cands = {sp} | m["names"]
        hit = None
        for c in cands:
            v = by_name.get(norm(c))
            if v is not None:
                hit = v
                break
        level, n_rel, vlabel, notes, nref = "nothing", 0, "", "", 0
        if hit is not None:
            srcs = hit.get("sources") or []
            rels = hit.get("relationships") or []
            n_rel = sum(1 for r in rels if r.get("vector"))
            w = hit.get("wur") or {}
            vlabel = w.get("vector_label") or ""
            notes = w.get("transmission_notes") or ""
            nref = len(w.get("refs") or [])
            level = "real_rel" if ("VH" in srcs and n_rel) else "wur_only"
            if level == "wur_only" and UNSTUDIED_RE.search(vlabel + " " + notes) \
                    and not re.search(r"aphid|whitefl|thrip|leafhopper|planthopper|"
                                      r"psyllid|mealybug|beetle|mite|nematode|"
                                      r"olpidium|polymyxa|spongospora", vlabel + " " + notes,
                                      re.I):
                level = "unstudied"
        fam = m["family"] or (hit or {}).get("family", "")
        gen = m["genus"] or (hit or {}).get("genus", "")
        rows.append({
            "species": sp, "family": fam, "genus": gen, "taxid": m["taxid"],
            "search_name": sp if sp else sorted(m["names"])[0],
            "common_names": " | ".join(sorted(
                n for n in (common.get(sp, set()) | (m["names"] - {sp}))
                if n and n.lower() != sp.lower())[:6]),
            "abbrevs": ";".join(sorted((named.get(sp, set()) | m["abbrevs"]))[:8]),
            "coverage": level, "n_relationships": n_rel,
            "wur_vector_label": vlabel, "wur_notes": notes[:200],
            "wur_refs": nref,
            "nonvector_family": int(fam in NONVECTOR_FAMILIES),
        })
        stat[level] += 1

    out = OUT / "universe_project.tsv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    print("universe_project.tsv:", len(rows), "species ->", out)
    for k, v in stat.most_common():
        print(f"  {k:10s} {v}")
    print("nonvector_family:", sum(r["nonvector_family"] for r in rows))
    print("\nby family (gap = wur_only+unstudied+nothing, vector-transmitted only):")
    gapfam = collections.Counter(r["family"] for r in rows
                                 if r["coverage"] != "real_rel" and not r["nonvector_family"])
    for k, v in gapfam.most_common(20):
        print(f"  {v:5d}  {k}")


if __name__ == "__main__":
    main()
