#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vsiRNA sequence layer: aggregate PVsiRNAdb and join it to the literature edges.

Input  (all read-only, produced elsewhere in the platform):
    src/tools/antiviral_genes/data/pvsirnadb_vsirna.tsv
        one row per curated virus-derived small interfering RNA (vsiRNA) read:
        PVsiRNA_ID, Plant_Common, Plant_Scientific, Virus_Abbr, Virus_Name,
        PMID, Tissue, Sequence
    src/knowledge/sirna_antiviral/data/sirna_literature.tsv     (built by build_edges.py)

Output:
    data/vsirna_by_virus_host_tissue.tsv   counts + length stats per stratum
    data/vsirna_by_virus.tsv               per-virus roll-up (sequence evidence)
    data/vsirna_paper_links.tsv            PMID join: sequence evidence x text evidence
    out/summary_vsirna.json                coverage + QC counters

Every number written here is counted directly from the inputs; nothing is
imputed. Records whose Virus_Name cannot be resolved to an ICTV species in the
platform reference table are kept in the coverage counters and reported, never
silently mapped.
"""
from __future__ import annotations

import csv
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

MODULE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE)))
DATA = os.path.join(MODULE, "data")
OUT = os.path.join(MODULE, "out")
VSIRNA_TSV = os.path.join(ROOT, "src/tools/antiviral_genes", "data", "pvsirnadb_vsirna.tsv")
LIT_TSV = os.path.join(DATA, "sirna_literature.tsv")

# same-directory import: reuse the ICTV lexicon + resolvers from build_edges.py
sys.path.insert(0, MODULE)
import build_edges as be  # noqa: E402

COMPOSITE_SPLIT = re.compile(r"\s+and\s+|;|,", re.I)


def split_virus_labels(label: str) -> list[str]:
    """PVsiRNAdb sometimes stores several viruses in one cell."""
    parts = [p.strip() for p in COMPOSITE_SPLIT.split(label or "") if p.strip()]
    return parts or ([label.strip()] if (label or "").strip() else [])


def resolve_label(label: str, name2sp: dict, name_amb: dict, abbr2sp: dict,
                  species: dict, name_sq: dict) -> tuple[str, str]:
    """Resolve a PVsiRNAdb virus label to an ICTV species (name, abbrev, alias)."""
    key = re.sub(r"\s+", " ", label.strip().lower())
    if key in name2sp:
        return name2sp[key], "name_unique"
    if key in name_amb:
        sp, how = be.resolve_name(key, name_amb[key], label, label, species)
        if sp:
            return sp, how
    sq = be.squash(key)
    if sq in name_sq:
        return name_sq[sq], "name_squashed"
    if label.strip() in abbr2sp:
        cands = abbr2sp[label.strip()]
        if len(cands) == 1:
            return next(iter(cands)), "abbrev_unique"
        sp, how = be.resolve_abbrev(label.strip(), cands, label, label, species)
        if sp:
            return sp, how
    return "", "unmapped"


def main() -> int:
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    for path in (VSIRNA_TSV, LIT_TSV):
        if not os.path.exists(path):
            print(f"missing input: {path}", file=sys.stderr)
            return 2

    species = be.load_plant_species()
    be.load_vmr(species)
    be.load_aliases(species)
    name2sp, name_amb, abbr2sp, name_sq = be.build_indexes(species)
    print(f"[lexicon] species={len(species)} names={len(name2sp)} "
          f"ambiguous={len(name_amb)} abbrevs={len(abbr2sp)}", flush=True)

    strata = defaultdict(lambda: {"n": 0, "seqs": set(), "pmids": set(),
                                  "lens": [], "abbrev": set()})
    virus_roll = defaultdict(lambda: {"n": 0, "seqs": set(), "pmids": set(),
                                      "hosts": set(), "lens": [], "tissues": Counter(),
                                      "abbrev": set(), "raw_labels": set()})
    label_stats = Counter()
    resolution = Counter()
    pmid_pvsirna = defaultdict(lambda: {"n": 0, "viruses": set(), "seqs": set()})

    total = 0
    with open(VSIRNA_TSV, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            total += 1
            seq = (row.get("Sequence") or "").strip().upper().replace("T", "U")
            pmid = (row.get("PMID") or "").strip()
            plant = (row.get("Plant_Scientific") or "").strip() or "unspecified"
            tissue = (row.get("Tissue") or "").strip() or "unspecified"
            label = (row.get("Virus_Name") or "").strip()
            compact_abbrev = (row.get("Virus_Abbr") or "").strip()
            for part in split_virus_labels(label):
                sp, how = resolve_label(part, name2sp, name_amb, abbr2sp,
                                        species, name_sq)
                resolution[how] += 1
                if not sp:
                    label_stats[part] += 1
                    continue
                s = strata[(sp, plant, tissue)]
                s["n"] += 1
                s["seqs"].add(seq)
                s["lens"].append(len(seq))
                if pmid:
                    s["pmids"].add(pmid)
                if compact_abbrev:
                    s["abbrev"].add(compact_abbrev)
                v = virus_roll[sp]
                v["n"] += 1
                v["seqs"].add(seq)
                v["lens"].append(len(seq))
                v["hosts"].add(plant)
                v["tissues"][tissue] += 1
                v["raw_labels"].add(part)
                if compact_abbrev:
                    v["abbrev"].add(compact_abbrev)
                if pmid:
                    v["pmids"].add(pmid)
                    pmid_pvsirna[pmid]["n"] += 1
                    pmid_pvsirna[pmid]["viruses"].add(sp)
                    pmid_pvsirna[pmid]["seqs"].add(seq)

    def stats(lens: list[int]) -> tuple[int, int, int]:
        if not lens:
            return 0, 0, 0
        return min(lens), int(statistics.median(lens)), max(lens)

    def write_tsv(path, rows, fields):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t",
                               extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)

    strat_rows = []
    for (sp, plant, tissue), s in strata.items():
        mn, md, mx = stats(s["lens"])
        strat_rows.append({
            "virus_species": sp,
            "virus_common": species.get(sp, {}).get("common", ""),
            "pvsirna_abbrev": ";".join(sorted(s["abbrev"])),
            "plant_scientific": plant,
            "tissue": tissue,
            "n_records": s["n"],
            "n_unique_sequences": len(s["seqs"]),
            "seq_len_min": mn,
            "seq_len_median": md,
            "seq_len_max": mx,
            "pmids": ";".join(sorted(s["pmids"])),
        })
    strat_rows.sort(key=lambda r: (-r["n_records"], r["virus_species"], r["plant_scientific"]))
    write_tsv(os.path.join(DATA, "vsirna_by_virus_host_tissue.tsv"), strat_rows,
              list(strat_rows[0].keys()) if strat_rows else [])

    roll_rows = []
    for sp, v in virus_roll.items():
        mn, md, mx = stats(v["lens"])
        roll_rows.append({
            "virus_species": sp,
            "virus_common": species.get(sp, {}).get("common", ""),
            "virus_family": species.get(sp, {}).get("family", ""),
            "pvsirna_abbrev": ";".join(sorted(v["abbrev"])),
            "pvsirna_labels": ";".join(sorted(v["raw_labels"])),
            "n_records": v["n"],
            "n_unique_sequences": len(v["seqs"]),
            "n_hosts": len(v["hosts"]),
            "hosts": ";".join(sorted(v["hosts"])),
            "n_pmids": len(v["pmids"]),
            "pmids": ";".join(sorted(v["pmids"])),
            "top_tissue": v["tissues"].most_common(1)[0][0] if v["tissues"] else "",
            "seq_len_min": mn,
            "seq_len_median": md,
            "seq_len_max": mx,
        })
    roll_rows.sort(key=lambda r: -r["n_records"])
    write_tsv(os.path.join(DATA, "vsirna_by_virus.tsv"), roll_rows,
              list(roll_rows[0].keys()) if roll_rows else [])

    # ---- PMID join: where sequence evidence and literature evidence meet ----
    lit = {}
    with open(LIT_TSV, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            lit[row["pmid"]] = row
    link_rows = []
    for pmid in sorted(set(pmid_pvsirna) | set(lit)):
        seq = pmid_pvsirna.get(pmid)
        text = lit.get(pmid)
        link_rows.append({
            "pmid": pmid,
            "has_vsirna_sequences": "yes" if seq else "no",
            "n_vsirna_records": seq["n"] if seq else 0,
            "n_vsirna_unique": len(seq["seqs"]) if seq else 0,
            "vsirna_viruses": ";".join(sorted(seq["viruses"])) if seq else "",
            "has_literature_edge": "yes" if text else "no",
            "literature_year": text["year"] if text else "",
            "literature_tier": text["tier"] if text else "",
            "literature_axis": text["axis"] if text else "",
            "literature_viruses": text["viruses"] if text else "",
            "literature_hosts": text["hosts"] if text else "",
            "link_type": ("dual_evidence" if seq and text else
                          "sequence_only" if seq else "literature_only"),
        })
    link_rows.sort(key=lambda r: (r["link_type"] != "dual_evidence",
                                  -r["n_vsirna_records"], r["pmid"]))
    write_tsv(os.path.join(DATA, "vsirna_paper_links.tsv"), link_rows,
              list(link_rows[0].keys()) if link_rows else [])

    dual = [r for r in link_rows if r["link_type"] == "dual_evidence"]
    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {
            "pvsirnadb_vsirna": os.path.relpath(VSIRNA_TSV, ROOT),
            "literature": os.path.relpath(LIT_TSV, ROOT),
        },
        "vsirna_records": total,
        "vsirna_record_virus_assignments": sum(s["n"] for s in strata.values()),
        "note_assignments": "one PVsiRNAdb record can carry several virus labels, so "
                            "assignments may exceed raw record count",
        "vsirna_species_mapped": len(virus_roll),
        "vsirna_distinct_sequences": len({seq for s in strata.values() for seq in s["seqs"]}),
        "vsirna_label_resolution": dict(resolution),
        "vsirna_unmapped_labels": dict(label_stats.most_common(20)),
        "vsirna_pmids": len(pmid_pvsirna),
        "literature_papers": len(lit),
        "pmid_dual_evidence": len(dual),
        "pmid_sequence_only": sum(1 for r in link_rows if r["link_type"] == "sequence_only"),
        "top_vsirna_species": [{"species": r["virus_species"],
                                "common": r["virus_common"],
                                "n_records": r["n_records"],
                                "n_unique_sequences": r["n_unique_sequences"],
                                "n_hosts": r["n_hosts"]} for r in roll_rows[:10]],
        "dual_evidence_pmids": [{"pmid": r["pmid"], "year": r["literature_year"],
                                 "tier": r["literature_tier"],
                                 "n_vsirna_records": r["n_vsirna_records"],
                                 "literature_viruses": r["literature_viruses"]}
                                for r in dual],
    }
    with open(os.path.join(OUT, "summary_vsirna.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:2200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
