#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the two data layers that the split virus pages need:

  data/site/virus_rna/<slug>.json
      Full-length RNAfold dot-bracket / sequence / pre-rendered SVG,
      terminal-window MFE and BPfold contact-map statistics, grouped by
      virus entity.

  data/site/virus_control/<slug>.json
      Antiviral compounds, immunostimulant inducers, host-resistance claims,
      RNAi pathway genes, every reference primer pair and every LAMP set.

The main virus bundle (virus_pages/<slug>.json) and the omics bundles already
exist; this script only adds the two layers that were previously only visible
in their own modules.

Usage:
  python src/knowledge/virus_profiles/build_modules.py
  python src/knowledge/virus_profiles/build_modules.py --only "Cucumovirus CMV,CTV"
  python src/knowledge/virus_profiles/build_modules.py --no-rna
  python src/knowledge/virus_profiles/build_modules.py --no-control
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
OUT = DATA
INDEX = DATA / "virus_pages" / "index.json"
ALIASES = DATA / "virus_pages" / "aliases.json"
DIRECTORY = DATA / "virus_directory.json"

RNA_2D = DATA / "rna_2d_structures.json"
RNA_FULL = DATA / "rna_structure_full.json"
RNA_SVG = DATA / "rna_2d_svg_index.json"
RNA_SVG_DIR = DATA / "rna_svg"
RNA_PLOT = DATA / "rna_2d_rnaplot_index.json"
RNA_PLOT_DIR = DATA / "rna_svg_rnaplot"

COMPOUND_INDEX = DATA / "compound_index.json"
COMPOUND_PVD = DATA / "pvdcdb_compounds.json"
ANTIVIRALS = DATA / "antivirals.json"
INDUCERS = DATA / "inducer_index.json"
RESISTANCE = DATA / "resistance_literature.json"
SIRNA = DATA / "sirna_virus_index.json"
PRIMERS = DATA / "primers" / "primer_reference.tsv"
LAMP = ROOT / "src/tools/virus_primer" / "designed_lamp" / "lamp_sets_display.tsv"


def log(msg):
    print(msg, flush=True)


def norm(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).casefold()
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def base_norm(s):
    s = norm(s)
    for _ in range(3):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant)\s+.*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Resolver:
    def __init__(self):
        self.slugs = {}
        self.by_slug = {}
        self.alias_slugs = defaultdict(set)
        for ent in load_json(INDEX)["entities"]:
            slug = ent["s"]
            self.by_slug[slug] = ent
            for key in (ent.get("n"), ent.get("i")):
                if key:
                    self.slugs[norm(key)] = slug
        for alias, slug in (load_json(ALIASES).get("aliases") or {}).items():
            self.slugs.setdefault(norm(alias), slug)
            self.alias_slugs[norm(alias)].add(slug)
            b = base_norm(alias)
            if b:
                self.alias_slugs[b].add(slug)

    def resolve(self, name):
        if not name:
            return None
        for key in (norm(name), base_norm(name)):
            if key in self.slugs:
                return self.slugs[key]
        return None

    def resolve_query(self, name):
        """CLI selector: exact display/ICTV → slug → alias, ambiguity fatal."""
        if not name:
            return None
        q_norm = norm(name)
        q_base = base_norm(name)
        q_slug = re.sub(r"[^a-z0-9]+", "-", q_norm).strip("-")
        cands = {
            slug
            for slug, ent in self.by_slug.items()
            if q_norm in (norm(ent.get("n")), norm(ent.get("i")))
        }
        if not cands:
            cands = {slug for slug in self.by_slug if slug == q_slug}
        if not cands:
            cands = set(self.alias_slugs.get(q_norm) or ())
            cands |= set(self.alias_slugs.get(q_base) or ())
        if len(cands) > 1:
            raise SystemExit(
                "ambiguous --only selector %r matches: %s"
                % (name, ", ".join(sorted(cands)))
            )
        return next(iter(cands)) if cands else None


def viroid_slugs(resolver) -> set:
    """Slugs that are viroids (single circular RNA, no segments)."""
    if not DIRECTORY.exists():
        return set()
    out = set()
    for rec in load_json(DIRECTORY).get("species") or []:
        family = str(rec.get("family") or "")
        genus = str(rec.get("genus") or "")
        name = str(rec.get("name") or "")
        hay = (name + " " + family + " " + genus).lower()
        if "viroid" not in hay and not family.lower().endswith("viroidae"):
            continue
        slug = resolver.resolve(name)
        if slug:
            out.add(slug)
    log("  viroid entities: %d (segment label cleared)" % len(out))
    return out



def acc_base(acc):
    return (acc or "").split(".")[0].strip()


def dna_genome_slugs(resolver) -> set:
    """Slugs whose genome type contains DNA (secondary structure not applicable)."""
    if not DIRECTORY.exists():
        log("  virus_directory.json not present; DNA applicability check skipped")
        return set()
    out = set()
    for rec in load_json(DIRECTORY).get("species") or []:
        genome = str(rec.get("genome") or "")
        if "dna" not in genome.lower():
            continue
        slug = resolver.resolve(rec.get("name"))
        if slug:
            out.add(slug)
    log("  DNA-genome entities: %d (RNA secondary structure not applicable)" % len(out))
    return out


# ── RNA secondary structure ────────────────────────────────────────────────


def build_rna(resolver, dna_slugs=None, viroid_slugs=None):
    """Group full-length 2D predictions and terminal-window stats by slug.

    DNA-genome viruses get an explicit ``not_applicable`` bundle instead of
    dot-bracket / terminal-window records: RNAfold on a DNA genome is
    scientifically meaningless.  Viroids are a single covalently closed
    circular RNA molecule, so a GenBank segment label (e.g. PLMVd "RNA6") is
    meaningless and is cleared.
    """
    dna_slugs = dna_slugs or set()
    viroids = viroid_slugs or set()
    have_rna = RNA_FULL.exists() or RNA_2D.exists()
    if not have_rna:
        log("  RNA structure files not present; only applicability bundles emitted")

    full_rows = load_json(RNA_FULL).get("rows", []) if RNA_FULL.exists() else []
    dbn_rows = load_json(RNA_2D).get("rows", []) if RNA_2D.exists() else []
    svg_index = load_json(RNA_SVG).get("index", {}) if RNA_SVG.exists() else {}
    plot_index = load_json(RNA_PLOT).get("index", {}) if RNA_PLOT.exists() else {}

    dbn = {}
    for row in dbn_rows:
        dbn[acc_base(row.get("acc"))] = row

    def svg_for(acc):
        keys = [acc, acc_base(acc)]
        for key in keys:
            if key in svg_index:
                item = svg_index[key]
                return {
                    "svg": "/data/rna_svg/" + item.get("svg", ""),
                    "svg_kind": "VARNA",
                    "svg_source": item.get("source", ""),
                    "svg_pairs": item.get("pairs"),
                }
        for key in keys:
            if key in plot_index:
                return {
                    "svg": "/data/rna_svg_rnaplot/" + plot_index[key],
                    "svg_kind": "RNAplot",
                    "svg_source": "ViennaRNA RNAplot",
                }
        return {}

    groups = defaultdict(list)
    matched = 0
    skipped_dna = 0
    for row in full_rows:
        species = row.get("species") or ""
        slug = resolver.resolve(species)
        if not slug:
            continue
        if slug in dna_slugs:
            skipped_dna += 1
            continue
        matched += 1
        acc = row.get("accession") or ""
        rec = {
            "accession": acc,
            "species": species,
            "segment": row.get("segment") or "",
            "length": row.get("len"),
            "mode": row.get("mode") or "",
            "mfe": row.get("mfe"),
            "mfe_5": row.get("mfe_5prime"),
            "mfe_3": row.get("mfe_3prime"),
            "bp_windows": row.get("bp_windows"),
            "bp_mean_pairs": row.get("bp_mean_pairs"),
            "bp_5": row.get("bp_5prime"),
            "bp_3": row.get("bp_3prime"),
            "srfm_cluster": row.get("srfm_cluster"),
        }
        d = dbn.get(acc_base(acc))
        if d and d.get("dbn"):
            rec.update({
                "dbn": d.get("dbn"),
                "sequence": d.get("sequence") or "",
                "length": d.get("len") or rec.get("length"),
                "mfe": d.get("mfe") if d.get("mfe") is not None else rec.get("mfe"),
                "full_length_2d": True,
            })
        rec.update(svg_for(acc))
        if slug in viroids:
            rec["segment"] = ""
            if not rec.get("mode"):
                rec["mode"] = "full_length"
        groups[slug].append(rec)

    # Some full-length 2D records may not be in the 8,787-row summary.
    seen = set()
    for slug, rows in groups.items():
        for r in rows:
            seen.add((slug, acc_base(r.get("accession"))))
    for acc, d in dbn.items():
        species = d.get("species") or ""
        slug = resolver.resolve(species)
        if not slug or slug in dna_slugs or (slug, acc_base(acc)) in seen:
            continue
        rec = {
            "accession": d.get("acc") or acc,
            "species": species,
            "segment": "",
            "length": d.get("len"),
            "mode": "full_length_2d",
            "mfe": d.get("mfe"),
            "dbn": d.get("dbn"),
            "sequence": d.get("sequence") or "",
            "full_length_2d": True,
        }
        rec.update(svg_for(acc))
        if slug in viroids:
            rec["segment"] = ""
            rec["mode"] = "full_length"
        groups[slug].append(rec)

    out = {}
    for slug, rows in groups.items():
        rows.sort(key=lambda r: (r.get("segment") or "", r.get("accession") or ""))
        segments = [s for s in dict.fromkeys(r.get("segment") for r in rows if r.get("segment"))]
        full = [r for r in rows if r.get("dbn")]
        with_svg = [r for r in rows if r.get("svg")]
        out[slug] = {
            "schema": "pvdb-virus-rna/1",
            "slug": slug,
            "name": resolver.by_slug.get(slug, {}).get("n") or "",
            "ictv": resolver.by_slug.get(slug, {}).get("i") or "",
            "records": rows,
            "summary": {
                "records": len(rows),
                "accessions": len({acc_base(r.get("accession")) for r in rows if r.get("accession")}),
                "source_species": len({r.get("species") for r in rows if r.get("species")}),
                "segments": segments,
                "full_length_2d": len(full),
                "with_svg": len(with_svg),
                "bp_windows": sum(int(r.get("bp_windows") or 0) for r in rows),
                "clusters": dict(Counter(r.get("srfm_cluster") for r in rows if r.get("srfm_cluster") is not None)),
            },
        }
    # DNA-genome viruses: RNA secondary structure is not applicable.  Emit an
    # explicit bundle for every such entity so the frontend can distinguish
    # "no prediction" from "prediction refused as meaningless".
    not_applicable = 0
    for slug in sorted(dna_slugs):
        meta_ent = resolver.by_slug.get(slug)
        if not meta_ent:
            continue
        out[slug] = {
            "schema": "pvdb-virus-rna/1",
            "slug": slug,
            "name": meta_ent.get("n") or "",
            "ictv": meta_ent.get("i") or "",
            "not_applicable": True,
            "reason": "DNA genome — RNA secondary structure not applicable",
            "records": [],
            "summary": {
                "records": 0,
                "accessions": 0,
                "source_species": 0,
                "segments": [],
                "full_length_2d": 0,
                "with_svg": 0,
                "bp_windows": 0,
                "clusters": {},
            },
        }
        not_applicable += 1
    log(
        "  RNA rows matched: %d, viruses: %d (DNA not_applicable: %d, skipped DNA rows: %d)"
        % (sum(len(v) for v in groups.values()), len(out), not_applicable, skipped_dna)
    )
    return out


# ── Control / resistance / compounds / primers ─────────────────────────────


def load_compounds(resolver):
    """Return {slug: [compound rows]} with per-virus evidence only."""
    chem = {}
    for c in load_json(COMPOUND_INDEX).get("compounds", []) if COMPOUND_INDEX.exists() else []:
        key = norm(c.get("name"))
        if key:
            chem[key] = dict(c)
    for c in load_json(COMPOUND_PVD).get("compounds", []) if COMPOUND_PVD.exists() else []:
        key = norm(c.get("name"))
        if not key:
            continue
        row = chem.setdefault(key, {"name": c.get("name")})
        row.setdefault("pvdcdb_id", c.get("public_id"))
        row.setdefault("pvdcdb_targets", c.get("target_organisms") or [])
        if c.get("smiles") and not row.get("smiles"):
            row["smiles"] = c.get("smiles")
        if c.get("formula") and not row.get("formula"):
            row["formula"] = c.get("formula")
        if c.get("mw") and not row.get("mw"):
            row["mw"] = c.get("mw")
        if c.get("pubchem_cid") and not row.get("pubchem_cid"):
            row["pubchem_cid"] = c.get("pubchem_cid")
        if c.get("chembl_id") and not row.get("chembl_id"):
            row["chembl_id"] = c.get("chembl_id")

    evidence = defaultdict(list)
    for c in load_json(ANTIVIRALS).get("compounds", []) if ANTIVIRALS.exists() else []:
        key = norm(c.get("name"))
        for v in c.get("viruses") or []:
            evidence[key].append(v)
    for c in load_json(COMPOUND_INDEX).get("compounds", []) if COMPOUND_INDEX.exists() else []:
        key = norm(c.get("name"))
        for v in c.get("viruses") or []:
            evidence[key].append(v)

    def add(rows, item):
        seen = {(x.get("doi"), x.get("pmid"), x.get("evidence"), x.get("virus")) for x in rows}
        k = (item.get("doi"), item.get("pmid"), item.get("evidence"), item.get("virus"))
        if k not in seen:
            rows.append(item)

    per_slug = defaultdict(list)
    for key, c in chem.items():
        rows = []
        for v in evidence.get(key, []):
            if not resolver.resolve(v.get("virus")):
                continue
            item = {
                "virus": v.get("virus") or "",
                "evidence": v.get("evidence") or "",
                "doi": v.get("doi") or "",
                "pmid": v.get("pmid") or "",
                "years": v.get("years") or [],
                "n": v.get("n") or 0,
            }
            add(rows, item)
        for target in c.get("pvdcdb_targets") or []:
            slug = resolver.resolve(target)
            if not slug:
                continue
            add(rows, {
                "virus": target,
                "evidence": "PVDCDB target organism",
                "doi": "",
                "pmid": "",
                "years": [],
                "n": 1,
                "source": "PVDCDB",
            })
        if not rows:
            continue
        out = {
            "name": c.get("name") or "",
            "pref_name": c.get("pref_name") or "",
            "formula": c.get("formula") or "",
            "mw": c.get("mw"),
            "smiles": c.get("smiles") or "",
            "inchikey": c.get("inchikey") or "",
            "pubchem_cid": c.get("pubchem_cid"),
            "chembl_id": c.get("chembl_id"),
            "compound_id": c.get("compound_id") or "",
            "pvdcdb_id": c.get("pvdcdb_id") or "",
            "n_papers": c.get("n_papers") or 0,
            "evidence": rows,
        }
        # attach to every slug represented in evidence
        by_slug = {}
        for item in rows:
            slug = resolver.resolve(item.get("virus"))
            if slug:
                by_slug.setdefault(slug, []).append(item)
        for slug, items in by_slug.items():
            row = dict(out)
            row["evidence"] = items
            per_slug[slug].append(row)
    for slug in per_slug:
        per_slug[slug].sort(key=lambda x: (-len(x.get("evidence") or []), x.get("name") or ""))
    log("  compound viruses: %d" % len(per_slug))
    return per_slug


def load_inducers(resolver):
    per_slug = defaultdict(list)
    for row in load_json(INDUCERS).get("inducers", []) if INDUCERS.exists() else []:
        name = row.get("virus_species") or row.get("canonical_virus") or ""
        slug = resolver.resolve(name)
        if not slug:
            continue
        per_slug[slug].append({
            "inducer_id": row.get("inducer_id"),
            "name_zh": row.get("name_zh"),
            "name_latin": row.get("name_latin"),
            "name_canonical": row.get("name_canonical"),
            "type": row.get("type"),
            "type_zh": row.get("type_zh"),
            "crops": row.get("crops") or [],
            "applications": row.get("applications") or [],
            "application_text": row.get("application_text") or [],
            "doses": row.get("doses") or [],
            "efficacy_pct": row.get("efficacy_pct") or [],
            "efficacy_detail": row.get("efficacy_detail") or [],
            "mechanism_tags": row.get("mechanism_tags") or [],
            "mechanism_text": row.get("mechanism_text") or [],
            "effect_text": row.get("effect_text") or [],
            "compound_id": row.get("compound_id"),
            "needs_review": row.get("needs_review"),
            "review_reasons": row.get("review_reasons") or [],
        })
    log("  inducer viruses: %d" % len(per_slug))
    return per_slug


def load_resistance(resolver):
    per_slug = defaultdict(list)
    for row in load_json(RESISTANCE).get("claims", []) if RESISTANCE.exists() else []:
        slug = resolver.resolve(row.get("virus"))
        if not slug:
            continue
        per_slug[slug].append({
            "claim_id": row.get("claim_id"),
            "virus": row.get("virus"),
            "host_latin": row.get("host_latin"),
            "host_common": row.get("host_common"),
            "claim_type": row.get("claim_type"),
            "evidence_status": row.get("evidence_status"),
            "attribution": row.get("attribution"),
            "sentence": row.get("sentence"),
            "doi": row.get("doi"),
            "pmid": row.get("pmid"),
            "source_kind": row.get("source_kind"),
        })
    log("  resistance viruses: %d" % len(per_slug))
    return per_slug


def load_sirna(resolver):
    per_slug = defaultdict(list)
    for row in load_json(SIRNA).get("viruses", []) if SIRNA.exists() else []:
        name = row.get("virus_species") or row.get("virus_common") or ""
        slug = resolver.resolve(name)
        if not slug:
            continue
        per_slug[slug].append(row)
    log("  RNAi viruses: %d" % len(per_slug))
    return per_slug


def load_primers(resolver):
    per_slug = defaultdict(list)
    if not PRIMERS.exists():
        log("  primer_reference.tsv not present; skipped")
        return per_slug
    with open(PRIMERS, encoding="utf-8-sig", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            slug = resolver.resolve(row.get("Species"))
            if not slug:
                continue
            per_slug[slug].append({
                "id": row.get("Pair_ID") or "",
                "type": row.get("Type") or "",
                "segment": row.get("Segment") or "",
                "family": row.get("Family") or "",
                "genus": row.get("Genus") or "",
                "forward": row.get("Fwd_Seq") or "",
                "reverse": row.get("Rev_Seq") or "",
                "probe": row.get("Probe_Seq") or "",
                "fwd_start": row.get("Fwd_Start") or "",
                "rev_start": row.get("Rev_Start") or "",
                "fwd_tm": row.get("Fwd_Tm") or "",
                "rev_tm": row.get("Rev_Tm") or "",
                "probe_tm": row.get("Probe_Tm") or "",
                "product": row.get("Product") or "",
                "gc_fwd": row.get("GC_Fwd") or "",
                "gc_rev": row.get("GC_Rev") or "",
                "degeneracy": row.get("Total_Degeneracy") or "",
                "tile_id": row.get("Tile_ID") or "",
                "penalty": row.get("Penalty") or "",
                "method": "Primer3" if row.get("Type") in ("PCR", "qPCR") else "",
            })
    log("  primer viruses: %d (%d rows)" % (len(per_slug), sum(len(v) for v in per_slug.values())))
    return per_slug


def load_lamp(resolver):
    per_slug = defaultdict(list)
    if not LAMP.exists():
        log("  lamp_sets_display.tsv not present; skipped")
        return per_slug
    with open(LAMP, encoding="utf-8-sig", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            slug = resolver.resolve(row.get("species"))
            if not slug:
                continue
            per_slug[slug].append({
                "segment": row.get("segment") or "",
                "accession": row.get("accession") or "",
                "n_isolates": row.get("n_isolates") or "",
                "method": row.get("method") or "",
                "rank": row.get("rank") or "",
                "score": row.get("score") or "",
                "recommendation": row.get("recommendation") or "",
                "product_bp": row.get("product_bp") or "",
                "f3": row.get("f3_seq") or "",
                "b3": row.get("b3_seq") or "",
                "fip": row.get("fip_seq") or "",
                "bip": row.get("bip_seq") or "",
                "lf": row.get("lf_seq") or "",
                "lb": row.get("lb_seq") or "",
                "f3_tm": row.get("f3_tm") or "",
                "b3_tm": row.get("b3_tm") or "",
                "fip_tm": row.get("fip_tm") or "",
                "bip_tm": row.get("bip_tm") or "",
                "lf_tm": row.get("lf_tm") or "",
                "lb_tm": row.get("lb_tm") or "",
                "cov_min": row.get("cov_min") or "",
                "cov_mean": row.get("cov_mean") or "",
                "max_cross_pct": row.get("max_cross_pct") or "",
                "max_self_pct": row.get("max_self_pct") or "",
            })
    log("  LAMP viruses: %d (%d sets)" % (len(per_slug), sum(len(v) for v in per_slug.values())))
    return per_slug


def build_control(resolver):
    compounds = load_compounds(resolver)
    inducers = load_inducers(resolver)
    resistance = load_resistance(resolver)
    sirna = load_sirna(resolver)
    primers = load_primers(resolver)
    lamp = load_lamp(resolver)

    slugs = set(compounds) | set(inducers) | set(resistance) | set(sirna) | set(primers) | set(lamp)
    out = {}
    for slug in slugs:
        ent = resolver.by_slug.get(slug, {})
        out[slug] = {
            "schema": "pvdb-virus-control/1",
            "slug": slug,
            "name": ent.get("n") or "",
            "ictv": ent.get("i") or "",
            "compounds": compounds.get(slug, []),
            "inducers": inducers.get(slug, []),
            "resistance": resistance.get(slug, []),
            "rnai": sirna.get(slug, []),
            "primers": primers.get(slug, []),
            "lamp": lamp.get(slug, []),
            "counts": {
                "compounds": len(compounds.get(slug, [])),
                "inducers": len(inducers.get(slug, [])),
                "resistance": len(resistance.get(slug, [])),
                "rnai": len(sirna.get(slug, [])),
                "primers": len(primers.get(slug, [])),
                "lamp": len(lamp.get(slug, [])),
            },
        }
    log("  control viruses: %d" % len(out))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", default="", help="comma-separated slug/name/ICTV subset")
    ap.add_argument("--no-rna", action="store_true")
    ap.add_argument("--no-control", action="store_true")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    resolver = Resolver()
    log("entities: %d" % len(resolver.by_slug))
    only_slugs = None
    if args.only:
        only_slugs = set()
        for w in [x.strip() for x in args.only.split(",") if x.strip()]:
            s = resolver.resolve_query(w)
            if s:
                only_slugs.add(s)
            else:
                log("  ! no entity: %s" % w)
        log("only: %d slugs" % len(only_slugs))

    t0 = time.time()
    dna_slugs = set() if args.no_rna else dna_genome_slugs(resolver)
    viroids = set() if args.no_rna else viroid_slugs(resolver)
    rna = {} if args.no_rna else build_rna(resolver, dna_slugs, viroids)
    control = {} if args.no_control else build_control(resolver)

    out_root = Path(args.out)
    rna_dir = out_root / "virus_rna"
    ctl_dir = out_root / "virus_control"
    rna_dir.mkdir(parents=True, exist_ok=True)
    ctl_dir.mkdir(parents=True, exist_ok=True)

    rna_written = ctl_written = 0
    for slug, doc in rna.items():
        if only_slugs is not None and slug not in only_slugs:
            continue
        with open(rna_dir / (slug + ".json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        rna_written += 1
    for slug, doc in control.items():
        if only_slugs is not None and slug not in only_slugs:
            continue
        with open(ctl_dir / (slug + ".json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        ctl_written += 1

    meta = {
        "schema": "pvdb-virus-modules/1",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "entities": len(resolver.by_slug),
        "rna_bundles": rna_written,
        "control_bundles": ctl_written,
        "rna_mapped": len(rna),
        "rna_not_applicable_dna": sum(
            1 for doc in rna.values() if doc.get("not_applicable")
        ),
        "dna_genome_slugs": len(dna_slugs),
        "viroid_slugs": len(viroids),
        "control_mapped": len(control),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    with open(out_root / "virus_modules_meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log("done %s" % json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
