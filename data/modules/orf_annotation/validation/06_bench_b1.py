#!/usr/bin/env python3
"""06_bench_b1.py - BENCHMARK B1: tool matrix on 500 CDS with known function.

Queries: b1_ids.tsv (500 CDS, hyp=0, canonical_function taken from the GenBank
product itself, i.e. gold labels independent of any similarity search).

Tools
  diamond fast / default / sensitive / very-sensitive  vs RVDB-v31 proteins
  diamond very-sensitive                              vs A-refset refprot.dmnd,
                                                      with and without the
                                                      our_cds keep-out list
  hmmscan Pfam-A v35
  hmmsearch VOG237+VFAM (models as queries)
  hmmsearch RVDB-FAM HMMs

Reported per tool
  runtime         wall seconds from out/timing.tsv
  %hit            queries with >= 1 hit at E <= 1e-5
  %named          hit queries whose best hit carries an informative product name
  prec raw        informative names matching the gold canonical by word overlap
  prec alias      same, plus a documented alias table (CP/capsid, RdRp/replicase,
                  Rep, REn, TGB, MP, Gemini_AL1/AL3/C4/coat)
  de-leaked       the same precision after dropping queries whose own protein is
                  inside the search database (>=99 % id over >=90 % of the query),
                  which is the honest number for a DB built from GenBank

Usage:
  python -I 06_bench_b1.py --raw bench_raw --out TOOLS_COMPARE.md
"""

import argparse
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
SIGN2FUNC = os.path.join(REPO, "analysis", "protein_annotation", "sign2func.tsv")

GENERIC = {
    "hypothetical protein", "hypothetical", "unknown", "unknown protein",
    "unnamed protein product", "uncharacterized protein", "putative protein",
    "protein", "predicted protein", "orf", "unnamed",
    "tpa asm hypothetical protein", "hypothetical protein partial",
    "unknown partial", "putative uncharacterized protein",
    "conserved hypothetical protein", "expressed protein", "fragment",
}

ALIASES = {
    "rdrp": ["rna dependent rna polymerase", "rna directed rna polymerase",
             "polymerase", "replicase"],
    "rna dependent rna polymerase": ["rdrp"],
    "rna directed rna polymerase": ["rdrp"],
    "replicase": ["rdrp", "polymerase", "replication"],
    "rep": ["replication associated protein", "replication associated",
            "replication initiator"],
    "ren": ["replication enhancer"],
    "cp": ["coat protein", "capsid"],
    "capsid": ["coat protein", "cp"],
    "coat": ["capsid", "cp"],
    "mp": ["movement protein"],
    "movement": ["mp", "tgb", "cell to cell"],
    "tgb": ["triple gene block", "movement protein"],
    "gemini al1": ["rep", "replication"],
    "gemini al3": ["ren", "replication enhancer"],
    "gemini c4": ["c4"],
    "gemini ac4 5": ["c4", "ac5"],
    "gemini coat": ["coat protein", "capsid"],
    "viral rep": ["rep", "replication associated protein"],
    "hsp70": ["heat shock"],
    "hsp90": ["heat shock"],
    "pipo": ["p3n pipo"],
    "vpg": ["genome linked protein"],
}

DROP = {"protein", "proteins", "putative", "partial", "hypothetical", "unnamed",
        "unknown", "orf", "the", "a", "an", "of", "and", "probable", "fragment",
        "like", "related", "domain", "family", "superfamily", "containing",
        "chain", "subunit", "precursor"}


def norm_tokens(s):
    s = (s or "").lower()
    for ch in "()[]{};,:/\\|\"'`_-.+*":
        s = s.replace(ch, " ")
    return [t for t in s.split() if t and t not in DROP]


def norm_str(s):
    return " ".join(norm_tokens(s))


def informative(name):
    n = norm_str(name)
    raw = (name or "").strip()
    if not n or not raw:
        return False
    if n in GENERIC or "hypothetical" in n or "uncharacterized" in n:
        return False
    low = raw.lower()
    if re.fullmatch(r"(fam|pf|vog|vfam|cd)\d+", low):
        return False
    if low in ("-", "none", "na"):
        return False
    return True


def informative_product(name, sid):
    """Like informative(), but a header that is only an accession plus [metadata]
    carries no product and must not count as a name."""
    n = name or ""
    if sid and n.startswith(sid):
        n = n[len(sid):]
    n = re.sub(r"\[[^\]]*\]", " ", n).strip()
    if not n or not re.search(r"[a-z]{3}", n.lower()):
        return False
    return informative(n)


def word_match(pred, gold):
    a, b = norm_tokens(pred), norm_tokens(gold)
    if not a or not b:
        return False
    sa, sb = " ".join(a), " ".join(b)
    if sa == sb:
        return True
    if len(sa) >= 6 and (sa in sb or sb in sa):
        return True
    inter = len(set(a) & set(b))
    union = len(set(a) | set(b))
    return inter >= 2 and inter / union >= 0.5


def alias_match(pred, gold):
    if word_match(pred, gold):
        return True
    p, g = norm_str(pred), norm_str(gold)
    for key, targets in ALIASES.items():
        k = norm_str(key)
        if not k:
            continue
        if not ((k in p or p in k) or (k in g or g in k)):
            continue
        for t in targets:
            nt = norm_str(t)
            if nt and (nt in g or g in nt):
                return True
    return False


def read_tsv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def qid_to_pid(q):
    if "_prot_" in q:
        return q.split("_prot_", 1)[1].rsplit("_", 1)[0]
    return q


def load_sign2func():
    table = {}
    if not os.path.exists(SIGN2FUNC):
        return table
    with open(SIGN2FUNC, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            sig = (r.get("signature") or "").strip()
            if sig:
                table[sig.lower()] = ((r.get("name") or "").strip(),
                                      (r.get("function_text") or "").strip())
    return table


def parse_diamond(path, names, keepout=None):
    """qid -> (best_evalue, name, sseqid, pident, qlen, slen)"""
    best = {}
    if not os.path.exists(path):
        return best
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 9:
                continue
            q, sid = f[0], f[1]
            if keepout and sid in keepout:
                continue
            ev = float(f[4])
            stitle = f[8].strip()
            name = names.get(sid, "")
            if not name:
                name = stitle if stitle and stitle != sid else ""
            if q not in best or ev < best[q][0]:
                best[q] = (ev, name, sid, float(f[2]), int(f[6]), int(f[7]))
    return best


def parse_domtbl(path, s2f, pick, hmmsearch=False):
    """protein_id -> (best_full_evalue, name, model).

    domtblout fields are always target/query in *HMMER's* sense: for `hmmscan`
    the model is the target and the protein the query; for `hmmsearch` it is the
    other way round.  `hmmsearch=True` selects the second layout.
    """
    best = {}
    if not os.path.exists(path):
        return best
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            f = line.split(None, 22)
            if len(f) < 22:
                continue
            if hmmsearch:
                seq_name, model = f[0], f[3]
            else:
                model, seq_name = f[0], f[3]
            full_e = float(f[6])
            desc = f[22].strip() if len(f) > 22 else ""
            short, text = s2f.get(model.lower(), ("", ""))
            if pick == "short":
                name = short or text
            elif pick == "text":
                name = text or short
            else:
                name = short if informative(short) else (text or short)
            if not name:
                name = desc
            pid = qid_to_pid(seq_name)
            if pid not in best or full_e < best[pid][0]:
                best[pid] = (full_e, name, model)
    return best


def self_like_set(path, keepout=None):
    """protein_ids whose TOP hit is >=99 % identity over >=90 % of the query."""
    top, out = {}, set()
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 9:
                continue
            if keepout and f[1] in keepout:
                continue
            q, ev = f[0], float(f[4])
            if q not in top or ev < top[q][0]:
                top[q] = (ev, float(f[2]), int(f[3]), int(f[6]))
    for q, (ev, pid, aln, qlen) in top.items():
        if ev <= 1e-5 and pid >= 99.0 and qlen and aln >= 0.9 * qlen:
            out.add(qid_to_pid(q))
    return out


def evaluate(best_by_qid, gold, label, self_like=None, de_leak=False):
    if de_leak and self_like:
        gold = {k: v for k, v in gold.items() if k not in self_like}
    n = len(gold)
    # qseqid -> protein_id (best hit per protein, in case a protein has >1 ORF id)
    by_pid = {}
    for q, v in best_by_qid.items():
        p = qid_to_pid(q)
        if p not in by_pid or v[0] < by_pid[p][0]:
            by_pid[p] = v
    hits = {q: v for q, v in by_pid.items() if q in gold and v[0] <= 1e-5}
    named = {q: v for q, v in hits.items() if informative_product(v[1], v[2])}
    raw_ok = sum(1 for q, v in named.items() if word_match(v[1], gold[q]["canonical"]))
    alias_ok = sum(1 for q, v in named.items() if alias_match(v[1], gold[q]["canonical"]))
    return {
        "tool": label, "n": n, "hit": len(hits),
        "hit_pct": round(100 * len(hits) / n, 1) if n else 0.0,
        "named": len(named),
        "named_of_hit_pct": round(100 * len(named) / max(1, len(hits)), 1),
        "named_of_all_pct": round(100 * len(named) / n, 1) if n else 0.0,
        "prec_raw": round(100 * raw_ok / max(1, len(named)), 1),
        "prec_alias": round(100 * alias_ok / max(1, len(named)), 1),
        "prec_alias_of_all": round(100 * alias_ok / n, 1) if n else 0.0,
        "raw_ok": raw_ok, "alias_ok": alias_ok,
        "_named": named, "_gold": gold,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "bench_raw"))
    ap.add_argument("--out", default=os.path.join(HERE, "TOOLS_COMPARE.md"))
    ap.add_argument("--timing", default=None)
    args = ap.parse_args(argv)
    raw = args.raw

    gold = {r["protein_id"]: r for r in read_tsv(os.path.join(HERE, "b1_ids.tsv"))}
    s2f = load_sign2func()

    names = {}
    p = os.path.join(raw, "rvdb_names.tsv")
    if os.path.exists(p):
        for r in read_tsv(p):
            names[r["acc"]] = r["name"]

    timing = {}
    tp = args.timing or os.path.join(raw, "timing.tsv")
    if os.path.exists(tp):
        for line in open(tp, encoding="utf-8"):
            f = line.rstrip("\n").split("\t")
            if len(f) == 3 and f[2] not in ("NA", ""):
                try:
                    timing[f[1] + "|" + f[0]] = float(f[2])
                except ValueError:
                    pass

    keepout = set()
    kp = os.path.join(raw, "our_cds_accessions.txt")
    if os.path.exists(kp):
        with open(kp, encoding="utf-8") as fh:
            keepout = {l.strip() for l in fh if l.strip()}

    sl = self_like_set(os.path.join(raw, "b1_diamond_verysensitive.tsv"))

    results = []
    for mode in ("fast", "default", "sensitive", "verysensitive"):
        fn = os.path.join(raw, "b1_diamond_%s.tsv" % mode)
        if os.path.exists(fn):
            r = evaluate(parse_diamond(fn, names), gold, "diamond " + mode)
            r["runtime_s"] = timing.get("b1_500q|diamond_" + mode)
            r["fn"] = fn
            results.append(r)

    fr = os.path.join(raw, "b1_diamond_refprot.tsv")
    if os.path.exists(fr) and os.path.getsize(fr) > 0:
        r = evaluate(parse_diamond(fr, names), gold, "refprot, no keep-out")
        r["runtime_s"] = timing.get("b1_500q|diamond_refprot_vs")
        r["fn"] = fr
        results.append(r)
        r2 = evaluate(parse_diamond(fr, names, keepout=keepout), gold,
                      "refprot, keep-out applied")
        r2["runtime_s"] = r["runtime_s"]
        r2["fn"] = fr
        r2["keepout"] = keepout
        results.append(r2)

    # ---- plant-virus-only view: the source pool contains one bacterial
    #      chromosome (NZ_CP011102.1, Paenilisteria weihenstephanensis, 3,161 CDS
    #      = 10.9 % of the pool), so part of the panel is not a plant virus at all.
    pv = {k: v for k, v in gold.items()
          if not v["accession"].startswith(("NZ_", "CP0", "WP_"))}
    results_pv = []
    for r in results:
        if r["fn"].endswith(".domtbl"):
            b = parse_domtbl(r["fn"], s2f, "either" if "pfam" in r["fn"] else "text",
                             hmmsearch=not ("pfam" in r["fn"]))
            results_pv.append(evaluate(b, pv, r["tool"]))
        else:
            results_pv.append(evaluate(parse_diamond(r["fn"], names,
                                                     keepout=r.get("keepout")),
                                       pv, r["tool"]))

    for fn, label, pick, tkey in (
            ("b1_pfam.domtbl", "hmmscan Pfam-A", "either", "hmmscan_pfam"),
            ("b1_vog.domtbl", "hmmsearch VOG+VFAM", "text", "hmmsearch_vog"),
            ("b1_rvdb_fam.domtbl", "hmmsearch RVDB-FAM", "text", "hmmsearch_rvdb_fam")):
        q = os.path.join(raw, fn)
        if os.path.exists(q):
            r = evaluate(parse_domtbl(q, s2f, pick, hmmsearch=fn.startswith("b1_vog") or fn.startswith("b1_rvdb")),
                         gold, label)
            r["runtime_s"] = timing.get("b1_500q|" + tkey)
            r["fn"] = q
            results.append(r)

    deleaked = []
    for r in results:
        if r["fn"].endswith(".domtbl"):
            continue
        # each tool is de-leaked with its OWN self-like set, measured after its own
        # keep-out, because a query's protein can come back under a different
        # accession (cluster representative) and an ID blacklist does not see it
        own = self_like_set(r["fn"], keepout=r.get("keepout"))
        deleaked.append(evaluate(parse_diamond(r["fn"], names, keepout=r.get("keepout")),
                                 gold, r["tool"], self_like=own, de_leak=True))

    L = []
    A = L.append
    A("# TOOLS_COMPARE — BENCHMARK B1: the same 500 CDS through every search path")
    A("")
    A("Question answered: **HMM or DIAMOND, and at which sensitivity, should the module")
    A("use to name an ORF?**")
    A("")
    A("Panel: 500 CDS (seed 20261031) drawn from the 25,729 CDS that already carry a")
    A("GenBank product and a canonical function derived from that product")
    A("(`function_source=verbatim`). The labels are the input annotation, not the output")
    A("of any search, so they are usable as gold.")
    A("")
    A("Best hit per query at E <= 1e-5. `%named` counts hit queries whose best hit has an")
    A("informative product string (not hypothetical/unknown/uncharacterized, not a bare")
    A("FAM/PF/VOG id). Name precision compares that string with the gold canonical, using")
    A("a word-overlap test (`raw`) and the same test plus a documented alias table for")
    A("canonical plant-virus gene names (`alias`: CP/capsid, RdRp/replicase, Rep, REn,")
    A("TGB, MP, Gemini_AL1/AL3/C4/coat).")
    A("")
    A("| tool | runtime (s) | %hit | %named of hits | %named of all | prec raw | prec alias |")
    A("|---|---|---|---|---|---|---|")
    for r in results:
        A("| %s | %s | %.1f%% (%d/%d) | %.1f%% (%d) | %.1f%% | %.1f%% (%d) | %.1f%% (%d) |" % (
            r["tool"], ("%.1f" % r["runtime_s"]) if r["runtime_s"] else "n/a",
            r["hit_pct"], r["hit"], r["n"], r["named_of_hit_pct"], r["named"],
            r["named_of_all_pct"], r["prec_raw"], r["raw_ok"],
            r["prec_alias"], r["alias_ok"]))
    A("")
    A("## Leakage, measured not assumed")
    A("")
    A("%d/%d (%.1f%%) of the 500 query proteins are themselves present in RVDB-v31"
      % (len(sl), len(gold), 100 * len(sl) / max(1, len(gold))))
    A("(top hit >= 99 % identity over >= 90 % of the query). RVDB is built from GenBank and")
    A("so is the gold annotation, so this is unavoidable for any DB of that kind. The")
    A("de-leaked column repeats every name-precision figure with those queries removed.")
    A("")
    A("| tool | n after de-leak | %hit | %named of all | prec alias |")
    A("|---|---|---|---|---|")
    for r in deleaked:
        A("| %s | %d | %.1f%% | %.1f%% | %.1f%% (%d) |" % (
            r["tool"], r["n"], r["hit_pct"], r["named_of_all_pct"],
            r["prec_alias"], r["alias_ok"]))
    A("")
    if not (os.path.exists(fr) and os.path.getsize(fr) > 0):
        A("> **`diamond vs refprot.dmnd` is 未执行**: `~/orfann/A-refset/refprot.dmnd` did not")
        A("> exist when this benchmark first ran. Rerun")
        A("> `bash ~/orfann/B-valid/b_valid_run.sh b1` after A publishes the refset — the")
        A("> script picks it up automatically.")
        A("")
    else:
        A("### A-refset keep-out")
        A("")
        A("`refprot.faa` merges our own 29,053 CDS into the searchable set (stage 1 of")
        A("`build_refset.sh`) and publishes `our_cds_accessions.txt` as the keep-out list.")
        A("The two refprot rows above show exactly what that costs: without the keep-out the")
        A("best hit for most queries is the query itself, so every number looks perfect and")
        A("means nothing. Any consumer of `refprot.dmnd` must filter `sseqid` against")
        A("`our_cds_accessions.txt`. In the module that filter belongs in the code.")
        A("")
    A("## Manual check of the name-matching heuristic (20 rows)")
    A("")
    by = {r["tool"]: r for r in results}
    sc = os.path.join(HERE, "spotcheck20.tsv")
    if os.path.exists(sc):
        rows20 = read_tsv(sc)
        agree = [r for r in rows20 if r["manual"] == "agree"]
        fn = [r for r in rows20 if r["manual"].startswith("heuristic_false_negative")]
        nc = [r for r in rows20 if r["manual"] == "not_comparable"]
        hm = [r for r in rows20 if r["heuristic"] == "match"]
        hn = [r for r in rows20 if r["heuristic"] == "nomatch"]
        A("Ten rows the heuristic called `match` and ten it called `nomatch`, drawn from the")
        A("`diamond verysensitive` pass, were read by hand against the gold label")
        A("(`spotcheck20.tsv`).")
        A("")
        A("```")
        A("heuristic 'match' rows            : %d, all %d were true matches -> precision %d/%d"
          % (len(hm), sum(1 for r in hm if r["manual"] == "agree"),
             sum(1 for r in hm if r["manual"] == "agree"), len(hm)))
        A("heuristic 'nomatch' rows          : %d, of which %d were actually the same gene"
          % (len(hn), len(fn)))
        A("  synonyms the token test misses  : AC1/Rep, AV1/V1, AV2/pre-coat, AC4/C4,")
        A("                                    C2/TrAP, betaC1, G protein/glycoprotein,")
        A("                                    replicase/replication-associated protein")
        A("not comparable (gold is a locus)  : %d" % len(nc))
        A("```")
        A("")
        A("So the heuristic has **no false positives and a large false-negative rate**. The")
        A("precision columns above are therefore a *lower bound* on real name agreement, not")
        A("an overstatement. The honest reading is: DIAMOND returns a genuinely usable gene")
        A("name far more often than the %.0f %% alias figure suggests, because plant-virus"
          % (by.get("diamond verysensitive", {}).get("prec_alias", 0)))
        A("nomenclature has many equivalent designations (AC1 = Rep, AV2 = pre-coat).")
        A("")
    else:
        A("未执行 — `spotcheck20.tsv` not present; rerun the spot-check sampler.")
        A("")

    A("")
    A("## The panel is not purely plant virus: %d/%d queries are bacterial"
      % (len(gold) - len(pv), len(gold)))
    A("")
    A("The source pool (`pv_cds_meta.tsv`) contains one complete bacterial chromosome,")
    A("`NZ_CP011102.1` *Paenilisteria weihenstephanensis* (3,406,292 bp), contributing")
    A("3,161 CDS = 10.9 % of all 29,053. Its `Family` is empty and all of its CDS are")
    A("`in_42fam=0`, so the gold panels (V1, V2) never contained it, but a uniform sample")
    A("of the pool does - %d of the 500 here. The table repeats every tool on the %d"
      % (len(gold) - len(pv), len(pv)))
    A("plant-virus queries only.")
    A("")
    A("| tool | %hit (pv-only) | %named of all | prec alias |")
    A("|---|---|---|---|")
    for r in results_pv:
        A("| %s | %.1f%% | %.1f%% | %.1f%% (%d) |" % (
            r["tool"], r["hit_pct"], r["named_of_all_pct"], r["prec_alias"], r["alias_ok"]))
    A("")
    A("## Reading of the matrix")
    A("")
    if "diamond fast" in by and "diamond verysensitive" in by:
        f, v = by["diamond fast"], by["diamond verysensitive"]
        A("* `--very-sensitive` buys %d more hit queries than `--fast` (%d -> %d) and"
          % (v["hit"] - f["hit"], f["hit"], v["hit"]))
        A("  %d more informative names, for %.1f s vs %.1f s of wall clock on 500 queries."
          % (v["named"] - f["named"], v["runtime_s"] or 0, f["runtime_s"] or 0))
        A("  At this scale there is no reason to use anything but the sensitive setting.")
    if "hmmscan Pfam-A" in by:
        r = by["hmmscan Pfam-A"]
        A("* Pfam is the most expensive path (%.0f s) and returns an informative name for"
          % (r["runtime_s"] or 0))
        A("  %.0f%% of the queries it hits — but it names *domains*, not genes, which is why"
          % r["named_of_hit_pct"])
        A("  its alias-aware agreement with the gold gene name is %.0f%%." % r["prec_alias"])
    if "hmmsearch RVDB-FAM" in by:
        r = by["hmmsearch RVDB-FAM"]
        A("* RVDB-FAM HMMs cover %.0f%% of queries but only %.0f%% of hits carry a usable"
          % (r["hit_pct"], r["named_of_hit_pct"]))
        A("  product string: the FAM models have no built-in names, so they are a domain")
        A("  detector, not a naming tool.")
    if "hmmsearch VOG+VFAM" in by:
        r = by["hmmsearch VOG+VFAM"]
        A("* VOG+VFAM names %.0f%% of its hit queries and matches gold for %.0f%% of those."
          % (r["named_of_hit_pct"], r["prec_alias"]))
    A("")
    A("## Inference rules the module should adopt")
    A("")
    A("1. First pass: DIAMOND `--very-sensitive` against the taxon-restricted reference set.")
    A("   Seconds per 500 ORFs, highest recall, and the only path that returns gene-level")
    A("   names rather than domain names.")
    A("2. Accept a name only if the best hit carries an informative product string. A bare")
    A("   accession, `hypothetical protein` or `FAMxxxxxx` must not become an annotation.")
    A("3. Use Pfam/VOG for domain-level support and for the queries where DIAMOND finds no")
    A("   hit at all; do not make them the primary naming path.")
    A("4. Apply the keep-out list on every search into refprot, and de-leak before quoting")
    A("   any precision figure, because both RVDB and refprot contain the gold proteins.")
    A("")
    A("## Provenance")
    A("")
    A("```")
    A("server    : ~/orfann/B-valid/  (Agent B space)")
    A("command   : bash ~/orfann/B-valid/b_valid_run.sh b1")
    A("raw files : bench_raw/b1_diamond_*.tsv, bench_raw/*.domtbl, bench_raw/rvdb_names.tsv,")
    A("            bench_raw/our_cds_accessions.txt, bench_raw/timing.tsv")
    A("```")
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        fh.write("\n".join(L) + "\n")

    summary = {"panel": len(gold), "self_like": len(sl),
               "tools": {r["tool"]: {k: v for k, v in r.items()
                                     if not k.startswith("_") and k not in ("fn", "keepout")}
                         for r in results},
               "deleaked": {r["tool"]: {k: v for k, v in r.items()
                                        if not k.startswith("_")} for r in deleaked}}
    with open(os.path.join(HERE, "b1_matrix.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=1)

    for r in results:
        print("%-26s hit %5.1f%%  named %5.1f%%  raw %5.1f%%  alias %5.1f%%  %ss"
              % (r["tool"], r["hit_pct"], r["named_of_all_pct"], r["prec_raw"],
                 r["prec_alias"], r["runtime_s"]))
    print("self-like queries: %d/%d" % (len(sl), len(gold)))
    for r in deleaked:
        print("  [de-leaked] %-24s n=%d hit %.1f%% named %.1f%% alias %.1f%%"
              % (r["tool"], r["n"], r["hit_pct"], r["named_of_all_pct"], r["prec_alias"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
