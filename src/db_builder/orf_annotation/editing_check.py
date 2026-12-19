#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""editing_check.py -- lightweight PREP-Mt analog (offline) for plant
mitochondrial ORFs (module src/db_builder/orf_annotation, Agent D).

What PREP-Mt does
-----------------
PREP-Mt (Mower 2009) predicts C-to-U RNA editing sites in plant mitochondrial
transcripts from codon-usage statistics and tests whether a predicted edit
restores a conserved amino acid in a user-supplied gene model.  Full PREP-Mt
needs a reference alignment per gene family; nothing of the sort exists for a
de-novo ORF caller, so this script implements the part that is decidable from
one genome and one ORF table, and it reports the part that is not.

The question this answers
-------------------------
orf_finder reports stop-to-stop ORFs, so no ORF it emits contains an internal
stop *by construction*.  For a gene model, the interesting stop is the ORF's
own terminator: if it can be removed, the ORF is a 5' fragment of a longer gene.
This script therefore tests, for every complete ORF, whether a single
nucleotide substitution at the terminal stop codon turns it into a sense codon,
in both directions:

  C->U   the documented plant-mitochondrial editing direction (genome C,
         transcript U).  TAA / TAG / TGA contain no cytosine, so this is
         mechanistically impossible -- the script verifies that programmatically
         instead of asserting it, and reports 0 for every genome.
  U->C   reverse editing (documented in plant mitochondria but rare).  A single
         U->C at codon position 1 turns TAA->CAA (Gln), TAG->CAG (Gln) and
         TGA->CGA (Arg).  These are the only single-base "stop rescues" that
         exist, and they need reverse editing, which PREP-Mt does not predict.

It also reports the two effects C->U editing *can* have on a de-novo ORF, which
is where the practical value is:

  editing-created internal stop   an in-frame CGA / CAA / CAG becomes UGA / UAA
                                  / UAG (stop) after C->U.  An ORF carrying such
                                  codons in the edited transcript would be
                                  broken; without a PREP-Mt site model this is an
                                  upper bound, so the raw codon count is given.
  editing-created start           ACG -> AUG (C->U at position 1) creates an
                                  upstream in-frame start; reported as a
                                  possible 5' extension.

Limits (stated, not hidden)
---------------------------
* No editing-site prediction: every CGA/CAA/CAG is assumed editable, so
  `orfs_with_editing_stop` is an upper bound, not a prediction.
* Introns are invisible: a plant mitochondrial gene split by a group I/II
  intron (nad1, nad2, nad5, cob, rps12 trans-splicing ...) looks like a short
  ORF ending at a stop.  Editing analysis cannot repair that; only an intron
  model can.  This is exactly the gap listed in TOOL_SURVEY.md.
* Only single substitutions are tested (PREP-Mt also models only single C->U).
* Translation tables 1, 4 and 11 are supported; plant mitochondria use 1.

Usage
-----
  python -I editing_check.py --orf-tsv mito1.orfs.tsv --fasta mito1.fna \
      --out mito1.editing.tsv --table 1
  # summary only
  python -I editing_check.py --orf-tsv ... --fasta ... --summary

Only the Python standard library is used; runs with ``python -I``.
"""

import argparse
import os
import re
import sys

# --------------------------------------------------------------------------
# genetic code (same tables as orf_finder.py; imported when available so the
# two scripts cannot drift, with a local fallback for isolated runs)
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


def load_tables():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import orf_finder            # noqa: F401  (trusted sibling module)
        return orf_finder.TABLES
    except Exception:
        return FALLBACK_TABLES


_COMPLEMENT = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn",
                            "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")


def revcomp(s):
    return s.translate(_COMPLEMENT)[::-1]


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


def read_orfs(path):
    """Read orf_finder --out-tsv."""
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < len(header):
                continue
            r = dict(zip(header, f))
            for k in ("start", "end", "aa_len", "nt_len", "frame", "complete"):
                if k in r:
                    try:
                        r[k] = int(r[k])
                    except ValueError:
                        pass
            rows.append(r)
    return rows


# --------------------------------------------------------------------------
# the check
# --------------------------------------------------------------------------
EDITED_STOP_CODONS = {"CGA": "UGA", "CAA": "UAA", "CAG": "UAG"}


def oriented_cds(seq, strand, start, end):
    """1-based inclusive forward coords -> coding-strand sequence (no stop)."""
    sub = seq[start - 1:end]
    return sub if strand == "+" else revcomp(sub)


def stop_after(seq, strand, start, end, table):
    """Return (stop_codon, stop_start, stop_end) or None if off the sequence."""
    L = len(seq)
    if strand == "+":
        s0, e0 = end + 1, end + 3
        if e0 > L:
            return None
        cod = seq[s0 - 1:e0].upper()
        return cod, s0, e0
    s0, e0 = start - 3, start - 1
    if s0 < 1:
        return None
    cod = revcomp(seq[s0 - 1:e0]).upper()
    return cod, s0, e0


def upstream_codons(seq, strand, start, end, n=3, table=None):
    """n in-frame codons immediately 5' of the start, 5'->3' order."""
    out = []
    if strand == "+":
        for k in range(1, n + 1):
            s0, e0 = start - 3 * k, start - 3 * (k - 1) - 1
            if s0 < 1:
                break
            out.append(seq[s0 - 1:e0].upper())
    else:
        for k in range(1, n + 1):
            s0, e0 = end + 3 * (k - 1) + 1, end + 3 * k
            if e0 > len(seq):
                break
            out.append(revcomp(seq[s0 - 1:e0]).upper())
    return out


def single_sub_rescue(stop, table):
    """All single-base substitutions that turn `stop` into a sense codon.

    Returns list of (from_base, to_base, position1based, new_codon, aa).
    """
    out = []
    for pos in range(3):
        for alt in "ACGT":
            if alt == stop[pos]:
                continue
            new = stop[:pos] + alt + stop[pos + 1:]
            aa = table.get(new, "X")
            if aa != "*":
                out.append((stop[pos], alt, pos + 1, new, aa))
    return out


def analyse(orf, seq, table, stop_context=0):
    strand = orf["strand"]
    start, end = orf["start"], orf["end"]
    res = {
        "orf_id": orf.get("orf_id", ""), "genome": orf.get("genome", ""),
        "strand": strand, "start": start, "end": end,
        "aa_len": orf.get("aa_len", ""), "complete": orf.get("complete", ""),
        "terminal_stop": "", "stop_span": "",
        "rescue_C2U": "", "rescue_U2C": "", "rescue_aa": "",
        "n_edit_stop_codons": 0, "edit_stop_codons": "",
        "upstream_acg": "", "notes": "",
    }
    if not orf.get("complete"):
        res["notes"] = "partial ORF (no terminator)"
        return res

    st = stop_after(seq, strand, start, end, table)
    if st is None:
        res["notes"] = "terminator outside sequence"
        return res
    stop, s0, e0 = st
    res["terminal_stop"] = stop
    res["stop_span"] = "%d..%d" % (s0, e0) if strand == "+" else "%d..%d" % (s0, e0)

    # --- stop rescue -------------------------------------------------------
    subs = single_sub_rescue(stop, table)
    c2u = [x for x in subs if x[0] == "C" and x[1] == "T"]      # C->U (DNA: T)
    u2c = [x for x in subs if x[0] == "T" and x[1] == "C"]      # U->C (DNA: C)
    res["rescue_C2U"] = len(c2u)
    res["rescue_U2C"] = len(u2c)
    if c2u:
        res["rescue_aa"] = ";".join("C%dU %s>%s(%s)" % (p, stop, cod, aa)
                                    for a, b, p, cod, aa in c2u)
    elif u2c:
        res["rescue_aa"] = ";".join("U%dC %s>%s(%s)" % (p, stop, cod, aa)
                                    for a, b, p, cod, aa in u2c)

    # --- editing-created internal stop ------------------------------------
    cds = oriented_cds(seq, strand, start, end)
    codons = [cds[i:i + 3] for i in range(0, len(cds) - len(cds) % 3, 3)]
    hits = [c for c in codons if c in EDITED_STOP_CODONS]
    res["n_edit_stop_codons"] = len(hits)
    if hits:
        res["edit_stop_codons"] = ",".join(
            "%s@%d" % (c, i + 1) for i, c in enumerate(codons)
            if c in EDITED_STOP_CODONS)

    # --- editing-created start (ACG -> AUG at codon position 1) -----------
    ups = upstream_codons(seq, strand, start, end, n=3)
    acg = [c for c in ups if c == "ACG"]
    if acg:
        res["upstream_acg"] = "%d ACG codon(s) within 3 codons upstream" % len(acg)
    return res


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Single-substitution RNA-editing check for plant "
                    "mitochondrial ORFs (PREP-Mt analog, offline).")
    ap.add_argument("--orf-tsv", required=True)
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--out", default="", help="per-ORF TSV (default stdout)")
    ap.add_argument("--table", type=int, default=1, choices=(1, 4, 11),
                    help="translation table (plant mito = 1)")
    ap.add_argument("--summary", action="store_true",
                    help="write only the per-genome summary (3 lines)")
    args = ap.parse_args(argv)

    tables = load_tables()
    table = tables[args.table]
    seqs = {}
    for name, s in read_fasta(args.fasta):
        seqs[sanitize(name)] = re.sub(r"[^A-Za-z]", "", s).upper()
    orfs = read_orfs(args.orf_tsv)

    results = []
    for o in orfs:
        g = o.get("genome", "")
        seq = seqs.get(g)
        if seq is None:
            continue
        results.append(analyse(o, seq, table))

    cols = ["orf_id", "genome", "strand", "start", "end", "aa_len", "complete",
            "terminal_stop", "stop_span", "rescue_C2U", "rescue_U2C",
            "rescue_aa", "n_edit_stop_codons", "edit_stop_codons",
            "upstream_acg", "notes"]

    if not args.summary:
        out = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
        out.write("\t".join(cols) + "\n")
        for r in results:
            out.write("\t".join(str(r.get(c, "")) for c in cols) + "\n")
        if args.out:
            out.close()

    # ---- summary ---------------------------------------------------------
    genomes = sorted({r["genome"] for r in results})
    summ = []
    for g in genomes:
        rs = [r for r in results if r["genome"] == g]
        complete = [r for r in rs if r["complete"] == 1]
        n_c2u = sum(1 for r in complete if str(r["rescue_C2U"]) not in ("", "0"))
        n_u2c = sum(1 for r in complete if str(r["rescue_U2C"]) not in ("", "0"))
        stops = {"TAA": 0, "TAG": 0, "TGA": 0}
        for r in complete:
            if r["terminal_stop"] in stops:
                stops[r["terminal_stop"]] += 1
        n_edit = sum(1 for r in rs if r["n_edit_stop_codons"] > 0)
        # chance baseline for the same ORFs: P(>=1 of CGA/CAA/CAG in n codons)
        exp = 0.0
        for r in rs:
            try:
                ncod = int(r["aa_len"])
            except (TypeError, ValueError):
                continue
            exp += 1.0 - (61.0 / 64.0) ** ncod
        n_acg = sum(1 for r in rs if r["upstream_acg"])
        summ.append({
            "genome": g, "orfs": len(rs), "complete": len(complete),
            "stops_TAA": stops["TAA"], "stops_TAG": stops["TAG"],
            "stops_TGA": stops["TGA"],
            "rescuable_C2U": n_c2u,
            "reverse_edit_only_stops": n_u2c,
            "orfs_with_edited_stop_codon": n_edit,
            "expected_orfs_with_edited_stop": "%.1f" % exp,
            "observed_expected_ratio": ("%.2f" % (n_edit / exp)) if exp else "na",
            "edited_stop_codons_total": sum(r["n_edit_stop_codons"] for r in rs),
            "orfs_with_upstream_ACG": n_acg,
        })
    scols = ["genome", "orfs", "complete", "stops_TAA", "stops_TAG", "stops_TGA",
             "rescuable_C2U", "reverse_edit_only_stops",
             "orfs_with_edited_stop_codon", "expected_orfs_with_edited_stop",
             "observed_expected_ratio", "edited_stop_codons_total",
             "orfs_with_upstream_ACG"]
    base = os.path.splitext(args.out)[0] if args.out else os.path.splitext(args.orf_tsv)[0]
    if args.summary:
        summ_path = args.out or "-"
        fh = open(summ_path, "w", encoding="utf-8") if summ_path != "-" else sys.stdout
    else:
        summ_path = base + ".summary.tsv"
        fh = open(summ_path, "w", encoding="utf-8")
    fh.write("\t".join(scols) + "\n")
    for r in summ:
        fh.write("\t".join(str(r[c]) for c in scols) + "\n")
    if fh is not sys.stdout:
        fh.close()

    for r in summ:
        print("editing_check %s: orfs=%d complete=%d stops TAA/TAG/TGA=%d/%d/%d  "
              "rescuable C->U=%d  reverse-edit-only=%d  ORFs with editing-created "
              "stop=%d (expected by chance %.1f, ratio %s)  upstream ACG=%d" % (
                  r["genome"], r["orfs"], r["complete"], r["stops_TAA"],
                  r["stops_TAG"], r["stops_TGA"], r["rescuable_C2U"],
                  r["reverse_edit_only_stops"], r["orfs_with_edited_stop_codon"],
                  float(r["expected_orfs_with_edited_stop"]),
                  r["observed_expected_ratio"], r["orfs_with_upstream_ACG"]))
    print("note: C->U cannot remove TAA/TAG/TGA (no cytosine in the codon) -- "
          "verified per ORF, not assumed. 'reverse-edit-only' stops would need a "
          "U->C substitution at codon position 1, which PREP-Mt does not predict. "
          "See TOOL_SURVEY.md 'RNA editing'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
