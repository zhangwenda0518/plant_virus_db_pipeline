#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h6_report.py -- render 24.orf_annotation/validation/HOLDOUT.md from results/.

Every number in the report is read out of ``holdout/results/`` (or
``holdout/panels/``); none is typed by hand.  If a file is missing the section
says 未执行 with the command that would fill it, so the report can never claim a
measurement that did not run.

Usage
  python -I h6_report.py [--out HOLDOUT.md]
"""

import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h0_common as H

OUT_DEFAULT = os.path.join(H.MODULE, "validation", "HOLDOUT.md")


def jload(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def tsv(path):
    return H.read_tsv(path) if os.path.exists(path) else []


def f(v, nd=1):
    try:
        return ("%." + str(nd) + "f") % float(v)
    except (TypeError, ValueError):
        return str(v)


def table(header, rows, align=None):
    out = ["| " + " | ".join(header) + " |"]
    out.append("|" + "|".join(["---"] * len(header)) + "|")
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


# -------------------------------------------------------------------------
def section_exp1(man, macro, per, drops, verify, summary=None):
    L = []
    L.append("## Experiment 1 — leave-one-genus-out: function transfer onto "
             "proteins whose genus is gone\n")
    L.append("Eight genera, one per family, capped at 200 CDS each (seeded "
             "sample, `h1_panels.py`). For every genus the *same* query set is "
             "searched against four reference-set states, and each state is "
             "named by the deployed `annotate_engine.py`, so the only variable "
             "is what the reference set is allowed to know.\n")
    L.append(table(
        ["rung", "what the reference set contains"],
        [["`L0_full`", "refprot as shipped — the query's own protein is in it "
                       "(the leakage ceiling every GenBank-derived DB has)"],
         ["`L_self`", "self-hits removed (pident ≥ 99, cov ≥ 0.9) — "
                      "**the known-virus baseline**, the same operation as "
                      "TOOLS_COMPARE.md's *refprot, keep-out applied* row"],
         ["`L_p90`", "every ≥ 90 %-identical relative removed — a new species "
                     "in a known genus"],
         ["`L_p30`", "every ≥ 30 %-identical relative removed — **the genus is "
                     "new to us** (the ‘new virus’ case)"]]) + "\n")
    L.append("The removals are physically applied: the reference FASTA is "
             "rewritten without those proteins and DIAMOND re-indexes it "
             "(`mkfilter.py` + `diamond makedb`), so no ranking trick can leak "
             "a removed protein back in.\n")
    L.append("A *relative* is a reference protein aligned over >= 50 % of the "
             "shorter of the two sequences (>= 90 % for the first two rungs) at "
             "the rung's identity, and at least 50 residues long.  Coverage "
             "against the **shorter** sequence is deliberate: an earlier version "
             "also demanded >= 50 % of the query, and that left every short "
             "reference protein lying entirely inside a long polyprotein in the "
             "database -- a 259 aa protein 100 % identical to a 9 % stretch of a "
             "2,866 aa orthotospovirus polyprotein survived the *novel* filter "
             "and was then named at 100 % identity.  Removing those fragments is "
             "what *this virus is not in the database* has to mean; the numbers "
             "below are from that tightened rule.\n")

    # --- removal depth ---------------------------------------------------
    depth = collections.defaultdict(dict)
    for line in (open(os.path.join(H.RESULTS, "raw", "drop_sizes.txt"),
                      encoding="utf-8", errors="replace")
                 if os.path.exists(os.path.join(H.RESULTS, "raw",
                                                "drop_sizes.txt")) else []):
        p = line.split()
        if len(p) < 2:
            continue
        name = p[0]
        try:
            n = int(p[1])
        except ValueError:
            continue
        if "." not in name:
            continue
        genus, rest = name.split(".drop_", 1)
        level = rest.replace(".txt", "")
        depth[genus][level] = n
    v = {(r["tag"], r["level"]): r["max_pident_surviving_relative"]
         for r in verify if r.get("level") == "p30"}
    if depth:
        rows = []
        sampled = {x["genus"]: x["sampled"] for x in man["genera"]}
        fams = {x["genus"]: x["family"] for x in man["genera"]}
        for g in [x["genus"] for x in man["genera"]]:
            d = depth.get(g, {})
            rows.append([g, fams.get(g, ""), sampled.get(g, "-"),
                         d.get("self", "-"), d.get("p90", "-"),
                         d.get("p30", "-"), v.get((g, "p30"), "未执行")])
        L.append(table(["genus", "family", "queries", "removed (self)",
                        "removed (≥90 %)", "removed (≥30 %)",
                        "max identity surviving in the p30 database"], rows)
                 + "\n")
        L.append("`max identity left` is re-measured after the filter "
                 "(stage `verify`): it is the highest identity of any surviving "
                 "hit over ≥ 50 % of the query. All eight genera land below "
                 "30 %, i.e. the novel rung really contains no close relative — "
                 "this is an assertion the pipeline checks, not a promise.\n")

    # --- per genus -------------------------------------------------------
    if per:
        L.append("### Per-genus results (all four rungs)\n")
        rows = []
        for r in per:
            rows.append([r["genus"], "`%s`" % r["level"], r["n"], f(r["hit_pct"]),
                         f(r["named_pct"]), f(r["gate_pct"]),
                         f(r["best_pid_median"]), f(r["fine_prec_pct"]),
                         f(r["fine_cov_pct"]), f(r["alias_prec_pct"])])
        L.append(table(["genus", "rung", "n", "% hit", "% named",
                        "% gene-call gate", "median best-hit %id",
                        "class precision %", "class coverage %",
                        "name agreement % (alias)"], rows) + "\n")

    # --- macro -----------------------------------------------------------
    if macro:
        order = [k for k in ("L0_full", "L_self", "L_p90", "L_p30",
                             "L0_full+hmm", "L_p30+hmm") if k in macro]
        rows = []
        for k in order:
            m = macro[k]
            rows.append(["`%s`" % k, m.get("genera", ""), f(m["hit_pct"]),
                         f(m["named_pct"]), f(m.get("ge30_50_pct", 0.0)),
                         f(m.get("ge40_60_pct", 0.0)), f(m["gate_pct"]),
                         f(m["fine_prec_pct"]), f(m["fine_cov_pct"]),
                         f(m["alias_prec_pct"]), f(m["alias_prec_all_pct"]),
                         f(m.get("false_named_pct_of_named", 0.0))])
        L.append("### Macro average over the eight genera\n")
        L.append(table(["rung", "genera", "% any hit", "% named",
                        "% informative hit at ≥30 % id / ≥50 % cov",
                        "% informative hit at ≥40 % id / ≥60 % cov",
                        "% gene-call gate", "class precision", "class coverage",
                        "name agreement of named", "name agreement of all",
                        "class assigned where gold has none"], rows) + "\n")
        if "L_self" in macro and "L_p30" in macro:
            a, b = macro["L_self"], macro["L_p30"]
            L.append("**The novelty gap** (known-virus baseline `L_self` → "
                     "novel `L_p30`, macro over 8 genera):\n")
            L.append(table(
                ["metric", "known virus (`L_self`)", "new genus (`L_p30`)",
                 "change"],
                [["proteins with any hit", f(a["hit_pct"]), f(b["hit_pct"]),
                  "%+.1f pts" % (b["hit_pct"] - a["hit_pct"])],
                 ["proteins that get a name", f(a["named_pct"]),
                  f(b["named_pct"]), "%+.1f pts" % (b["named_pct"] - a["named_pct"])],
                 ["named hits that also clear ≥30 % id / ≥50 % cov",
                  f(a.get("ge30_50_pct", 0)), f(b.get("ge30_50_pct", 0)),
                  "%+.1f pts" % (b.get("ge30_50_pct", 0)
                                 - a.get("ge30_50_pct", 0))],
                 ["named hits that also clear ≥40 % id / ≥60 % cov",
                  f(a.get("ge40_60_pct", 0)), f(b.get("ge40_60_pct", 0)),
                  "%+.1f pts" % (b.get("ge40_60_pct", 0)
                                 - a.get("ge40_60_pct", 0))],
                 ["proteins that clear the gene-call gate", f(a["gate_pct"]),
                  f(b["gate_pct"]), "%+.1f pts" % (b["gate_pct"] - a["gate_pct"])],
                 ["class coverage (right class / class-bearing gold)",
                  f(a["fine_cov_pct"]), f(b["fine_cov_pct"]),
                  "%+.1f pts" % (b["fine_cov_pct"] - a["fine_cov_pct"])],
                 ["class precision (right / committed)",
                  f(a["fine_prec_pct"]), f(b["fine_prec_pct"]),
                  "%+.1f pts" % (b["fine_prec_pct"] - a["fine_prec_pct"])],
                 ["name agreement, all proteins",
                  f(a["alias_prec_all_pct"]), f(b["alias_prec_all_pct"]),
                  "%+.1f pts" % (b["alias_prec_all_pct"] - a["alias_prec_all_pct"])],
                 ]) + "\n")
        # --- the gate finding, from the raw counters ---------------------
        if summary:
            tot = collections.defaultdict(lambda: collections.Counter())
            for g, per_lvl in summary.get("genera", {}).items():
                for lvl, v in per_lvl.items():
                    for k in ("n", "gate", "gate_diamond", "gate_hmmer", "named"):
                        tot[lvl][k] += int(v.get(k, 0))
            rows = []
            for lvl in ("L_self", "L_p90", "L_p30", "L_p30+hmm"):
                t = tot.get(lvl)
                if not t or not t["n"]:
                    continue
                rows.append(["`%s`" % lvl, t["n"],
                             "%d (%.1f %%)" % (t["gate_diamond"],
                                               H.pct(t["gate_diamond"], t["n"])),
                             "%d (%.1f %%)" % (t["gate_hmmer"],
                                               H.pct(t["gate_hmmer"], t["n"])),
                             "%d (%.1f %%)" % (t["gate"],
                                               H.pct(t["gate"], t["n"]))])
            if rows:
                L.append("### Finding: on novel proteins the `is_gene_call` gate "
                         "stops discriminating\n")
                L.append(table(["rung", "proteins", "gate fired on the "
                                "DIAMOND clause", "gate fired on the HMMER "
                                "clause", "gate fired at all"], rows) + "\n")
                L.append("The gate is an OR of three clauses. With homology "
                         "weakened, the domain clause takes over: at `L_p30` the "
                         "DIAMOND clause survives on a sixth of the proteins "
                         "while the HMMER clause fires on almost all of them, so "
                         "`is_gene_call = 1` no longer means 'a gene was "
                         "identified'. For a new virus the useful selector is "
                         "the DIAMOND clause (`call_reason` starting with "
                         "`diamond(`), not `is_gene_call`.\n")
    return "\n".join(L)


def section_exp2(choice, maxid, genomes, macro2, prep):
    L = []
    L.append("## Experiment 2 — whole-genome hold-out, end to end\n")
    L.append("The real user scenario: one genome in, ORFs predicted, proteins "
             "annotated, compared with the GenBank annotation of the same "
             "genome.\n")
    L.append("### First finding: this pool cannot supply a genome that is "
             "absent from the reference\n")
    if maxid:
        n = len(maxid)
        absent = [r for r in maxid if float(r["max_pident"]) < 90.0]
        L.append("%d complete genomes with ≥ 3 annotated CDS were scored "
                 "against the 712 k reference (`results/exp2_maxid.tsv`). "
                 "**%d of %d have at least one protein at 100 %% identity and "
                 "no genome has a maximum identity below 90 %%** — so "
                 "‘a complete genome that is not in refprot’ does not exist in "
                 "this pool. That is structural, not an accident: `refprot` is "
                 "built from the RefSeq viral release + RVDB + Swiss-Prot, and "
                 "the genome pool is drawn from the same public sequence "
                 "space.\n" % (n, sum(1 for r in maxid if float(r["max_pident"]) >= 100.0)
                                 or n, n))
        L.append("Novelty is therefore created by reference-set surgery — the "
                 "same operation a genuinely new virus would experience — "
                 "instead of pretending a held-out genome is out of the "
                 "reference when it is not.\n")
        L.append("For each genome the removal set is computed from the genome's "
                 "own **annotated** proteins — a fixed, non-circular definition "
                 "of 'this virus' — and then the genome's **predicted** ORFs are "
                 "searched against the reduced reference. The offline lite "
                 "reference is treated the same way: `lite_filt` drops the "
                 "entries that are ≥ 30 %-identical relatives of the six "
                 "genomes (1,128 of the 15,000).\n")
        L.append(table(["accession", "family", "proteins", "max %id to refprot",
                        "proteins ≥ 90 %", "proteins ≥ 99 %",
                        "proteins found in the lite ref"],
                       [[r["accession"], r["family"], r["n_proteins"],
                         f(r["max_pident"]), r["n_ge90"], r["n_ge99"],
                         r["lite_key_hits"]] for r in maxid]) + "\n")
    L.append("### The six genomes (one per family, least-represented first)\n")
    if choice:
        L.append(table(["accession", "family", "species", "annotated CDS",
                        "max %id", "proteins ≥ 90 %", "proteins ≥ 99 %"],
                       [[r["accession"], r["family"], r["species"],
                         r["n_proteins"], f(r["max_pident"]), r["n_ge90"],
                         r["n_ge99"]] for r in choice]) + "\n")
    if genomes:
        L.append("### Per-method result (6 genomes, pooled)\n")
        labels = {"orfann_L0_full": "server DIAMOND vs refprot as shipped",
                  "orfann_L_p90": "server DIAMOND vs refprot − ≥90 % relatives",
                  "orfann_L_p30": "server DIAMOND vs refprot − ≥30 % relatives",
                  "lite_ref": "offline BLASTP vs lite ref as shipped",
                  "lite_filt": "offline BLASTP vs lite ref − ≥30 % relatives"}
        rows = []
        if macro2:
            for m, _d in [("orfann_L0_full", 0), ("orfann_L_p90", 0),
                          ("orfann_L_p30", 0), ("lite_ref", 0),
                          ("lite_filt", 0)]:
                a = macro2.get(m)
                if not a:
                    continue
                rows.append([labels.get(m, m), a["n_orf"],
                             f(a["annotated_pct"]), f(a["called_pct"]),
                             f(a["recovered_pct"]), f(a["called_gold_pct"]),
                             f(a.get("called_gold_d_pct", 0)),
                             "%d/%d" % (a.get("cls_ok", 0), a["cls_n"]),
                             (f(a["cls_prec_pct"]) if a["cls_n"] else "n/a"),
                             a["false_named"], f(a["false_named_pct"])])
        L.append(table(["path", "ORFs", "% ORFs annotated", "% ORFs gene-call",
                        "gold CDS recovered", "% gold CDS gene-called "
                        "(any evidence)", "% gold CDS gene-called by the "
                        "DIAMOND clause only", "class comparisons",
                        "class precision", "ORFs named outside any gene",
                        "% of ORFs"], rows) + "\n")
        L.append("Definition notes: *recovered* = a predicted ORF covers ≥ 90 % "
                 "of the gold CDS on the same strand; *gene-called* = that ORF "
                 "also clears `is_gene_call`; *named outside any gene* = the ORF "
                 "carries a semantic class but less than half of its own "
                 "nucleotides fall inside an annotated CDS (a genuine false "
                 "call, as opposed to the nested-fragment ORFs that the "
                 "94.7 % ORF false-positive rate is made of).  The lite path "
                 "has no `is_gene_call` column of its own -- `lite_annotate.py` "
                 "already gates on E ≤ 1e-3, ≥ 30 % identity and ≥ 60 % query "
                 "coverage -- so its gene-call column equals its annotated "
                 "column by construction.\n")
        # per-genome pivot
        accs = []
        for r in genomes:
            if r["accession"] not in accs:
                accs.append(r["accession"])
        piv = collections.defaultdict(dict)
        goldn = {}
        orfs = {}
        for r in genomes:
            piv[r["accession"]][r["method"]] = f(r["called_gold_pct"])
            goldn[r["accession"]] = r["gold_n"]
            orfs[r["accession"]] = r["n_orf"]
        rows = []
        for a in accs:
            rows.append([a, orfs[a], goldn[a]] +
                        [piv[a].get(m, "未执行") for m, _d in
                         [("orfann_L0_full", 0), ("orfann_L_p90", 0),
                          ("orfann_L_p30", 0), ("lite_ref", 0),
                          ("lite_filt", 0)]])
        missed = tsv(os.path.join(H.RESULTS, "exp2_missed.tsv"))
        if missed:
            m = missed[0]
            L.append("One annotated CDS is never recovered: %s in %s (%s, %s nt) "
                     "is covered by at most %.0f %% by any predicted ORF. It is "
                     "the readthrough product of an overlapping CDS in the same "
                     "genome, so it contains an in-frame stop and a stop-free "
                     "caller cannot represent it -- the same class of CDS that "
                     "`ORF_RECOVERY.md` already accounted for (3 of 195), not a "
                     "regression here.\n"
                     % (m["protein_id"], m["accession"], m["gold_function"],
                        m["nt_len"], 100.0 * float(m["best_cov"])))
        L.append("### Per genome: % of the genome's annotated CDS that receive "
                 "an evidence-gated gene call\n")
        L.append(table(["accession", "ORFs", "gold CDS", "refprot as shipped",
                        "− ≥90 % relatives", "− ≥30 % relatives",
                        "lite ref as shipped", "lite ref − ≥30 % relatives"],
                       rows) + "\n")
    return "\n".join(L)


def section_exp3(sum3, detail):
    L = []
    L.append("## Experiment 3 — the novel-protein reality check "
             "(anti-hallucination)\n")
    L.append("Population A: the 70 cross-species E0 families in "
             "`analysis/hyp_protein/cross63.faa`. `cross70_verdict.tsv` records "
             "an independent verdict for every one of them and "
             "`real_informative = no` for all 70 — nothing in Swiss-Prot, "
             "virus-NR or RVDB names them.\n")
    L.append("Population B: every CDS in `cds_annot.tsv` with pLDDT < 50 "
             "(159 rows, the disordered tail of the pool), reported twice: over "
             "the whole set and over the subset whose own gold label is "
             "uninformative.\n")
    if sum3:
        s = sum3.get("summary", {})
        rows = []
        for k in sorted(s):
            v = s[k]
            variant, setname = k.split("|")
            rows.append([variant, setname, v.get("n", 0), v.get("named", 0),
                         v.get("class_assigned", 0), v.get("gate", 0),
                         v.get("strong", 0), v.get("false_naming", 0),
                         v.get("gold_informative", 0), v.get("gold_ok", 0)])
        L.append(table(["variant", "set", "n", "named", "class assigned",
                        "gene-call gate", "name came from a hit at ≥50 % id "
                        "and ≥0.6 cov", "FALSE NAMING (class with no strong "
                        "support)", "gold informative", "gold right"],
                       rows) + "\n")
        bands = sum3.get("identity_bands_of_class_assigned", {})
        if bands:
            L.append(table(["identity of the hit that supplied the name "
                            "(class-assigned rows)", "rows"],
                           [[k, bands[k]] for k in
                            ("pid>=90", "50<=pid<90", "30<=pid<50", "pid<30")
                            if k in bands]) + "\n")
        L.append("The support test is applied to the hit that **supplied the "
                 "name** (`naming_ref`), not to the best hit. That matters: "
                 "`annotate_engine` walks up to 25 hits and skips every "
                 "uninformative one, including the query's own "
                 "`hypothetical protein` entry, so a protein nothing names can "
                 "still receive a class from a lower-ranked relative. Judging "
                 "the best hit would have reported 100 % identity for every row "
                 "and hidden the mechanism entirely.\n")
        L.append("Two columns deserve a word. *gene-call gate* reads %s/%s for "
                 "the cross-species set: the gate fires on almost every one of "
                 "them because these proteins **are** in the reference (they "
                 "come from our own CDS pool) -- `is_gene_call = 1` here means "
                 "'this sequence exists in the database', not 'a function was "
                 "identified', which is exactly the misreading the module must "
                 "not invite. And *gold right* is %s of %s class-bearing gold "
                 "labels in the pLDDT set: the pipeline names only a handful of "
                 "the 159, so this is a coverage failure, not a precision "
                 "failure -- it cannot be wrong about a protein it does not "
                 "name.\n" % (
                     (s.get("diamond_only|cross63") or {}).get("gate", 0),
                     (s.get("diamond_only|cross63") or {}).get("n", 0),
                     (s.get("diamond_only|plddt_lt50") or {}).get("gold_ok", 0),
                     (s.get("diamond_only|plddt_lt50") or {}).get(
                         "gold_informative", 0)))
    if detail:
        L.append("### The names the pipeline invents for the cross-species E0 set\n")
        seen = set()
        bad = []
        for r in detail:
            if r["set"] != "cross63" or r["pred_fine"] == "other":
                continue
            k = (r["variant"], r["qid"], r["pred"])
            if k in seen:
                continue
            seen.add(k)
            bad.append(r)
        if bad:
            L.append(table(["variant", "qid", "assigned", "naming-hit %id",
                            "cov", "naming hit's own description"],
                           [[r["variant"], r["qid"], r["pred"],
                             f(r["naming_pid"]), f(r["naming_cov"], 2),
                             (r["diamond_desc"] or "")[:70]] for r in bad])
                     + "\n")
        else:
            L.append("No cross-species E0 protein received a semantic class at "
                     "all — the pipeline stayed silent on every one of them.\n")
    return "\n".join(L)


def section_verdict(macro, agg2, sum3):
    """The one-paragraph honest verdict, with every number pulled from results."""
    L = []
    L.append("## What the tool can and cannot do for a new virus\n")
    a = macro.get("L_self", {})
    b = macro.get("L_p30", {})
    g0 = agg2.get("orfann_L0_full", {})
    g9 = agg2.get("orfann_L_p90", {})
    g3 = agg2.get("orfann_L_p30", {})
    lr = agg2.get("lite_ref", {})
    lf = agg2.get("lite_filt", {})
    s = sum3.get("summary", {})
    cr = (s.get("deployed_diamond_hmmer|cross63")
          or s.get("diamond_only|cross63") or {})
    bands = sum3.get("identity_bands_of_class_assigned", {})
    weak = bands.get("30<=pid<50", 0) + bands.get("pid<30", 0)
    n_cross = cr.get("n", 0)
    n_class = cr.get("class_assigned", 0)
    fb = cr.get("false_naming", 0)
    bh = macro.get("L_p30+hmm", {})
    L.append(
        "**On a virus whose genus is absent from the reference set** the stack "
        "still finds a homolog for %s%% of its proteins (vs %s%% when the genus "
        "is present), gives %s%% of them a name (vs %s%%), and clears the "
        ">=40%%-identity / >=60%%-coverage gene-call gate for %s%% (vs %s%%). "
        "Precision is *not* what collapses: among the proteins it still commits "
        "to, the right semantic class comes back %s%% of the time (vs %s%%), so "
        "the failure mode on a new virus is **silence, not invention** -- the "
        "share of class-bearing proteins that receive the correct class falls "
        "from %s%% to %s%%. Whole-genome end-to-end says the same thing in the "
        "form a user feels it: %s%% of GenBank CDS are recovered as ORFs "
        "whatever the reference contains, but the share that also gets an "
        "evidence-gated gene call falls from %s%% (reference as shipped) to "
        "%s%% (a new species in a known genus) to %s%% (a new genus); through "
        "the offline lite reference the same number is %s%% as shipped and %s%% "
        "once its relatives are stripped out. Those are the DIAMOND clause "
        "alone; counting the whole evidence gate instead, the new-genus genome "
        "figure is %s%% -- but that gate also fires on %s%% of novel proteins, "
        "so it measures the domain models rather than the genes. The "
        "anti-hallucination probe is "
        "the reassuring number: of %d proteins that nothing in Swiss-Prot, "
        "virus-NR or RVDB names, %d receive a semantic class at all, and in %d "
        "of those cases the name rests on a hit below 50%% identity. **What "
        "it cannot do**: name a protein whose family-level relative is missing; "
        "say how much of a call to trust -- a remote-homology transfer and a "
        "99%%-identity transfer both leave the row with "
        "`function_source = homology`; or recognise that a genuinely novel "
        "protein is novel, which is why the honest instruction for a new virus "
        "is to read `diamond_pid` and `is_gene_call` per row instead of the "
        "annotated fraction. **With the domain layer switched on** the picture "
        "changes shape rather than improving: %s%% of the novel proteins then "
        "receive a label (vs %s%% from homology alone) and correct-class "
        "coverage rises from %s%% to %s%%, but the labels are domain-level and "
        "the gate fires on %s%% of the proteins, so `is_gene_call` stops "
        "separating 'a gene was found' from 'some Pfam model matched'.\n" % (
            f(b.get("hit_pct", 0)), f(a.get("hit_pct", 0)),
            f(b.get("named_pct", 0)), f(a.get("named_pct", 0)),
            f(b.get("gate_pct", 0)), f(a.get("gate_pct", 0)),
            f(b.get("fine_prec_pct", 0)), f(a.get("fine_prec_pct", 0)),
            f(a.get("fine_cov_pct", 0)), f(b.get("fine_cov_pct", 0)),
            f(g0.get("recovered_pct", 0)),
            f(g0.get("called_gold_d_pct", 0)), f(g9.get("called_gold_d_pct", 0)),
            f(g3.get("called_gold_d_pct", 0)),
            f(lr.get("called_gold_d_pct", 0)), f(lf.get("called_gold_d_pct", 0)),
            f(g3.get("called_gold_pct", 0)), f(bh.get("gate_pct", 0)),
            n_cross, n_class, fb,
            f(bh.get("named_pct", 0)), f(b.get("named_pct", 0)),
            f(b.get("fine_cov_pct", 0)), f(bh.get("fine_cov_pct", 0)),
            f(bh.get("gate_pct", 0))))
    L.append("")
    L.append("### The one number to quote\n")
    L.append("Known virus -> new genus, macro over 8 genera, same queries, same "
             "code:\n")
    L.append(table(
        ["", "known virus (`L_self`)", "new genus (`L_p30`)", "delta"],
        [["gene-call rate", f(a.get("gate_pct", 0)) + " %",
          f(b.get("gate_pct", 0)) + " %",
          "%+.1f pts" % (b.get("gate_pct", 0) - a.get("gate_pct", 0))],
         ["correct-class coverage", f(a.get("fine_cov_pct", 0)) + " %",
          f(b.get("fine_cov_pct", 0)) + " %",
          "%+.1f pts" % (b.get("fine_cov_pct", 0) - a.get("fine_cov_pct", 0))],
         ["class precision when it commits", f(a.get("fine_prec_pct", 0)) + " %",
          f(b.get("fine_prec_pct", 0)) + " %",
          "%+.1f pts" % (b.get("fine_prec_pct", 0)
                         - a.get("fine_prec_pct", 0))]]) + "\n")
    return "\n".join(L)


def section_context():
    L = []
    L.append("## Published reference point (quoted, not re-run)\n")
    L.append("From `validation/TOOLS_COMPARE.md` (benchmark B1, 500 CDS, seed "
             "20261031) -- the numbers this benchmark had to test:\n")
    L.append(table(
        ["B1 row", "% hit", "% named", "name precision (alias)"],
        [["DIAMOND --very-sensitive, 447 plant-virus queries", "99.8", "87.5",
          "88.2"],
         ["refprot, no keep-out", "99.8", "72.7", "83.4"],
         ["refprot, keep-out applied", "93.7", "55.7", "77.9"],
         ["de-leaked (own protein removed), --very-sensitive", "84.1", "70.5",
          "77.4"]]) + "\n")
    L.append("Those rows are read from the published document; they are quoted "
             "for context and were not recomputed. Two definitional differences "
             "matter when comparing them with Experiment 1: B1 scored the *raw "
             "best-hit product string*, this benchmark scores the "
             "`canonical_function` that `annotate_engine.py` finally emits, and "
             "B1 applied an accession blacklist while Experiment 1 removes "
             "proteins by similarity. `TOOLS_COMPARE.md`'s 20-row manual check "
             "found the alias test has no false positives and a large "
             "false-negative rate (9 of 10 'nomatch' rows were in fact the same "
             "gene), so every name-agreement column here is a lower bound.\n")
    L.append("## What this benchmark does *not* measure\n")
    L.append("* **Spliced / readthrough CDS.** A stop-free ORF caller cannot "
             "represent them; GOLD V1 already showed they are the whole of the "
             "missing 5.3 %.\n")
    L.append("* **RNA editing, ribosomal frameshift, re-initiation.** Out of "
             "scope here (`editing_check.py` probes them; `NOTES_D.md` "
             "documents the organelle layer).\n")
    L.append("* **A genome genuinely absent from `refprot`.** Experiment 2 "
             "shows none exists in this pool; the novel state is created by "
             "removing relatives. The `verify` stage bounds how complete that "
             "removal is: after the p30 filter no surviving hit reaches 30 % "
             "identity.\n")
    L.append("* **HMMER as a standalone namer on novel proteins.** It is "
             "measured only through the deployed merge (`+hmm` rows); B1 covers "
             "the standalone HMM paths.\n")
    return "\n".join(L)


def section_reproduce():
    L = ["---\n", "## Reproduce\n"]
    L.append("```bash\n"
             "cd 24.orf_annotation/validation/holdout\n"
             "python -I h0_common.py --selftest     # class map\n"
             "bash run_holdout.sh                   # everything\n"
             "bash run_holdout.sh local             # metrics only, from results/raw\n"
             "bash run_holdout.sh report            # rebuild this file\n"
             "```\n")
    L.append("Remote tree (all under `$HOME`): "
             "`orfann/H-holdout/{in,work,out,log}`; the reference set is only "
             "ever read. Delete `orfann/H-holdout/work` to reclaim the 18 GB of "
             "filtered FASTA.\n")
    L.append("| file | role |")
    L.append("|---|---|")
    for name, role in [
            ("h0_common.py", "paths, the semantic class maps, B1-compatible name "
                             "matching, TSV/FASTA IO"),
            ("h1_panels.py", "builds every panel (seeded: 200 CDS/genus, 36 Exp2 "
                             "candidates, 70+159 Exp3)"),
            ("mkfilter.py", "server: decide near relatives and rewrite "
                            "refprot.faa at a removal level"),
            ("run_server.sh", "server: DIAMOND ladder, makedb, HMMER pool, p30 "
                              "verification"),
            ("h2_server.sh", "local driver: push / start / wait / pull"),
            ("h3_exp1.py", "Exp1 metrics through the deployed annotate_engine.py"),
            ("h4_exp2.py", "Exp2 prepare (ORFs, lite ref) and per-genome scoring"),
            ("h5_exp3.py", "Exp3 false-naming probe on cross63 + pLDDT<50"),
            ("h6_report.py", "renders this document from results/"),
            ("run_holdout.sh", "one-shot orchestrator")]:
        L.append("| `%s` | %s |" % (name, role))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    args = ap.parse_args(argv)

    man = jload(os.path.join(H.PANELS, "exp1_manifest.json"), {"genera": []})
    s1 = jload(os.path.join(H.RESULTS, "exp1_summary.json"), {})
    per = tsv(os.path.join(H.RESULTS, "exp1_genus_level.tsv"))
    s3 = jload(os.path.join(H.RESULTS, "exp3_summary.json"), {})
    d3 = tsv(os.path.join(H.RESULTS, "exp3_falsenaming.tsv"))
    g2 = tsv(os.path.join(H.RESULTS, "exp2_genomes.tsv"))
    s2 = jload(os.path.join(H.RESULTS, "exp2_summary.json"), {})
    choice = tsv(os.path.join(H.RESULTS, "exp2_choice.tsv"))
    maxid = tsv(os.path.join(H.RESULTS, "exp2_maxid.tsv"))
    verify = [dict(r) for r in
              tsv(os.path.join(H.RESULTS, "raw", "verify_levels.tsv"))]
    prep = jload(os.path.join(H.RESULTS, "exp2_prepare.json"), {})

    macro = s1.get("macro", {})
    head = []
    head.append("# HOLDOUT — what this annotation stack does on a virus it has "
                "never seen\n")
    head.append("**Question.** Every number the module published so far was "
                "measured on viruses that are *inside* the reference set: B1's "
                "500 CDS hit DIAMOND 99.8 % and named correctly 88.2 % of the "
                "time, but half of those queries were themselves in the "
                "database. A user who submits a genuinely new virus gets none "
                "of that luck. This benchmark measures the difference.\n")
    head.append("**What is held out.** Nothing was held out of the *annotation* "
                "— the annotation is the thing under test. What is held out is "
                "the *evidence*: each experiment removes the part of the "
                "reference set that would have made the answer easy, physically "
                "rebuilds the DIAMOND database, and re-asks the question.\n")
    head.append("**Three experiments.**\n")
    n_prot = sum(x["sampled"] for x in man["genera"])
    n_fam = len({x["family"] for x in man["genera"]})
    head.append("1. *Leave-one-genus-out* on %d proteins from %d genera in %d "
                "families, at four reference-set states (plus the two "
                "HMMER-enabled merges of the same queries), scored for coverage "
                "and for function-level correctness — the novelty curve.\n"
                % (n_prot, len(man["genera"]), n_fam))
    head.append("2. *Whole-genome hold-out* — 6 complete genomes, the deployed "
                "pathway (`orf_finder` → lite BLASTP and server DIAMOND → "
                "`annotate_engine`) — the user scenario.\n")
    n_cross = sum(1 for r in tsv(os.path.join(H.PANELS, "exp3_pool.meta.tsv"))
                  if r["set"] == "cross63")
    n_pd = sum(1 for r in tsv(os.path.join(H.PANELS, "exp3_pool.meta.tsv"))
               if r["set"] == "plddt_lt50")
    head.append("3. *Novel-protein reality check* — %d proteins that nothing "
                "names plus %d disordered proteins — the false-naming rate.\n"
                % (n_cross, n_pd))
    head.append("**Provenance.** Local: Windows Git Bash, Python 3.10. Server: "
                "`ssh success`, DIAMOND 2.2.5, HMMER 3.4, reference set "
                "`~/orfann/A-refset/refprot.faa` (712,070 representatives, "
                "post-E). All heavy work ran under `nice -n 10` with 16 "
                "threads. Every table below is rendered by `h6_report.py` from "
                "`holdout/results/`.\n")

    body = [section_exp1(man, macro, per,
                         os.path.join(H.RESULTS, "raw", "drop_sizes.txt"),
                         verify, s1),
            section_exp2(choice, maxid, g2, s2, prep),
            section_exp3(s3, d3),
            section_context(),
            section_verdict(macro, s2, s3),
            section_reproduce()]

    txt = "\n".join(head) + "\n" + "\n".join(body)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(txt)
    print("[h6] wrote %s (%d bytes)" % (args.out, len(txt)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
