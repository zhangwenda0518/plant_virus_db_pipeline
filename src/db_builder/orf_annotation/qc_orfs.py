#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qc_orfs.py -- GenBank-submission-style QC gate for ORF tables
(module src/db_builder/orf_annotation, Agent D).

The engine emits candidate ORFs.  A GenBank submission (tbl2asn / table2asn)
accepts only features that satisfy a handful of mechanical rules, and the
organelle annotators (GeSeq, CPGAVAS2, MFannot) all run the same checks before
they let a record out.  This script applies the rules that matter, offline:

  E1 START     ORF begins with an initiation codon of the table (partials flagged)
  E2 STOP      complete ORF ends in a stop codon of the table
  E3 INTERNAL  translated ORF contains no internal stop (no '*')
  E4 LENGTH    aa_len >= --min-aa (NCBI also flags CDS < 30 aa)
  E5 DUP       no two ORFs with identical coordinates
  E6 FRAME     nt_len % 3 == 0 and aa_len == nt_len / 3
  E7 BOUNDS    coordinates inside the genome
  E8 AMBIG     protein has no X (ambiguous codon / N run)
  E9 TRANSL    FASTA protein == translation of the genome span (when --faa given)
  W1 NESTED    ORF entirely inside another on the same strand+frame
  W2 PROTDUP   two ORFs with identical protein (not identical coordinates)
  W3 SHORT     aa_len < 30 (NCBI "short CDS" review trigger)

Cross-check against the repo's own CDS table (--meta, e.g.
analysis/hyp_protein/pv_cds_meta.tsv) reports, for genomes the pipeline
curated itself, how many GenBank CDS an ORF recovers (>=90 % of CDS nt on the
same strand) and how many ORFs land on a CDS (>=50 % of the ORF nt).  Those two
percentages are the "agreement %" quoted in qc_gate.md.

Outputs (in --outdir)
  qc_report.tsv    one row per ORF + flag codes + cross-check columns
  qc_summary.txt   rule table, PASS/FAIL, agreement %, exit status
  qc_missing_cds.tsv  CDS from --meta that no ORF recovers (when --meta given)

Exit code: 0 = no ERROR-severity flag (or --strict not given), 1 = ERROR flags
present with --strict.

Usage
  python -I qc_orfs.py --orfs out/orfs.tsv --fasta g.fna --faa out/orfs.faa \
      --table 11 --min-aa 100 --outdir out/qc
  python -I qc_orfs.py --orfs out/orfs.tsv --fasta g.fna --meta \
      ../analysis/hyp_protein/pv_cds_meta.tsv --outdir out/qc --strict

Only the Python standard library is used; runs with ``python -I``.
"""

import argparse
import os
import re
import sys

# --------------------------------------------------------------------------
# genetic code (mirrors orf_finder.py; imported when available)
# --------------------------------------------------------------------------
_BASES = "TCAG"
_AA_ORDER = ("FFLLSSSSYY**CC*W"
             "LLLLPPPPHHQQRRRR"
             "IIIMTTTTNNKKSSRR"
             "VVVVAAAADDEEGGGG")


def _build(overrides):
    t, i = {}, 0
    for b1 in _BASES:
        for b2 in _BASES:
            for b3 in _BASES:
                t[b1 + b2 + b3] = _AA_ORDER[i]
                i += 1
    t.update(overrides)
    return t


FALLBACK_TABLES = {1: _build({}), 4: _build({"TGA": "W"}), 11: _build({})}
STARTS = {1: {"ATG"},
          4: {"TTA", "TTG", "CTG", "ATT", "ATC", "ATA", "ATG", "GTG"},
          11: {"TTG", "CTG", "ATT", "ATC", "ATA", "ATG", "GTG"}}


def load_tables():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import orf_finder
        return orf_finder.TABLES, orf_finder.STARTS
    except Exception:
        return FALLBACK_TABLES, STARTS


_COMP = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn",
                      "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")


def revcomp(s):
    return s.translate(_COMP)[::-1]


def translate(seq, table):
    out = []
    n = len(seq) - len(seq) % 3
    for i in range(0, n, 3):
        out.append(table.get(seq[i:i + 3].upper(), "X"))
    return "".join(out)


def read_fasta(path):
    name, chunks = None, []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, "".join(chunks)
                name = line[1:].strip().split()[0]
                chunks = []
            else:
                s = line.strip()
                if s:
                    chunks.append(s)
    if name is not None:
        yield name, "".join(chunks)


def sanitize(name):
    s = re.sub(r"[|/\\\s]+", "_", name.strip().lstrip(">"))
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    return re.sub(r"_+", "_", s).strip("_") or "genome"


def read_tsv(path, key="orf_id"):
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < len(header):
                continue
            rows.append(dict(zip(header, f)))
    return rows


# --------------------------------------------------------------------------
# GenBank location parsing (pv_cds_meta `location` column)
# --------------------------------------------------------------------------
def parse_location(loc):
    """'77..991', 'complement(join(1..10,20..30))', '<1..>100' -> spans,strand."""
    if not loc:
        return [], "+"
    strand = "-" if "complement" in loc else "+"
    spans = []
    for m in re.finditer(r"(\d+)\s*\.\.\s*(\d+)", loc):
        spans.append((int(m.group(1)), int(m.group(2))))
    if not spans:
        for m in re.finditer(r"(\d+)", loc):
            v = int(m.group(1))
            spans.append((v, v))
    return spans, strand


def overlaps(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0) + 1)


# --------------------------------------------------------------------------
# QC
# --------------------------------------------------------------------------
def qc_run(orfs, genomes, table_id, min_aa, faa=None, meta=None):
    tables, startsets = load_tables()
    table = tables[table_id]
    starts = startsets[table_id]
    faa_prot = {}
    if faa:
        for name, seq in read_fasta(faa):
            faa_prot[name] = re.sub(r"[^A-Za-z*]", "", seq).rstrip("\n")

    # group ORFs per genome for duplicate / nested checks
    by_genome = {}
    for r in orfs:
        by_genome.setdefault(r["genome"], []).append(r)

    for r in orfs:
        flags = []
        g = r["genome"]
        seq = genomes.get(g, "")
        try:
            start, end = int(r["start"]), int(r["end"])
            aa_len = int(r["aa_len"])
            nt_len = int(r["nt_len"])
            complete = int(r.get("complete", 1))
        except (KeyError, ValueError):
            r["_flags"] = ["E6_FRAME"]
            r["_protein"] = ""
            r["_codon_start"] = ""
            continue
        strand = r.get("strand", "+")
        orf_cds = seq[start - 1:end] if strand == "+" else revcomp(seq[start - 1:end])
        prot = translate(orf_cds, table)
        r["_protein"] = prot

        # E7 BOUNDS
        if start < 1 or end > len(seq) or start > end:
            flags.append("E7_BOUNDS")
        # E6 FRAME
        if nt_len % 3 or aa_len != nt_len // 3:
            flags.append("E6_FRAME")
        # E1 START
        codon = ""
        if len(orf_cds) >= 3:
            codon = orf_cds[:3].upper()
        r["_codon_start"] = codon
        if r.get("start_codon"):
            codon = r["start_codon"].upper()
            r["_codon_start"] = codon
        if codon and codon not in starts:
            flags.append("E1_START")
        # E2 STOP
        if complete == 1:
            if not r.get("stop_codon"):
                flags.append("E2_STOP")
            elif table.get(r["stop_codon"].upper(), "") != "*":
                flags.append("E2_STOP")
        # E3 INTERNAL STOP
        if "*" in prot:
            flags.append("E3_INTERNAL_STOP")
        # E4 LENGTH
        if aa_len < min_aa:
            flags.append("E4_LENGTH")
        # W3 SHORT
        if aa_len < 30:
            flags.append("W3_SHORT")
        # E8 AMBIG
        if "X" in prot:
            flags.append("E8_AMBIG")
        # E9 TRANSL (faa)
        if faa_prot and r["orf_id"] in faa_prot:
            if faa_prot[r["orf_id"]].rstrip("*") != prot.rstrip("*"):
                flags.append("E9_TRANSL")
        r["_flags"] = flags

    # W2 PROTDUP (identical protein, different coordinates)
    prot_groups = {}
    for r in orfs:
        prot = r.get("_protein", "")
        if prot:
            prot_groups.setdefault((r["genome"], prot), []).append(r)
    for grp in prot_groups.values():
        coords = {(x.get("strand"), x["start"], x["end"]) for x in grp}
        if len(grp) > 1 and len(coords) > 1:
            for x in grp:
                x["_flags"].append("W2_PROTDUP")

    # E5 DUP coords, W1 NESTED
    for g, rs in by_genome.items():
        seen = {}
        for r in rs:
            k = (r.get("strand"), r["start"], r["end"])
            if k in seen:
                r["_flags"].append("E5_DUP")
                seen[k]["_flags"].append("E5_DUP")
            else:
                seen[k] = r
        rs_sorted = sorted(rs, key=lambda x: (x["start"], -int(x["end"])))
        for i, a in enumerate(rs_sorted):
            a0, a1 = int(a["start"]), int(a["end"])
            for b in rs_sorted[i + 1:]:
                b0 = int(b["start"])
                if b0 > a1:
                    break
                b1 = int(b["end"])
                if b.get("strand") != a.get("strand"):
                    continue
                if b.get("frame") != a.get("frame"):
                    continue
                if b1 <= a1 and (b0 > a0 or b1 < a1):
                    b["_flags"].append("W1_NESTED")

    # ---- meta cross-check ----
    agree = None
    if meta and os.path.exists(meta):
        rows = read_tsv(meta)
        by_acc = {}
        for m in rows:
            by_acc.setdefault(m.get("accession", ""), []).append(m)
        n_cds = n_found = n_orf_on_cds = 0
        missing = []
        for g, rs in by_genome.items():
            for m in by_acc.get(g, []):
                spans, mstrand = parse_location(m.get("location", ""))
                cds_nt = sum(e - s + 1 for s, e in spans)
                if cds_nt <= 0:
                    continue
                n_cds += 1
                best = 0.0
                for r in rs:
                    if r.get("strand") != mstrand:
                        continue
                    ov = sum(overlaps(s, e, int(r["start"]), int(r["end"]))
                             for s, e in spans)
                    best = max(best, ov / float(cds_nt))
                if best >= 0.90:
                    n_found += 1
                else:
                    missing.append((m.get("protein_id", ""), g,
                                    m.get("product", ""), m.get("location", ""),
                                    "%.2f" % best))
            for r in rs:
                r0, r1 = int(r["start"]), int(r["end"])
                hit = False
                for m in by_acc.get(g, []):
                    spans, mstrand = parse_location(m.get("location", ""))
                    if mstrand != r.get("strand"):
                        continue
                    ov = sum(overlaps(s, e, r0, r1) for s, e in spans)
                    if ov >= 0.5 * (r1 - r0 + 1):
                        hit = True
                        break
                if hit:
                    n_orf_on_cds += 1
                    r["_flags"].append("CDS_OVERLAP")
        agree = {"cds": n_cds, "found": n_found,
                 "orf_on_cds": n_orf_on_cds,
                 "orfs": sum(len(v) for v in by_genome.values()),
                 "missing": missing}
    return agree


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
ERROR_CODES = ("E1_START", "E2_STOP", "E3_INTERNAL_STOP", "E4_LENGTH",
               "E5_DUP", "E6_FRAME", "E7_BOUNDS", "E8_AMBIG", "E9_TRANSL")
WARN_CODES = ("W1_NESTED", "W2_PROTDUP", "W3_SHORT")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="GenBank-style QC gate for ORF tables.")
    ap.add_argument("--orfs", required=True)
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--faa", default="")
    ap.add_argument("--meta", default="",
                    help="pv_cds_meta.tsv for the cross-check")
    ap.add_argument("--table", type=int, default=11, choices=(1, 4, 11))
    ap.add_argument("--min-aa", type=int, default=100)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when any ERROR flag is present")
    args = ap.parse_args(argv)

    os.makedirs(args.outdir, exist_ok=True)
    genomes = {}
    for name, s in read_fasta(args.fasta):
        genomes[sanitize(name)] = re.sub(r"[^A-Za-z]", "", s).upper()
    orfs = read_tsv(args.orfs)
    for r in orfs:
        r["genome"] = sanitize(r.get("genome", ""))

    agree = qc_run(orfs, genomes, args.table, args.min_aa,
                   faa=args.faa or None, meta=args.meta or None)

    cols = ["orf_id", "genome", "strand", "start", "end", "aa_len",
            "codon_start", "flags"]
    rep = os.path.join(args.outdir, "qc_report.tsv")
    with open(rep, "w", encoding="utf-8") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in orfs:
            row = [r.get("orf_id", ""), r.get("genome", ""), r.get("strand", ""),
                   r.get("start", ""), r.get("end", ""), r.get("aa_len", ""),
                   r.get("_codon_start", ""), ",".join(r.get("_flags", []))]
            fh.write("\t".join(str(x) for x in row) + "\n")

    n = len(orfs)
    counts = {}
    for code in ERROR_CODES + WARN_CODES + ("CDS_OVERLAP",):
        counts[code] = sum(1 for r in orfs if code in r.get("_flags", []))
    n_err_orf = sum(1 for r in orfs
                    if any(c in r.get("_flags", []) for c in ERROR_CODES))
    n_warn_orf = sum(1 for r in orfs
                     if any(c in r.get("_flags", []) for c in WARN_CODES))

    lines = []
    lines.append("QC gate: %d ORF(s) from %s (%d genome(s), table %d, min %d aa)"
                 % (n, os.path.basename(args.orfs), len(genomes), args.table,
                    args.min_aa))
    lines.append("ORFs with >=1 ERROR flag: %d (%.1f%%)"
                 % (n_err_orf, 100.0 * n_err_orf / n if n else 0))
    lines.append("ORFs with >=1 WARN flag : %d (%.1f%%)"
                 % (n_warn_orf, 100.0 * n_warn_orf / n if n else 0))
    lines.append("")
    lines.append("%-20s %-7s %8s  %s" % ("rule", "severity", "count", "meaning"))
    meaning = {
        "E1_START": "starts with an initiation codon of the table",
        "E2_STOP": "terminator is a stop codon of the table",
        "E3_INTERNAL_STOP": "no internal stop in the translation",
        "E4_LENGTH": "aa_len >= --min-aa",
        "E5_DUP": "no identical coordinates",
        "E6_FRAME": "nt_len divisible by 3, aa_len consistent",
        "E7_BOUNDS": "coordinates inside the genome",
        "E8_AMBIG": "no ambiguous codon (X)",
        "E9_TRANSL": "FASTA protein == genome translation",
        "W1_NESTED": "not contained in a same-frame ORF",
        "W2_PROTDUP": "protein not identical to another ORF",
        "W3_SHORT": "aa_len >= 30 (NCBI short-CDS review trigger)",
    }
    for code in ERROR_CODES:
        lines.append("%-20s %-7s %8d  %s" % (code, "ERROR", counts[code],
                                             meaning[code]))
    for code in WARN_CODES:
        lines.append("%-20s %-7s %8d  %s" % (code, "WARN", counts[code],
                                             meaning[code]))
    lines.append("")
    if agree:
        lines.append("Cross-check vs %s:" % os.path.basename(args.meta))
        lines.append("  GenBank CDS               : %d" % agree["cds"])
        lines.append("  recovered by an ORF (>=90%% nt, same strand): %d (%.1f%%)"
                     % (agree["found"], 100.0 * agree["found"] / agree["cds"]
                        if agree["cds"] else 0))
        lines.append("  ORFs landing on a CDS (>=50%% of ORF nt): %d/%d (%.1f%%)"
                     % (agree["orf_on_cds"], agree["orfs"],
                        100.0 * agree["orf_on_cds"] / agree["orfs"]
                        if agree["orfs"] else 0))
        mp = os.path.join(args.outdir, "qc_missing_cds.tsv")
        with open(mp, "w", encoding="utf-8") as fh:
            fh.write("protein_id\taccession\tproduct\tlocation\tbest_cov\n")
            for row in agree["missing"]:
                fh.write("\t".join(row) + "\n")
        lines.append("  unrecovered CDS listed in %s" % os.path.basename(mp))
    else:
        lines.append("Cross-check vs pv_cds_meta: not requested (input is not "
                     "one of our own accessions).")
    status = "PASS" if n_err_orf == 0 else "FAIL"
    lines.append("")
    lines.append("STATUS: %s%s" % (status, " (ERROR flags present)" if
                                   n_err_orf else ""))
    txt = "\n".join(lines) + "\n"
    with open(os.path.join(args.outdir, "qc_summary.txt"), "w",
              encoding="utf-8") as fh:
        fh.write(txt)
    sys.stdout.write(txt)
    if args.strict and n_err_orf:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
