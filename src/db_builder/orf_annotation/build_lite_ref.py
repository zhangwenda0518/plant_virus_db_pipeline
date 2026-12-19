#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_lite_ref.py -- build the LOCAL (laptop) protein reference for
src/db_builder/orf_annotation's Flask app.

The heavy pipeline (`run_pipeline.sh`) searches a 715k-representative DIAMOND
database on the build server.  A browser-facing app cannot do that, so this
script distils our own 29,053 plant-virus CDS into a *light* reference that fits
a laptop and still covers the taxon / function space of the module:

    input   analysis/protein_annotation/cds_annot.tsv   (canonical_function,
            species, family, family_id, domains, evidence_tier per CDS)
            analysis/protein_annotation/families.tsv    (sequence families)
            analysis/hyp_protein/pv_all_cds.faa         (their proteins)
    output  static_data/orfann_lite_ref.tsv    metadata (one row per ref)
            static_data/orfann_lite_ref.faa    sequences (sseqid = ref_id)
            static_data/lite_blast.*           BLAST protein database
            static_data/LITE_REF_STATS.txt     provenance / selection log

Selection (deterministic; no randomness, so rebuilds are byte-stable):
    1. one exemplar per sequence family in families.tsv            (~2,000)
    2. at least one member per (taxon family, canonical_function)  (~1,563)
    3. up to --per-family-id per sequence family
    4. up to --per-taxon per taxon family, spread over functions
    5. round-robin fill over the (taxon family, canonical_function) keys, the
       longest protein of each key first, until --max-seqs is reached

Non-viral rows (empty taxon family and a bacterial ``NZ_``/``WP_`` accession)
are dropped: validation/BENCHMARKS.md section B2 measured that 10.9 % of the CDS
pool is a single bacterial chromosome and that it is the source of the extraneous
reference hits.  The exclusion is logged, not silent.

Usage:
    python -I build_lite_ref.py
    python -I build_lite_ref.py --max-seqs 12000 --per-taxon 40
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from collections import OrderedDict, defaultdict

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MODULE_DIR)))
if MODULE_DIR not in sys.path:
    # `python -I` does not prepend the script directory
    sys.path.insert(0, MODULE_DIR)

DEFAULT_ANN = os.path.join(ROOT, "analysis", "protein_annotation", "cds_annot.tsv")
DEFAULT_FAMS = os.path.join(ROOT, "analysis", "protein_annotation", "families.tsv")
DEFAULT_FAA = os.path.join(ROOT, "analysis", "hyp_protein", "pv_all_cds.faa")
DEFAULT_OUT = os.path.join(MODULE_DIR, "static_data")

# metadata written to orfann_lite_ref.tsv (order matters: it is the contract
# read by lite_annotate.py and re-exported by the app's /api/lite-ref)
REF_COLS = [
    "ref_id", "key", "accession", "protein_id", "species", "genus", "family",
    "in_42fam", "canonical_function", "function_source", "function_confidence",
    "domains", "family_id", "family_size", "family_n_species",
    "family_consensus", "evidence_tier", "aa_len", "selection",
]

# bacterial / non-viral accessions that leak into the CDS pool
_NONVIRAL_RE = re.compile(r"^(NZ_|WP_|CP0\d{5}|AE\d{6}|CP\d{6}\.\d+$)")
_HEADER_PID = re.compile(r"\[protein_id=([^\]]+)\]")


def read_tsv(path):
    """Yield dicts from a TSV; tolerant of short rows."""
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            line = line.rstrip("\r\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            yield dict(zip(header, parts))


def load_proteins(path):
    """key -> sequence, key = '<accession>|<protein_id>' parsed from the header.

    The NCBI-style header is
        >lcl|NC_116488.1_prot_YP_013024979.1_1 [protein=..] [protein_id=..]
    with the accession before ``_prot_``.  Anything unparseable is skipped.
    """
    seqs = OrderedDict()
    name, buf = None, []
    parsed = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name:
                    _store(seqs, name, "".join(buf))
                    parsed += 1
                name, buf = line[1:].strip(), []
            else:
                s = line.strip()
                if s:
                    buf.append(s)
    if name:
        _store(seqs, name, "".join(buf))
        parsed += 1
    return seqs, parsed


def _store(seqs, header, seq):
    if not seq:
        return
    pid = ""
    m = _HEADER_PID.search(header)
    if m:
        pid = m.group(1).strip()
    acc = ""
    head = header.split(None, 1)[0]
    if head.startswith("lcl|"):
        head = head[4:]
    if "_prot_" in head:
        acc = head.split("_prot_", 1)[0]
    if not pid or not acc:
        return
    seqs[acc + "|" + pid] = seq.upper().rstrip("*")


def rank_key(row, seqs):
    """Ordering inside one (family, function) bucket: longest first, stable."""
    return (-len(seqs.get(row["key"], "")), row["key"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the local lite protein reference")
    ap.add_argument("--ann", default=DEFAULT_ANN, help="cds_annot.tsv")
    ap.add_argument("--families", default=DEFAULT_FAMS, help="families.tsv")
    ap.add_argument("--faa", default=DEFAULT_FAA, help="our-CDS protein FASTA")
    ap.add_argument("--outdir", default=DEFAULT_OUT, help="output directory")
    ap.add_argument("--max-seqs", type=int, default=15000,
                    help="hard cap on reference proteins (default 15000)")
    ap.add_argument("--per-family-id", type=int, default=3,
                    help="members kept per sequence family (stage 3)")
    ap.add_argument("--per-taxon", type=int, default=40,
                    help="members kept per taxon family (stage 4)")
    ap.add_argument("--no-blastdb", action="store_true",
                    help="skip makeblastdb even when it is available")
    args = ap.parse_args(argv)

    t0 = time.time()
    for path, label in ((args.ann, "cds_annot.tsv"), (args.faa, "protein FASTA")):
        if not os.path.isfile(path):
            sys.stderr.write("ERROR: %s not found: %s\n" % (label, path))
            return 2
    os.makedirs(args.outdir, exist_ok=True)

    # ---- 1. metadata -----------------------------------------------------
    ann = {}
    n_rows = n_noseq = 0
    for row in read_tsv(args.ann):
        key = row.get("key", "")
        if not key:
            continue
        n_rows += 1
        ann[key] = row
    fam_exemplars = []
    if os.path.isfile(args.families):
        for row in read_tsv(args.families):
            k = row.get("exemplar_key", "")
            if k:
                fam_exemplars.append(k)

    seqs, n_parsed = load_proteins(args.faa)
    sys.stderr.write("loaded %d CDS rows, %d protein sequences\n" % (n_rows, len(seqs)))

    # ---- 2. drop non-viralrows -------------------------------------------
    viral = {}
    dropped_nonviral = defaultdict(int)
    for key, seq in seqs.items():
        row = ann.get(key)
        if row is None:
            n_noseq += 1
            continue
        fam = row.get("family", "").strip()
        acc = row.get("accession", "").strip()
        if not fam and _NONVIRAL_RE.match(acc):
            dropped_nonviral[acc] += 1
            continue
        rec = dict(row)
        rec["aa_len"] = str(len(seq))
        viral[key] = rec
    sys.stderr.write("viral candidates: %d  (skipped %d unannotated, %d non-viral)\n"
                     % (len(viral), n_noseq, sum(dropped_nonviral.values())))

    # ---- 3. buckets ------------------------------------------------------
    by_family_id = defaultdict(list)
    by_taxon = defaultdict(list)
    by_taxon_func = defaultdict(list)
    for key, rec in viral.items():
        by_family_id[rec.get("family_id", "") or "_none"].append(key)
        tax = rec.get("family", "").strip() or "_unknown"
        fn = rec.get("canonical_function", "").strip() or "_unannotated"
        by_taxon[tax].append(key)
        by_taxon_func[(tax, fn)].append(key)
    for bucket in (by_family_id, by_taxon, by_taxon_func):
        for v in bucket.values():
            v.sort(key=lambda k: (-len(seqs[k]), k))

    chosen = OrderedDict()   # key -> stage label (first stage wins)

    def take(key, stage):
        if key in chosen or key not in viral:
            return False
        chosen[key] = stage
        return True

    # stage 1: one exemplar per sequence family
    for key in fam_exemplars:
        take(key, "family_exemplar")
    stage1 = len(chosen)

    # stage 2: every (taxon family, canonical function) has a member
    funcs_sorted = sorted(by_taxon_func)
    for tf in funcs_sorted:
        for key in by_taxon_func[tf]:
            if take(key, "function_cover"):
                break
    stage2 = len(chosen)

    # stage 3: richer sequence-family coverage
    for fid in sorted(by_family_id):
        for key in by_family_id[fid][:args.per_family_id]:
            take(key, "family_fill")
    stage3 = len(chosen)

    # stage 4: taxon coverage spread over functions
    for tax in sorted(by_taxon):
        # round-robin over this taxon's functions so one big CDS set
        # (e.g. 3,133 coat proteins) does not eat the quota
        pools = [by_taxon_func[(tax, fn)] for (t, fn) in funcs_sorted if t == tax]
        idx = [0] * len(pools)
        taken = 0
        while taken < args.per_taxon and any(idx[i] < len(p) for i, p in enumerate(pools)):
            progressed = False
            for i, pool in enumerate(pools):
                if taken >= args.per_taxon:
                    break
                while idx[i] < len(pool) and pool[idx[i]] in chosen:
                    idx[i] += 1
                if idx[i] < len(pool):
                    take(pool[idx[i]], "taxon_fill")
                    idx[i] += 1
                    taken += 1
                    progressed = True
            if not progressed:
                break
    stage4 = len(chosen)

    # stage 5: round-robin fill, longest-first inside each key
    idx = {tf: 0 for tf in funcs_sorted}
    while len(chosen) < args.max_seqs:
        progressed = False
        for tf in funcs_sorted:
            if len(chosen) >= args.max_seqs:
                break
            pool = by_taxon_func[tf]
            i = idx[tf]
            while i < len(pool) and pool[i] in chosen:
                i += 1
            if i < len(pool):
                take(pool[i], "fill")
                idx[tf] = i + 1
                progressed = True
        if not progressed:
            break
    stage5 = len(chosen)

    # ---- 4. write --------------------------------------------------------
    ref_tsv = os.path.join(args.outdir, "orfann_lite_ref.tsv")
    ref_faa = os.path.join(args.outdir, "orfann_lite_ref.faa")
    rows_out = []
    with open(ref_faa, "w", encoding="utf-8", newline="\n") as fh:
        for i, (key, stage) in enumerate(chosen.items(), start=1):
            rec = viral[key]
            rid = "R%05d" % i
            seq = seqs[key]
            fh.write(">%s %s %s\n" % (rid, key, rec.get("family", "") or "NA"))
            for j in range(0, len(seq), 60):
                fh.write(seq[j:j + 60] + "\n")
            rows_out.append({
                "ref_id": rid,
                "key": key,
                "accession": rec.get("accession", ""),
                "protein_id": rec.get("protein_id", ""),
                "species": rec.get("species", ""),
                "genus": rec.get("genus", ""),
                "family": rec.get("family", ""),
                "in_42fam": rec.get("in_42fam", ""),
                "canonical_function": rec.get("canonical_function", ""),
                "function_source": rec.get("function_source", ""),
                "function_confidence": rec.get("function_confidence", ""),
                "domains": rec.get("domain_architecture", ""),
                "family_id": rec.get("family_id", ""),
                "family_size": rec.get("family_size", ""),
                "family_n_species": rec.get("family_n_species", ""),
                "family_consensus": rec.get("family_consensus", ""),
                "evidence_tier": rec.get("evidence_tier", ""),
                "aa_len": rec.get("aa_len", ""),
                "selection": stage,
            })
    with open(ref_tsv, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\t".join(REF_COLS) + "\n")
        for r in rows_out:
            fh.write("\t".join(str(r[c]).replace("\t", " ") for c in REF_COLS) + "\n")

    # ---- 5. BLAST database ----------------------------------------------
    # BLAST's LMDB refuses non-ASCII paths on Windows, so the builder tries the
    # module dir first and falls back to %TEMP%/%LOCALAPPDATA% (see
    # lite_annotate.ensure_db).  The app rebuilds it on demand anyway.
    db_note = "not built"
    if not args.no_blastdb:
        try:
            import lite_annotate  # same directory
            ref = lite_annotate.LiteRef()
            base = lite_annotate.ensure_db(ref, force=True)
            db_note = ("built (%s)" % base) if base else (
                "deferred: blastp=%s makeblastdb=%s" % (
                    bool(shutil.which("blastp")), bool(shutil.which("makeblastdb"))))
        except Exception as exc:  # pragma: no cover - environment specific
            db_note = "FAILED: %s" % exc
    else:
        db_note = "skipped (--no-blastdb)"

    # ---- 6. stats + provenance ------------------------------------------
    stage_counts = defaultdict(int)
    for stage in chosen.values():
        stage_counts[stage] += 1
    tax_cover = len({viral[k]["family"] for k in chosen if viral[k].get("family")})
    fn_cover = len({viral[k]["canonical_function"] for k in chosen
                    if viral[k].get("canonical_function")})
    n_func_key = len(funcs_sorted)
    covered_func_key = len({(viral[k]["family"],
                              viral[k].get("canonical_function") or "_unannotated")
                            for k in chosen})
    stats = OrderedDict([
        ("generated", time.strftime("%Y-%m-%dT%H:%M:%S")),
        ("source_ann", os.path.relpath(args.ann, ROOT)),
        ("source_faa", os.path.relpath(args.faa, ROOT)),
        ("source_families", os.path.relpath(args.families, ROOT)),
        ("cds_rows", n_rows),
        ("protein_sequences", n_parsed),
        ("viral_candidates", len(viral)),
        ("non_viral_dropped", sum(dropped_nonviral.values())),
        ("non_viral_accessions", ",".join(sorted(dropped_nonviral)) or "-"),
        ("ref_sequences", len(chosen)),
        ("max_seqs", args.max_seqs),
        ("stage_family_exemplar", stage1),
        ("stage_function_cover", stage2 - stage1),
        ("stage_family_fill", stage3 - stage2),
        ("stage_taxon_fill", stage4 - stage3),
        ("stage_fill", stage5 - stage4),
        ("taxon_families_covered", "%d / %d" % (tax_cover, len(by_taxon))),
        ("canonical_functions_covered", fn_cover),
        ("family_function_keys_covered",
         "%d / %d" % (covered_func_key, n_func_key)),
        ("blast_db", db_note),
        ("blastp", shutil.which("blastp") or "missing"),
        ("mmseqs", shutil.which("mmseqs") or "missing"),
        ("elapsed_s", "%.1f" % (time.time() - t0)),
    ])
    stats_path = os.path.join(args.outdir, "LITE_REF_STATS.txt")
    with open(stats_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# orfann lite reference -- build log (%s)\n" % stats["generated"])
        for k, v in stats.items():
            fh.write("%-30s %s\n" % (k, v))
    for k, v in stats.items():
        sys.stderr.write("%-30s %s\n" % (k, v))
    sys.stderr.write("\nwrote %s (%d refs), %s, %s\n"
                     % (ref_tsv, len(rows_out), ref_faa, stats_path))
    return 0


def db_note_path(dbbase):
    """Return a real file from the BLAST db family (for the log line)."""
    for ext in (".pin", ".phr", ".psq", ".pv"):
        cand = dbbase + ext
        if os.path.isfile(cand):
            return cand
    return dbbase + ".p*"


if __name__ == "__main__":
    sys.exit(main())
