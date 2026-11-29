#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h3_exp1.py -- EXPERIMENT 1 metrics: leave-one-genus-out function transfer.

Reads the DIAMOND output downloaded by ``h2_server.sh pull`` and scores it with
the *deployed* naming code: ``annotate_engine.py`` is invoked once per
(genus, novelty level) on a synthesised ORF table, so ``canonical_function``,
``is_gene_call`` and ``call_reason`` are produced by exactly the code the
pipeline ships -- not by a re-implementation.

Novelty ladder (one reference set per rung, same queries)

    L0_full   refprot as shipped            -- leakage ceiling (the query's own
                                               protein is in the database)
    L_self    every refprot sequence >=99 % identical over >=90 % of both
              removed                       -- the ordinary keep-out; this is the
                                               "known virus" rung that
                                               TOOLS_COMPARE.md's
                                               "refprot, keep-out applied" row
                                               measured
    L_p90     every >=90 % relative removed  -- "new species, known genus"
    L_p30     every >=30 % relative removed  -- "the genus is new to us"

Definitions (identical to B1 where they overlap, so the numbers are comparable)

    hit      best hit at E <= 1e-5
    named    a hit whose product survives cleanup_title/is_uninformative and
             classifies -- i.e. annotate_engine produced a canonical_function
    gate     is_gene_call == 1 (pident >= 40 and aln/min(qlen,slen) >= 0.6 at
             E <= 1e-5, or a domain at i-Evalue <= 1e-5, or our own CDS at
             >= 95 %/>= 90 %)
    class    semantic class from ``sem_class`` (the 12+other map asked for) and
             ``fine_class`` (adds polyprotein/TrAP/REn/C4/pre-coat/... so the
             denominator is not 5 rows for Badnavirus)
    name prec  B1's ``alias_match`` between the returned canonical_function and
             the gold product -- the large-denominator metric that is directly
             comparable with B1's 88.2 %

Usage
  python -I h3_exp1.py [--raw results/raw] [--out results]
"""

import argparse
import collections
import json
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h0_common as H

REF_LEN_CACHE = {}

LEVELS = [
    ("L0_full", "refprot as shipped (leakage ceiling)"),
    ("L_self", "self-hits removed (known-virus baseline)"),
    ("L_p90", ">=90% relatives removed (new species, known genus)"),
    ("L_p30", ">=30% relatives removed (new genus)"),
]
REFDATA = os.path.join(H.MODULE, "refdata")
REF_DESC = os.path.join(REFDATA, "refprot.desc.tsv")
REF_SOURCE = os.path.join(REFDATA, "refprot.source.tsv")
REF_LEN = os.path.join(REFDATA, "refprot.len.tsv")


def load_gold(genus):
    meta = os.path.join(H.PANELS, "genus_%s.meta.tsv" % genus)
    gold = {}
    for r in H.iter_tsv(meta):
        gf = r["gold_function"] or r["gold_verbatim"]
        gold[r["qid"]] = {
            "function": gf,
            "verbatim": r["gold_verbatim"],
            "coarse": H.sem_class(gf),
            "fine": H.fine_class(gf),
            "locus": int(r["gold_locus"] or 0),
            "aa_len": int(r["aa_len"]),
            "species": r["species"],
        }
    return gold


def write_orf_tsv(path, gold):
    rows = []
    for qid, g in gold.items():
        nt = 3 * g["aa_len"]
        rows.append([qid, qid.split("__")[0], "+", 1, 1, nt, nt, g["aa_len"],
                     "ATG", "TAA", 1])
    H.write_tsv(path, ["orf_id", "genome", "strand", "frame", "start", "end",
                       "nt_len", "aa_len", "start_codon", "stop_codon",
                       "complete"], rows)


def run_engine(diamond_tsv, orf_tsv, out_tsv, orf_faa, domtbl=None):
    cmd = [sys.executable, "-I", H.ANNOTATE_ENGINE,
           "--orf-faa", orf_faa, "--orf-tsv", orf_tsv, "--out", out_tsv,
           "--diamond-tsv", diamond_tsv,
           "--bc-path", H.BC_PATH, "--sign2func", H.SIGN2FUNC,
           "--ref-source", REF_SOURCE, "--ref-desc", REF_DESC,
           "--ref-len", REF_LEN]
    if domtbl:
        cmd += ["--pfam-domtbl", domtbl[0], "--pfam-mode", "scan",
                "--vog-domtbl", domtbl[1], "--vog-mode", "search",
                "--rvdb-domtbl", domtbl[2], "--rvdb-mode", "search"]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        raise SystemExit("annotate_engine failed:\n%s\n%s"
                         % (proc.stdout[-2000:], proc.stderr[-4000:]))
    return proc.stdout


def load_ref_len():
    out = {}
    if not os.path.exists(REF_LEN):
        return out
    with open(REF_LEN, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) >= 2:
                try:
                    out[p[0]] = int(p[1])
                except ValueError:
                    continue
    return out


def identity_bands(diamond_tsv, ref_len):
    """qid -> (best pident, cov) for the hit with the highest bitscore.

    cov = aln / min(qlen, slen) -- the same coverage definition the gene-call
    gate uses.  qlen is recovered from DIAMOND's qcovhsp column.
    """
    best = {}
    with open(diamond_tsv, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) < 9:
                continue
            try:
                qid, sid, pid, aln = p[0], p[1], float(p[2]), int(p[3])
                qcov, scov, bits = float(p[4]), float(p[5]), float(p[7])
            except ValueError:
                continue
            slen = ref_len.get(sid, 0)
            qlen = int(round(aln / (qcov / 100.0))) if qcov > 0 else 0
            if slen and qlen:
                cov = min(1.0, aln / float(min(qlen, slen)))
            else:
                cov = max(qcov, scov) / 100.0
            cur = best.get(qid)
            if cur is None or bits > cur[0]:
                best[qid] = (bits, pid, cov)
    return {k: (v[1], v[2]) for k, v in best.items()}


def score_rows(engine_tsv, gold, band=None):
    out = {}
    rows = {}
    for r in H.iter_tsv(engine_tsv):
        rows[r["orf_id"]] = r
    n = len(gold)
    names = []
    for qid, g in gold.items():
        r = rows.get(qid) or {}
        pred = (r.get("canonical_function") or "").strip()
        ev = (r.get("diamond_eval") or "").strip()
        pid = r.get("diamond_pid") or ""
        call = (r.get("is_gene_call") or "0").strip()
        reason = r.get("call_reason") or ""
        names.append({
            "qid": qid, "pred": pred, "gold": g["function"], "hit": bool(ev),
            "pid": float(pid) if pid else None,
            "gate": call == "1",
            "gate_diamond": "diamond(" in reason,
            "gate_hmmer": "hmmer(" in reason,
            "source": r.get("function_source") or "",
            "pred_class": H.sem_class(pred),
            "pred_fine": H.fine_class(pred),
            "gold_class": g["coarse"], "gold_fine": g["fine"],
            "gold_locus": g["locus"],
        })
    hit = sum(1 for x in names if x["hit"])
    named = [x for x in names if x["pred"]]
    gate = sum(1 for x in names if x["gate"])
    gate_d = sum(1 for x in names if x["gate_diamond"])
    gate_h = sum(1 for x in names if x["gate_hmmer"])
    # identity of the best hit, for the novelty-depth column
    pids = [x["pid"] for x in names if x["pid"] is not None]
    # fraction of queries with an *informative* hit that also clears the two
    # identity/coverage bands the brief asks for (named is the informative part)
    band = band or {}
    n_ge30_50 = sum(1 for x in names if x["pred"] and
                    band.get(x["qid"], (0.0, 0.0))[0] >= 30.0 and
                    band.get(x["qid"], (0.0, 0.0))[1] >= 0.5)
    n_ge40_60 = sum(1 for x in names if x["pred"] and
                    band.get(x["qid"], (0.0, 0.0))[0] >= 40.0 and
                    band.get(x["qid"], (0.0, 0.0))[1] >= 0.6)
    # --- coarse class ---------------------------------------------------
    coarse_gold = [x for x in names if x["gold_class"] != "other"]
    coarse_pred = [x for x in coarse_gold if x["pred_class"] != "other"]
    coarse_ok = sum(1 for x in coarse_pred if x["pred_class"] == x["gold_class"])
    # --- fine class -----------------------------------------------------
    fine_gold = [x for x in names if x["gold_fine"] != "other"]
    fine_pred = [x for x in fine_gold if x["pred_fine"] != "other"]
    fine_ok = sum(1 for x in fine_pred if x["pred_fine"] == x["gold_fine"])
    fine_cov = sum(1 for x in fine_gold if x["pred_fine"] == x["gold_fine"])
    # --- name level (B1 alias_match) ------------------------------------
    alias_ok = sum(1 for x in named if H.alias_match(x["pred"], x["gold"]))
    alias_ok_all = sum(1 for x in names if x["pred"] and
                       H.alias_match(x["pred"], x["gold"]))
    # --- false naming: a class is assigned where gold has none ----------
    false_named = sum(1 for x in named if x["gold_fine"] == "other"
                      and x["pred_fine"] != "other")
    out.update({
        "n": n,
        "hit": hit, "hit_pct": H.pct(hit, n),
        "named": len(named), "named_pct": H.pct(len(named), n),
        "gate": gate, "gate_pct": H.pct(gate, n),
        "gate_diamond": gate_d, "gate_hmmer": gate_h,
        "n_ge30_50": n_ge30_50, "n_ge40_60": n_ge40_60,
        "ge30_50_pct": H.pct(n_ge30_50, n), "ge40_60_pct": H.pct(n_ge40_60, n),
        "best_pid_median": round(statistics.median(pids), 1) if pids else 0.0,
        "best_pid_mean": round(statistics.mean(pids), 1) if pids else 0.0,
        "coarse_gold_n": len(coarse_gold),
        "coarse_pred_n": len(coarse_pred),
        "coarse_correct": coarse_ok,
        "coarse_prec_pct": H.pct(coarse_ok, len(coarse_pred)),
        "coarse_cov_pct": H.pct(coarse_ok, len(coarse_gold)),
        "fine_gold_n": len(fine_gold),
        "fine_pred_n": len(fine_pred),
        "fine_correct": fine_ok,
        "fine_cov_all": fine_cov,
        "fine_prec_pct": H.pct(fine_ok, len(fine_pred)),
        "fine_cov_pct": H.pct(fine_ok, len(fine_gold)),
        "fine_covall_pct": H.pct(fine_cov, len(fine_gold)),
        "alias_ok": alias_ok, "alias_prec_pct": H.pct(alias_ok, len(named)),
        "alias_prec_all_pct": H.pct(alias_ok_all, n),
        "gold_locus_n": sum(1 for x in names if x["gold_locus"]),
        "false_named": false_named,
        "false_named_pct_of_named": H.pct(false_named, len(named)),
        "rows": names,
    })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(H.RESULTS, "raw"))
    ap.add_argument("--out", default=H.RESULTS)
    ap.add_argument("--domtbl", action="store_true",
                    help="also score the DIAMOND+HMMER (deployed) path")
    args = ap.parse_args(argv)

    manifest = json.load(open(os.path.join(H.PANELS, "exp1_manifest.json"),
                             encoding="utf-8"))
    genera = [g["genus"] for g in manifest["genera"]]
    os.makedirs(args.out, exist_ok=True)
    work = os.path.join(args.out, "engine")
    os.makedirs(work, exist_ok=True)

    REF_LEN_CACHE.clear()
    REF_LEN_CACHE.update(load_ref_len())
    table, detail, summary = [], [], {"genera": {}, "levels": dict(LEVELS)}
    for genus in genera:
        gold = load_gold(genus)
        orf_tsv = os.path.join(work, "%s.orfs.tsv" % genus)
        orf_faa = os.path.join(H.PANELS, "genus_%s.faa" % genus)
        write_orf_tsv(orf_tsv, gold)
        per = {}
        for level, desc in LEVELS:
            d_tsv = os.path.join(args.raw, "%s.%s.diamond.tsv" % (genus, level))
            if not os.path.exists(d_tsv):
                print("[h3] MISSING %s" % d_tsv, file=sys.stderr)
                continue
            out_tsv = os.path.join(work, "%s.%s.annot.tsv" % (genus, level))
            run_engine(d_tsv, orf_tsv, out_tsv, orf_faa)
            s = score_rows(out_tsv, gold,
                           band=identity_bands(d_tsv, REF_LEN_CACHE))
            per[level] = s
            table.append([genus, level, s["n"], s["hit_pct"], s["named_pct"],
                          s["gate_pct"], s["best_pid_median"],
                          s["coarse_gold_n"], s["coarse_prec_pct"],
                          s["coarse_cov_pct"], s["fine_gold_n"],
                          s["fine_prec_pct"], s["fine_cov_pct"],
                          s["alias_prec_pct"], s["false_named_pct_of_named"],
                          s["ge30_50_pct"], s["ge40_60_pct"]])
            for x in s["rows"]:
                detail.append([genus, level, x["qid"], x["gold"], x["gold_fine"],
                               x["pred"], x["pred_fine"], x["hit"],
                               x["pid"] if x["pid"] is not None else "",
                               x["gate"], x["gate_diamond"], x["gate_hmmer"],
                               int(bool(x["pred"]) and
                                   H.alias_match(x["pred"], x["gold"])),
                               x["gold_locus"]])
            print("[h3] %-16s %-8s hit=%5.1f named=%5.1f gate=%5.1f "
                  "fine_prec=%5.1f fine_cov=%5.1f alias=%5.1f (n=%d)"
                  % (genus, level, s["hit_pct"], s["named_pct"], s["gate_pct"],
                     s["fine_prec_pct"], s["fine_cov_pct"],
                     s["alias_prec_pct"], s["n"]), file=sys.stderr)
        # the deployed DIAMOND+HMMER merge, at the two informative ends
        if args.domtbl:
            dt = (os.path.join(args.raw, "exp1.pfam.domtbl"),
                  os.path.join(args.raw, "exp1.vog.domtbl"),
                  os.path.join(args.raw, "exp1.rvdb.domtbl"))
            if all(os.path.exists(p) for p in dt):
                for level in ("L0_full", "L_p30"):
                    d_tsv = os.path.join(args.raw,
                                         "%s.%s.diamond.tsv" % (genus, level))
                    if not os.path.exists(d_tsv):
                        continue
                    out_tsv = os.path.join(
                        work, "%s.%s.annot_hmm.tsv" % (genus, level))
                    run_engine(d_tsv, orf_tsv, out_tsv, orf_faa, domtbl=dt)
                    s = score_rows(out_tsv, gold,
                                   band=identity_bands(d_tsv, REF_LEN_CACHE))
                    per[level + "+hmm"] = s
                    table.append([genus, level + "+hmm", s["n"], s["hit_pct"],
                                  s["named_pct"], s["gate_pct"],
                                  s["best_pid_median"], s["coarse_gold_n"],
                                  s["coarse_prec_pct"], s["coarse_cov_pct"],
                                  s["fine_gold_n"], s["fine_prec_pct"],
                                  s["fine_cov_pct"], s["alias_prec_pct"],
                                  s["false_named_pct_of_named"],
                                  s["ge30_50_pct"], s["ge40_60_pct"]])
                    for x in s["rows"]:
                        detail.append([genus, level + "+hmm", x["qid"],
                                       x["gold"], x["gold_fine"], x["pred"],
                                       x["pred_fine"], x["hit"],
                                       x["pid"] if x["pid"] is not None else "",
                                       x["gate"], x["gate_diamond"],
                                       x["gate_hmmer"],
                                       int(bool(x["pred"]) and
                                           H.alias_match(x["pred"], x["gold"])),
                                       x["gold_locus"]])
                    print("[h3] %-16s %-12s hit=%5.1f named=%5.1f gate=%5.1f "
                          "fine_prec=%5.1f alias=%5.1f"
                          % (genus, level + "+hmm", s["hit_pct"],
                             s["named_pct"], s["gate_pct"],
                             s["fine_prec_pct"], s["alias_prec_pct"]),
                          file=sys.stderr)
        summary["genera"][genus] = {
            k: {kk: vv for kk, vv in v.items() if kk != "rows"}
            for k, v in per.items()}

    H.write_tsv(os.path.join(args.out, "exp1_genus_level.tsv"),
                ["genus", "level", "n", "hit_pct", "named_pct", "gate_pct",
                 "best_pid_median", "coarse_gold_n", "coarse_prec_pct",
                 "coarse_cov_pct", "fine_gold_n", "fine_prec_pct",
                 "fine_cov_pct", "alias_prec_pct", "false_named_pct_of_named",
                 "ge30_50_pct", "ge40_60_pct"],
                table)
    H.write_tsv(os.path.join(args.out, "exp1_detail.tsv"),
                ["genus", "level", "qid", "gold", "gold_fine", "pred",
                 "pred_fine", "hit", "best_pid", "gate", "gate_diamond",
                 "gate_hmmer", "alias_match", "gold_locus"], detail)
    # macro averages over genera for the headline table
    macro = {}
    for level in [l for l, _d in LEVELS] + ["L0_full+hmm", "L_p30+hmm"]:
        gs = [g for g in summary["genera"] if level in summary["genera"][g]]
        if not gs:
            continue
        keys = ["hit_pct", "named_pct", "gate_pct", "fine_prec_pct",
                "fine_cov_pct", "coarse_prec_pct", "coarse_cov_pct",
                "alias_prec_pct", "alias_prec_all_pct", "false_named_pct_of_named",
                "ge30_50_pct", "ge40_60_pct"]
        macro[level] = {k: round(statistics.mean(
            summary["genera"][g][level][k] for g in gs), 1) for k in keys}
        macro[level]["genera"] = len(gs)
    summary["macro"] = macro
    H.write_json(os.path.join(args.out, "exp1_summary.json"), summary)
    print("[h3] wrote exp1_genus_level.tsv / exp1_detail.tsv / exp1_summary.json",
          file=sys.stderr)
    for level in macro:
        m = macro[level]
        print("  MACRO %-12s hit=%5.1f named=%5.1f ge30/50=%5.1f ge40/60=%5.1f "
              "gate=%5.1f fine_prec=%5.1f fine_cov=%5.1f alias=%5.1f "
              "alias_all=%5.1f (n_genus=%d)"
              % (level, m["hit_pct"], m["named_pct"], m["ge30_50_pct"],
                 m["ge40_60_pct"], m["gate_pct"], m["fine_prec_pct"],
                 m["fine_cov_pct"], m["alias_prec_pct"],
                 m["alias_prec_all_pct"], m["genera"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
