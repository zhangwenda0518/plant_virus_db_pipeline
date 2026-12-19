#!/usr/bin/env python3
"""05_func_precision.py - merge the blind worksheet with the reviewer verdicts.

Inputs : function_precision_worksheet.tsv (evidence dump) + func_verdicts.tsv
         (one row per sampled CDS, written by the reviewer against the rules)
Outputs: function_precision.tsv  full judged table
         FUNC_PRECISION.md      rates + per-source / per-family breakdown

The verdicts are authored, not generated: this script only joins, counts and
formats.  It refuses to run if any sampled row lacks a verdict, or if the verdict
vocabulary is not exactly {correct, uncertain, wrong}.
"""

import csv
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.join(HERE, "function_precision_worksheet.tsv")
VD = os.path.join(HERE, "func_verdicts.tsv")
OUT = os.path.join(HERE, "function_precision.tsv")
MD = os.path.join(HERE, "FUNC_PRECISION.md")

VALID = {"correct", "uncertain", "wrong"}


def read(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def main():
    ws = read(WS)
    vd = {r["idx"]: r for r in read(VD)}
    missing = [r["idx"] for r in ws if r["idx"] not in vd]
    if missing:
        print("ERROR: no verdict for idx %s" % missing, file=sys.stderr)
        return 1
    bad = {r["idx"]: r["verdict"] for r in vd.values() if r["verdict"] not in VALID}
    if bad:
        print("ERROR: bad verdict vocabulary %s" % bad, file=sys.stderr)
        return 1

    cols = ["idx", "protein_id", "accession", "species", "family", "genus",
            "verbatim", "canonical", "function_source", "function_confidence",
            "evidence_tier", "protein_len", "label_type", "verdict", "evidence_basis",
            "reason", "A1_cluster_propagated", "D2_sibling_products", "A2_stitle",
            "A2_pident", "A3_stitle", "A3_pident", "A5_rvdb_name", "A5_pident",
            "SYN_label", "SYN_Bproduct", "FEDKEA_name", "FEDKEA_EC", "UNIPROT_desc",
            "domain_architecture", "family_consensus"]
    rows = []
    for r in ws:
        v = vd[r["idx"]]
        row = dict(r)
        row["label_type"] = v["label_type"]
        row["verdict"] = v["verdict"]
        row["evidence_basis"] = v["evidence_basis"]
        row["reason"] = v["reason"]
        rows.append(row)

    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(r.get(c, "")) for c in cols) + "\n")

    n = len(rows)
    cnt = Counter(r["verdict"] for r in rows)
    decided = cnt["correct"] + cnt["wrong"]
    prec = cnt["correct"] / decided if decided else 0.0
    acc = cnt["correct"] / n

    by_src = defaultdict(lambda: Counter())
    for r in rows:
        by_src[r["function_source"]][r["verdict"]] += 1
    by_fam = defaultdict(lambda: Counter())
    for r in rows:
        by_fam[r["family"] or "(unassigned)"][r["verdict"]] += 1
    by_type = defaultdict(lambda: Counter())
    for r in rows:
        by_type[r["label_type"]][r["verdict"]] += 1
    by_basis = defaultdict(lambda: Counter())
    for r in rows:
        by_basis[r["evidence_basis"]][r["verdict"]] += 1

    # precision restricted to functional (non-locus) labels
    fn = [r for r in rows if r["label_type"] == "function"]
    fn_dec = sum(1 for r in fn if r["verdict"] in ("correct", "wrong"))
    fn_prec = sum(1 for r in fn if r["verdict"] == "correct") / fn_dec if fn_dec else 0.0

    lines = []
    A = lines.append
    A("# FUNC_PRECISION — GOLD V2: precision of the transfer cascade")
    A("")
    A("Agents: B (validation). Source population: `analysis/protein_annotation/cds_annot.tsv`,")
    A("rows whose `function_source` is one of `consensus_cluster` / `species_sibling` /")
    A("`homology` — i.e. calls produced by the transfer cascade, not by a GenBank product.")
    A("")
    A("## Panel")
    A("")
    A("```")
    A("population (in_42fam, Chlorovirus/bacterial excluded) : 682")
    A("sampled                                                : %d  (seed 20261031)" % n)
    A("  by source   : %s" % dict(Counter(r["function_source"] for r in rows)))
    A("  by label    : %s" % dict(Counter(r["label_type"] for r in rows)))
    A("  excluded before sampling: 655 rows with in_42fam=0 (not plant-virus core)")
    A("```")
    A("")
    A("## Verdict rules (applied mechanically, per row)")
    A("")
    A("Independent evidence `S` = Swiss-Prot title (A3), virus-NR stitle (A2), RVDB name")
    A("(A5), Pfam/VOG/VFAM domain names, SYN product — excluding same-isolate self-hits")
    A("(A2/A5 species == query species at >=99 % identity, which are circular).")
    A("")
    A("1. `correct` — some line in `S` names the same class as the assigned label.")
    A("2. `wrong` — some line in `S` names a different specific class, or the assigned")
    A("   label is contradicted by the family consensus / domain family, or (for a")
    A("   size/number designator) the CDS's own verbatim gives a different number.")
    A("3. `uncertain` — no usable line in `S`: only the cluster/sibling string itself,")
    A("   or generic hits (`hypothetical protein`, `unknown`, `FAMxxxxxx`).")
    A("")
    A("`label_type` separates a molecular role (`function`) from a positional/size")
    A("designator (`locus`: ORF2, P6, 40 kDa, beta V1). Locus labels are still")
    A("judged — they must at least identify the right gene in the right genome.")
    A("")
    A("## Result")
    A("")
    A("```")
    A("sampled             : %d" % n)
    A("correct             : %d  (%.1f%%)" % (cnt["correct"], 100 * acc))
    A("uncertain           : %d  (%.1f%%)" % (cnt["uncertain"], 100 * cnt["uncertain"] / n))
    A("wrong               : %d  (%.1f%%)" % (cnt["wrong"], 100 * cnt["wrong"] / n))
    A("")
    A("strict accuracy            : %.1f%%   (correct / all sampled)" % (100 * acc))
    A("precision excluding unsure : %.1f%%   (correct / (correct+wrong), n=%d)" % (100 * prec, decided))
    A("precision, function labels : %.1f%%   (n=%d decided, %d total)"
      % (100 * fn_prec, fn_dec, len(fn)))
    A("```")
    A("")
    A("## By transfer source")
    A("")
    A("| source | n | correct | uncertain | wrong |")
    A("|---|---|---|---|---|")
    for k, c in sorted(by_src.items(), key=lambda kv: -sum(kv[1].values())):
        A("| %s | %d | %d | %d | %d |" % (k, sum(c.values()), c["correct"], c["uncertain"], c["wrong"]))
    A("")
    A("## By evidence basis (what actually carried the call)")
    A("")
    A("| basis | n | correct | uncertain | wrong |")
    A("|---|---|---|---|---|")
    for k, c in sorted(by_basis.items(), key=lambda kv: -sum(kv[1].values())):
        A("| %s | %d | %d | %d | %d |" % (k, sum(c.values()), c["correct"], c["uncertain"], c["wrong"]))
    A("")
    A("## By label type")
    A("")
    A("| label_type | n | correct | uncertain | wrong |")
    A("|---|---|---|---|---|")
    for k, c in sorted(by_type.items(), key=lambda kv: -sum(kv[1].values())):
        A("| %s | %d | %d | %d | %d |" % (k, sum(c.values()), c["correct"], c["uncertain"], c["wrong"]))
    A("")
    A("## By family")
    A("")
    A("| family | n | correct | uncertain | wrong |")
    A("|---|---|---|---|---|")
    for k, c in sorted(by_fam.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        A("| %s | %d | %d | %d | %d |" % (k, sum(c.values()), c["correct"], c["uncertain"], c["wrong"]))
    A("")
    A("## The three wrong calls (verbatim)")
    A("")
    for r in rows:
        if r["verdict"] == "wrong":
            A("* `%s` %s (%s) — assigned **%s**, verbatim `%s`" % (
                r["protein_id"], r["species"], r["family"], r["canonical"], r["verbatim"]))
            A("  - why: %s" % r["reason"])
    A("")
    A("## Findings that matter for the module")
    A("")
    A("1. **Locus labels dominate.** %d/%d sampled calls are positional/size designators"
      % (sum(1 for r in rows if r["label_type"] == "locus"), n))
    A("   (ORF2, P6, 40 kDa, beta V1). They are transferred correctly most of the time but")
    A("   they are not functions; a downstream 'annotated' count that includes them")
    A("   overstates functional coverage.")
    A("2. **Same-isolate self-hits are circular.** Amalgaviridae cases [03]/[04] show A2/A5")
    A("   returning the query's own product string at 100 %. They must be excluded from")
    A("   evidence sets or every such call looks 'confirmed'.")
    A("3. **Label instability within one protein family.** [03] vs [04] are the same")
    A("   RdRp+CP fusion annotated `coat protein` and `ORF1p` respectively; [20] gets P26")
    A("   while its own domain models say p27; [49] gets ORF5 while the family consensus")
    A("   says ORF3. Cluster-majority naming is not stable across a family.")
    hd = by_basis.get("homolog+domain", Counter())
    df = by_basis.get("domain_fam", Counter())
    to = by_basis.get("transfer_only", Counter())
    nn = by_basis.get("none", Counter())
    strong_n = sum(hd.values()) + sum(df.values())
    strong_c = hd["correct"] + df["correct"]
    weak_n = sum(to.values()) + sum(nn.values())
    weak_c = to["correct"] + nn["correct"]
    A("4. **Evidence kind, not confidence label, predicts correctness.** Calls carried by a")
    A("   named homolog or a Pfam/VOG domain family were %d/%d correct; calls carried only"
      % (strong_c, strong_n))
    A("   by the cluster string or nothing at all were %d/%d correct and %d unverifiable."
      % (weak_c, weak_n, to["uncertain"] + nn["uncertain"]))
    A("   The cascade already stores `function_confidence`, but it labels both kinds")
    A("   'high' - the confidence field should be derived from the evidence kind.")
    A("5. **`species_sibling` is the weakest source and the most confidently labelled.**")
    ss = by_src.get("species_sibling", Counter())
    A("   %d/%d correct (%d wrong, %d uncertain) while the cascade assigns it confidence"
      % (ss["correct"], sum(ss.values()), ss["wrong"], ss["uncertain"]))
    A("   'high'. It is used in only 3 of the 50 sampled calls but it produces the single")
    A("   worst failure (a movement-protein call contradicted by both the family consensus")
    A("   and the capsid domain family).")
    A("")
    with open(MD, "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(lines) + "\n")

    print("sampled %d | correct %d (%.1f%%) | uncertain %d (%.1f%%) | wrong %d (%.1f%%)"
          % (n, cnt["correct"], 100 * acc, cnt["uncertain"],
             100 * cnt["uncertain"] / n, cnt["wrong"], 100 * cnt["wrong"] / n))
    print("precision excl. unsure %.1f%% (n=%d) | function-label precision %.1f%%"
          % (100 * prec, decided, 100 * fn_prec))
    print("by source:", {k: dict(v) for k, v in by_src.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
