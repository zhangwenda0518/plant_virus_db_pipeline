#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark the PVDB evidence layers on known proteins vs dark matter.

Known set : baseline proteins whose reference name is informative
            (canonical_function not hypothetical/uncharacterized, tier != E0).
            Per-method score = does the method's name agree with the reference
            name (same_function: 大小写/括号/同义词归一后按词重合判定).
            The sequence layer excludes the query's own entry (self-hit), so the
            number is not inflated by identity.

Dark set  : baseline proteins that are still E0 after our correction.
            No ground truth -> score = how many get a name + tier/confidence.

Outputs: <prefix>.tsv (per query), <prefix>.json (per-method metrics).
"""
import argparse, collections, csv, io, json, tempfile

import pvdb_annotate as P


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sign2func", default="")
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()

    p = P.paths(a.db)
    state = P.layer_state(p)
    proteins = P.read_tsv(p["proteins"])
    sign = P.load_sign2func(a.sign2func) if a.sign2func else {}
    seqs = P.read_fasta(a.query)
    labels = {}
    with io.open(a.labels, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            labels[r["query"]] = r

    work = tempfile.mkdtemp(prefix="pvdb_bench_")
    seq_hits = P.run_seq(p, a.query, work, a.threads) if state["seq"] else {}
    hmm_hits, _err = P.run_hmm(p, a.query, work, threads=a.threads,
                               refz=P.load_refz(a.db)) \
        if (state["hmm_pfam"] or state["hmm_vog"] or state["hmm_vfam"]
            or state.get("hmm_virbot") or state.get("hmm_rdrpcatch")
            or state.get("hmm_rvdbp")) else ({}, "missing")
    bfvd_hits = P.run_bfvd(p, a.query, work, a.threads) if state["bfvd"] else {}
    cdd_hits = P.run_cdd(p, a.query, work, a.threads) if state["cdd"] else {}
    m2e, bnames = P.load_bfvd_tables(p) if state["bfvd"] else ({}, {})

    rows = []
    for q, seq in seqs.items():
        lab = labels.get(q, {})
        s = P.name_from_seq(proteins, seq_hits.get(q, []), exclude_self=q)
        h = P.name_from_domains(sign, hmm_hits.get(q, []), P.HMM_MAX_IE, P.HMM_MIN_COV)
        b = P.name_from_bfvd(bfvd_hits.get(q, []), m2e, bnames)
        c = P.name_from_domains(sign, cdd_hits.get(q, []), P.CDD_MAX_IE)
        final = P.decide(s, h, b, c)
        ref = (lab.get("reference") or "").strip()

        def got(x):
            return x[0] if x else ""

        def ok(x):
            return bool(x) and bool(ref) and P.same_function(x[0], ref)

        rows.append({
            "query": q, "label": lab.get("label", ""), "reference": ref,
            "seq_name": got(s), "hmm_name": got(h), "bfvd_name": got(b), "cdd_name": got(c),
            "final_name": final[0], "final_tier": final[2], "final_source": final[1],
            "seq_ok": int(ok(s)), "hmm_ok": int(ok(h)), "bfvd_ok": int(ok(b)),
            "cdd_ok": int(ok(c)), "final_ok": int(ok(final)),
        })

    cols = list(rows[0].keys()) if rows else []
    with io.open(a.out + ".tsv", "w", encoding="utf-8", newline="\n") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader(); w.writerows(rows)

    summary = {"layers": state, "n_known": 0, "n_dark": 0, "methods": {}}
    known = [r for r in rows if r["label"] == "known" and r["reference"]]
    dark = [r for r in rows if r["label"] == "dark"]
    summary["n_known"] = len(known)
    summary["n_dark"] = len(dark)

    for m, key in (("sequence", "seq"), ("hmm", "hmm"), ("bfvd", "bfvd"), ("cdd", "cdd"), ("final", "final")):
        named_k = [r for r in known if r[key + "_name"]]
        good_k = [r for r in known if r[key + "_ok"]]
        named_d = [r for r in dark if r[key + "_name"]]
        tiers = collections.Counter(r["final_tier"] for r in named_d) if m == "final" else {}
        summary["methods"][m] = {
            "known_named": len(named_k), "known_ok": len(good_k),
            "known_coverage": round(100 * len(named_k) / max(1, len(known)), 1),
            "known_precision": round(100 * len(good_k) / max(1, len(named_k)), 1),
            "known_recall": round(100 * len(good_k) / max(1, len(known)), 1),
            "dark_named": len(named_d),
            "dark_coverage": round(100 * len(named_d) / max(1, len(dark)), 1),
            "dark_tiers": dict(tiers),
        }
    io.open(a.out + ".json", "w", encoding="utf-8", newline="\n").write(
        json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
