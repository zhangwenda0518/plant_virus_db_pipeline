#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""orf_finder.py -- six-frame ORF prediction for the plant-virus annotation
module (src/db_builder/orf_annotation).

Predicts ORFs on all six frames of nucleotide FASTA input, using NCBI genetic
code 11 (Bacterial/Archaeal/Plant Plastid) by default. Codon tables 1 and 4 are
available through --table.

Model
-----
Scanning is delegated to **orfipy** (https://github.com/urmi-21/orfipy); this
module only adapts its output to the coordinate/ID convention the rest of the
pipeline expects. An ORF starts at an in-frame start codon (ATG by default;
GTG/TTG/CTG/ATT/ATC/ATA are accepted when they are initiation codons of the
selected table and are enabled with --starts) and ends at the next in-frame
stop codon. A run that reaches the sequence end without a stop is reported as
a partial ORF and flagged (complete=0) unless --no-partial is given.

orfipy reports the **longest** ORF per stop region, so alternative in-frame
starts that terminate at the same stop collapse into one record. The
``collapse_nested`` argument is kept for backward compatibility but no longer
changes the output.

IDs are deterministic and position-encoded:

    <genome>_<frame><strand>_<start>_<end>      e.g. NC_116488.1_1+_77_991

where <frame> is 1/2/3 in the biological reading frame of that strand and
<start>/<end> are 1-based inclusive coordinates on the forward genome
(start < end for both strands). Coordinates refer to the nucleotide span from
the start codon through the last sense codon before the stop (the stop codon is
never included).

Outputs
-------
  --out-faa   protein FASTA, header = ">ORF_ID start=.. end=.. strand=.. frame=..
              genome=<genome> aa_len=.. codons=" (deterministic IDs, coordinates)
  --out-tsv   all ORFs (including those below --min-aa when --keep-short), one
              row per ORF: orf_id genome strand frame start end nt_len aa_len
              start_codon stop_codon complete

Usage
-----
  python -I orf_finder.py --fasta genomes.fna --out-faa orfs.faa --out-tsv orfs.tsv
  python -I orf_finder.py --fasta a.fna b.fna --min-aa 50 --table 1 \
        --starts ATG --no-partial --out-faa orfs.faa --out-tsv orfs.tsv

Requires ``orfipy`` (``pip install orfipy``). Everything else is standard
library, so the module still runs with ``python -I``.
"""

import argparse
import os
import re
import sys

# --------------------------------------------------------------------------
# genetic codes
# --------------------------------------------------------------------------
# NCBI translation tables limited to the three codes this module needs.
# '*' is a stop codon. Anything not listed (ambiguity codes) translates to X.

_BASES = "TCAG"
_AA_ORDER = (
    "FFLLSSSSYY**CC*W"
    "LLLLPPPPHHQQRRRR"
    "IIIMTTTTNNKKSSRR"
    "VVVVAAAADDEEGGGG"
)

def _build_table(overrides):
    """Standard table as codon->AA dict, with an overrides dict applied."""
    table = {}
    i = 0
    for b1 in _BASES:
        for b2 in _BASES:
            for b3 in _BASES:
                table[b1 + b2 + b3] = _AA_ORDER[i]
                i += 1
    table.update(overrides)
    return table


TABLES = {
    # 1: Standard
    1: _build_table({}),
    # 4: Mold/Protozoan/Coelenterate Mitochondrial; Mycoplasma/Spiroplasma
    #    TGA = Trp instead of stop
    4: _build_table({"TGA": "W"}),
    # 11: Bacterial, Archaeal and Plant Plastid (amino acids identical to 1)
    11: _build_table({}),
}

# initiation codons per table (NCBI "start codon" column)
STARTS = {
    1: {"ATG"},
    4: {"TTA", "TTG", "CTG", "ATT", "ATC", "ATA", "ATG", "GTG"},
    11: {"TTG", "CTG", "ATT", "ATC", "ATA", "ATG", "GTG"},
}

DEFAULT_STARTS_TEXT = "ATG,GTG,TTG"

_COMPLEMENT = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn",
                            "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")


def revcomp(seq):
    return seq.translate(_COMPLEMENT)[::-1]


def translate(seq, table, stop_at_stop=False):
    """Translate a nucleotide sequence (len % 3 == 0 handled by caller).

    Unknown codons -> 'X'. Returns the protein string; a trailing incomplete
    codon is ignored.
    """
    out = []
    n = len(seq) - len(seq) % 3
    for i in range(0, n, 3):
        aa = table.get(seq[i:i + 3].upper(), "X")
        if aa == "*":
            if stop_at_stop:
                break
            out.append("*")
        else:
            out.append(aa)
    return "".join(out)


# --------------------------------------------------------------------------
# FASTA I/O
# --------------------------------------------------------------------------
def read_fasta(path):
    """Yield (name, description, sequence) records, streaming."""
    name = None
    desc = ""
    chunks = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, desc, "".join(chunks)
                head = line[1:].strip()
                parts = head.split(None, 1)
                name = parts[0] if parts else "unnamed"
                desc = parts[1] if len(parts) > 1 else ""
                chunks = []
            else:
                s = line.strip()
                if s:
                    chunks.append(s)
    if name is not None:
        yield name, desc, "".join(chunks)


def sanitize_id(name):
    """Make a genome name safe inside a deterministic ORF id."""
    s = name.strip().lstrip(">")
    s = re.sub(r"[|/\\\s]+", "_", s)
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "genome"


# --------------------------------------------------------------------------
# ORF prediction
# --------------------------------------------------------------------------
def _orfipy_table_id(table_id):
    """Map an NCBI translation-table number to orfipy's internal table key.

    orfipy's ``--table`` argument is an index into
    ``orfipy.translation_tables.translation_tables_dict``, **not** the NCBI
    number: NCBI 11 (Bacterial/Archaeal/Plant Plastid) is orfipy key 9, and
    orfipy key 11 is NCBI 13 (Ascidian Mitochondrial, stops TAA/TAG only).
    Passing the NCBI number straight through silently drops TGA as a stop and
    produces ORFs that run through it. Resolve by the table name instead, so
    the mapping survives any reordering upstream.
    """
    try:
        from orfipy.translation_tables import translation_tables_dict as _T
    except Exception:
        return str(table_id)
    want = "transl_table=%d)" % int(table_id)
    for key, val in _T.items():
        if key == "source" or not isinstance(val, dict):
            continue
        if want in (val.get("name") or ""):
            return str(key)
    return str(table_id)


def _orfipy_bed(seq, table_id, starts, min_aa, both_strands,
                allow_partial, require_start):
    """Run orfipy on one sequence; return its BED records as dicts.

    orfipy writes files, so this uses a temporary directory and reads the BED
    back. ``--single-mode`` is used because spawning orfipy's multiprocessing
    pool costs more than scanning a 3-30 kb viral genome.
    """
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        fa = os.path.join(td, "in.fa")
        bed = os.path.join(td, "out.bed")
        with open(fa, "w") as f:
            f.write(">q\n")
            for i in range(0, len(seq), 70):
                f.write(seq[i:i + 70] + "\n")

        cmd = [sys.executable, "-m", "orfipy", fa,
               "--outdir", td, "--bed", bed,
               "--table", _orfipy_table_id(table_id),
               "--min", str(int(min_aa) * 3),
               "--strand", "b" if both_strands else "f",
               "--single-mode"]
        if require_start:
            cmd += ["--start", ",".join(sorted(starts or {"ATG"}))]
        else:
            cmd.append("--between-stops")
        if allow_partial:
            cmd.append("--partial-3")

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            raise RuntimeError("orfipy failed (rc=%d): %s"
                               % (proc.returncode, (proc.stderr or "")[-400:]))
        if not os.path.exists(bed):
            return []

        rows = []
        for line in open(bed):
            p = line.rstrip("\n").split("\t")
            if len(p) < 6:
                continue
            attrs = {}
            for kv in p[3].split(";"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                elif ":" in kv:
                    k, v = kv.split(":", 1)
                else:
                    continue
                attrs[k.strip()] = v.strip()
            try:
                rows.append({
                    "start0": int(p[1]),
                    "end0": int(p[2]),
                    "strand": p[5].strip(),
                    "frame_raw": int(attrs.get("ORF_frame", "0") or 0),
                    "complete": 1 if attrs.get("ORF_type") == "complete" else 0,
                    "start_codon": attrs.get("Start", ""),
                    "stop_codon": attrs.get("Stop", ""),
                })
            except ValueError:
                continue
        return rows


def predict(genome_id, seq, table_id, starts, min_aa, require_start=True,
            allow_partial=True, both_strands=True, collapse_nested=False):
    """Predict ORFs for one genome; returns list of ORF dicts (forward coords).

    Scanning is done by orfipy. ``collapse_nested`` is accepted for backward
    compatibility only: orfipy already reports the longest ORF per stop region,
    so alternative in-frame starts never reach this function.
    """
    table = TABLES[table_id]
    L = len(seq)
    rc = revcomp(seq)
    out = []
    for r in _orfipy_bed(seq, table_id, starts, min_aa, both_strands,
                         allow_partial, require_start):
        start = r["start0"] + 1          # BED is 0-based, half-open
        end = r["end0"]
        if start < 1 or end > L or start > end:
            continue
        strand = r["strand"] if r["strand"] in ("+", "-") else "+"
        frame = abs(r["frame_raw"]) or 1
        if frame not in (1, 2, 3):
            frame = 1
        nt_len = end - start + 1
        # oriented 0-based slice; the stop codon is not part of the ORF
        if strand == "+":
            s0, e0 = start - 1, end
        else:
            s0, e0 = L - end, L - start + 1
        prot = translate(rc[s0:e0] if strand == "-" else seq[s0:e0], table)
        out.append({
            "orf_id": "%s_%d%s_%d_%d" % (genome_id, frame, strand, start, end),
            "genome": genome_id,
            "strand": strand,
            "frame": frame,
            "start": start,
            "end": end,
            "nt_len": nt_len,
            "aa_len": nt_len // 3,
            "start_codon": r["start_codon"],
            "stop_codon": r["stop_codon"],
            "complete": int(r["complete"]),
            "protein": prot,
        })
    # deterministic order: genome order preserved by caller; within a genome
    # sort by start, then strand, then frame
    out.sort(key=lambda r: (r["start"], r["strand"], r["frame"], r["end"]))
    return out


# --------------------------------------------------------------------------
# 引擎二：pyrodigal-rv（病毒模型，DP 单路径）
# --------------------------------------------------------------------------
def predict_rv(genome_id, seq, table_id=1, min_aa=30, meta=True, closed=False):
    """pyrodigal-rv 调用，输出与 predict() 同构的 ORF 记录。

    为什么 closed 默认 False：参考库含大量部分/边缘不完整记录，closed 会强制
    基因跑到序列边界。GC 窗口模型选不中时退回 pyrodigal 常规模型（rv 自带的
    模型选择在 GC>=0.70 会失败且不报错）。
    """
    try:
        import pyrodigal_rv
    except ImportError:
        raise SystemExit("pyrodigal_rv not installed: pip install pyrodigal-rv")

    min_gene = int(min_aa * 3)
    # pyrodigal 要求 max_overlap < min_gene；rv 的默认 max_overlap 更大，
    # 短基因阈值下会直接抛 ValueError，必须显式收窄。
    overlap = min(60, min_gene - 3)
    finder = pyrodigal_rv.ViralGeneFinder(meta=meta, closed=closed,
                                          min_gene=min_gene, max_overlap=overlap)
    genes = finder.find_genes(seq.upper())
    if len(genes) == 0:
        import pyrodigal
        genes = pyrodigal.GeneFinder(meta=meta, closed=closed,
                                     min_gene=min_gene,
                                     max_overlap=overlap).find_genes(seq.upper())

    L = len(seq)
    out = []
    for g in genes:
        begin, end = int(g.begin), int(g.end)        # 含终止密码子
        strand = "+" if int(g.strand) == 1 else "-"
        if strand == "+":
            start, coding_end = begin, end - 3
            frame = (start - 1) % 3 + 1
            start_codon = seq[start - 1:start + 2].upper()
            stop_codon = seq[coding_end:coding_end + 3].upper()
        else:
            start, coding_end = begin + 3, end
            frame = (L - end) % 3 + 1
            start_codon = revcomp(seq[end - 3:end]).upper()
            stop_codon = revcomp(seq[begin - 1:begin + 2]).upper()
        nt_len = coding_end - start + 1
        if nt_len < 3:
            continue
        sub = seq[start - 1:coding_end]
        if strand == "-":
            sub = revcomp(sub)
        prot = translate(sub, TABLES[table_id])
        out.append({
            "orf_id": "%s_%d%s_%d_%d" % (genome_id, frame, strand, start, coding_end),
            "genome": genome_id, "strand": strand, "frame": frame,
            "start": start, "end": coding_end,
            "nt_len": nt_len, "aa_len": nt_len // 3,
            "start_codon": start_codon, "stop_codon": stop_codon,
            "complete": int(not g.partial_begin and not g.partial_end),
            "protein": prot,
        })
    out.sort(key=lambda r: (r["start"], r["strand"], r["frame"], r["end"]))
    return out


def predict_builtin(genome_id, seq, table_id=1, min_aa=30):
    """纯 Python 枚举（orf_refine.enumerate_orfs）。不依赖外部命令行工具。"""
    from orf_refine import enumerate_orfs, translate_orf
    out = []
    L = len(seq)
    for (s, e, st) in enumerate_orfs(seq, min_aa=min_aa):
        frame = ((s - 1) % 3 + 1) if st == "+" else ((L - e) % 3 + 1)
        out.append({
            "orf_id": "%s_%d%s_%d_%d" % (genome_id, frame, st, s, e),
            "genome": genome_id, "strand": st, "frame": frame,
            "start": s, "end": e, "nt_len": e - s + 1, "aa_len": (e - s + 1) // 3,
            "start_codon": (seq[s - 1:s + 2] if st == "+"
                            else revcomp(seq[e - 3:e])).upper(),
            "stop_codon": (seq[e:e + 3] if st == "+"
                           else revcomp(seq[s - 1:s + 2])).upper(),
            "complete": 1,
            "protein": translate_orf(seq, s, e, st),
        })
    out.sort(key=lambda r: (r["start"], r["strand"], r["frame"], r["end"]))
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def parse_start_list(text, table_id):
    raw = [t.strip().upper().replace("U", "T") for t in text.split(",") if t.strip()]
    allowed = STARTS[table_id]
    bad = [t for t in raw if t not in allowed]
    if bad:
        sys.stderr.write(
            "warning: start codons %s are not initiation codons in table %d; "
            "they are used anyway\n" % (",".join(bad), table_id))
    return set(raw)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Six-frame ORF prediction (translation table 11 default).")
    ap.add_argument("--fasta", nargs="+", required=True,
                    help="nucleotide FASTA file(s)")
    ap.add_argument("--out-faa", required=True, help="protein FASTA output")
    ap.add_argument("--out-tsv", required=True, help="ORF table output")
    ap.add_argument("--min-aa", type=int, default=100,
                    help="minimum protein length in aa (default 100)")
    ap.add_argument("--table", type=int, default=11, choices=sorted(TABLES),
                    help="NCBI translation table (default 11)")
    ap.add_argument("--starts", default=DEFAULT_STARTS_TEXT,
                    help="comma-separated start codons (default ATG,GTG,TTG)")
    ap.add_argument("--no-require-start", action="store_true",
                    help="report stop-to-stop ORFs that have no start codon")
    ap.add_argument("--no-partial", action="store_true",
                    help="drop ORFs that run off the sequence end without a stop")
    ap.add_argument("--forward-only", action="store_true",
                    help="only the three forward frames")
    ap.add_argument("--collapse-nested", action="store_true",
                    help="keep only the longest ORF per stop region "
                         "(removes 5'-truncated alternative starts; "
                         "recommended for report output)")
    ap.add_argument("--keep-short", action="store_true",
                    help="also write ORFs shorter than --min-aa to the TSV "
                         "(they never enter the protein FASTA)")
    ap.add_argument("--engine", choices=("auto", "rv", "orfipy", "builtin"),
                    default="auto",
                    help="ORF 调用引擎：rv=pyrodigal-rv（默认，植物病毒）、"
                         "orfipy=orfipy 枚举、builtin=纯 Python 枚举；"
                         "auto 优先 rv，不可用时退回 orfipy")
    args = ap.parse_args(argv)

    starts = parse_start_list(args.starts, args.table)
    require_start = not args.no_require_start
    allow_partial = not args.no_partial

    engine = args.engine
    if engine == "auto":
        try:
            import pyrodigal_rv  # noqa: F401
            engine = "rv"
        except ImportError:
            engine = "orfipy"
    sys.stderr.write("orf_finder: engine=%s table=%d min_aa=%d\n"
                     % (engine, args.table, args.min_aa))

    n_seq = n_orf = n_short = 0
    seen_ids = set()
    out_dir = os.path.dirname(os.path.abspath(args.out_faa)) or "."
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.out_faa, "w", encoding="utf-8") as faa, \
            open(args.out_tsv, "w", encoding="utf-8") as tsv:
        tsv.write("orf_id\tgenome\tstrand\tframe\tstart\tend\tnt_len\taa_len\t"
                  "start_codon\tstop_codon\tcomplete\n")
        for path in args.fasta:
            for name, _desc, seq in read_fasta(path):
                n_seq += 1
                gid = sanitize_id(name)
                if gid in seen_ids:
                    k = 2
                    while "%s_%d" % (gid, k) in seen_ids:
                        k += 1
                    sys.stderr.write("warning: duplicate genome id %s -> %s_%d\n"
                                     % (gid, gid, k))
                    gid = "%s_%d" % (gid, k)
                seen_ids.add(gid)
                seq = re.sub(r"[^A-Za-z]", "", seq).upper()
                # translate with the minimum-length filter at 1 aa, then
                # apply min-aa here so --keep-short can still log short ORFs
                if engine == "rv":
                    orfs = predict_rv(gid, seq, args.table, 1)
                elif engine == "builtin":
                    orfs = predict_builtin(gid, seq, args.table, 1)
                else:
                    orfs = predict(gid, seq, args.table, starts, 1,
                                   require_start=require_start,
                                   allow_partial=allow_partial,
                                   both_strands=not args.forward_only,
                                   collapse_nested=args.collapse_nested)
                for r in orfs:
                    n_orf += 1
                    short = r["aa_len"] < args.min_aa
                    if short:
                        n_short += 1
                        if not args.keep_short:
                            continue
                    tsv.write("%s\t%s\t%s\t%d\t%d\t%d\t%d\t%d\t%s\t%s\t%d\n" % (
                        r["orf_id"], r["genome"], r["strand"], r["frame"],
                        r["start"], r["end"], r["nt_len"], r["aa_len"],
                        r["start_codon"], r["stop_codon"], r["complete"]))
                    if short:
                        continue
                    faa.write(">%s start=%d end=%d strand=%s frame=%d "
                              "genome=%s aa_len=%d codons=%d complete=%d\n" % (
                                  r["orf_id"], r["start"], r["end"], r["strand"],
                                  r["frame"], r["genome"], r["aa_len"],
                                  r["aa_len"] + int(r["complete"]), r["complete"]))
                    prot = r["protein"]
                    for k in range(0, len(prot), 60):
                        faa.write(prot[k:k + 60] + "\n")

    sys.stderr.write(
        "orf_finder: genomes=%d orfs_total=%d short(<%daa)=%d wrote=%d\n" % (
            n_seq, n_orf, args.min_aa, n_short, n_orf - n_short))
    return 0


if __name__ == "__main__":
    sys.exit(main())
