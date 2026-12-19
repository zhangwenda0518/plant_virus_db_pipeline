#!/usr/bin/env python3
"""04_func_precision_prep.py - GOLD V2 worksheet: blind function-transfer audit.

Population
----------
Rows of `cds_annot.tsv` whose canonical function was assigned by the *transfer*
cascade rather than by a GenBank product, i.e. function_source in
{consensus_cluster, species_sibling, homology}.  These are exactly the calls the
new module will make on unannotated genomes, so their precision is the number
that matters.

Filters: in_42fam == 1 (plant-virus core families); exclude Chlorovirus /
Phycodnaviridae and bacterial-host artifacts, which are not plant viruses.

Sample: 50, stratified by family proportionally, deterministic seed.

Outputs
-------
  function_precision_worksheet.tsv  machine-readable evidence dump
  function_precision_worksheet.txt  one readable block per sampled CDS with
                                    verbatim, assigned canonical and EVERY
                                    independent evidence string
The verdict column is NOT filled here: `function_precision.tsv` is written by
the human/agent reviewer against the rules in FUNC_PRECISION.md.
"""

import csv
import json
import os
import random
import sys
from collections import defaultdict, Counter

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ANNOT = os.path.join(REPO, "analysis", "protein_annotation", "cds_annot.tsv")
HYPTAB = os.path.join(REPO, "analysis", "hyp_protein", "F_hyp_annotated.tsv")
META = os.path.join(REPO, "analysis", "hyp_protein", "pv_cds_meta.tsv")

N = 50
SEED = 20261031
SOURCES = {"consensus_cluster", "species_sibling", "homology"}
EXCLUDE_FAM = {"Phycodnaviridae"}
EXCLUDE_SPECIES_RE = ("chlorovirus", "chlorella", "bacteri", "escherichia",
                      "pseudomonas", "bacillus", "salmonella", "staphylococcus")


def main():
    hyp = {}
    with open(HYPTAB, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            hyp[r["key"]] = r

    meta = {}
    with open(META, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            meta.setdefault("%s|%s" % (r["accession"], r["protein_id"]), r)

    rows, excluded = [], Counter()
    with open(ANNOT, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["function_source"] not in SOURCES:
                continue
            if not r["canonical_function"].strip():
                continue
            if r["in_42fam"] != "1":
                excluded["not_in_42fam"] += 1
                continue
            if r["family"] in EXCLUDE_FAM:
                excluded["chlorovirus"] += 1
                continue
            sp = (r["species"] or "").lower()
            if any(k in sp for k in EXCLUDE_SPECIES_RE):
                excluded["bacterial_artifact"] += 1
                continue
            rows.append(r)

    rnd = random.Random(SEED)
    strat = defaultdict(list)
    for r in rows:
        strat[r["family"].strip()].append(r)
    total = len(rows)
    picked = []
    for fam, items in sorted(strat.items()):
        k = max(1, round(N * len(items) / total))
        rnd.shuffle(items)
        picked.extend(items[:k])
    rnd.shuffle(picked)
    if len(picked) > N:
        picked = picked[:N]
    elif len(picked) < N:
        have = {id(x) for x in picked}
        rest = [r for r in rows if id(x) not in have]
        rnd.shuffle(rest)
        picked.extend(rest[: N - len(picked)])
    picked.sort(key=lambda r: (r["family"], r["protein_id"]))

    # ---- evidence dump
    cols = ["idx", "key", "protein_id", "accession", "species", "family", "genus",
            "verbatim", "canonical", "function_source", "function_confidence",
            "A1_cluster_propagated", "D2_sibling_products", "A2_stitle", "A2_pident",
            "A3_stitle", "A3_pident", "A5_rvdb_name", "A5_pident", "A5_rvdb_species",
            "SYN_label", "SYN_Bproduct", "SYN_conf", "FEDKEA_name", "FEDKEA_EC",
            "FEDKEA_conf", "UNIPROT_desc", "STR_desc", "domain_architecture",
            "family_id", "family_size", "family_n_species", "family_consensus",
            "evidence_tier", "protein_len", "location"]
    out_tsv = os.path.join(HERE, "function_precision_worksheet.tsv")
    blocks = []
    with open(out_tsv, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for i, r in enumerate(picked, 1):
            h = hyp.get(r["key"], {})
            m = meta.get(r["key"], {})
            loc = m.get("location", "")
            plen = 0
            if loc:
                import re
                nums = [int(x) for x in re.findall(r"\d+", loc.replace("<", "").replace(">", ""))]
                if len(nums) >= 2:
                    plen = sum(nums[k + 1] - nums[k] + 1 for k in range(0, len(nums) - 1, 2))
            rec = {
                "idx": i, "key": r["key"], "protein_id": r["protein_id"],
                "accession": r["accession"], "species": r["species"],
                "family": r["family"], "genus": r["genus"],
                "verbatim": r["verbatim_function"],
                "canonical": r["canonical_function"],
                "function_source": r["function_source"],
                "function_confidence": r["function_confidence"],
                "A1_cluster_propagated": h.get("A1_cluster_propagated", ""),
                "D2_sibling_products": h.get("D2_sibling_products", ""),
                "A2_stitle": h.get("A2_stitle", ""), "A2_pident": h.get("A2_pident", ""),
                "A3_stitle": h.get("A3_stitle", ""), "A3_pident": h.get("A3_pident", ""),
                "A5_rvdb_name": h.get("A5_rvdb_name", ""), "A5_pident": h.get("A5_pident", ""),
                "A5_rvdb_species": h.get("A5_rvdb_species", ""),
                "SYN_label": h.get("SYN_label", ""), "SYN_Bproduct": h.get("SYN_Bproduct", ""),
                "SYN_conf": h.get("SYN_conf", ""),
                "FEDKEA_name": h.get("FEDKEA_name", ""), "FEDKEA_EC": h.get("FEDKEA_EC", ""),
                "FEDKEA_conf": h.get("FEDKEA_conf", ""),
                "UNIPROT_desc": h.get("UNIPROT_desc", ""), "STR_desc": h.get("STR_desc", ""),
                "domain_architecture": r["domain_architecture"],
                "family_id": r["family_id"], "family_size": r["family_size"],
                "family_n_species": r["family_n_species"],
                "family_consensus": r["family_consensus"],
                "evidence_tier": r["evidence_tier"], "protein_len": plen,
                "location": loc,
            }
            fh.write("\t".join(str(rec[c]) for c in cols) + "\n")
            blocks.append(rec)

    # ---- readable blocks
    out_txt = os.path.join(HERE, "function_precision_worksheet.txt")
    with open(out_txt, "w", encoding="utf-8", newline="") as fh:
        fh.write("GOLD V2 blind worksheet - %d CDS, seed %d\n" % (len(blocks), SEED))
        fh.write("Verdict per row goes to function_precision.tsv "
                 "(correct / uncertain / wrong) using the rules in FUNC_PRECISION.md.\n\n")
        for b in blocks:
            fh.write("=" * 78 + "\n")
            fh.write("[%02d] %s  %s (%s)\n" % (b["idx"], b["protein_id"],
                                                b["species"] or "-", b["family"] or "-"))
            fh.write("  genus=%s  len=%saa  tier=%s  family_id=%s (%s members / %s species)\n"
                     % (b["genus"] or "-", b["protein_len"], b["evidence_tier"],
                        b["family_id"], b["family_size"], b["family_n_species"]))
            fh.write("  VERBATIM : %s\n" % (b["verbatim"] or "-"))
            fh.write("  ASSIGNED : %s   [source=%s, conf=%s]\n"
                     % (b["canonical"], b["function_source"], b["function_confidence"]))
            fh.write("  cluster  : %s\n" % (b["A1_cluster_propagated"] or "-"))
            fh.write("  sibling  : %s\n" % (b["D2_sibling_products"] or "-"))
            fh.write("  famcons  : %s\n" % (b["family_consensus"] or "-"))
            fh.write("  nr(A2)   : %s (%.1f%%)\n"
                     % (b["A2_stitle"] or "-", float(b["A2_pident"] or 0)))
            fh.write("  sprot(A3): %s (%.1f%%)\n"
                     % (b["A3_stitle"] or "-", float(b["A3_pident"] or 0)))
            fh.write("  rvdb(A5) : %s (%.1f%%, %s)\n"
                     % (b["A5_rvdb_name"] or "-", float(b["A5_pident"] or 0),
                        b["A5_rvdb_species"] or "-"))
            fh.write("  SYN      : label=%s product=%s conf=%s\n"
                     % (b["SYN_label"] or "-", b["SYN_Bproduct"] or "-", b["SYN_conf"] or "-"))
            fh.write("  FEDKEA   : %s / EC %s / %s\n"
                     % (b["FEDKEA_name"] or "-", b["FEDKEA_EC"] or "-", b["FEDKEA_conf"] or "-"))
            fh.write("  uniprot  : %s\n" % (b["UNIPROT_desc"] or "-"))
            fh.write("  domains  : %s\n" % (b["domain_architecture"] or "-"))
            if b["STR_desc"]:
                fh.write("  structure: %s\n" % b["STR_desc"])
            fh.write("\n")

    stats = {"population": len(rows), "sampled": len(picked), "seed": SEED,
             "excluded": dict(excluded),
             "source_counts": dict(Counter(r["function_source"] for r in picked)),
             "family_counts": dict(sorted(Counter(r["family"] for r in picked).items())),
             "population_source_counts": dict(Counter(r["function_source"] for r in rows))}
    with open(os.path.join(HERE, "function_precision_worksheet.json"), "w",
              encoding="utf-8") as fh:
        json.dump(stats, fh, indent=1)
    print(json.dumps(stats, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
