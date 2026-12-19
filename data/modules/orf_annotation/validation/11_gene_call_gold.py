#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11_gene_call_gold.py -- does the evidence gate keep recall and kill the
false-positive ORF rate?  (Agent E fix pass, DEFECT 2)

Uses Agent B's own metric implementation (``02_orf_metrics.analyse``) rather
than a re-implementation: the module is imported and its output directory is
redirected, so ``orfs_gold.tsv`` / ``orfs_orflvl_*.tsv`` are written to a temp
dir and B's artefacts are never touched.

Two runs on the same 60-genome / 195-CDS gold panel:
  baseline   all 3,310 ORFs emitted by the finder (B's published 94.7 % / 94.7 %)
  gated      only the ORFs whose ``is_gene_call`` column is 1

Reported: CDS sensitivity at >= 100 aa (and on the clean subset), ORF-level
class counts and fp_rate for both, plus the per-ORF call-reason breakdown.

Usage:
  python -I 11_gene_call_gold.py --annot gold_annotated.tsv \
      --orfs orfs_A_atg.tsv [--out-json gene_call_gold.json]
"""

import argparse
import collections
import csv
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load_metrics():
    path = os.path.join(HERE, "02_orf_metrics.py")
    spec = importlib.util.spec_from_file_location("orf_metrics_b", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_rows(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--annot", required=True, help="annotate_engine.py output")
    ap.add_argument("--orfs", default=os.path.join(HERE, "orfs_A_atg.tsv"))
    ap.add_argument("--gold", default=os.path.join(HERE, "gold_cds.tsv"))
    ap.add_argument("--genomes", default=os.path.join(HERE, "gold_genomes.fna"))
    ap.add_argument("--faa", default=None,
                    help="orf_finder protein FASTA (orf_id -> seq); without it "
                         "02_orf_metrics cannot compute its ATG diagnostic and "
                         "crashes on rows that lack a protein")
    ap.add_argument("--min-overlap", type=float, default=0.90)
    ap.add_argument("--min-aa", type=int, default=100)
    ap.add_argument("--out-json", default=os.path.join(HERE, "gene_call_gold.json"))
    args = ap.parse_args(argv)

    m = load_metrics()
    tmp = tempfile.mkdtemp(prefix="egold_")
    m.HERE = tmp          # keep B's orfs_gold.tsv / orflvl tables out of the repo

    annot = read_rows(args.annot)
    call = {r["orf_id"]: (r.get("is_gene_call") or "0").strip() for r in annot}
    reason = {r["orf_id"]: (r.get("call_reason") or "").strip() for r in annot}
    orfs = read_rows(args.orfs)
    hdr = list(orfs[0].keys())

    called = [r for r in orfs if call.get(r["orf_id"]) == "1"]
    kept = os.path.join(tmp, "orfs_called.tsv")
    with open(kept, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(hdr) + "\n")
        for r in called:
            fh.write("\t".join(r[c] for c in hdr) + "\n")

    print("ORFs %d -> called %d (%.1f%%)"
          % (len(orfs), len(called), 100.0 * len(called) / max(1, len(orfs))))

    base = m.analyse(args.orfs, args.gold, args.min_overlap, "E_baseline",
                     args.min_aa, args.genomes, args.faa)
    gated = m.analyse(kept, args.gold, args.min_overlap, "E_gated",
                      args.min_aa, args.genomes, args.faa)

    def pick(d):
        g = d["gold_cds_ge_minaa"]
        c = d["gold_cds_clean"]
        return {
            "orfs": d["pred_orfs"], "orfs_per_genome": d["orfs_per_genome"],
            "sens_ge_minaa": g["sens"], "n_ge_minaa": g["n"],
            "recovered_ge_minaa": g["recovered"],
            "sens_clean": c["sens"], "n_clean": c["n"],
            "orf_matched": d["orf_matched"], "orf_container": d["orf_container"],
            "orf_fp": d["orf_fp"], "fp_rate_all_orfs": d["fp_rate_all_orfs"],
            "fp_rate_excl_container": d["fp_rate_excl_container"],
        }

    tb = collections.Counter()
    for r in orfs:
        if call.get(r["orf_id"]) != "1":
            tb["no_call"] += 1
            continue
        tags = [t for t in ("diamond", "hmmer", "curated")
                if t + "(" in reason.get(r["orf_id"], "")]
        tb["+".join(tags) if tags else "?"] += 1

    out = {
        "min_overlap": args.min_overlap, "min_aa": args.min_aa,
        "baseline": pick(base), "gated": pick(gated),
        "call_reason_mix": dict(tb.most_common()),
    }
    b, g = out["baseline"], out["gated"]
    out["delta"] = {
        "sens_ge_minaa_pp": round(100 * (g["sens_ge_minaa"] - b["sens_ge_minaa"]), 1),
        "fp_rate_pp": round(100 * (g["fp_rate_all_orfs"] - b["fp_rate_all_orfs"]), 1),
        "orfs_removed": b["orfs"] - g["orfs"],
    }
    with open(args.out_json, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)

    print("\n%-26s %10s %10s" % ("metric", "baseline", "gated"))
    for k in ("orfs", "orfs_per_genome", "recovered_ge_minaa", "n_ge_minaa",
              "sens_ge_minaa", "sens_clean", "orf_matched", "orf_container",
              "orf_fp", "fp_rate_all_orfs", "fp_rate_excl_container"):
        print("%-26s %10s %10s" % (k, b[k], g[k]))
    print("\ncall reasons: %s" % out["call_reason_mix"])
    print("delta: sens %+.1f pp, fp_rate %+.1f pp, %d ORFs not called"
          % (out["delta"]["sens_ge_minaa_pp"], out["delta"]["fp_rate_pp"],
             out["delta"]["orfs_removed"]))
    print("wrote %s" % args.out_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
