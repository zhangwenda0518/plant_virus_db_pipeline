#!/usr/bin/env python3
"""Infer the genomic component/segment of each accession from its CDS content.

Why not use ICTV's Segment_Name: it is recorded only for ICTV exemplar
isolates, and those accessions do not overlap the NCBI-level set the trees are
built from (Geminiviridae: 975 VMR accessions, 0 shared with the 842 labelled
rows in processed_accessions_b.tsv).  The CDS content of each GenBank record is
available for every accession, so it is the only source with full coverage.

Rules are per family and stated explicitly; a sequence that matches neither
side stays `unassigned` rather than being guessed into a group.

    python3 infer_segment.py --cds cds --out seg_inferred.tsv
"""
import argparse
import collections
import csv
import os
import re

# Marker CDS patterns that identify a component.  Matching is on the
# product/gene text, lower-cased.
# Older Geminiviridae records use V1/V2/C1/C2/C3 instead of AV1/AV2/AC1..:
#   V1=CP, V2=pre-CP, C1=Rep, C2=TrAP, C3=REn   -> all on DNA-A
#   BV1/BC1 (or B1/B2) are the DNA-B movement proteins
A_MARKERS = [
    r"coat protein", r"\bav1\b", r"\bcp\b", r"replication[- ]associated",
    r"\brep\b", r"replication enhancer", r"\bac[1-4]\b", r"\bav2\b",
    r"pre-?coat", r"transcriptional activator",
    r"\bv1\b", r"\bv2\b", r"\bc1\b", r"\bc2\b", r"\bc3\b", r"\bc4\b",
]
B_MARKERS = [
    r"\bbv1\b", r"\bbc1\b", r"movement protein", r"\bmp\b",
    r"nuclear shuttle", r"\bb1\b", r"\bb2\b",
]


def match_any(text, pats):
    return any(re.search(p, text, re.I) for p in pats)


def definition_map(gb_dir, family):
    """accession -> DEFINITION text, read straight from the flat files."""
    out = {}
    d = os.path.join(gb_dir, family)
    if not os.path.isdir(d):
        return out
    for fn in os.listdir(d):
        if not fn.endswith(".gb"):
            continue
        acc = fn[:-3]
        try:
            with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("DEFINITION"):
                        out[acc] = line[12:].strip()
                        break
        except OSError:
            pass
    return out


def infer_geminiviridae(products):
    """DNA-A carries CP/Rep; DNA-B carries BV1/BC1 movement proteins."""
    a = match_any(" ".join(products), A_MARKERS)
    b = match_any(" ".join(products), B_MARKERS)
    if a and not b:
        return "DNA-A"
    if b and not a:
        return "DNA-B"
    if a and b:
        # alpha-satellite-like or merged records: keep the replication signal
        return "DNA-A"
    return "unassigned"


# Nanoviridae: six+ ~1 kb components, each named DNA-R/M/C/S/N/U*.  The
# component letter is usually in the DEFINITION or in the CDS product.
NANO_COMP = re.compile(r"\bDNA[\s\-]?([RMCSNU][0-9]?)\b", re.I)


def infer_nanoviridae(products, definition=""):
    m = NANO_COMP.search(definition) or NANO_COMP.search(" ".join(products))
    if m:
        return "DNA-" + m.group(1).upper()
    p = " ".join(products).lower()
    # Component names are functional in most records: Rep=DNA-R, CP=DNA-S,
    # MP=DNA-M, Clink=DNA-C, NSP=DNA-N, U1..U4 for the unassigned ones.
    if re.search(r"replication|master|initiator|\brep\b", p):
        return "DNA-R"
    if re.search(r"capsid|coat", p):
        return "DNA-S"
    if re.search(r"movement", p):
        return "DNA-M"
    if re.search(r"clink|cell[- ]cycle", p):
        return "DNA-C"
    if re.search(r"nuclear shuttle|\bnsp\b", p):
        return "DNA-N"
    return "unassigned"


# Bromoviridae / Fimoviridae / Phenuiviridae etc.: RNA1..RNA3 / L,M,S.
# The DEFINITION line is the usual carrier ("segment RNA1"); /segment is rare.
RNA_COMP = re.compile(r"(?:segment[\s\-]*)?RNA[\s\-]?([0-9]+[a-z]?)", re.I)
LMS_COMP = re.compile(r"\bsegment[\s\-]?(L|M|S)\b", re.I)


def infer_rna(family, products, definition=""):
    # Phenuiviridae/Tospoviridae name their three components L/M/S; the RNA1/2/3
    # spelling appears in some records for the same molecules.  Normalise to
    # L/M/S so one segment does not become two separate trees.
    if family in ("Phenuiviridae", "Tospoviridae"):
        m = LMS_COMP.search(definition or "")
        if m:
            return m.group(1).upper()
        m = RNA_COMP.search(definition or "")
        if m:
            return {"1": "L", "2": "M", "3": "S"}.get(m.group(1), "RNA" + m.group(1).lower())
    m = RNA_COMP.search(definition or "")
    if m:
        return "RNA" + m.group(1).lower()

    # Fall back to CDS content: the component can be identified by which genes
    # it carries even when DEFINITION omits the segment name.
    p = " ".join(products).lower()
    has_replicase = bool(re.search(r"replicase|polymerase|\bp1\b|1a|orf1", p))
    has_mp = bool(re.search(r"movement|\bmp\b|orf3|3a", p))
    has_cp = bool(re.search(r"coat|capsid|\bcp\b|orf4|3b", p))
    seg = "unassigned"
    if has_mp and has_cp:
        seg = "RNA3"
    elif has_cp and not has_mp:
        seg = "RNA3"
    elif has_replicase and not has_mp and not has_cp:
        seg = "RNA1"
    elif has_mp and not has_cp:
        seg = "RNA2"

    if family in ("Phenuiviridae", "Tospoviridae") and seg in ("RNA1", "RNA2", "RNA3"):
        return {"RNA1": "L", "RNA2": "M", "RNA3": "S"}[seg]
    return seg


FAMILY_RULES = {
    "Geminiviridae": lambda p, d: infer_geminiviridae(p),
    "Nanoviridae": infer_nanoviridae,
    "Bromoviridae": lambda p, d: infer_rna("Bromoviridae", p, d),
    "Fimoviridae": lambda p, d: infer_rna("Fimoviridae", p, d),
    "Partitiviridae": lambda p, d: infer_rna("Partitiviridae", p, d),
    "Secoviridae": lambda p, d: infer_rna("Secoviridae", p, d),
    "Phenuiviridae": lambda p, d: infer_rna("Phenuiviridae", p, d),
    "Tospoviridae": lambda p, d: infer_rna("Tospoviridae", p, d),
    "Sedoreoviridae": lambda p, d: infer_rna("Sedoreoviridae", p, d),
    "Spinareoviridae": lambda p, d: infer_rna("Spinareoviridae", p, d),
    "Kitaviridae": lambda p, d: infer_rna("Kitaviridae", p, d),
    "Konkoviridae": lambda p, d: infer_rna("Konkoviridae", p, d),
    "Mayoviridae": lambda p, d: infer_rna("Mayoviridae", p, d),
    "Aspiviridae": lambda p, d: infer_rna("Aspiviridae", p, d),
    "Virgaviridae": lambda p, d: infer_rna("Virgaviridae", p, d),
    "Closteroviridae": lambda p, d: infer_rna("Closteroviridae", p, d),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cds", default="cds")
    ap.add_argument("--gb", default="gb", help="needed for DEFINITION lines")
    ap.add_argument("--out", default="seg_inferred.tsv")
    args = ap.parse_args()

    tsvs = sorted(f for f in os.listdir(args.cds) if f.endswith(".cds.tsv"))
    with open(args.out, "w", encoding="utf-8") as out:
        out.write("family\taccession\tsegment\tn_cds\tproducts\n")
        for tsv in tsvs:
            fam = tsv.split(".")[0]
            rule = FAMILY_RULES.get(fam)
            if not rule:
                continue
            prods = collections.defaultdict(list)
            with open(os.path.join(args.cds, tsv), encoding="utf-8") as f:
                for r in csv.DictReader(f, delimiter="\t"):
                    prods[r["accession"]].append(
                        (r["product"] or "") + " " + (r["gene"] or ""))
            defs = definition_map(args.gb, fam)
            counts = collections.Counter()
            for acc, plist in prods.items():
                seg = rule(plist, defs.get(acc, ""))
                counts[seg] += 1
                out.write(f"{fam}\t{acc}\t{seg}\t{len(plist)}\t"
                          f"{'|'.join(p.strip() for p in plist[:4])}\n")
            print(f"[{fam}] " + ", ".join(f"{k}={v}" for k, v in counts.most_common()))

    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
