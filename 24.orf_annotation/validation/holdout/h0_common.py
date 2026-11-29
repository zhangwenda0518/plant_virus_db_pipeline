#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h0_common.py -- shared pieces for the HOLD-OUT benchmark
(24.orf_annotation/validation/holdout).

Contents
--------
* path constants for every input the benchmark consumes;
* ``sem_class()`` -- the semantic function-class map used on BOTH sides of
  every accuracy comparison (gold GenBank product and pipeline output), so the
  metric never depends on nomenclature drift;
* ``looks_like_locus()`` -- separates a molecular role from a positional/size
  designator (ORF2, P6, 40 kDa, beta V1), the label-type split that
  FUNC_PRECISION.md found to matter;
* thin loaders for the repository tables (streaming, utf-8/replace);
* ``load_module()`` -- import the numbered validation scripts
  (``01_orf_gold.py`` / ``06_bench_b1.py``) by path, so the hold-out benchmark
  reuses the *same* word/alias name-matching code B1 published and its
  ``parse_location``, instead of a re-implementation that could silently drift;
* small TSV/JSON writers.

Nothing here runs a search; the scripts h1..h5 do.

Semantic class map (15 names asked for, 12 distinct after merging the two pairs
that denote one thing -- documented, not hidden):

    requested          implemented as
    -----------------  ------------------------------------------------
    polymerase         polymerase      (RdRp / replicase / L protein / RNA-
                                        directed RNA polymerase)
    RdRp               (same slot) merged into polymerase: RdRp IS the polymerase
    Rep                Rep             (replication-associated protein, RepA/B,
                                        replication initiator, AL1/AC1/C1)
    CP                 CP              (coat protein, capsid, major capsid)
    coat               (same slot) merged into CP: coat IS CP
    MP                 MP              (movement protein, triple gene block,
                                        nuclear shuttle protein)
    protease           protease
    helicase           helicase
    RT                 RT              (reverse transcriptase)
    nucleocapsid       nucleocapsid    (N protein)
    phosphoprotein     phosphoprotein  (P protein)
    matrix             matrix          (M protein)
    glycoprotein       glycoprotein    (G protein)
    silencing_suppressor
    other              everything else, including locus-only labels such as
                       ORF2 / P6 / 40 kDa / beta V1 and generic descriptors.

Both the gold side and the predicted side go through ``sem_class``; a map that
is coarse is therefore coarse *symmetrically*, and the comparison stays honest.
"""

import csv
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.abspath(os.path.join(HERE, "..", ".."))          # 24.orf_annotation
REPO = os.path.abspath(os.path.join(MODULE, ".."))

# ---- repository inputs ---------------------------------------------------
CDS_ANNOT = os.path.join(REPO, "analysis", "protein_annotation", "cds_annot.tsv")
PV_META = os.path.join(REPO, "analysis", "hyp_protein", "pv_cds_meta.tsv")
PV_FAA = os.path.join(REPO, "analysis", "hyp_protein", "pv_all_cds.faa")
CROSS63_FAA = os.path.join(REPO, "analysis", "hyp_protein", "cross63.faa")
CROSS70_VERDICT = os.path.join(REPO, "analysis", "hyp_protein", "cross70_verdict.tsv")
INFO_TSV = os.path.join(REPO, "docs", "data", "Plant_Virus_Full.Info.tsv")
GENOME_FASTA = os.path.join(REPO, "docs", "data", "Plant_Virus_Full.fasta")
LITE_TSV = os.path.join(MODULE, "static_data", "orfann_lite_ref.tsv")
LITE_FAA = os.path.join(MODULE, "static_data", "orfann_lite_ref.faa")
ORF_FINDER = os.path.join(MODULE, "orf_finder.py")
ANNOTATE_ENGINE = os.path.join(MODULE, "annotate_engine.py")
BC_PATH = os.path.join(REPO, "analysis", "protein_annotation", "build_canonical.py")
SIGN2FUNC = os.path.join(REPO, "analysis", "protein_annotation", "sign2func.tsv")
B1_SCRIPT = os.path.join(MODULE, "validation", "06_bench_b1.py")
GOLD_SCRIPT = os.path.join(MODULE, "validation", "01_orf_gold.py")

# ---- benchmark outputs (all inside validation/holdout/) ------------------
PANELS = os.path.join(HERE, "panels")
RESULTS = os.path.join(HERE, "results")

SEED = 20261101
SEP = "\t"


# =========================================================================
# module loading
# =========================================================================
def load_module(path, name):
    """Import a numbered script (01_..., 06_...) by path."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# =========================================================================
# semantic function classes
# =========================================================================
# Order matters: the first rule that matches wins, and narrow vocabularies are
# tested before broad ones ("pre-coat protein" must not become CP, "reverse
# transcriptase" must not become polymerase).
_RULES = [
    ("silencing_suppressor", r"silenc\w*\s+suppress|suppressor of (?:rna )?silencing"
                             r"|rna silenc\w*\s+suppress\w*"),
    ("RT", r"reverse transcriptase"),
    ("helicase", r"helicase"),
    ("protease", r"protease|proteinase|picornain|3c[- ]?like|npro\b"),
    ("glycoprotein", r"glycoprotein"),
    ("nucleocapsid", r"nucleocapsid"),
    ("phosphoprotein", r"phosphoprotein"),
    ("matrix", r"^matrix protein|\bmatrix protein \(?m\)?$"),
    # Rep before polymerase: "replication-associated protein" / "Rep" never
    # contains "polymerase", but keeping the order explicit avoids surprises.
    ("Rep", r"replication[- ]associated protein|replication[- ]associated "
            r"polyprotein|replication initiator|master replication initiator"
            r"|replication (?:initiation|association) protein"
            r"|^rep(?:a|b|c)?(?: protein)?$|^m-?rep$|^alpha[- ]?rep$"
            r"|^al1(?: protein)?$|^ac1(?: protein)?$|^c1(?: protein)?$"
            r"|^replication protein$|^replicase$|^viral replicase$"
            r"|satellite replication initiator"),
    ("polymerase", r"polymerase|rdrp|replicase|transcriptase(?!.*reverse)"),
    # "pre-coat"/"precoat" (AV2/V2) is a movement protein, not the coat protein.
    ("CP", r"(?<!pre-)(?<!pre)(?<!pro)coat protein|^\s*cp\b|capsid"
           r"|major coat|viral coat|\bmcp\b|coat protein readthrough"),
    ("MP", r"movement protein|triple gene block|nuclear shuttle|cell[- ]to[- ]cell"
           r"|^mp(?: protein)?$|^\s*mp\b|movement"),
]

_RULES = [(k, re.compile(v)) for k, v in _RULES]

# locus-only / size designators: they name a position, not a molecular role
_LOCUS_RX = re.compile(
    r"^(?:orf\s?\d+[a-z]?|p\d+[a-z]?|beta[- ]?v\d+|alphac\d+|beta\s?\d+|"
    r"\d+\s?kda(?:\s+protein)?|\d+(?:\.\d+)?\s?k\s+protein|"
    r"putative\s+\d+\s?kda\s+protein|protein\s+\d+\s?kda|"
    r"unnamed protein product|hypothetical protein)$", re.I)


def looks_like_locus(name):
    """True for a positional/size designator (ORF2, P6, 40 kDa, beta V1)."""
    n = (name or "").strip()
    if not n:
        return False
    return bool(_LOCUS_RX.match(n))


def sem_class(name):
    """Map a canonical function string to one of the 12 classes + 'other'."""
    n = (name or "").strip().lower()
    if not n:
        return "other"
    n = re.sub(r"\s+", " ", n)
    n = re.sub(r"\(.*?\)", " ", n).strip() or n
    for key, rx in _RULES:
        if rx.search(n):
            return key
    return "other"


CLASS_NAMES = ["polymerase", "CP", "MP", "protease", "helicase", "RT",
               "nucleocapsid", "phosphoprotein", "matrix", "glycoprotein",
               "silencing_suppressor", "Rep", "other"]

# -------------------------------------------------------------------------
# fine map: additional plant-virus roles, applied ONLY where the coarse map
# answered "other".  The coarse map is what the brief asked for; this one
# exists because 93 % of Potyvirus gold labels are "polyprotein"/"PIPO" and
# 65 % of Begomovirus labels are TrAP/REn/C4/pre-coat, which the coarse map
# collapses into "other" -- on the coarse map the class metric would rest on
# 5-80 rows per genus instead of 150-200.
# -------------------------------------------------------------------------
_FINE_EXTRA = [
    ("polyprotein", r"^polyprotein$|^p1[- ]p2 fusion|^p3[- ]p5 fusion"
                    r"|^polyprotein \(\d+ kda\)$"),
    ("PIPO", r"pipo"),
    ("TrAP", r"\btrap\b|transcri\w* (?:activ|enhanc)\w*|transactiv"),
    ("REn", r"^ren\b|replication[- ]enhancer|replication[- ]enhancement"),
    ("C4", r"^c4\b|^ac4\b|^l4\b"),
    ("precoat", r"pre[- ]?coat|precoat|procoat"),
    ("NSP", r"nuclear shuttle"),
    ("betaC1", r"beta ?c1|c1 protein"),
    ("HSP70h", r"hsp70|heat shock protein 70"),
    ("methyltransferase", r"methyltransferase|methyl transferase"),
    ("endonuclease", r"endonuclease"),
    ("virion_associated", r"virion[- ]associated"),
]
_FINE_EXTRA = [(k, re.compile(v)) for k, v in _FINE_EXTRA]

FINE_CLASS_NAMES = CLASS_NAMES[:-1] + [
    "polyprotein", "PIPO", "TrAP", "REn", "C4", "precoat", "NSP", "betaC1",
    "HSP70h", "methyltransferase", "endonuclease", "virion_associated", "other"]


def fine_class(name):
    """Coarse class when it is informative, else the plant-virus-specific role."""
    c = sem_class(name)
    if c != "other":
        return c
    n = (name or "").strip().lower()
    if not n:
        return "other"
    n = re.sub(r"\s+", " ", n)
    for key, rx in _FINE_EXTRA:
        if rx.search(n):
            return key
    return "other"


# =========================================================================
# B1-compatible name matching (same code B1 published)
# =========================================================================
_B1 = None


def b1():
    """The B1 validation module (word_match / alias_match / informative_product)."""
    global _B1
    if _B1 is None:
        _B1 = load_module(B1_SCRIPT, "bench_b1_holdout")
    return _B1


def alias_match(pred, gold):
    return b1().alias_match(pred, gold)


def word_match(pred, gold):
    return b1().word_match(pred, gold)


def informative_product(name, sid=""):
    return b1().informative_product(name, sid)


# =========================================================================
# table loaders
# =========================================================================
def read_tsv(path):
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def iter_tsv(path):
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            yield row


def read_faa(path):
    """Yield (name, description, sequence). Header is split on first space."""
    name = None
    desc = ""
    chunks = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, desc, "".join(chunks)
                head = line[1:].rstrip("\r\n")
                parts = head.split(None, 1)
                name = parts[0] if parts else "unnamed"
                desc = parts[1].strip() if len(parts) > 1 else ""
                chunks = []
            else:
                s = line.strip()
                if s:
                    chunks.append(s)
    if name is not None:
        yield name, desc, "".join(chunks)


def write_faa(path, records):
    """records: iterable of (name, description, sequence)."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for name, desc, seq in records:
            fh.write(">%s%s\n" % (name, (" " + desc) if desc else ""))
            for i in range(0, len(seq), 60):
                fh.write(seq[i:i + 60] + "\n")
    os.replace(tmp, path)


def write_tsv(path, header, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", errors="replace", newline="") as fh:
        fh.write(SEP.join(header) + "\n")
        for r in rows:
            fh.write(SEP.join("" if x is None else str(x) for x in r) + "\n")
    os.replace(tmp, path)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def pct(a, b, nd=1):
    return 0.0 if not b else round(100.0 * a / b, nd)


# =========================================================================
# self-test
# =========================================================================
def _selftest():
    cases = [
        ("coat protein", "CP"),
        ("CP", "CP"),
        ("major capsid protein", "CP"),
        ("pre-coat protein", "other"),
        ("RNA-directed RNA polymerase", "polymerase"),
        ("replicase", "Rep"),          # build_canonical treats replicase as Rep
        ("large polymerase (L)", "polymerase"),
        ("reverse transcriptase", "RT"),
        ("movement protein", "MP"),
        ("triple gene block protein 1", "MP"),
        ("nuclear shuttle protein", "MP"),
        ("helicase", "helicase"),
        ("protease", "protease"),
        ("nucleocapsid protein", "nucleocapsid"),
        ("phosphoprotein (P)", "phosphoprotein"),
        ("matrix protein (M)", "matrix"),
        ("glycoprotein", "glycoprotein"),
        ("RNA silencing suppressor", "silencing_suppressor"),
        ("replication-associated protein (Rep)", "Rep"),
        ("RepA protein", "Rep"),
        ("transcription activator protein (TrAP)", "other"),
        ("ORF2", "other"),
        ("40 kDa protein", "other"),
        ("", "other"),
    ]
    bad = [(n, want, sem_class(n)) for n, want in cases if sem_class(n) != want]
    print("sem_class selftest: %d cases, %d mismatches" % (len(cases), len(bad)))
    for n, want, got in bad:
        print("  MISMATCH %-45r want=%-18s got=%s" % (n, want, got))
    print("looks_like_locus:",
          {"ORF2": looks_like_locus("ORF2"), "P6 protein": looks_like_locus("P6 protein"),
           "coat protein": looks_like_locus("coat protein"),
           "40 kDa protein": looks_like_locus("40 kDa protein")})
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(_selftest())
    print(__doc__)
