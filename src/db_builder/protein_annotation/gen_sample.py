#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a small, runnable SAMPLE dataset for src/db_builder/protein_annotation.

Real tables are produced concurrently by Agent B in analysis/protein_annotation/:
    cds_annot.tsv / families.tsv / heatmap.tsv / synonyms.tsv / conflicts.tsv / sign2func.tsv
This script derives the same column contract from the older fallback tables
(analysis/hyp_protein/F_hyp_annotated.tsv + F_all_cds_annotated.tsv) so the web
module is fully runnable before Agent B's files land.

Output: src/db_builder/protein_annotation/sample_data/*.tsv  (~200 CDS rows, visibly marked
SAMPLE DATA by the app).  Run from the repository root or by absolute path:

    python -I src/db_builder/protein_annotation/gen_sample.py
"""
from __future__ import annotations

import csv
import hashlib
import os
import re
import sys
from collections import Counter, defaultdict

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))
HYP = os.path.join(ROOT, "analysis", "hyp_protein", "F_hyp_annotated.tsv")
ALL = os.path.join(ROOT, "analysis", "hyp_protein", "F_all_cds_annotated.tsv")
CROSSWALK = os.path.join(ROOT, "data", "site", "plant_virus_taxonomy_crosswalk.tsv")
OUT_DIR = os.path.join(MODULE_DIR, "sample_data")

CONTRACT_COLS = [
    "key", "accession", "protein_id", "species", "genus", "family", "in_42fam",
    "verbatim_function", "canonical_function", "function_source", "function_confidence",
    "domain_architecture", "family_id", "family_size", "family_n_species",
    "family_consensus", "evidence_tier", "ec", "ec_conf", "plddt", "fold_class",
    "tm_score", "structure_orphan", "syn_label", "vm_profile", "conflict",
]

TIER_CONF = {
    "E1": "0.90", "E2": "0.75", "E3": "0.70", "E4": "0.60",
    "E5": "0.55", "E6": "0.50", "E0": "0.00",
}

WORD_STOP = {
    "a", "an", "and", "of", "the", "to", "in", "for", "with", "by", "or",
    "protein", "putative", "unknown", "hypothetical", "uncharacterized",
    "fragment", "partial", "chain", "subunit", "precursor", "isoform",
    "virus", "viral", "plant", "cds",
}


def read_tsv(path):
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        cols = [c for c in (rd.fieldnames or []) if c]
        rows = []
        for raw in rd:
            rows.append({c: (raw.get(c) or "").strip() for c in cols})
    return rows, cols


def load_genus_map():
    """NCBI species name / ICTV name -> genus (crosswalk is the only genus source here)."""
    out = {}
    if not os.path.exists(CROSSWALK):
        return out
    with open(CROSSWALK, encoding="utf-8-sig", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            genus = (row.get("Genus") or "").strip()
            if not genus:
                continue
            for key in ("Species_ICTV", "NCBI_Names"):
                for name in (row.get(key) or "").split(";"):
                    name = name.strip().lower()
                    if name:
                        out.setdefault(name, genus)
    return out


def clean_function(text):
    s = (text or "").strip()
    s = re.sub(r"\s*\(cluster\s+\d+/\d+\)\s*$", "", s, flags=re.I)
    return s.strip()


def cluster_of(text):
    m = re.search(r"\(cluster\s+(\d+)/(\d+)\)", text or "", flags=re.I)
    if not m:
        return "", ""
    return "cluster_%s" % m.group(1), m.group(2)


def tier_conf(tier):
    return TIER_CONF.get((tier or "")[:2].upper(), "0.50")


def domain_architecture(row):
    """B1 Pfam + B2 CDD + B3 VOG -> 'SIG:NAME;SIG:NAME' (no coordinates available)."""
    parts, seen = [], set()

    def add(sig, name):
        sig = (sig or "").strip()
        name = (name or "").strip() or sig
        if not sig or sig.lower() in seen:
            return
        seen.add(sig.lower())
        parts.append("%s:%s" % (sig, name))

    for entry in (row.get("B1_pfam") or "").split(";"):
        entry = entry.strip()
        if not entry:
            continue
        m = re.match(r"([^()]+)\(([A-Za-z]+\d+)(?:\.\d+)?\)", entry)
        if m:
            add(m.group(2), m.group(1))
        elif ":" in entry:
            sig, name = entry.split(":", 1)
            add(sig, name)
        else:
            add(entry, entry)

    for entry in (row.get("B2_cdd") or "").split(";"):
        entry = entry.strip()
        if entry.startswith("cd"):
            add(entry, "CDD domain")

    for entry in (row.get("B3_vog") or "").split(";"):
        entry = entry.strip()
        if not entry:
            continue
        sig, _, rest = entry.partition(":")
        if "|" in rest:
            name = rest.split("|")[-1].strip()
        else:
            name = rest.strip() or sig
        add(sig, name)

    return ";".join(parts)


def build_cluster_stats(rows):
    """cluster id -> size / n_species / consensus function, computed on the FULL hyp table."""
    members = defaultdict(list)
    sizes = {}
    for row in rows:
        fid, size = cluster_of(row.get("A1_cluster_propagated", ""))
        if not fid:
            continue
        members[fid].append(row)
        if size:
            sizes[fid] = int(size)
    stats = {}
    for fid, rs in members.items():
        funcs = [clean_function(r.get("A1_cluster_propagated") or r.get("best_functional_guess")) for r in rs]
        funcs = [f for f in funcs if f]
        consensus = Counter(funcs).most_common(1)[0][0] if funcs else ""
        stats[fid] = {
            "family_size": sizes.get(fid, len(rs)),
            "n_species": len({r.get("species", "") for r in rs if r.get("species")}),
            "consensus": consensus,
        }
    return stats


def pick_hyp(rows, want=160):
    rows = sorted(rows, key=lambda r: r.get("key", ""))
    buckets = [
        (lambda r: bool(r.get("B1_pfam") or r.get("B2_cdd")), 70),
        (lambda r: (r.get("VM_PROFILE") or "") not in ("", "not_run"), 40),
        (lambda r: bool(r.get("pLDDT") or r.get("fold_class")), 25),
        (lambda r: bool(r.get("FEDKEA_EC")), 10),
    ]
    chosen, seen = [], set()
    for pred, cap in buckets:
        n = 0
        for row in rows:
            if row["key"] in seen or not pred(row):
                continue
            chosen.append(row)
            seen.add(row["key"])
            n += 1
            if n >= cap:
                break
    for row in rows:
        if len(chosen) >= want:
            break
        if row["key"] not in seen:
            chosen.append(row)
            seen.add(row["key"])
    return chosen[:want]


def pick_all_rows(path, exclude, want=40):
    if not os.path.exists(path):
        return []
    chosen = []
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        for raw in rd:
            key = (raw.get("key") or "").strip()
            if not key or key in exclude:
                continue
            if not (raw.get("B1_pfam") or raw.get("B2_cdd")):
                continue
            row = {c: (raw.get(c) or "").strip() for c in rd.fieldnames if c}
            chosen.append(row)
            exclude.add(key)
            if len(chosen) >= want:
                break
    return chosen


def make_record(row, genus_map, cluster_stats):
    key = row.get("key", "")
    accession = row.get("accession", "")
    protein_id = key.split("|")[-1] if "|" in key else row.get("protein_id", "")
    species = row.get("species", "")
    family = row.get("family", "")
    verbatim = row.get("genbank_product", "") or row.get("verbatim_function", "")
    canonical = clean_function(
        row.get("best_functional_guess") or row.get("A1_cluster_propagated")
        or row.get("canonical_function") or ""
    )
    fid, size = cluster_of(row.get("A1_cluster_propagated", ""))
    if not fid:
        if canonical:
            fid = "cf_" + hashlib.md5(canonical.lower().encode("utf-8")).hexdigest()[:8]
        else:
            fid = "unclustered"
    stats = cluster_stats.get(fid, {})
    syn = row.get("SYN_label", "")
    a1 = row.get("A1_cluster_propagated", "")
    conflict = "1" if (syn and a1 and syn.lower() not in a1.lower() and canonical and syn.lower() not in canonical.lower()) else "0"
    fold = row.get("fold_class", "")
    foldseek = row.get("C1_foldseek_target", "") or row.get("STR_target", "")
    structure_orphan = "1" if (fold == "structured" and not foldseek) else "0"
    tm = row.get("C1_tm", "") or row.get("STR_tm", "")
    rec = {
        "key": key,
        "accession": accession,
        "protein_id": protein_id,
        "species": species,
        "genus": genus_map.get(species.lower(), "") or row.get("genus", ""),
        "family": family,
        "in_42fam": row.get("in_42fam", ""),
        "verbatim_function": verbatim,
        "canonical_function": canonical,
        "function_source": ("A1 cluster propagation" if row.get("A1_cluster_propagated")
                            else ("best functional guess" if canonical
                                  else ("GenBank product" if verbatim else "none"))),
        "function_confidence": tier_conf(row.get("evidence_tier", "")),
        "domain_architecture": domain_architecture(row),
        "family_id": fid,
        "family_size": str(stats.get("family_size") or size or 1),
        "family_n_species": str(stats.get("n_species") or (1 if species else 0)),
        "family_consensus": stats.get("consensus") or canonical,
        "evidence_tier": row.get("evidence_tier", ""),
        "ec": row.get("FEDKEA_EC", ""),
        "ec_conf": row.get("FEDKEA_conf", ""),
        "plddt": row.get("pLDDT", ""),
        "fold_class": fold,
        "tm_score": tm,
        "structure_orphan": structure_orphan,
        "syn_label": syn,
        "vm_profile": row.get("VM_PROFILE", ""),
        "conflict": conflict,
    }
    return rec


def derive_families(records):
    groups = defaultdict(list)
    for r in records:
        groups[r["family_id"]].append(r)
    out = []
    for fid, rs in groups.items():
        funcs = [r["canonical_function"] for r in rs if r["canonical_function"]]
        consensus = Counter(funcs).most_common(1)[0][0] if funcs else ""
        sigs = Counter()
        for r in rs:
            for seg in (r["domain_architecture"] or "").split(";"):
                if seg.strip():
                    sigs[seg.split(":", 1)[0].strip()] += 1
        exemplar = sorted(rs, key=lambda r: r["key"])[0]
        viral = sorted({r["family"] for r in rs if r["family"]})
        genera = sorted({r["genus"] for r in rs if r["genus"]})
        out.append({
            "family_id": fid,
            "family_size": str(max(int(r["family_size"] or 1) for r in rs)),
            "n_species": str(len({r["species"] for r in rs if r["species"]})),
            "n_genera": str(len(genera)),
            "families": ";".join(viral),
            "consensus_function": consensus,
            "top_domains": ";".join("%s(%d)" % (s, n) for s, n in sigs.most_common(6)),
            "n_members_hyp": str(sum(1 for r in rs if r.get("in_42fam") == "0")),
            "exemplar_key": exemplar["key"],
            "exemplar_accession": exemplar["accession"],
            "exemplar_species": exemplar["species"],
            "_genus": genera[0] if len(genera) == 1 else (genera[0] if genera else ""),
        })
    out.sort(key=lambda r: (-int(r["family_size"] or 0), r["family_id"]))
    return out


def derive_heatmap(records):
    counts = Counter()
    for r in records:
        fam = r["family_id"]
        fn = r["canonical_function"]
        if fam and fn:
            counts[(fam, fn)] += 1
    return [{"family": f, "canonical_function": c, "n": str(n)}
            for (f, c), n in sorted(counts.items())]


def derive_synonyms(records):
    counts = Counter()
    sources = defaultdict(set)
    for r in records:
        verbatim = re.sub(r"\s+", " ", (r["verbatim_function"] or "").strip().lower())
        canon = r["canonical_function"]
        if not verbatim or not canon or verbatim == canon.lower():
            continue
        counts[(verbatim, canon)] += 1
        sources[(verbatim, canon)].add(r["function_source"])
    rows = [{
        "verbatim_normalized": v,
        "canonical": c,
        "n_records": str(n),
        "sources": ";".join(sorted(sources[(v, c)])),
    } for (v, c), n in counts.most_common(120)]
    return rows


def derive_conflicts(records):
    out = []
    for r in records:
        if r["conflict"] != "1":
            continue
        out.append({
            "key": r["key"],
            "accession": r["accession"],
            "species": r["species"],
            "verbatim_function": r["verbatim_function"],
            "canonical_function": r["canonical_function"],
            "family_consensus": r["family_consensus"],
            "note": "syntax label '%s' disagrees with propagated function" % r["syn_label"],
        })
    return out


def derive_sign2func(records):
    counts = defaultdict(Counter)
    names = {}
    for r in records:
        for seg in (r["domain_architecture"] or "").split(";"):
            seg = seg.strip()
            if not seg:
                continue
            sig, _, name = seg.partition(":")
            sig = sig.strip()
            if not sig:
                continue
            names.setdefault(sig, name.strip())
            if r["canonical_function"]:
                counts[sig][r["canonical_function"]] += 1
    out = []
    for sig, c in counts.items():
        fn, n = c.most_common(1)[0]
        typ = ("Pfam" if sig.lower().startswith("pf") else
               "CDD" if sig.lower().startswith("cd") else
               "VOG" if sig.upper().startswith(("VOG", "VFAM")) else "Other")
        out.append({"signature": sig, "type": typ,
                    "name": names.get(sig, sig), "function_text": fn, "n": str(n)})
    out.sort(key=lambda r: (-int(r["n"]), r["signature"]))
    return out


def write_tsv(path, cols, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore",
                            lineterminator="\n")
        wr.writeheader()
        for row in rows:
            wr.writerow(row)


def main():
    if not os.path.exists(HYP):
        sys.exit("missing fallback table: %s" % HYP)
    hyp_rows, _ = read_tsv(HYP)
    genus_map = load_genus_map()
    cluster_stats = build_cluster_stats(hyp_rows)
    picked = pick_hyp(hyp_rows, want=160)
    seen = {r["key"] for r in picked}
    picked += pick_all_rows(ALL, seen, want=40)

    records = [make_record(r, genus_map, cluster_stats) for r in picked]
    records = [r for r in records if r["key"]]
    records.sort(key=lambda r: r["key"])

    families = derive_families(records)
    heatmap = derive_heatmap(records)
    synonyms = derive_synonyms(records)
    conflicts = derive_conflicts(records)
    sign2func = derive_sign2func(records)

    write_tsv(os.path.join(OUT_DIR, "cds_annot.tsv"), CONTRACT_COLS, records)
    write_tsv(os.path.join(OUT_DIR, "families.tsv"), [
        "family_id", "family_size", "n_species", "n_genera", "families",
        "consensus_function", "top_domains", "n_members_hyp", "exemplar_key",
        "exemplar_accession", "exemplar_species"], families)
    write_tsv(os.path.join(OUT_DIR, "heatmap.tsv"),
              ["family", "canonical_function", "n"], heatmap)
    write_tsv(os.path.join(OUT_DIR, "synonyms.tsv"),
              ["verbatim_normalized", "canonical", "n_records", "sources"], synonyms)
    write_tsv(os.path.join(OUT_DIR, "conflicts.tsv"),
              ["key", "accession", "species", "verbatim_function",
               "canonical_function", "family_consensus", "note"], conflicts)
    write_tsv(os.path.join(OUT_DIR, "sign2func.tsv"),
              ["signature", "type", "name", "function_text", "n"], sign2func)

    print("sample_data written: %d CDS, %d families, %d heatmap cells, %d synonyms, "
          "%d conflicts, %d signatures" % (
              len(records), len(families), len(heatmap), len(synonyms),
              len(conflicts), len(sign2func)))
    for r in records[:3]:
        print("  %-24s %-40s %s" % (r["key"], r["canonical_function"][:40], r["domain_architecture"][:60]))


if __name__ == "__main__":
    main()
