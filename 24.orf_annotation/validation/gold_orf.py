#!/usr/bin/env python3
"""gold_orf.py - reference ORF finder used as the V1 benchmark yardstick.

Purpose
-------
Agent A owns the production `orf_finder.py` in `24.orf_annotation/`.  Until that
lands (and afterwards, as an independent cross-check) this script provides a
*reference* six-frame ORF caller so that CDS-recovery numbers can be produced
either way.  It deliberately implements the plain, documented rule set:

  * six frames (3 forward, 3 reverse-complement)
  * ORF = maximal stop-free stretch, i.e. from the codon after a stop (or the
    sequence edge) to the codon before the next stop
  * genetic code from `--table` (default 11 = Bacterial/Archaeal/Plant Plastid,
    per the module spec; note table 11 shares table 1's stop set, so stop-based
    ORF boundaries are identical for both - only alternative initiation codons
    differ, which is reported separately)
  * minimum length in amino acids (`--min-aa`, default 100), excluding the stop
  * strand-aware genomic coordinates, 1-based inclusive

Coordinates are emitted in the *genome* coordinate system (1-based inclusive),
with strand '+'/'-', so they compare directly with GenBank CDS locations.

Only biopython is required (installed: 1.87).  No network, stdlib + Bio.

Usage
-----
  python -I gold_orf.py --fasta genomes.fna --out orfs.tsv [--min-aa 100]
                        [--table 11] [--report-json out.json]

Output columns (TSV, header first):
  genome  orf_id  strand  start  end  nt_len  aa_len  frame
  start_codon  has_atg  nt_seq_hash  protein

`start_codon` is the first codon of the ORF in the ORF's own orientation.
`has_atg` is 1 when that codon is ATG (a canonical start), else 0.
"""

import argparse
import hashlib
import json
import sys

from Bio.Seq import Seq
from Bio.Data import CodonTable

STOPS = None  # populated per table


def stop_set(table_id):
    tbl = CodonTable.unambiguous_dna_by_id[table_id]
    return set(tbl.stop_codons)


def iter_orfs(seq, genome_id, table_id, min_aa, both_strands=True):
    """Yield ORF records for one genome sequence (upper-case str)."""
    stops = stop_set(table_id)
    strands = (("+", seq), ("-", str(Seq(seq).reverse_complement()))) if both_strands else (("+", seq),)

    for strand, s in strands:
        n = len(s)
        for frame in range(3):
            # codon start positions (0-based) for this frame
            codons = [(i, s[i:i + 3].upper()) for i in range(frame, n - 2, 3)]
            # split into stop-free runs
            run_start = 0  # index into codons
            for idx, (pos, cod) in enumerate(codons):
                if cod in stops:
                    if idx > run_start:
                        yield _make_record(genome_id, s, strand, frame,
                                           codons[run_start][0], codons[idx - 1][0] + 3,
                                           min_aa, idx - run_start, table_id)
                    run_start = idx + 1
            # trailing run to sequence end (no terminal stop)
            if len(codons) > run_start:
                yield _make_record(genome_id, s, strand, frame,
                                   codons[run_start][0], codons[-1][0] + 3,
                                   min_aa, len(codons) - run_start, table_id)


def _make_record(genome_id, s, strand, frame, start0, end0, min_aa, n_codons, table_id):
    aa_len = n_codons
    if aa_len < min_aa:
        return None
    nt = s[start0:end0]
    prot = str(Seq(nt).translate(table=table_id))
    # genomic coordinates: plus strand direct, minus strand mirrored
    if strand == "+":
        gstart, gend = start0 + 1, end0
    else:
        L = len(s)
        gstart, gend = L - end0 + 1, L - start0
    start_codon = nt[:3].upper()
    return {
        "genome": genome_id,
        "strand": strand,
        "start": gstart,
        "end": gend,
        "nt_len": end0 - start0,
        "aa_len": aa_len,
        "frame": frame + 1,
        "start_codon": start_codon,
        "has_atg": 1 if start_codon == "ATG" else 0,
        "nt_seq_hash": hashlib.sha1(nt.encode()).hexdigest()[:12],
        "protein": prot,
    }


def read_fasta(path):
    """Minimal streaming FASTA reader (single-sequence-at-a-time)."""
    name, chunks = None, []
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, "".join(chunks)
                name = line[1:].split()[0].strip()
                chunks = []
            else:
                chunks.append(line.strip())
    if name is not None:
        yield name, "".join(chunks)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Reference six-frame ORF finder (V1 yardstick)")
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-aa", type=int, default=100)
    ap.add_argument("--table", type=int, default=11)
    ap.add_argument("--single-strand", action="store_true", help="forward strand only")
    ap.add_argument("--report-json", default=None)
    args = ap.parse_args(argv)

    cols = ["genome", "orf_id", "strand", "start", "end", "nt_len", "aa_len",
            "frame", "start_codon", "has_atg", "nt_seq_hash", "protein"]
    n_gen = n_orf = 0
    with open(args.out, "w", encoding="utf-8", newline="") as out:
        out.write("\t".join(cols) + "\n")
        for genome_id, seq in read_fasta(args.fasta):
            seq = seq.upper()
            # strip non-ACGT ambiguities that break codon boundaries
            if not seq:
                continue
            n_gen += 1
            k = 0
            for rec in iter_orfs(seq, genome_id, args.table, args.min_aa,
                                 both_strands=not args.single_strand):
                if rec is None:
                    continue
                k += 1
                n_orf += 1
                rec["orf_id"] = "%s_orf%05d" % (genome_id, k)
                out.write("\t".join(str(rec[c]) for c in cols) + "\n")

    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fh:
            json.dump({"genomes": n_gen, "orfs": n_orf, "min_aa": args.min_aa,
                       "table": args.table}, fh, indent=1)
    print("[gold_orf] genomes=%d orfs=%d min_aa=%d table=%d -> %s"
          % (n_gen, n_orf, args.min_aa, args.table, args.out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
