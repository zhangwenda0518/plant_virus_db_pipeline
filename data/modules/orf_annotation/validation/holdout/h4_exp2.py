#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h4_exp2.py -- EXPERIMENT 2: whole-genome hold-out, end to end.

The user question is "a new virus arrives, I have only its genome -- what does
the module say?".  This script reproduces that path:

    genome FASTA
      -> 24.orf_annotation/orf_finder.py      (table 11, min 100 aa, pipeline
                                               default starts ATG,GTG,TTG)
      -> 24.orf_annotation/lite_annotate.py   (offline BLASTP vs
                                               static_data/orfann_lite_ref)
      -> DIAMOND --very-sensitive vs the 712 k reference (server), at three
         reference-set states, then annotate_engine.py merges and names
      -> compared against the GenBank CDS of the same genome

Reference-set states (see h3_exp1.py for the definition of the levels; the
removal here is computed from the genome's *annotated* proteins, a fixed,
non-circular definition of "this virus"):

    L0_full   refprot as shipped
    L_p90     >=90 % relatives removed  -- "a new isolate of a known species
                                            group"
    L_p30     >=30 % relatives removed  -- "a genuinely new virus"

Selection of the 6 genomes (one per family) is *measured*, not assumed: every
complete genome in the pool with >=3 annotated CDS is scored for how close it
sits to refprot (``results/exp2_maxid.tsv``), and the least-represented genome
of each of the six most populated families is taken.  If the measurement says
no genome is absent from the reference -- it does -- the report says so and the
novelty is created by reference-set surgery instead of pretending.

Usage
  python -I h4_exp2.py prepare     # select, extract, predict ORFs, lite ref, pool
  python -I h4_exp2.py score       # after `bash h2_server.sh run exp2`
"""

import argparse
import collections
import json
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
LITE_FILT_FAA = os.path.join(H.PANELS, "lite_filt.faa")
LITE_FILT_TSV = os.path.join(H.PANELS, "lite_filt.tsv")
METHODS = [("orfann_L0_full", "DIAMOND vs refprot as shipped"),
           ("orfann_L_p90", "DIAMOND vs refprot minus >=90% relatives"),
           ("orfann_L_p30", "DIAMOND vs refprot minus >=30% relatives"),
           ("lite_ref", "offline BLASTP vs static_data/orfann_lite_ref"),
           ("lite_filt", "offline BLASTP vs lite ref minus >=30% relatives")]


# -------------------------------------------------------------------------
# prepare
# -------------------------------------------------------------------------
def maxid_table(raw_dir):
    """results/exp2_maxid.tsv: how close every candidate genome sits to refprot.

    Reads the shortlist proteins' DIAMOND hits against the unfiltered reference
    and records, per genome, the highest identity any of its proteins reaches.
    This is the measurement the brief asks for ("check by accession AND by
    >=90 % id"); the genome choice is made from it rather than assumed.
    """
    meta = H.read_tsv(os.path.join(H.PANELS, "exp2_shortlist.meta.tsv"))
    by_acc = collections.defaultdict(list)
    for r in meta:
        by_acc[r["accession"]].append(r)
    d_tsv = os.path.join(raw_dir, "exp2sel.L0_full.diamond.tsv")
    if not os.path.exists(d_tsv):
        raise SystemExit("missing %s (run: bash h2_server.sh run exp2sel)" % d_tsv)
    per_q = {}
    for line in open(d_tsv, encoding="utf-8", errors="replace"):
        p = line.rstrip("\n").split("\t")
        if len(p) < 9:
            continue
        q, pid = p[0], float(p[2])
        cur = per_q.get(q)
        if cur is None or pid > cur[0]:
            per_q[q] = (pid, p[1])
    lite = {r["key"] for r in H.iter_tsv(H.LITE_TSV)}
    out = []
    for acc, rs in sorted(by_acc.items()):
        scored = [(per_q[r["qid"]][0], per_q[r["qid"]][1])
                  for r in rs if r["qid"] in per_q]
        best = max(scored, default=(0.0, "-"))
        pids = [x[0] for x in scored]
        out.append([acc, rs[0]["family"], rs[0]["species"], len(rs),
                    round(best[0], 1), best[1],
                    sum(1 for x in pids if x >= 90),
                    sum(1 for x in pids if x >= 99),
                    sum(1 for r in rs if r["key"] in lite)])
    H.write_tsv(os.path.join(H.RESULTS, "exp2_maxid.tsv"),
                ["accession", "family", "species", "n_proteins", "max_pident",
                 "best_subject", "n_ge90", "n_ge99", "lite_key_hits"], out)
    absent = sum(1 for r in out if r[4] < 90.0)
    print("[h4] %d candidate genomes scored; %d with max identity < 90 %%"
          % (len(out), absent), file=sys.stderr)
    return out


def choose_genomes():
    rows = H.read_tsv(os.path.join(H.RESULTS, "exp2_maxid.tsv"))
    by_fam = collections.defaultdict(list)
    for r in rows:
        by_fam[r["family"]].append(r)
    chosen = []
    for fam in sorted(by_fam):
        cand = sorted(by_fam[fam],
                      key=lambda r: (int(r["n_ge99"]), int(r["lite_key_hits"]),
                                     r["accession"]))
        chosen.append((fam, cand[0]))
    # one genome per family, the six most populated families first
    chosen.sort(key=lambda t: (-len(by_fam[t[0]]), t[0]))
    out = chosen[:6]
    rows_out = []
    for fam, r in out:
        rows_out.append([r["accession"], fam, r["species"], r["n_proteins"],
                         r["max_pident"], r["n_ge90"], r["n_ge99"],
                         r["lite_key_hits"],
                         len(by_fam[fam])])
    H.write_tsv(os.path.join(H.RESULTS, "exp2_choice.tsv"),
                ["accession", "family", "species", "n_proteins", "max_pident",
                 "n_ge90", "n_ge99", "lite_key_hits", "n_candidates_in_family"],
                rows_out)
    print("[h4] selected %d genomes:" % len(rows_out), file=sys.stderr)
    for r in rows_out:
        print("   %-14s %-16s n=%-3d maxid=%s n>=90=%s n>=99=%s lite=%s"
              % (r[0], r[1], int(r[3]), r[4], r[5], r[6], r[7]),
              file=sys.stderr)
    return [r[0] for r in rows_out]


def extract_genomes(accs):
    want = set(accs)
    path = os.path.join(H.PANELS, "exp2_genomes.fna")
    recs = []
    for name, _d, seq in H.read_faa(path):
        if name in want:
            recs.append((name, "", seq))
    H.write_faa(os.path.join(H.PANELS, "exp2_sel.fna"), recs)
    print("[h4] extracted %d/%d genome sequences" % (len(recs), len(want)),
          file=sys.stderr)
    return [r[0] for r in recs]


def run_orf_finder(acc):
    faa = os.path.join(H.PANELS, "orfs_%s.faa" % acc)
    tsv = os.path.join(H.PANELS, "orfs_%s.tsv" % acc)
    one = os.path.join(H.PANELS, "_one_%s.fna" % acc)
    src = os.path.join(H.PANELS, "exp2_sel.fna")
    H.write_faa(one, (r for r in H.read_faa(src) if r[0] == acc))
    if not os.path.exists(faa) or not os.path.exists(tsv):
        cmd = [sys.executable, "-I", H.ORF_FINDER, "--fasta", one,
               "--out-faa", faa, "--out-tsv", tsv,
               "--min-aa", "100", "--table", "11", "--starts", "ATG,GTG,TTG"]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              errors="replace")
        if proc.returncode != 0:
            raise SystemExit("orf_finder failed for %s:\n%s" % (acc, proc.stderr))
    n = sum(1 for _ in H.read_faa(faa))
    print("[h4] %s ORFs=%d" % (acc, n), file=sys.stderr)
    return n


def build_gold(acc):
    """gold_<acc>.faa : the genome's annotated proteins (for the removal scan)."""
    meta = [r for r in H.iter_tsv(os.path.join(H.PANELS,
                                               "exp2_shortlist.meta.tsv"))
            if r["accession"] == acc]
    recs = []
    for r in H.read_faa(os.path.join(H.PANELS, "exp2_shortlist.faa")):
        if r[0] in {m["qid"] for m in meta}:
            recs.append((r[0], "", r[2]))
    out = os.path.join(H.PANELS, "gold_%s.faa" % acc)
    H.write_faa(out, recs)
    return len(recs)


def build_pool(accs):
    recs = []
    for acc in accs:
        for name, _d, seq in H.read_faa(os.path.join(H.PANELS,
                                                     "orfs_%s.faa" % acc)):
            recs.append((name, "", seq))
    H.write_faa(os.path.join(H.PANELS, "exp2_orfs_pool.faa"), recs)
    print("[h4] pooled %d ORFs for the HMMER pass" % len(recs), file=sys.stderr)


def build_lite_filter(accs):
    """Drop lite-reference entries that are >=30 %-id relatives of any genome.

    The lite reference is distilled from our own CDS, so for any genome that
    lives in that pool its own proteins are inside the lite reference.  The
    filtered copy is what "a new virus" would actually be searched against.
    """
    import shutil
    q = []
    for acc in accs:
        q.extend(H.read_faa(os.path.join(H.PANELS, "gold_%s.faa" % acc)))
    qfa = os.path.join(H.PANELS, "_exp2_gold_pool.faa")
    H.write_faa(qfa, q)
    raw = os.path.join(H.PANELS, "_lite_relatives.tsv")
    blastp = shutil.which("blastp")
    if not blastp:
        print("[h4] blastp missing: lite-ref filtering skipped", file=sys.stderr)
        return None
    cmd = [blastp, "-query", qfa, "-subject", H.LITE_FAA,
           "-outfmt", "6 qseqid sseqid pident length qlen slen evalue",
           "-evalue", "1e-5", "-max_target_seqs", "10000", "-out", raw]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        print("[h4] blastp for lite filtering failed: %s"
              % (proc.stderr or "")[-300:], file=sys.stderr)
        return None
    drop = set()
    for line in open(raw, encoding="utf-8", errors="replace"):
        p = line.rstrip("\n").split("\t")
        if len(p) < 7:
            continue
        try:
            pid = float(p[2]); aln = int(p[3]); ql = int(p[4]); sl = int(p[5])
        except ValueError:
            continue
        if pid < 30.0:
            continue
        if aln < 0.5 * min(ql, sl) or aln < 0.5 * ql:
            continue
        drop.add(p[1])
    H.write_faa(LITE_FILT_FAA, (r for r in H.read_faa(H.LITE_FAA)
                                if r[0] not in drop))
    with open(H.LITE_TSV, "r", encoding="utf-8", errors="replace",
              newline="") as src, \
            open(LITE_FILT_TSV, "w", encoding="utf-8", newline="") as dst:
        header = src.readline()
        dst.write(header)
        hdr = header.rstrip("\r\n").split("\t")
        i_ref = hdr.index("ref_id")
        kept = 0
        for line in src:
            p = line.rstrip("\r\n").split("\t")
            if len(p) > i_ref and p[i_ref] not in drop:
                dst.write(line)
                kept += 1
    print("[h4] lite ref: %d entries dropped as >=30%% relatives, %d kept"
          % (len(drop), kept), file=sys.stderr)
    return {"dropped": len(drop), "kept": kept}


def prepare(args):
    accs = choose_genomes()
    accs = extract_genomes(accs)
    with open(os.path.join(H.PANELS, "exp2_list.txt"), "w",
              encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(accs) + "\n")
    for acc in accs:
        run_orf_finder(acc)
        build_gold(acc)
    build_pool(accs)
    build_lite_filter(accs)
    H.write_json(os.path.join(H.RESULTS, "exp2_prepare.json"),
                 {"genomes": accs})
    return 0


# -------------------------------------------------------------------------
# scoring helpers
# -------------------------------------------------------------------------
def gold_cds(acc):
    """[(protein_id, strand, [(s,e)], nt_len, gold_function, class, locus)]"""
    G = H.load_module(H.GOLD_SCRIPT, "gold_orf_holdout")
    out = []
    for r in H.iter_tsv(H.PV_META):
        if (r.get("accession") or "").strip() != acc:
            continue
        loc = G.parse_location(r.get("location") or "")
        if not loc:
            continue
        strand, segs, _partial = loc
        nt = sum(e - s + 1 for s, e in segs)
        prod = (r.get("product") or "").strip()
        out.append({
            "protein_id": r.get("protein_id", ""),
            "strand": strand, "segs": segs, "nt": nt,
            "gold": prod, "class": H.sem_class(prod),
            "fine": H.fine_class(prod),
            "locus": int(bool(H.looks_like_locus(prod))),
        })
    return out


def parse_orfs(tsv_path):
    out = {}
    for r in H.iter_tsv(tsv_path):
        try:
            out[r["orf_id"]] = {"start": int(r["start"]), "end": int(r["end"]),
                                "strand": r["strand"],
                                "aa_len": int(r["aa_len"])}
        except (KeyError, ValueError):
            continue
    return out


def overlap_nt(orf, cds):
    if orf["strand"] != cds["strand"]:
        return 0
    tot = 0
    for s, e in cds["segs"]:
        a = max(orf["start"], s)
        b = min(orf["end"], e)
        if b >= a:
            tot += b - a + 1
    return tot


def best_orf_for(cds, orfs):
    best, best_cov = None, 0.0
    for oid, o in orfs.items():
        cov = overlap_nt(o, cds) / float(cds["nt"]) if cds["nt"] else 0.0
        if cov > best_cov:
            best, best_cov = oid, cov
    return best, best_cov


def engine_rows(diamond_tsv, orf_tsv, orf_faa, out_tsv, domtbl=None):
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
        raise SystemExit("annotate_engine failed (%s):\n%s\n%s"
                         % (orf_tsv, proc.stdout[-1500:], proc.stderr[-2500:]))
    return {r["orf_id"]: r for r in H.iter_tsv(out_tsv)}


def score_predictions(acc, rows, orfs, gold, label):
    """rows: orf_id -> engine-like dict with canonical_function."""
    n_orf = len(orfs)
    annotated = [o for o in orfs if (rows.get(o, {}).get("canonical_function")
                                     or "").strip()]
    called = [o for o in orfs if str(rows.get(o, {}).get("is_gene_call", "0")) == "1"]
    # gold-driven recall
    rec_any = rec_called = rec_called_d = 0
    cls_n = cls_ok = 0
    missed = []
    for c in gold:
        oid, cov = best_orf_for(c, orfs)
        if cov < 0.9:
            missed.append((c, cov))
            continue
        rec_any += 1
        r = rows.get(oid) or {}
        if str(r.get("is_gene_call", "0")) == "1":
            rec_called += 1
        # the DIAMOND clause alone: on a novel protein the HMMER clause fires
        # for almost everything, so the two are reported separately
        if "diamond(" in (r.get("call_reason") or ""):
            rec_called_d += 1
        if c["fine"] != "other":
            pred = (r.get("canonical_function") or "").strip()
            pf = H.fine_class(pred)
            if pf != "other":
                cls_n += 1
                cls_ok += 1 if pf == c["fine"] else 0
    # false naming: an ORF with an assigned class that overlaps no gold CDS
    false_named = 0
    for oid, o in orfs.items():
        pred = (rows.get(oid) or {}).get("canonical_function") or ""
        if H.fine_class(pred) == "other":
            continue
        # "this ORF is not a gene": less than half of the ORF's own
        # nucleotides fall inside any annotated CDS
        o_nt = o["end"] - o["start"] + 1
        if not any(overlap_nt(o, c) >= 0.5 * o_nt for c in gold):
            false_named += 1
    return {
        "_missed": missed,
        "method": label, "n_orf": n_orf,
        "annotated": len(annotated), "annotated_pct": H.pct(len(annotated), n_orf),
        "called": len(called), "called_pct": H.pct(len(called), n_orf),
        "unannotated": n_orf - len(annotated),
        "gold_n": len(gold),
        "recovered": rec_any, "recovered_pct": H.pct(rec_any, len(gold)),
        "called_gold": rec_called, "called_gold_pct": H.pct(rec_called, len(gold)),
        "called_gold_d": rec_called_d,
        "called_gold_d_pct": H.pct(rec_called_d, len(gold)),
        "cls_n": cls_n, "cls_ok": cls_ok,
        "cls_prec_pct": H.pct(cls_ok, cls_n),
        "false_named": false_named,
        "false_named_pct": H.pct(false_named, n_orf),
    }


def score(args):
    accs = [l.strip() for l in open(os.path.join(H.PANELS, "exp2_list.txt"),
                                    encoding="utf-8") if l.strip()]
    os.makedirs(args.raw, exist_ok=True)
    dom = (os.path.join(args.raw, "exp2.pfam.domtbl"),
           os.path.join(args.raw, "exp2.vog.domtbl"),
           os.path.join(args.raw, "exp2.rvdb.domtbl"))
    use_dom = all(os.path.exists(p) for p in dom)
    missed_rows = []
    if not use_dom:
        print("[h4] HMMER domtbls not present: scoring DIAMOND-only", file=sys.stderr)
    table, detail = [], []
    # ---- offline lite annotation (both reference variants) ---------------
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "lite_annotate_mod", os.path.join(H.MODULE, "lite_annotate.py"))
    la = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(la)
    def _subject_only(ref):
        """Pin the search to blastp -subject.

        lite_annotate ensures one database per machine (``lite_blast``) and only
        compares mtimes, so two different lite references would otherwise be
        served by whichever database was built last.  -subject takes the FASTA
        directly, which is what this comparison needs.
        """
        ref.makeblastdb = None
        ref.backend, ref.db_path = ref._probe_backend()
        return ref
    lite_variants = [("lite_ref", _subject_only(la.LiteRef(threads=8)))]
    if os.path.exists(LITE_FILT_FAA) and os.path.exists(LITE_FILT_TSV):
        lite_variants.append(("lite_filt", _subject_only(la.LiteRef(
            ref_tsv=LITE_FILT_TSV, ref_faa=LITE_FILT_FAA, threads=8))))
    lite_rows = {}
    for label, ref in lite_variants:
        for acc in accs:
            q = {n: s for n, _d, s in
                 H.read_faa(os.path.join(H.PANELS, "orfs_%s.faa" % acc))}
            ann = ref.annotate(q, workdir=os.path.join(H.PANELS, "litework"))
            lite_rows[(label, acc)] = ann
        print("[h4] lite variant %-9s backend=%s available=%s"
              % (label, getattr(ref, "backend", "?"), ref.available()),
              file=sys.stderr)

    for acc in accs:
        orfs = parse_orfs(os.path.join(H.PANELS, "orfs_%s.tsv" % acc))
        gold = gold_cds(acc)
        orf_faa = os.path.join(H.PANELS, "orfs_%s.faa" % acc)
        orf_tsv = os.path.join(H.PANELS, "orfs_%s.tsv" % acc)
        # --- server DIAMOND levels ---------------------------------------
        for label, _desc in METHODS[:3]:
            level = label.replace("orfann_", "")
            d_tsv = os.path.join(args.raw, "E2_%s.%s.diamond.tsv" % (acc, level))
            if not os.path.exists(d_tsv):
                print("[h4] MISSING %s" % d_tsv, file=sys.stderr)
                continue
            out_tsv = os.path.join(H.PANELS, "annot_%s_%s.tsv" % (acc, level))
            rows = engine_rows(d_tsv, orf_tsv, orf_faa, out_tsv,
                               domtbl=dom if use_dom else None)
            s = score_predictions(acc, rows, orfs, gold, label)
            if label == "orfann_L0_full":
                for c, cov in s.get("_missed", []):
                    missed_rows.append([acc, c["protein_id"], c["nt"],
                                        round(cov, 3), c["gold"],
                                        str(c["segs"])])
            s.update({"accession": acc})
            table.append(s)
            for oid, r in rows.items():
                detail.append([acc, label, oid, r.get("start"), r.get("end"),
                               r.get("length"), (r.get("canonical_function") or ""),
                               r.get("function_source"), r.get("is_gene_call"),
                               r.get("diamond_pid"), r.get("diamond_eval")])
        # --- offline lite variants ---------------------------------------
        for label, _desc in METHODS[3:]:
            ann = lite_rows.get((label, acc))
            if ann is None:
                continue
            rows = {}
            for oid, a in ann.items():
                rows[oid] = {"canonical_function": a.get("canonical_function", ""),
                             "function_source": a.get("function_source", ""),
                             "is_gene_call": "1" if a.get("canonical_function")
                             else "0",
                             # the lite gate is a homology gate
                             "call_reason": ("diamond(lite)" if
                                             a.get("canonical_function") else
                                             "no_evidence"),
                             "diamond_pid": a.get("diamond_pid", ""),
                             "diamond_eval": a.get("diamond_eval", ""),
                             "start": orfs.get(oid, {}).get("start"),
                             "end": orfs.get(oid, {}).get("end"),
                             "length": orfs.get(oid, {}).get("aa_len")}
            s = score_predictions(acc, rows, orfs, gold, label)
            s.update({"accession": acc})
            table.append(s)
            for oid, r in rows.items():
                detail.append([acc, label, oid, r.get("start"), r.get("end"),
                               r.get("length"), r.get("canonical_function") or "",
                               r.get("function_source"), r.get("is_gene_call"),
                               r.get("diamond_pid"), r.get("diamond_eval")])
        print("[h4] %s gold_cds=%d done" % (acc, len(gold)), file=sys.stderr)

    cols = ["accession", "method", "n_orf", "annotated", "annotated_pct",
            "called", "called_pct", "unannotated", "gold_n", "recovered",
            "recovered_pct", "called_gold", "called_gold_pct",
            "called_gold_d", "called_gold_d_pct", "cls_n",
            "cls_ok", "cls_prec_pct", "false_named", "false_named_pct"]
    for r in table:
        r.pop("_missed", None)
    H.write_tsv(os.path.join(H.RESULTS, "exp2_genomes.tsv"), cols,
                [[r.get(c, "") for c in cols] for r in table])
    H.write_tsv(os.path.join(H.RESULTS, "exp2_detail.tsv"),
                ["accession", "method", "orf_id", "start", "end", "aa_len",
                 "canonical_function", "function_source", "is_gene_call",
                 "diamond_pid", "diamond_eval"], detail)
    H.write_tsv(os.path.join(H.RESULTS, "exp2_missed.tsv"),
                ["accession", "protein_id", "nt_len", "best_cov",
                 "gold_function", "segments"], missed_rows)

    # aggregate per method
    agg = {}
    for m, _d in METHODS:
        rs = [r for r in table if r["method"] == m]
        if not rs:
            continue
        agg[m] = {
            "genomes": len(rs),
            "n_orf": sum(r["n_orf"] for r in rs),
            "annotated_pct": H.pct(sum(r["annotated"] for r in rs),
                                   sum(r["n_orf"] for r in rs)),
            "called_pct": H.pct(sum(r["called"] for r in rs),
                                sum(r["n_orf"] for r in rs)),
            "recovered_pct": H.pct(sum(r["recovered"] for r in rs),
                                   sum(r["gold_n"] for r in rs)),
            "called_gold_pct": H.pct(sum(r["called_gold"] for r in rs),
                                     sum(r["gold_n"] for r in rs)),
            "called_gold_d_pct": H.pct(sum(r["called_gold_d"] for r in rs),
                                       sum(r["gold_n"] for r in rs)),
            "cls_prec_pct": H.pct(sum(r["cls_ok"] for r in rs),
                                  sum(r["cls_n"] for r in rs)),
            "cls_n": sum(r["cls_n"] for r in rs),
            "cls_ok": sum(r["cls_ok"] for r in rs),
            "false_named": sum(r["false_named"] for r in rs),
            "false_named_pct": H.pct(sum(r["false_named"] for r in rs),
                                     sum(r["n_orf"] for r in rs)),
        }
    H.write_json(os.path.join(H.RESULTS, "exp2_summary.json"), agg)
    for m, a in agg.items():
        print("  %-14s orfs=%4d annot=%5.1f%% called=%5.1f%% rec=%5.1f%% "
              "called_gold=%5.1f%% cls_prec=%5.1f%% false_named=%5.1f%%"
              % (m, a["n_orf"], a["annotated_pct"], a["called_pct"],
                 a["recovered_pct"], a["called_gold_pct"], a["cls_prec_pct"],
                 a["false_named_pct"]), file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("maxid", "prepare", "score"))
    ap.add_argument("--raw", default=os.path.join(H.RESULTS, "raw"))
    args = ap.parse_args(argv)
    if args.mode == "maxid":
        maxid_table(args.raw)
        return 0
    return prepare(args) if args.mode == "prepare" else score(args)


if __name__ == "__main__":
    sys.exit(main())
