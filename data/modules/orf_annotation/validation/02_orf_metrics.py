#!/usr/bin/env python3
"""02_orf_metrics.py - GOLD V1 metrics: CDS recovery, FP ORF rate, boundary precision.

Compares a predicted-ORF table (gold_orf.py output, or Agent A's orf_finder
output reshaped to columns genome/start/end/strand/aa_len/protein) against the
gold CDS intervals in gold_cds.tsv.

Definitions (mirrored in ORF_RECOVERY.md)
----------------------------------------
recovered           gold CDS whose best same-strand predicted ORF covers >= 90 %
                    of the CDS nucleotides.  Multi-segment (spliced) CDS use the
                    summed coverage of all segments.
start_exact         predicted ORF start == gold CDS outer start.
end_exact           predicted ORF end == gold CDS outer end.
*_stopadj          the same comparison after extending the predicted ORF by the
                    stop codon in its own direction.  A maximal stop-free ORF
                    necessarily ends 3 nt before a stop-inclusive GenBank CDS,
                    so the raw end_exact column is definitionally ~0 and the
                    stop-adjusted column is the meaningful one.
atg_start_exact     the in-frame ATG closest to the gold start coincides with it
                    (start-codon reachability; independent of where the maximal
                    ORF happens to begin).
jaccard             overlap_nt / (pred_nt + gold_nt - overlap_nt).
ORF classes         matched    >=90 % of the ORF covered by one gold CDS
                    container  ORF contains a gold CDS at >=90 % but is itself
                               longer (maximal-ORF inflation, not a false call)
                    fp         neither of the above
fp_rate             fp / all predicted ORFs.
internal_stops      stop codons strictly inside the gold CDS (its own frame and
                    strand, table 11).  >0 flags readthrough / fusion / spliced
                    annotations that a stop-free ORF caller cannot represent.

Primary sensitivity population is CDS with nt_len >= 300 (>= 100 aa), i.e. the
population a --min-aa 100 finder is able to return.  The all-CDS figure is also
reported.

Usage:
  python -I 02_orf_metrics.py --pred orfs_pred_t11.tsv --label t11_min100
"""

import argparse
import csv
import json
import os
import statistics
import sys
from collections import defaultdict, Counter

from Bio.Seq import Seq

HERE = os.path.dirname(os.path.abspath(__file__))


def read_tsv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_fasta(path):
    name, chunks = None, []
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name:
                    yield name, "".join(chunks)
                name = line[1:].split()[0]
                chunks = []
            else:
                chunks.append(line.strip())
    if name:
        yield name, "".join(chunks)


def segs_from_field(s):
    return [tuple(int(x) for x in part.split("-")) for part in s.split(",")]


def overlap_nt(a_start, a_end, segs):
    tot = 0
    for s, e in segs:
        lo, hi = max(a_start, s), min(a_end, e)
        if hi >= lo:
            tot += hi - lo + 1
    return tot


def cds_sequence(genome, strand, segs):
    """Spliced CDS sequence in coding orientation."""
    parts = [genome[s - 1:e] for s, e in segs]
    seq = "".join(parts)
    if strand == "-":
        seq = str(Seq(seq).reverse_complement())
    return seq


def internal_stops(seq, table=11):
    seq = seq[: (len(seq) // 3) * 3]
    if len(seq) < 6:
        return 0
    prot = str(Seq(seq).translate(table=table))
    return prot[:-1].count("*")


def atg_positions(protein):
    return [i for i, ch in enumerate(protein) if ch == "M"]


def analyse(pred_path, gold_path, min_overlap, label, min_aa, genomes_path, faa_path=None):
    genomes = dict(read_fasta(genomes_path)) if os.path.exists(genomes_path) else {}
    gold = read_tsv(gold_path)
    pred = [r for r in read_tsv(pred_path) if r.get("genome") and r.get("start")
            and r.get("end")]

    # optional protein FASTA (orf_finder --out-faa) so the ATG diagnostics also work
    # for predictions whose TSV has no protein column
    if faa_path and os.path.exists(faa_path):
        prot = {name: seq for name, seq in read_fasta(faa_path)}
        for r in pred:
            if not r.get("protein"):
                r["protein"] = prot.get(r.get("orf_id", ""), "")

    pred_by_genome = defaultdict(list)
    for r in pred:
        r["_s"], r["_e"] = int(r["start"]), int(r["end"])
        pred_by_genome[r["genome"]].append(r)

    gold_by_genome = defaultdict(list)
    for r in gold:
        r["_segs"] = segs_from_field(r["segments"])
        r["_nt"] = int(r["nt_len"])
        g = genomes.get(r["genome"])
        r["_stops"] = internal_stops(cds_sequence(g, r["strand"], r["_segs"])) if g else ""
        gold_by_genome[r["genome"]].append(r)

    orf_class = {}
    for g, orfs in pred_by_genome.items():
        for o in orfs:
            orf_class[o["orf_id"]] = {"genome": g, "strand": o["strand"],
                                      "start": o["_s"], "end": o["_e"],
                                      "nt": o["_e"] - o["_s"] + 1,
                                      "aa": int(o.get("aa_len") or 0),
                                      "cls": "fp", "match_cds": ""}

    rows = []
    for g, cdss in gold_by_genome.items():
        orfs = pred_by_genome.get(g, [])
        for c in cdss:
            best, best_cov = None, 0
            for o in orfs:
                if o["strand"] != c["strand"]:
                    continue
                cov = overlap_nt(o["_s"], o["_e"], c["_segs"])
                if cov > best_cov:
                    best, best_cov = o, cov
            gs, ge = c["_segs"][0][0], c["_segs"][-1][1]
            row = {
                "genome": g, "family": c["family"], "protein_id": c["protein_id"],
                "product": c["product"], "hyp": c["hyp"],
                "gold_strand": c["strand"], "gold_start": gs, "gold_end": ge,
                "gold_nt": c["_nt"], "aa_len": round(c["_nt"] / 3.0, 1),
                "n_segments": int(c["n_segments"]), "partial": c["partial"],
                "internal_stops": c["_stops"],
                "best_orf": "", "pred_start": "", "pred_end": "", "pred_nt": "",
                "overlap_nt": 0, "overlap_frac": 0.0, "recovered": 0,
                "start_exact": "", "end_exact": "", "d_start": "", "d_end": "",
                "jaccard": "", "start_exact_stopadj": "", "end_exact_stopadj": "",
                "atg_start_exact": "", "atg_d_start": "", "miss_reason": "",
            }
            if best is not None:
                frac = best_cov / c["_nt"]
                p_nt = best["_e"] - best["_s"] + 1
                denom = p_nt + c["_nt"] - best_cov
                rec = 1 if frac >= min_overlap else 0
                if best["strand"] == "+":
                    adj_s, adj_e = best["_s"], best["_e"] + 3
                else:
                    adj_s, adj_e = best["_s"] - 3, best["_e"]
                row.update({
                    "best_orf": best["orf_id"], "pred_start": best["_s"],
                    "pred_end": best["_e"], "pred_nt": p_nt,
                    "overlap_nt": best_cov, "overlap_frac": round(frac, 4),
                    "recovered": rec,
                    "start_exact": 1 if best["_s"] == gs else 0,
                    "end_exact": 1 if best["_e"] == ge else 0,
                    "d_start": best["_s"] - gs, "d_end": best["_e"] - ge,
                    "jaccard": round(best_cov / denom, 4) if denom > 0 else 0.0,
                    "start_exact_stopadj": 1 if adj_s == gs else 0,
                    "end_exact_stopadj": 1 if adj_e == ge else 0,
                })
                metas = atg_positions(best.get("protein", ""))
                if metas:
                    cands = ([best["_s"] + 3 * i for i in metas]
                             if best["strand"] == "+"
                             else [best["_e"] - 3 * i for i in metas])
                    near = min(cands, key=lambda x: abs(x - gs))
                    row["atg_start_exact"] = 1 if near == gs else 0
                    row["atg_d_start"] = near - gs
                info = orf_class[best["orf_id"]]
                if frac >= min_overlap and p_nt <= c["_nt"] * 1.1:
                    info.update(cls="matched", match_cds=c["protein_id"])
                elif frac >= min_overlap and info["cls"] != "matched":
                    info.update(cls="container", match_cds=c["protein_id"])
            # miss attribution
            if not row["recovered"]:
                if c["_nt"] < 3 * min_aa:
                    row["miss_reason"] = "below_min_aa"
                elif best is None:
                    row["miss_reason"] = "no_same_strand_orf"
                elif int(c["n_segments"]) > 1:
                    row["miss_reason"] = "spliced_cds"
                elif c["_stops"] not in ("", 0):
                    row["miss_reason"] = "internal_stop_readthrough"
                elif int(c["partial"]) == 1:
                    row["miss_reason"] = "partial_cds_boundary"
                else:
                    row["miss_reason"] = "orf_not_spanning"
            rows.append(row)

    # ---------------- aggregates
    def subset(pred_fn):
        return [r for r in rows if pred_fn(r)]

    ge = lambda r: r["gold_nt"] >= 3 * min_aa
    # "recoverable" = >=100 aa, single segment, no internal stop
    clean = lambda r: ge(r) and r["n_segments"] == 1 and r["internal_stops"] in ("", 0)

    def summarise(rs):
        rec = sum(r["recovered"] for r in rs)
        matched = [r for r in rs if r["recovered"]]
        return {
            "n": len(rs), "recovered": rec,
            "sens": round(rec / len(rs), 4) if rs else 0.0,
            "start_exact_pct": round(100 * sum(r["start_exact"] for r in matched) / max(1, len(matched)), 1),
            "end_exact_pct": round(100 * sum(r["end_exact"] for r in matched) / max(1, len(matched)), 1),
            "start_stopadj_pct": round(100 * sum(r["start_exact_stopadj"] for r in matched) / max(1, len(matched)), 1),
            "end_stopadj_pct": round(100 * sum(r["end_exact_stopadj"] for r in matched) / max(1, len(matched)), 1),
            "atg_start_exact_pct": round(100 * sum(r["atg_start_exact"] for r in matched) / max(1, len(matched)), 1),
            "median_abs_d_start": (round(statistics.median([abs(r["d_start"]) for r in matched]), 1)
                                   if matched else None),
            "median_abs_d_end": (round(statistics.median([abs(r["d_end"]) for r in matched]), 1)
                                 if matched else None),
            "mean_jaccard": round(statistics.mean([r["jaccard"] for r in matched]), 4) if matched else None,
        }

    per_family = {}
    fams = sorted({r["family"] for r in rows})
    for f in fams:
        per_family[f] = summarise(subset(lambda r, f=f: r["family"] == f and ge(r)))

    orf_counts = Counter(v["cls"] for v in orf_class.values())
    n_orf = sum(orf_counts.values())
    out = {
        "label": label, "pred_file": os.path.basename(pred_path),
        "min_overlap": min_overlap, "min_aa": min_aa,
        "pred_orfs": n_orf,
        "orfs_per_genome": round(n_orf / max(1, len(pred_by_genome)), 2),
        "gold_cds_all": summarise(rows),
        "gold_cds_ge_minaa": summarise(subset(ge)),
        "gold_cds_clean": summarise(subset(clean)),
        "miss_reasons": dict(Counter(r["miss_reason"] for r in rows if not r["recovered"])),
        "orf_matched": orf_counts.get("matched", 0),
        "orf_container": orf_counts.get("container", 0),
        "orf_fp": orf_counts.get("fp", 0),
        "fp_rate_all_orfs": round(orf_counts.get("fp", 0) / max(1, n_orf), 4),
        "fp_rate_excl_container": round(orf_counts.get("fp", 0) /
                                        max(1, orf_counts.get("fp", 0) + orf_counts.get("matched", 0)), 4),
        "per_family_ge_minaa": per_family,
    }

    cols = ["genome", "family", "protein_id", "product", "hyp", "gold_strand",
            "gold_start", "gold_end", "gold_nt", "aa_len", "n_segments", "partial",
            "internal_stops", "best_orf", "pred_start", "pred_end", "pred_nt",
            "overlap_nt", "overlap_frac", "recovered", "start_exact", "end_exact",
            "d_start", "d_end", "jaccard", "start_exact_stopadj",
            "end_exact_stopadj", "atg_start_exact", "atg_d_start", "miss_reason"]
    with open(os.path.join(HERE, "orfs_gold.tsv"), "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(r[c]) for c in cols) + "\n")

    with open(os.path.join(HERE, "orfs_orflvl_%s.tsv" % label), "w",
              encoding="utf-8", newline="") as fh:
        fh.write("orf_id\tgenome\tstrand\tstart\tend\tnt\taa\tclass\tmatched_cds\n")
        for oid, v in sorted(orf_class.items(), key=lambda kv: (kv[1]["genome"], kv[1]["start"])):
            fh.write("\t".join(str(x) for x in (oid, v["genome"], v["strand"], v["start"],
                                                v["end"], v["nt"], v["aa"], v["cls"],
                                                v["match_cds"])) + "\n")

    with open(os.path.join(HERE, "orf_metrics_%s.json" % label), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)

    a, g_, cl = out["gold_cds_all"], out["gold_cds_ge_minaa"], out["gold_cds_clean"]
    print("== GOLD V1 (%s) ==" % label)
    print("predicted ORFs %d over %d genomes (%.1f/genome)"
          % (n_orf, len(pred_by_genome), out["orfs_per_genome"]))
    print("CDS sensitivity  all %d: %.1f%% | >=%daa %d: %.1f%% | clean* %d: %.1f%%"
          % (a["n"], 100 * a["sens"], min_aa, g_["n"], 100 * g_["sens"],
             cl["n"], 100 * cl["sens"]))
    print("  (*clean = >=%daa, single-segment, no internal stop)" % min_aa)
    print("ORF classes: matched %d, container %d, fp %d -> fp_rate %.1f%%"
          % (out["orf_matched"], out["orf_container"], out["orf_fp"],
             100 * out["fp_rate_all_orfs"]))
    print("boundary (>=%daa recovered, n=%d): start raw %.1f%% / stopadj %.1f%% / ATG %.1f%%;"
          % (min_aa, g_["recovered"], g_["start_exact_pct"], g_["start_stopadj_pct"],
             g_["atg_start_exact_pct"]))
    print("         end raw %.1f%% / stopadj %.1f%%; median |dStart| %s |dEnd| %s; mean Jaccard %.3f"
          % (g_["end_exact_pct"], g_["end_stopadj_pct"],
             g_["median_abs_d_start"], g_["median_abs_d_end"], g_["mean_jaccard"]))
    if out["miss_reasons"]:
        print("miss reasons:", out["miss_reasons"])
    print("\n%-20s %4s %4s %7s %7s %8s %8s" %
          ("family", "cds", "rec", "sens", "startADJ", "endADJ", "jac"))
    for f, s in per_family.items():
        print("%-20s %4d %4d %6.1f%% %7.1f%% %7.1f%% %8.3f" %
              (f, s["n"], s["recovered"], 100 * s["sens"],
               s["start_stopadj_pct"], s["end_stopadj_pct"],
               s["mean_jaccard"] if s["mean_jaccard"] is not None else -1))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gold", default=os.path.join(HERE, "gold_cds.tsv"))
    ap.add_argument("--genomes", default=os.path.join(HERE, "gold_genomes.fna"))
    ap.add_argument("--label", default="pred")
    ap.add_argument("--min-overlap", type=float, default=0.90)
    ap.add_argument("--min-aa", type=int, default=100)
    ap.add_argument("--faa", default=None,
                    help="optional protein FASTA keyed by orf_id (orf_finder --out-faa)")
    args = ap.parse_args(argv)
    analyse(args.pred, args.gold, args.min_overlap, args.label, args.min_aa,
            args.genomes, args.faa)
    return 0


if __name__ == "__main__":
    sys.exit(main())
