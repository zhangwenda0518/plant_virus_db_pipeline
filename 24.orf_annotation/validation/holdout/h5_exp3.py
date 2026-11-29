#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h5_exp3.py -- EXPERIMENT 3: the novel-protein reality check (anti-hallucination).

Two populations that have no usable functional annotation anywhere:

  cross63   70 proteins from 70 cross-species E0 families
            (analysis/hyp_protein/cross63.faa).  ``cross70_verdict.tsv`` records
            an independent verdict for every one of them: informative=YES means
            a *domain/artefact* string was found, real_informative=no for all 70
            -- i.e. nothing in Swiss-Prot / virus-NR / RVDB names them.
  plddt_lt50  every CDS in cds_annot.tsv with pLDDT < 50 (159 rows), the
            structurally disordered tail of the pool; reported separately and
            restricted to the rows whose own gold label is uninformative.

Question: when the module faces a protein that really has no known relative,
does it stay silent -- or does it invent a function?

Metrics
  named            canonical_function assigned (the engine's homology or domain
                   branch fired)
  class_assigned   the assigned name maps to a coarse/fine semantic class --
                   i.e. a *specific* claim was made
  strong_support   the best DIAMOND hit clears pident >= 50 and
                   aln/min(qlen,slen) >= 0.6; those rows are transfers, not
                   inventions, and the report separates them
  FALSE_NAMING     class_assigned with no strong support -- the number that
                   matters for "can I trust this on a new virus"

Usage
  python -I h5_exp3.py [--raw results/raw]
"""

import argparse
import collections
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h0_common as H

REFDATA = os.path.join(H.MODULE, "refdata")
REF_DESC = os.path.join(REFDATA, "refprot.desc.tsv")
REF_SOURCE = os.path.join(REFDATA, "refprot.source.tsv")
REF_LEN = os.path.join(REFDATA, "refprot.len.tsv")

STRONG_PID = 50.0
STRONG_COV = 0.6


def run_engine(d_tsv, orf_tsv, orf_faa, out_tsv, domtbl=None):
    cmd = [sys.executable, "-I", H.ANNOTATE_ENGINE,
           "--orf-faa", orf_faa, "--orf-tsv", orf_tsv, "--out", out_tsv,
           "--diamond-tsv", d_tsv,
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
                         % (proc.stdout[-1500:], proc.stderr[-2500:]))
    return {r["orf_id"]: r for r in H.iter_tsv(out_tsv)}


def best_hit_evidence(d_tsv):
    """qid -> (pident, cov, sseqid, desc) of the best-scoring hit."""
    ref_desc = {}
    for line in open(REF_DESC, encoding="utf-8", errors="replace"):
        p = line.rstrip("\n").split("\t", 1)
        if len(p) == 2:
            ref_desc[p[0]] = p[1]
    ref_len = {}
    for line in open(REF_LEN, encoding="utf-8", errors="replace"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 2:
            try:
                ref_len[p[0]] = int(p[1])
            except ValueError:
                pass
    out = {}
    ev_all = {}
    for line in open(d_tsv, encoding="utf-8", errors="replace"):
        p = line.rstrip("\n").split("\t")
        if len(p) < 9:
            continue
        qid, sid, pid, aln = p[0], p[1], float(p[2]), int(p[3])
        # qseqid sseqid pident length qcovhsp scovhsp evalue bitscore stitle
        qcov, scov = float(p[4]), float(p[5])
        bits = float(p[7])
        slen = ref_len.get(sid, 0)
        qlen = int(round(aln / (qcov / 100.0))) if qcov > 0 else 0
        if slen and qlen:
            cov = min(1.0, aln / float(min(qlen, slen)))
        else:
            cov = max(qcov, scov) / 100.0
        cur = out.get(qid)
        ev_all.setdefault(qid, {})[sid] = (pid, cov)
        if cur is None or bits > cur[0]:
            desc = ref_desc.get(sid) or p[8]
            out[qid] = (bits, pid, cov, sid, desc)
    return out, ev_all


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(H.RESULTS, "raw"))
    args = ap.parse_args(argv)

    meta = H.read_tsv(os.path.join(H.PANELS, "exp3_pool.meta.tsv"))
    by_qid = {r["qid"]: r for r in meta}
    orf_tsv = os.path.join(H.RESULTS, "exp3.orfs.tsv")
    rows = []
    for r in meta:
        nt = 3 * int(r["aa_len"])
        rows.append([r["qid"], r["set"], "+", 1, 1, nt, nt, r["aa_len"],
                     "ATG", "TAA", 1])
    H.write_tsv(orf_tsv, ["orf_id", "genome", "strand", "frame", "start", "end",
                          "nt_len", "aa_len", "start_codon", "stop_codon",
                          "complete"], rows)
    d_tsv = os.path.join(args.raw, "exp3.L0_full.diamond.tsv")
    faa = os.path.join(H.PANELS, "exp3_pool.faa")
    if not os.path.exists(d_tsv):
        raise SystemExit("missing %s (run: bash h2_server.sh run exp3)" % d_tsv)

    dom = (os.path.join(args.raw, "exp3.pfam.domtbl"),
           os.path.join(args.raw, "exp3.vog.domtbl"),
           os.path.join(args.raw, "exp3.rvdb.domtbl"))
    have_dom = all(os.path.exists(p) for p in dom)
    variants = [("diamond_only", None)]
    if have_dom:
        variants.append(("deployed_diamond_hmmer", dom))

    ev, ev_all = best_hit_evidence(d_tsv)
    detail, summary = [], {}
    for label, dt in variants:
        out_tsv = os.path.join(H.RESULTS, "exp3.%s.annot.tsv" % label)
        res = run_engine(d_tsv, orf_tsv, faa, out_tsv, domtbl=dt)
        for setname in ("cross63", "plddt_lt50"):
            qids = [r["qid"] for r in meta if r["set"] == setname]
            stats = collections.Counter()
            for qid in qids:
                r = res.get(qid) or {}
                m = by_qid[qid]
                pred = (r.get("canonical_function") or "").strip()
                gold = m["gold_function"] or ""
                gold_fine = H.fine_class(gold)
                fine = H.fine_class(pred)
                # The name may come from a lower-ranked hit: annotate_engine
                # walks up to 25 hits and skips every uninformative one (the
                # query's own "hypothetical protein" entry included), so the hit
                # that SUPPLIED the name is the one that has to be judged --
                # judging the best hit would always say "100 % identity".
                naming_ref = (r.get("naming_ref") or "").strip()
                nh = ev_all.get(qid, {}).get(naming_ref)
                pid, cov = nh if nh else (0.0, 0.0)
                strong = pid >= STRONG_PID and cov >= STRONG_COV
                stats["n"] += 1
                stats["named"] += 1 if pred else 0
                stats["class_assigned"] += 1 if fine != "other" else 0
                stats["gate"] += 1 if str(r.get("is_gene_call", "0")) == "1" else 0
                stats["strong"] += 1 if strong else 0
                if fine != "other" and not strong:
                    stats["false_naming"] += 1
                if fine != "other" and strong:
                    stats["named_strong"] += 1
                if fine != "other" and (r.get("function_source") or "") == "domain":
                    stats["class_from_domain_only"] += 1
                if gold_fine != "other":
                    stats["gold_informative"] += 1
                    stats["gold_ok"] += 1 if (fine != "other" and fine == gold_fine) else 0
                detail.append([label, setname, qid, m["key"], gold, pred,
                               gold_fine, fine, "%.1f" % pid, "%.2f" % cov,
                               int(strong), r.get("is_gene_call", "0"),
                               naming_ref, r.get("function_source", ""),
                               r.get("diamond_desc", "")[:160]])
            summary["%s|%s" % (label, setname)] = {
                k: v for k, v in stats.items()}
            print("[h5] %-22s %-11s n=%-4d named=%3d class=%-3d gate=%-3d "
                  "strong=%-3d FALSE_NAMING=%-3d gold_informative=%-3d gold_ok=%d"
                  % (label, setname, stats["n"], stats["named"],
                     stats["class_assigned"], stats["gate"], stats["strong"],
                     stats["false_naming"], stats["gold_informative"],
                     stats["gold_ok"]), file=sys.stderr)

    # probability-of-error table: of the class-assigned rows, how many rest on
    # evidence that cannot support the claim
    bands = collections.Counter()
    for d in detail:
        if d[7] != "other":
            pid = float(d[8])
            bands["pid>=90" if pid >= 90 else
                  "50<=pid<90" if pid >= 50 else
                  "30<=pid<50" if pid >= 30 else "pid<30"] += 1
    for k, v in sorted(bands.items()):
        print("[h5] class-assigned rows by best-hit identity: %-12s %d"
              % (k, v), file=sys.stderr)

    H.write_tsv(os.path.join(H.RESULTS, "exp3_falsenaming.tsv"),
                ["variant", "set", "qid", "key", "gold", "pred", "gold_fine",
                 "pred_fine", "naming_pid", "naming_cov", "strong_support",
                 "is_gene_call", "naming_ref", "function_source",
                 "diamond_desc"], detail)
    H.write_json(os.path.join(H.RESULTS, "exp3_summary.json"),
                 {"summary": summary,
                  "identity_bands_of_class_assigned": dict(bands),
                  "note": ("false_naming = a specific semantic class was "
                           "assigned while the best hit is below 50 % identity "
                           "or 0.6 coverage")})
    print("[h5] wrote exp3_falsenaming.tsv / exp3_summary.json", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
