#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""annotate_engine.py -- evidence merge + canonical naming for predicted ORFs
(module src/db_builder/orf_annotation).

The engine takes ORFs predicted by ``orf_finder.py`` and produces one annotated
row per ORF from three evidence layers:

  1. DIAMOND blastp against the curated viral protein reference set
     (``refprot.dmnd`` built by ``server/build_refset.sh``);
  2. HMMER domain evidence (hmmscan) against Pfam-A, the VOG/VFAM profile DB
     and the RVDB v31 protein-family profile DB;
  3. a canonical-name cascade identical in priority and naming rules to
     ``analysis/protein_annotation/build_canonical.py`` (Agent A's CDS layer).

Cascade (same order as build_canonical.py's B-branch, restricted to the
evidence a de-novo ORF can have -- it has no verbatim product, no CDS cluster
and no species siblings):

    cluster consensus > species sibling > homology > domain > prediction

For a predicted ORF the first two and the last do not exist, so the effective
order is:

    homology (DIAMOND)  >  domain (HMM)  >  none

Naming rules, alias tables and the cross-kingdom artefact guards
(tetrahydromethanopterin / GPCR / calpain / dynein / ... ) are *imported* from
``build_canonical.py`` rather than re-implemented: the module is imported by
path (``--bc-path``) and its ``Classifier``, ``DomainLayer``, ``is_uninformative``,
``majority``, ``cleanup_title`` and friends are used directly.

Modes
-----
  run   (--run)      execute DIAMOND + hmmscan, then merge. Needs the binaries
                     and the databases (i.e. the build server).
  merge (default)    consume pre-computed ``--diamond-tsv`` / ``--pfam-domtbl``
                     / ``--vog-domtbl`` / ``--rvdb-domtbl`` and merge locally.

Output columns (tab-separated, one row per input ORF):
  orf_id genome strand start end length verbatim canonical_function
  function_source function_confidence domains diamond_ref diamond_pid
  diamond_eval tier diamond_desc naming_ref is_gene_call call_reason

``is_gene_call`` (0/1) is the evidence gate: 1 when the ORF clears at least one
of (a) DIAMOND pident >= 40 and aln/min(qlen,slen) >= 0.6 at E <= 1e-5,
(b) any HMMER domain at i-Evalue <= 1e-5, (c) a hit on our own curated CDS at
>= 95 % identity over >= 90 % coverage; ``call_reason`` names the lines that
fired (``no_evidence`` when none did).  The two columns are appended at the end,
so the original 17-column schema is unchanged.

``function_source`` uses build_canonical.py's vocabulary
(verbatim / consensus_cluster / species_sibling / homology / domain / structure
/ prediction / none); for de-novo ORFs only homology / domain / none occur.
``tier`` follows the E-code used in cds_annot.tsv
(E3_swissprot_homology, E4_rvdb_homology, E4_nr_virus_homology, E6_domain,
E0_unannotated); it is derived from the reference protein's provenance
(``refprot.source.tsv``) when that file is supplied.

Usage (server, heavy mode):
  python -I annotate_engine.py --run --orf-faa orfs.faa --orf-tsv orfs.tsv \
      --dmnd ~/orfann/A-refset/refprot.dmnd \
      --pfam-db ~/database/pfam-v35/Pfam-A.hmm \
      --vog-db ~/hyp_annot_20261029/work/db/vog_all.hmm \
      --rvdb-db ~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm \
      --bin-dir ~/biosoft/binary --hmmer-dir ~/mambaforge/bin \
      --workdir work --threads 32 --out orfs_annotated.tsv

Usage (local, merge only):
  python -I annotate_engine.py --orf-faa orfs.faa --orf-tsv orfs.tsv \
      --diamond-tsv work/orfs.diamond.tsv --pfam-domtbl work/orfs.pfam.domtbl \
      --vog-domtbl work/orfs.vog.domtbl --rvdb-domtbl work/orfs.rvdb.domtbl \
      --sign2func ../analysis/protein_annotation/sign2func.tsv \
      --bc-path ../analysis/protein_annotation/build_canonical.py \
      --ref-source work/refprot.source.tsv --ref-desc work/refprot.desc.tsv \
      --ref-len work/refprot.len.tsv \
      --out orfs_annotated.tsv
"""

import argparse
import importlib.util
import os
import re
import subprocess
import sys

# --------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------
OUT_COLS = [
    "orf_id", "genome", "strand", "start", "end", "length", "verbatim",
    "canonical_function", "function_source", "function_confidence", "domains",
    "diamond_ref", "diamond_pid", "diamond_eval", "tier", "diamond_desc",
    "naming_ref",
    # E fix pass: evidence-gated gene call.  Appended after the original columns
    # so every existing consumer (header-name readers and positional readers of
    # the first 17 columns) keeps working.
    "is_gene_call", "call_reason",
    # segment_orfs (2026-11): fusion decomposition + start correction.  Plain
    # columns, no extra rows, so positional readers stay safe.  `segments` is
    # compact ("1-577:P1 protein;686-1196:...") and only non-empty for
    # composite ORFs; corrected_start/end fire for the wrong-start case.
    "segments", "corrected_start", "corrected_end",
]

DEFAULT_EVALUE = 1e-5

# --- gene-call gate (E fix pass) -------------------------------------------
# An ORF is reported as a gene call when at least one independent line of
# evidence clears its threshold.  Coverage is alignment length over
# min(query length, subject length): a short reference fragment cannot claim
# full coverage of a long ORF, and a fragment ORF cannot claim the whole
# reference.  This is the same identity+coverage idea as the validation gates
# (validation/07_bench_b2.py), tightened for a positive call.
GATE_PIDENT = 40.0          # % identity for the DIAMOND clause
GATE_COV = 0.6              # aln_len / min(qlen, slen)
CURATED_PIDENT = 95.0       # % identity against our own curated CDS
CURATED_COV = 0.9           # aln_len / min(qlen, slen)
GATE_EVALUE = 1e-5

# provenance -> evidence tier (mirrors cds_annot.tsv's tier vocabulary)
SOURCE_TIER = {
    "swissprot": "E3_swissprot_homology",
    "rvdb": "E4_rvdb_homology",
    "refseq": "E4_nr_virus_homology",
    "our_cds": "E4_our_cds_homology",
    "unknown": "E4_virus_homology",
}

DIAMOND_FIELDS = ("qseqid", "sseqid", "pident", "length", "qcovhsp",
                  "scovhsp", "evalue", "bitscore", "stitle",
                  "qstart", "qend")
#: 保留同一批搜索里的多个 HSP —— segment_orfs 靠它把融合 ORF 切成成分段。
#: 只影响保留的 HSP 数量，不增加比对量。旧 9 列 TSV 仍可读：parse_diamond
#: 对缺失列缺省为 0，segment_orfs 拿不到坐标时自然不触发。
DIAMOND_MAX_HSPS = 8


# 远端引擎以 `python -I annotate_engine.py` 运行：隔离模式不把脚本目录放进
# sys.path，普通 import 会失败——所以像 build_canonical 一样按显式路径加载。
try:
    _seg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "segment_orfs.py")
    _seg_spec = importlib.util.spec_from_file_location("segment_orfs_mod", _seg_path)
    segment_orfs = importlib.util.module_from_spec(_seg_spec)
    _seg_spec.loader.exec_module(segment_orfs)
except Exception:  # pragma: no cover
    segment_orfs = None


# --------------------------------------------------------------------------
# build_canonical.py import (naming rules + artefact guards)
# --------------------------------------------------------------------------
def load_bc(path):
    """Import build_canonical.py by path and return the module."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        raise SystemExit("build_canonical.py not found: %s" % path)
    spec = importlib.util.spec_from_file_location("build_canonical_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------
# input tables
# --------------------------------------------------------------------------
def read_tsv_dicts(path):
    rows = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) < len(header):
                p += [""] * (len(header) - len(p))
            rows.append(dict(zip(header, p)))
    return rows


def read_orfs(path):
    """ORF rows from orf_finder.py --out-tsv, keeping files order."""
    out = []
    for r in read_tsv_dicts(path):
        try:
            out.append({
                "orf_id": r["orf_id"],
                "genome": r["genome"],
                "strand": r["strand"],
                "start": r["start"],
                "end": r["end"],
                "length": int(r["aa_len"]),
            })
        except (KeyError, ValueError):
            continue
    return out


def read_id_desc(path):
    """2-column id -> description map (refprot.desc.tsv / source.tsv)."""
    out = {}
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t", 1)
            if len(p) == 2 and p[0]:
                out[p[0]] = p[1].strip()
    return out


def read_id_int(path):
    """2-column id -> int map (refprot.len.tsv: representative id -> aa length)."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) >= 2 and p[0]:
                try:
                    out[p[0]] = int(p[1])
                except ValueError:
                    continue
    return out


# --------------------------------------------------------------------------
# DIAMOND
# --------------------------------------------------------------------------
def parse_diamond(path, evalue):
    """qseqid -> list of hit dicts sorted by bitscore (desc), best first."""
    hits = {}
    if not path or not os.path.exists(path):
        return hits
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 8:
                continue
            try:
                ev = float(p[6])
            except ValueError:
                continue
            if ev > evalue:
                continue
            rec = {
                "sseqid": p[1],
                "pident": float(p[2]),
                "aln": int(p[3]) if p[3] else 0,
                "qcov": float(p[4]) if p[4] else 0.0,
                "scov": float(p[5]) if len(p) > 5 and p[5] else 0.0,
                "evalue": ev,
                "bitscore": float(p[7]) if p[7] else 0.0,
                "stitle": p[8].strip() if len(p) > 8 else "",
                # 2026-11: HSP 坐标（蛋白，1-based inclusive）。
                # 旧 9 列 TSV 没有这两列时缺省 0 -> segment_orfs 不触发。
                "qstart": int(p[9]) if len(p) > 9 and p[9] else 0,
                "qend": int(p[10]) if len(p) > 10 and p[10] else 0,
            }
            hits.setdefault(p[0], []).append(rec)
    for k in hits:
        hits[k].sort(key=lambda h: (-h["bitscore"], h["evalue"]))
    return hits


# --------------------------------------------------------------------------
# HMMER domtblout
# --------------------------------------------------------------------------
def parse_domtbl(path, evalue, mode="scan"):
    """orf -> list of (signature, model_name, accession, desc, score, ev, iev).

    mode='scan'  : hmmscan  (target=model, query=sequence)
    mode='search': hmmsearch(query=model, target=sequence)
    Only the best score per (orf, signature) is kept; the full-sequence
    E-value must be <= evalue.  ``iev`` is the independent domain E-value
    (domtblout column 13), used by the gene-call gate.
    """
    out = {}
    if not path or not os.path.exists(path):
        return out
    best = {}
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            if len(p) < 22:
                continue
            if mode == "scan":
                model, acc, seq = p[0], p[1], p[3]
            else:
                seq, model, acc = p[0], p[3], p[4]
            try:
                ev = float(p[6])
                score = float(p[7])
                iev = float(p[12])
            except ValueError:
                continue
            if ev > evalue:
                continue
            desc = " ".join(p[22:]).strip() if len(p) > 22 else ""
            if desc == "-":
                desc = ""
            sig = acc if acc and acc != "-" else model
            k = (seq, sig)
            if k not in best or score > best[k][4]:
                best[k] = (sig, model, acc, desc, score, ev, iev)
    for (seq, _sig), rec in best.items():
        out.setdefault(seq, []).append(rec)
    for k in out:
        out[k].sort(key=lambda r: -r[4])
    return out


def parse_domain_ev(path, mode="scan", evalue=1e-5):
    """orf -> (best domain i-Evalue, model, signature) for the gene-call gate.

    Independent of ``parse_domtbl``: it applies the *domain* E-value (column 13)
    without a pre-filter on the full-sequence E-value, because a long protein can
    carry one strong domain while its whole-sequence score stays weak.  The
    naming path keeps its original stricter filter.
    """
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            if len(p) < 22:
                continue
            if mode == "scan":
                model, acc, seq = p[0], p[1], p[3]
            else:
                seq, model, acc = p[0], p[3], p[4]
            try:
                iev = float(p[12])
            except ValueError:
                continue
            if iev > evalue:
                continue
            sig = acc if acc and acc != "-" else model
            cur = out.get(seq)
            if cur is None or iev < cur[0]:
                out[seq] = (iev, model, sig)
    return out


# --------------------------------------------------------------------------
# evidence merge
# --------------------------------------------------------------------------
def make_row(orf, pfam_hits, vog_hits, rvdb_hits, sign2func):
    """Build a build_canonical-style row (B1_pfam / B3_vog / B2_cdd)."""
    b1 = []
    for sig, model, acc, desc, score, ev, _iev in pfam_hits:
        # build_canonical expects NAME(PFxxxxx.N)
        label = model or sig
        if acc and acc.startswith("PF") and "." in acc:
            b1.append("%s(%s)" % (label, acc))
        elif acc and acc.startswith("PF"):
            b1.append("%s(%s.1)" % (label, acc))
        else:
            b1.append(label)
    b3 = []
    for sig, model, acc, desc, score, ev, _iev in list(vog_hits) + list(rvdb_hits):
        name = sign2func.get(sig.upper(), "")
        if not name and sig.upper() != model.upper():
            name = sign2func.get(model.upper(), "")
        txt = name or desc
        b3.append("%s:%s" % (sig, txt) if txt else sig)
    return {
        "key": orf["orf_id"],
        "family": "",
        "B1_pfam": ";".join(b1),
        "B2_cdd": "",
        "B3_vog": ";".join(b3),
        "_len": orf["length"],
    }


def gene_call(orf, hits, ref_src, ref_len, dom_ev):
    """Evidence gate: return (is_gene_call, call_reason).

    Three independent lines, any one suffices:
      * DIAMOND  pident >= 40, cov = aln/min(qlen,slen) >= 0.6, E <= 1e-5
      * HMMER    any domain i-Evalue <= 1e-5 (Pfam / VOG / RVDB)
      * curated  hit on one of our own CDS at >= 95 % id, cov >= 0.9

    ``ref_len`` maps reference id -> aa length; when an id is missing the
    hit's own query-coverage column is used instead and the reason says so.
    """
    qlen = orf["length"] or 0
    parts = []

    best = None
    curated = None
    for h in hits:
        slen = ref_len.get(h["sseqid"], 0)
        if slen > 0 and qlen > 0:
            # aln_len can exceed min(qlen,slen) when the shorter sequence
            # contributes gaps, so the ratio is capped at 1
            cov = min(1.0, h["aln"] / float(min(qlen, slen)))
            cov_kind = "cov"
        else:
            cov = h["qcov"] / 100.0
            cov_kind = "qcov"
        if (h["pident"] >= GATE_PIDENT and cov >= GATE_COV
                and h["evalue"] <= GATE_EVALUE):
            if best is None or cov > best[0]:
                best = (cov, h, cov_kind)
        # curated-similarity clause, independent of the generic one
        if (curated is None and ref_src.get(h["sseqid"]) == "our_cds"
                and h["pident"] >= CURATED_PIDENT and cov >= CURATED_COV):
            curated = (h, cov_kind, cov)
    if curated is not None:
        h, cov_kind, cov = curated
        parts.append("curated(pid=%.1f,%s=%.2f,e=%.1g)" % (
            h["pident"], cov_kind, cov, h["evalue"]))
    if best is not None:
        cov, h, cov_kind = best
        parts.insert(0, "diamond(pid=%.1f,%s=%.2f,qcov=%.2f,e=%.1g)" % (
            h["pident"], cov_kind, cov, h["qcov"] / 100.0, h["evalue"]))

    if dom_ev:
        iev, model, sig = dom_ev
        parts.append("hmmer(%s:%s,iev=%.1g)" % (sig, model, iev))

    if not parts:
        return 0, "no_evidence"
    return 1, ";".join(parts)


def _diamond_bin(bin_dir):
    """bin_dir 下的 diamond（Windows 上是 diamond.exe）。"""
    if not bin_dir:
        return "diamond"
    p = os.path.join(bin_dir, "diamond")
    if not os.path.exists(p) and os.path.exists(p + ".exe"):
        p += ".exe"
    return p


def merge(engine, args):
    bc = engine["bc"]
    clf = bc.Classifier()
    dom = bc.DomainLayer(clf, engine["sign2func"], {})

    orfs = read_orfs(args.orf_tsv)
    diamond = parse_diamond(args.diamond_tsv, args.evalue)
    pfam = parse_domtbl(args.pfam_domtbl, args.evalue, args.pfam_mode)
    vog = parse_domtbl(args.vog_domtbl, args.evalue, args.vog_mode)
    rvdb = parse_domtbl(args.rvdb_domtbl, args.evalue, args.rvdb_mode)
    # domain-level evidence for the gate (independent of the naming filter)
    d_ev = {}
    for path, mode in ((args.pfam_domtbl, args.pfam_mode),
                       (args.vog_domtbl, args.vog_mode),
                       (args.rvdb_domtbl, args.rvdb_mode)):
        for k, v in parse_domain_ev(path, mode, args.evalue).items():
            cur = d_ev.get(k)
            if cur is None or v[0] < cur[0]:
                d_ev[k] = v
    ref_src = engine["ref_src"]
    ref_desc = engine["ref_desc"]
    ref_len = engine["ref_len"]

    # 2026-11 segment_orfs: 用基因组序列校验纠正后的起点是不是 ATG。
    # 可选 —— 不给 --fasta 时纠正仍会触发，只是不做 ATG 校验。
    genome_seq = {}
    if getattr(args, "fasta", "") and os.path.exists(args.fasta):
        try:
            from orf_finder import read_fasta
            for _h, _d, _s in read_fasta(args.fasta):
                genome_seq[_h.split()[0]] = _s
        except Exception:
            genome_seq = {}

    # 2026-11 orf_refine: 证据补全（嵌套 ORF）+ 同源起点纠正。
    # 需要 --fasta（基因组序列）；补全还需要 --dmnd 才能给候选打同源证据。
    refine_stat = None
    if getattr(args, "refine", False) and genome_seq:
        try:
            from orf_refine import refine as _refine, RefineConfig
            refseq = {}
            if args.ref_faa and os.path.exists(args.ref_faa):
                from orf_finder import read_fasta as _rf
                for _h, _d, _s in _rf(args.ref_faa):
                    refseq[_h.split()[0]] = _s
            best = {}
            for _oid, _lst in diamond.items():
                if not _lst:
                    continue
                _h = _lst[0]
                best[_oid] = {"sseqid": _h["sseqid"], "pident": _h["pident"],
                              "qcov": _h["qcov"], "evalue": _h["evalue"],
                              "bitscore": _h["bitscore"], "len_ratio": 1.0}
            cfg = RefineConfig(
                refseq=refseq, dmnd=args.dmnd,
                diamond_bin=_diamond_bin(args.bin_dir),
                threads=args.threads, evalue=args.evalue,
                max_target_seqs=args.max_target_seqs,
                min_ident=args.refine_min_ident, min_qcov=args.refine_min_qcov,
                min_len_ratio=args.refine_min_len_ratio,
                min_aa=args.refine_min_aa, window=args.refine_window,
                dedupe_subject=args.refine_dedupe_subject,
                workdir=os.path.join(args.workdir, "refine"))
            orfs, best2, refine_stat = _refine(
                genome_seq, orfs, best, cfg,
                complete_orfs=bool(args.dmnd),
                correct=not args.refine_no_correct)
            new_diamond = {}
            for _o in orfs:
                _prev = _o.pop("_prev_id", None)
                _lst = diamond.get(_o["orf_id"]) or (diamond.get(_prev) if _prev else None)
                if _lst:
                    new_diamond[_o["orf_id"]] = _lst
                    continue
                _h = best2.get(_o["orf_id"])
                if _h:
                    new_diamond[_o["orf_id"]] = [{
                        "sseqid": _h["sseqid"], "pident": _h["pident"],
                        "aln": _h.get("aln", 0), "qcov": _h["qcov"],
                        "scov": _h.get("scov", 0.0), "evalue": _h["evalue"],
                        "bitscore": _h["bitscore"], "stitle": "",
                        "qstart": 0, "qend": 0}]
            diamond = new_diamond
            print("annotate_engine: refine added %d ORFs, corrected %d starts"
                  % (refine_stat["added"], refine_stat["corrected"]))
        except Exception as exc:      # 后处理失败不应中断注释
            print("annotate_engine: refine skipped (%s)" % exc)

    rows_out = []
    stat = {"homology": 0, "domain": 0, "none": 0}
    tier_stat = {}
    call_stat = {"call": 0, "nocall": 0}
    reason_stat = {"diamond": 0, "hmmer": 0, "curated": 0}
    seg_stat = {"multi": 0, "startfix": 0}

    for orf in orfs:
        oid = orf["orf_id"]
        row = make_row(orf, pfam.get(oid, []), vog.get(oid, []),
                       rvdb.get(oid, []), engine["sign2func"])

        # --- best diamond hit overall (reported as diamond_ref) ------------
        hits = diamond.get(oid, [])
        dref = dpid = deval = ddesc = dsource = ""
        if hits:
            h = hits[0]
            dref = h["sseqid"]
            dpid = "%.1f" % h["pident"]
            deval = "%.3g" % h["evalue"]
            dsource = ref_src.get(h["sseqid"], "")
            ddesc = ref_desc.get(h["sseqid"]) or h["stitle"]

        # --- segment_orfs: 融合蛋白成分 + 起点纠正 (2026-11) ---------------
        seg_txt = fix_start = fix_end = ""
        if segment_orfs is not None and hits:
            # 自命中（我们自己的 CDS 在 refprot 里，100%/全长）会把成分段
            # 全部压住——按 pident>=99.5 且 qcov>=99 剔除；对真实新病毒没有
            # 自命中，不受影响。
            seg_hits = [x for x in hits
                        if not (x["pident"] >= 99.5 and x["qcov"] >= 99.0)]
            try:
                sres = segment_orfs.segment_orf(
                    {"start": int(orf["start"]), "end": int(orf["end"]),
                     "strand": orf["strand"], "aa_len": int(orf["length"])},
                    seg_hits, seq=genome_seq.get(orf.get("genome")))
                if sres["segments"]:
                    seg_txt = ";".join(
                        "%d-%d:%s" % (s["qstart"], s["qend"],
                                      s["product"] or s["sseqid"])
                        for s in sres["segments"])
                if sres["corrected_start"]:
                    fix_start = str(sres["corrected_start"])
                    fix_end = str(sres["corrected_end"])
                    seg_stat["startfix"] += 1
                if len(sres["segments"]) >= 2:
                    seg_stat["multi"] += 1
            except Exception:
                seg_txt = fix_start = fix_end = ""

        # --- evidence-gated gene call -------------------------------------
        is_call, reason = gene_call(orf, hits, ref_src, ref_len, d_ev.get(oid))
        call_stat["call" if is_call else "nocall"] += 1
        for tag in ("diamond", "hmmer", "curated"):
            if tag + "(" in reason:
                reason_stat[tag] += 1


        # --- (1) homology --------------------------------------------------
        got = False
        for h in hits:
            source = ref_src.get(h["sseqid"], "")
            kind = "sprot" if h["sseqid"].startswith("sp|") else ""
            title = h["stitle"]
            if not title or source == "rvdb":
                # RVDB FASTA headers carry no description; use info.tab
                title = ref_desc.get(h["sseqid"], title)
            title = bc.cleanup_title(title, kind)
            if not title or bc.is_uninformative(title):
                continue
            c = clf.classify(title)
            if not c:
                continue
            if h["pident"] >= 90:
                conf = "high"
            elif h["pident"] >= 50:
                conf = "medium"
            else:
                conf = "low"
            tier = SOURCE_TIER.get(source or "unknown", "E4_virus_homology")
            rows_out.append([
                oid, orf["genome"], orf["strand"], orf["start"], orf["end"],
                orf["length"], "", c[1], "homology", conf,
                dom.architecture(row), dref, dpid, deval, tier, ddesc,
                h["sseqid"], is_call, reason,
                seg_txt, fix_start, fix_end,
            ])
            stat["homology"] += 1
            tier_stat[tier] = tier_stat.get(tier, 0) + 1
            got = True
            break
        if got:
            continue

        # --- (2) conserved domains (same vote as build_canonical E6) ------
        cands = dom.candidates(row)
        dkey, ddisp, dsupport = bc.majority(cands)
        if dkey:
            rows_out.append([
                oid, orf["genome"], orf["strand"], orf["start"], orf["end"],
                orf["length"], "", ddisp, "domain", "medium",
                dom.architecture(row), dref, dpid, deval, "E6_domain", ddesc,
                "", is_call, reason,
                seg_txt, fix_start, fix_end,
            ])
            stat["domain"] += 1
            tier_stat["E6_domain"] = tier_stat.get("E6_domain", 0) + 1
            continue

        # --- (3) nothing ---------------------------------------------------
        rows_out.append([
            oid, orf["genome"], orf["strand"], orf["start"], orf["end"],
            orf["length"], "", "", "none", "none",
            dom.architecture(row), dref, dpid, deval, "E0_unannotated", ddesc,
            "", is_call, reason,
            seg_txt, fix_start, fix_end,
        ])
        stat["none"] += 1
        tier_stat["E0_unannotated"] = tier_stat.get("E0_unannotated", 0) + 1

    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\t".join(OUT_COLS) + "\n")
        for r in rows_out:
            fh.write("\t".join(str(x) for x in r) + "\n")

    print("annotate_engine: orfs=%d homology=%d domain=%d none=%d -> %s" % (
        len(rows_out), stat["homology"], stat["domain"], stat["none"], args.out))
    print("  gene calls: %d/%d (%.1f%%)  evidence lines: diamond=%d hmmer=%d "
          "curated=%d" % (
              call_stat["call"], len(rows_out),
              100.0 * call_stat["call"] / max(1, len(rows_out)),
              reason_stat["diamond"], reason_stat["hmmer"], reason_stat["curated"]))
    if seg_stat["multi"] or seg_stat["startfix"]:
        print("  segments: multi=%d startfix=%d" % (
            seg_stat["multi"], seg_stat["startfix"]))
    for t in sorted(tier_stat):
        print("  %-28s %d" % (t, tier_stat[t]))
    return 0


# --------------------------------------------------------------------------
# heavy mode: run DIAMOND + hmmscan
# --------------------------------------------------------------------------
def shell(cmd, log_path):
    with open(log_path, "a", encoding="utf-8") as log:
        log.write("\n[cmd] %s\n" % " ".join(cmd))
        log.flush()
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        raise SystemExit("command failed (%d): %s\nsee %s" % (
            proc.returncode, " ".join(cmd), log_path))


def run_tools(args):
    os.makedirs(args.workdir, exist_ok=True)
    log = os.path.join(args.workdir, "engine_run.log")
    diamond_bin = os.path.join(args.bin_dir, "diamond")
    hmmscan_bin = os.path.join(args.hmmer_dir, "hmmscan")

    d_out = os.path.join(args.workdir, "orfs.diamond.tsv")
    if not (os.path.exists(d_out) and os.path.getsize(d_out) > 0):
        cmd = [diamond_bin, "blastp", "--query", args.orf_faa,
               "--db", args.dmnd, "--out", d_out, "--outfmt", "6"]
        cmd += list(DIAMOND_FIELDS)
        cmd += ["--evalue", "%.1e" % args.evalue,
                "--max-target-seqs", str(args.max_target_seqs),
                "--max-hsps", str(DIAMOND_MAX_HSPS),
                "--threads", str(args.threads), "--quiet"]
        if args.diamond_args:
            cmd += args.diamond_args.split()
        shell(cmd, log)

    for label, db, mode in (("pfam", args.pfam_db, "scan"),
                            ("vog", args.vog_db, "scan"),
                            ("rvdb", args.rvdb_db, "scan")):
        if not db:
            continue
        out = os.path.join(args.workdir, "orfs.%s.domtbl" % label)
        if os.path.exists(out) and os.path.getsize(out) > 0:
            continue
        cmd = [hmmscan_bin, "--cpu", str(args.threads),
               "-E", "%.1e" % args.evalue,
               "--domE", "%.1e" % args.evalue,
               "--domtblout", out, "--noali",
               "-o", os.devnull, db, args.orf_faa]
        shell(cmd, log)
    print("annotate_engine: tool outputs in %s" % args.workdir)
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Annotate predicted ORFs (DIAMOND + HMMER + canonical merge)")
    ap.add_argument("--orf-faa", required=True)
    ap.add_argument("--orf-tsv", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fasta", default="",
                    help="基因组 FASTA（可选）：给了就用 ATG 校验起点纠正；"
                         "不给时纠正仍会触发，只是不做 ATG 校验")
    ap.add_argument("--run", action="store_true",
                    help="run DIAMOND + hmmscan before merging")
    ap.add_argument("--workdir", default="work")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--evalue", type=float, default=DEFAULT_EVALUE)
    ap.add_argument("--max-target-seqs", type=int, default=25)

    ap.add_argument("--diamond-tsv", default="")
    ap.add_argument("--pfam-domtbl", default="")
    ap.add_argument("--vog-domtbl", default="")
    ap.add_argument("--rvdb-domtbl", default="")
    ap.add_argument("--pfam-mode", choices=("scan", "search"), default="scan")
    ap.add_argument("--vog-mode", choices=("scan", "search"), default="scan")
    ap.add_argument("--rvdb-mode", choices=("scan", "search"), default="scan")

    ap.add_argument("--dmnd", default="")
    ap.add_argument("--pfam-db", default="")
    ap.add_argument("--vog-db", default="")
    ap.add_argument("--rvdb-db", default="")
    ap.add_argument("--bin-dir", default="")
    ap.add_argument("--hmmer-dir", default="")
    ap.add_argument("--diamond-args", default="",
                    help="extra DIAMOND flags (e.g. '--sensitive')")

    ap.add_argument("--bc-path", default=os.path.join(
        "..", "analysis", "protein_annotation", "build_canonical.py"))
    ap.add_argument("--sign2func", default=os.path.join(
        "..", "analysis", "protein_annotation", "sign2func.tsv"))
    ap.add_argument("--ref-source", default="",
                    help="refprot.source.tsv (rep id -> provenance)")
    ap.add_argument("--ref-desc", default="",
                    help="refprot.desc.tsv (rep id -> description)")
    ap.add_argument("--ref-len", default="",
                    help="refprot.len.tsv (rep id -> aa length); needed for the "
                         "gene-call coverage aln/min(qlen,slen).  Without it the "
                         "gate falls back to DIAMOND's query coverage")
    ap.add_argument("--refine", action="store_true",
                    help="证据补全嵌套 ORF + 同源起点纠正（需要 --fasta）")
    ap.add_argument("--ref-faa", default="",
                    help="参考蛋白 FASTA（起点纠正用；不给则只做补全）")
    ap.add_argument("--refine-no-correct", action="store_true",
                    help="只补全，不做起点纠正")
    ap.add_argument("--refine-min-ident", type=float, default=40.0)
    ap.add_argument("--refine-min-qcov", type=float, default=0.7)
    ap.add_argument("--refine-min-len-ratio", type=float, default=0.85)
    ap.add_argument("--refine-min-aa", type=int, default=30)
    ap.add_argument("--refine-window", type=int, default=180)
    ap.add_argument("--refine-dedupe-subject", action="store_true",
                    help="同一参考蛋白只补一条（默认关；实测开启会漏掉正确候选）")

    args = ap.parse_args(argv)

    if args.run:
        if not os.path.isfile(args.orf_faa):
            raise SystemExit("missing --orf-faa: %s" % args.orf_faa)
        if not args.dmnd:
            raise SystemExit("--run needs --dmnd")
        run_tools(args)
        args.diamond_tsv = args.diamond_tsv or os.path.join(
            args.workdir, "orfs.diamond.tsv")
        args.pfam_domtbl = args.pfam_domtbl or os.path.join(
            args.workdir, "orfs.pfam.domtbl")
        args.vog_domtbl = args.vog_domtbl or os.path.join(
            args.workdir, "orfs.vog.domtbl")
        args.rvdb_domtbl = args.rvdb_domtbl or os.path.join(
            args.workdir, "orfs.rvdb.domtbl")

    bc = load_bc(args.bc_path)
    sign2func = bc.load_sign2func(args.sign2func)
    engine = {
        "bc": bc,
        "sign2func": sign2func,
        "ref_src": read_id_desc(args.ref_source) if args.ref_source else {},
        "ref_len": read_id_int(args.ref_len),
        "ref_desc": read_id_desc(args.ref_desc) if args.ref_desc else {},
    }
    print("annotate_engine: sign2func=%d signatures, provenance=%d ids, "
          "descriptions=%d ids, subject lengths=%d ids"
          % (len(sign2func), len(engine["ref_src"]), len(engine["ref_desc"]),
             len(engine["ref_len"])))
    return merge(engine, args)


if __name__ == "__main__":
    sys.exit(main())
