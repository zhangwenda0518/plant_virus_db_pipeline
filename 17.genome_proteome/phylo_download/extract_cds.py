#!/usr/bin/env python3
"""Extract CDS features from downloaded GenBank flat files.

Outputs per family (under --out):

  <Family>.cds.faa    protein translations, header carries gene/product/coords
  <Family>.cds.fna    nucleotide CDS, same header
  <Family>.cds.tsv    one row per CDS
  <Family>.genome.fna whole-genome sequence, one record per accession/segment

Header format (stable, parseable by the marker-gene selector):

  >acc|seg=<segment>|gene=<gene>|product=<product>|pid=<protein_id>|loc=<s>-<e>(<strand>)

The flat file is parsed directly rather than with Bio.SeqIO: the download is one
small .gb per accession, and per-file SeqIO.parse is several times slower here
with no benefit.  Feature qualifiers are simple key="value" pairs.
"""
import argparse
import glob
import os
import re

QUAL = re.compile(r'^/([A-Za-z_]+)="?(.*?)"?$')

_COMP = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn",
                      "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")

_CODON = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L", "CTT": "L", "CTC": "L",
    "CTA": "L", "CTG": "L", "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V", "TCT": "S", "TCC": "S",
    "TCA": "S", "TCG": "S", "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T", "GCT": "A", "GCC": "A",
    "GCA": "A", "GCG": "A", "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q", "AAT": "N", "AAC": "N",
    "AAA": "K", "AAG": "K", "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E",
    "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W", "CGT": "R", "CGC": "R",
    "CGA": "R", "CGG": "R", "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}


def revcomp(s):
    return s.translate(_COMP)[::-1]


def translate(nt):
    nt = nt.upper().replace("U", "T")
    return "".join(_CODON.get(nt[i:i + 3], "X")
                   for i in range(0, len(nt) - 2, 3))


def parse_gb(path):
    """Yield (accession, definition, sequence, features[])."""
    with open(path, encoding="utf-8", errors="replace") as f:
        acc = None
        definition = ""
        seq_chunks = []
        features = []
        in_features = False
        in_origin = False
        cur = None
        for line in f:
            if line.startswith("LOCUS"):
                acc = line.split()[1]
                definition = ""
                seq_chunks = []
                features = []
                in_features = in_origin = False
                cur = None
                continue
            if line.startswith("DEFINITION"):
                definition = line[12:].strip()
                continue
            if line.startswith("ACCESSION") and acc is None:
                acc = line[12:].split()[0]
                continue
            if line.startswith("FEATURES"):
                in_features = True
                in_origin = False
                continue
            if line.startswith("ORIGIN"):
                in_features = False
                in_origin = True
                continue
            if line.startswith("//"):
                if acc and seq_chunks:
                    yield acc, definition, "".join(seq_chunks), features
                acc = None
                in_features = in_origin = False
                continue
            if in_origin:
                seq_chunks.append(re.sub(r"[^A-Za-z]", "", line))
                continue
            if in_features:
                if len(line) > 5 and line[:5] == "     " and line[5] != " ":
                    body = line[5:].rstrip()
                    m = re.match(r"(\S+)\s+(.*)", body)
                    key = m.group(1) if m else body.strip()
                    loc = m.group(2).strip() if m else ""
                    cur = {"key": key, "loc": loc, "q": {}}
                    features.append(cur)
                elif cur is not None and line.strip().startswith("/"):
                    mm = QUAL.match(line.strip())
                    if mm:
                        cur["q"].setdefault(mm.group(1), mm.group(2))
                elif cur is not None and cur["q"]:
                    k = list(cur["q"])[-1]
                    cur["q"][k] += " " + line.strip().strip('"')


def loc_span(loc):
    """(start, end, strand) from a GenBank location, 1-based inclusive."""
    strand = -1 if "complement" in loc else 1
    nums = [int(x) for x in re.findall(r"\d+", loc)]
    if not nums:
        return None
    return min(nums), max(nums), strand


# GenBank records for multipartite viruses rarely carry /segment=; the
# component is stated in the DEFINITION line instead.  Observed spellings:
#   "segment RNA1, complete"      "segment RNA 1, complete"
#   "segment RNA1, RdRp gene"     "DNA-A, complete sequence"
#   "DNA A component"             "RNA1: <acc> DEFINITION ..."  (FASTA-style prefix)
#   "Ilarvirus RIV1, complete genome."   <- genuinely single-component
_SEG_PATTERNS = [
    (re.compile(r"\bDNA[\s\-]?(?:component[\s\-]?)?(beta|alpha|gamma)\b", re.I),
     lambda m: "DNA-" + m.group(1).lower()),
    (re.compile(r"\bDNA[\s\-]?(?:component[\s\-]?)?([AB])\b", re.I),
     lambda m: "DNA-" + m.group(1).upper()),
    (re.compile(r"\bDNA[\s\-]?(?:component[\s\-]?)?([0-9]+)\b", re.I),
     lambda m: "DNA-" + m.group(1)),
    (re.compile(r"\bRNA[\s\-]?(?:component[\s\-]?)?([0-9]+[a-z]?)\b", re.I),
     lambda m: "RNA" + m.group(1).lower()),
    (re.compile(r"\bsegment[\s\-]?(?:RNA[\s\-]?)?([0-9]+[a-z]?)\b", re.I),
     lambda m: "RNA" + m.group(1).lower()),
    (re.compile(r"\bsegment[\s\-]?([A-Z])\b"),
     lambda m: "Seg" + m.group(1)),
    (re.compile(r"\bcomponent[\s\-]?([A-Z0-9]+)\b", re.I),
     lambda m: m.group(1).upper()),
]


def segment_from_definition(definition):
    """Best-effort segment label from a GenBank DEFINITION line."""
    d = definition or ""
    for rx, fn in _SEG_PATTERNS:
        m = rx.search(d)
        if m:
            return fn(m)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gb", default="gb", help="dir of <Family>/<acc>.gb")
    ap.add_argument("--out", default="cds")
    ap.add_argument("--segmap", default="segmap.tsv",
                    help="accession -> segment table from build_segmap.py")
    ap.add_argument("--families", nargs="*", default=None)
    args = ap.parse_args()

    segmap = {}
    if args.segmap and os.path.exists(args.segmap):
        with open(args.segmap, encoding="utf-8") as f:
            next(f, None)
            for line in f:
                c = line.rstrip("\n").split("\t")
                if len(c) >= 2 and c[1].strip():
                    segmap[c[0].strip()] = c[1].strip()
        print(f"segmap: {len(segmap)} accessions with a segment label", flush=True)

    os.makedirs(args.out, exist_ok=True)
    fams = sorted(d for d in os.listdir(args.gb)
                  if os.path.isdir(os.path.join(args.gb, d)))
    if args.families:
        want = set(args.families)
        fams = [f for f in fams if f in want]

    grand = {"files": 0, "cds": 0, "no_cds": 0, "genomes": 0}
    for fam in fams:
        files = sorted(glob.glob(os.path.join(args.gb, fam, "*.gb")))
        if not files:
            continue
        n_cds = n_no = n_gen = 0
        base = os.path.join(args.out, fam)
        with open(base + ".cds.faa", "w", encoding="utf-8") as faa, \
                open(base + ".cds.fna", "w", encoding="utf-8") as fna, \
                open(base + ".cds.tsv", "w", encoding="utf-8") as tsv, \
                open(base + ".genome.fna", "w", encoding="utf-8") as gen:
            tsv.write("family\taccession\tsegment\tgene\tproduct\tprotein_id\t"
                      "start\tend\tstrand\taa_len\tnt_len\n")
            for p in files:
                for acc, definition, seq, feats in parse_gb(p):
                    # ICTV's normalised Segment_Name wins; DEFINITION is a fallback
                    defseg = segmap.get(acc) or segment_from_definition(definition)
                    gen.write(f">{acc} seg={defseg} {definition}\n")
                    for i in range(0, len(seq), 60):
                        gen.write(seq[i:i + 60] + "\n")
                    n_gen += 1
                    cds = [f for f in feats if f["key"] == "CDS"]
                    if not cds:
                        n_no += 1
                        continue
                    for c in cds:
                        q = c["q"]
                        span = loc_span(c["loc"])
                        if not span:
                            continue
                        s, e, strand = span
                        gene = q.get("gene", "").replace(" ", "_")
                        product = q.get("product", "").replace("\t", " ")
                        pid = q.get("protein_id", "")
                        seg = q.get("segment", "") or defseg
                        tr = q.get("translation", "")
                        nt = seq[s - 1:e]
                        if strand == -1:
                            nt = revcomp(nt)
                        if not tr:
                            tr = translate(nt)
                        if not tr:
                            continue
                        hdr = (f"{acc}|seg={seg}|gene={gene}|product={product}|"
                               f"pid={pid}|loc={s}-{e}({'+' if strand == 1 else '-'})")
                        faa.write(f">{hdr}\n")
                        for i in range(0, len(tr), 60):
                            faa.write(tr[i:i + 60] + "\n")
                        fna.write(f">{hdr}\n")
                        for i in range(0, len(nt), 60):
                            fna.write(nt[i:i + 60] + "\n")
                        tsv.write(f"{fam}\t{acc}\t{seg}\t{gene}\t{product}\t{pid}\t"
                                  f"{s}\t{e}\t{strand}\t{len(tr)}\t{len(nt)}\n")
                        n_cds += 1
        grand["files"] += len(files)
        grand["cds"] += n_cds
        grand["no_cds"] += n_no
        grand["genomes"] += n_gen
        print(f"[{fam}] files={len(files)} genomes={n_gen} cds={n_cds} "
              f"no_cds={n_no}", flush=True)

    print(f"\nDONE files={grand['files']} genomes={grand['genomes']} "
          f"cds={grand['cds']} accessions_without_CDS={grand['no_cds']}",
          flush=True)


if __name__ == "__main__":
    main()
