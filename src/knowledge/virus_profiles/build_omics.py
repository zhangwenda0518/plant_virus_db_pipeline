#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build per-virus omics bundles: genome annotations, CDS/proteins, structures,
all GenBank sequence records and year/country/host trends.

Outputs (served by nginx under /data/):
  data/site/virus_omics/<slug>.genome.json
  data/site/virus_omics/<slug>.sequences.json
  data/site/virus_omics/meta.json

The main virus bundle (virus_pages/<slug>.json) stays small; /viruspage/ fetches
these two files when it opens a profile.  Variation is built separately by
build_variation.py because it needs sequence alignment.

All inputs are local:
  data/genome_annotations/<species>/*.gff3|*.gb
  src/tools/rvpsd_structures/webapp/data/structures_index.json
  data/site/Plant_Virus_Full.Info.tsv
  data/site/virus_pages/index.json + aliases.json

Usage:
  python src/knowledge/virus_profiles/build_omics.py
  python src/knowledge/virus_profiles/build_omics.py --only "Cucumovirus CMV,TYLCV"
  python src/knowledge/virus_profiles/build_omics.py --no-genome
  python src/knowledge/virus_profiles/build_omics.py --no-sequences
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
ANN = ROOT / "data/genome_annotations"
OUT = DATA / "virus_omics"
INDEX = DATA / "virus_pages" / "index.json"
ALIASES = DATA / "virus_pages" / "aliases.json"
FULL_TSV = DATA / "Plant_Virus_Full.Info.tsv"
REF_FASTA = DATA / "Plant_Virus_Ref.fasta"
STRUCT = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_best.json"


def log(msg):
    print(msg, flush=True)


def norm(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).casefold()
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def base_norm(s):
    s = norm(s)
    for _ in range(3):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant)\s+.*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Resolver:
    def __init__(self):
        self.slugs = {}          # normalized display/ICTV -> slug
        self.base_slugs = {}
        self.names = {}
        self.by_slug = {}
        self.alias_slugs = defaultdict(set)
        for ent in load_json(INDEX)["entities"]:
            slug = ent["s"]
            self.by_slug[slug] = ent
            for key in (ent.get("n"), ent.get("i")):
                if key:
                    self.slugs[norm(key)] = slug
                    self.names[slug] = ent.get("n") or ent.get("i")
        doc = load_json(ALIASES)
        for alias, slug in (doc.get("aliases") or {}).items():
            self.slugs.setdefault(norm(alias), slug)
            self.alias_slugs[norm(alias)].add(slug)
            b = base_norm(alias)
            if b:
                self.alias_slugs[b].add(slug)

    def resolve(self, name):
        if not name:
            return None
        for key in (norm(name), base_norm(name)):
            if key in self.slugs:
                return self.slugs[key]
        return None

    def resolve_query(self, name):
        """Resolve a CLI selector: exact display/ICTV → slug → alias.

        Ambiguity is fatal and lists the candidates instead of silently
        picking the first slug that happens to match.
        """
        if not name:
            return None
        q_norm = norm(name)
        q_base = base_norm(name)
        q_slug = re.sub(r"[^a-z0-9]+", "-", q_norm).strip("-")
        cands = {
            slug
            for slug, ent in self.by_slug.items()
            if q_norm in (norm(ent.get("n")), norm(ent.get("i")))
        }
        if not cands:
            cands = {slug for slug in self.by_slug if slug == q_slug}
        if not cands:
            cands = set(self.alias_slugs.get(q_norm) or ())
            cands |= set(self.alias_slugs.get(q_base) or ())
        if len(cands) > 1:
            raise SystemExit(
                "ambiguous --only selector %r matches: %s"
                % (name, ", ".join(sorted(cands)))
            )
        return next(iter(cands)) if cands else None


def parse_gff(path):
    cds = []
    seen = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                cols = line.rstrip("\n").split("\t")
                if len(cols) < 9 or cols[2] != "CDS":
                    continue
                attrs = {}
                for kv in cols[8].split(";"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        attrs[k.strip()] = v.strip()
                try:
                    start, end = int(cols[3]), int(cols[4])
                except (TypeError, ValueError):
                    continue
                if start < 1 or end < 1 or end < start:
                    # placeholder GFF rows (empty or zero coordinates)
                    continue
                key = (cols[0], start, end, attrs.get("protein_id", ""))
                if key in seen:
                    continue
                seen.add(key)
                cds.append({
                    "segment": cols[0],
                    "start": start,
                    "end": end,
                    "strand": cols[6],
                    "product": attrs.get("product", ""),
                    "protein_id": attrs.get("protein_id", ""),
                    "id": attrs.get("ID", ""),
                })
    except OSError:
        pass
    cds.sort(key=lambda x: (x["segment"], x["start"], x["end"]))
    return cds


def revcomp(seq):
    return (seq or "").translate(str.maketrans("ACGTUacgtuNn", "TGCAAtgcaaNn"))[::-1]


# Standard genetic code, used only to fill a mature peptide whose GenBank
# feature has no /translation qualifier.
_CODONS = (
    "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"
)
_BASES = "TCAG"
_CODON_TABLE = {
    a + b + c: _CODONS[i * 16 + j * 4 + k]
    for i, a in enumerate(_BASES)
    for j, b in enumerate(_BASES)
    for k, c in enumerate(_BASES)
}


def translate_nt(nt):
    seq = (nt or "").upper().replace("U", "T")
    out = []
    for i in range(0, len(seq) - 2, 3):
        codon = seq[i:i + 3]
        out.append(_CODON_TABLE.get(codon, "X"))
    return "".join(out)


# ── sequence sanity checks ─────────────────────────────────────────────────
# Some per-accession CDS FASTA files contain GenBank qualifier text
# (e.g. '/GENE="3A"/LOCUS_TAG=...') instead of nucleotides, and some protein
# FASTA files are all-X placeholders.  Never publish those as biology.
NT_ALLOWED = set("ACGTUNRYKMSWBDHV-")


def valid_nt(s) -> bool:
    """True when ``s`` is a plausible nucleotide sequence (len>=30, IUPAC)."""
    if not isinstance(s, str):
        return False
    t = s.strip().upper()
    if len(t) < 30:
        return False
    if any(ch in t for ch in "/=\\\"' \t\r\n0123456789"):
        return False
    return set(t) <= NT_ALLOWED


def valid_aa(s) -> bool:
    """True when ``s`` is a plausible protein (len>=10, X fraction < 0.2)."""
    if not isinstance(s, str):
        return False
    t = s.strip().upper()
    if len(t) < 10:
        return False
    return (t.count("X") / len(t)) < 0.2


def gb_location(location):
    """Return (strand, [(start, end), ...]) from a GenBank location."""
    loc = location or ""
    strand = "-" if "complement" in loc else "+"
    spans = []
    for a, b in re.findall(r"(\d+)\s*\.\.\s*[<>]?(\d+)", loc):
        try:
            spans.append((int(a), int(b)))
        except ValueError:
            pass
    return strand, spans


MATURE_PEPTIDE_RE = re.compile(r"coat|capsid|\bCP\b", re.I)
POLYPROTEIN_RE = re.compile(r"\bpolyprotein\b", re.I)


def parse_gb(path):
    """Parse CDS + mat_peptide features and ORIGIN sequence from a GenBank file.

    Returns ``(cds_rows, mat_peptide_rows, sequence)``.  GenBank is the
    authoritative source for the *parent* CDS of a polyprotein and for the
    mature peptides cleaved from it; GFF3 files exported from GenBank
    sometimes carry a mature peptide's product/protein_id on the parent row.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return [], [], ""
    if "FEATURES" not in text or "ORIGIN" not in text:
        return [], [], ""
    head, tail = text.split("ORIGIN", 1)
    origin = tail.split("//", 1)[0]
    seq = re.sub(r"[^A-Za-z]", "", origin).upper()
    feat_text = head.split("FEATURES", 1)[1]
    lines = feat_text.splitlines()
    blocks = []
    current = None
    for line in lines:
        if not line.strip() or line.strip().startswith("Location/Qualifiers"):
            continue
        key = line[5:21].strip() if len(line) > 21 else ""
        if key and not line[:5].strip():
            if current:
                blocks.append(current)
            current = {"key": key, "location": line[21:].strip(), "qual": []}
        elif current is not None and len(line) > 21:
            q = line[21:].strip()
            if q.startswith("/"):
                current["qual"].append(q[1:])
            elif q and current["qual"]:
                current["qual"][-1] += " " + q
    if current:
        blocks.append(current)

    def rows_for(kind):
        rows = []
        for b in blocks:
            if b["key"] != kind:
                continue
            qual = {}
            for q in b["qual"]:
                if "=" in q:
                    k, v = q.split("=", 1)
                else:
                    k, v = q, ""
                qual[k.strip()] = v.strip().strip('"')
            strand, spans = gb_location(b["location"])
            if not spans:
                continue
            start, end = min(x[0] for x in spans), max(x[1] for x in spans)
            parts = []
            for a, z in spans:
                if a < 1 or z > len(seq):
                    continue
                parts.append(seq[a - 1:z])
            if strand == "-":
                parts = [revcomp(p) for p in reversed(parts)]
            rows.append({
                "segment": "",
                "start": start,
                "end": end,
                "strand": strand,
                "product": qual.get("product") or qual.get("gene") or "",
                "protein_id": qual.get("protein_id") or "",
                "id": "%s_%s_%s" % (kind, start, end),
                "nt": "".join(parts),
                "aa": re.sub(r"\s+", "", qual.get("translation") or ""),
                "feature_type": kind,
                "spans": [[a, z] for a, z in spans],
            })
        rows.sort(key=lambda x: (x["start"], x["end"]))
        return rows

    return rows_for("CDS"), rows_for("mat_peptide"), seq


def parse_fasta(path):
    """Small FASTA reader for the per-accession CDS / protein files."""
    out = []
    header = None
    chunks = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if line.startswith(">"):
                    if header is not None:
                        out.append({"header": header, "seq": "".join(chunks)})
                    header = line[1:].strip()
                    chunks = []
                elif header is not None:
                    chunks.append(line.strip())
        if header is not None:
            out.append({"header": header, "seq": "".join(chunks)})
    except OSError:
        return []
    return out


def fasta_attrs(header):
    attrs = {}
    for k, v in re.findall(r"\[([^\]=]+)=([^\]]*)\]", header or ""):
        attrs[k.strip()] = v.strip()
    return attrs


def loc_spans(location):
    """All (start, end) pairs of a GenBank location string."""
    return [
        (int(a), int(b))
        for a, b in re.findall(r"(\d+)\s*\.\.\s*[<>]?(\d+)", location or "")
    ]


def loc_span(location):
    # GenBank fuzzy bounds (<1..>506) still carry usable coordinates.  A join
    # location must report the full span (min start, max end); taking the
    # first pair truncated join CDS to their first exon.
    spans = loc_spans(location)
    if not spans:
        return None, None
    return min(a for a, _ in spans), max(b for _, b in spans)


def fasta_protein_id(header, acc):
    attrs = fasta_attrs(header)
    if attrs.get("protein_id"):
        return attrs["protein_id"]
    m = re.search(r"_cds_([^_\s]+)|_prot_([^_\s]+)", header or "")
    if m:
        return m.group(1) or m.group(2) or ""
    return ""


def fasta_header_span(header, attrs=None):
    """Span encoded in a CDS/protein FASTA header (``>polyprotein_123..3428``)."""
    attrs = attrs if attrs is not None else fasta_attrs(header)
    start, end = loc_span(attrs.get("location") or "")
    if start is not None:
        return start, end
    m = re.search(r"(\d+)\s*\.\.\s*[<>]?(\d+)", header or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def cds_from_fasta(cds_fasta, protein_fasta, acc):
    """Build CDS rows from per-accession FASTA files.

    Protein sequences are attached only on an exact protein_id match or an
    exact header-coordinate match.  Row-order pairing across records was the
    source of published CDS/protein length mismatches, so it is never used.
    """
    cds_rows = parse_fasta(cds_fasta) if cds_fasta else []
    prot_rows = parse_fasta(protein_fasta) if protein_fasta else []
    aa_by_pid = {}
    aa_by_span = {}
    for p in prot_rows:
        attrs = fasta_attrs(p["header"])
        pid = fasta_protein_id(p["header"], acc)
        if pid and pid not in aa_by_pid:
            aa_by_pid[pid] = p["seq"]
        s, e = fasta_header_span(p["header"], attrs)
        if s and e and (s, e) not in aa_by_span:
            aa_by_span[(s, e)] = p["seq"]

    rows = []
    for c in cds_rows:
        attrs = fasta_attrs(c["header"])
        pid = fasta_protein_id(c["header"], acc)
        location = attrs.get("location") or ""
        spans = loc_spans(location)
        start, end = loc_span(location)
        if start is None:
            start, end = fasta_header_span(c["header"], attrs)
        strand = "-" if "complement" in location else "+"
        aa = aa_by_pid.get(pid) if pid else ""
        if not aa and start and end:
            aa = aa_by_span.get((start, end), "")
        row = {
            "segment": acc,
            "start": start,
            "end": end,
            "strand": strand,
            "product": attrs.get("protein") or attrs.get("gene") or "",
            "protein_id": pid,
            "id": attrs.get("ID") or ("CDS_%s_%s" % (start or "", end or "")),
            "nt": c["seq"],
            "aa": aa or "",
            "feature_type": "CDS",
        }
        if len(spans) > 1:
            row["spans"] = [[a, z] for a, z in spans]
        rows.append(row)
    return rows


def base_acc(acc):
    return (acc or "").split(".")[0].strip()


def gb_record_accession(path):
    """Accession of the record inside a GenBank file (VERSION, else LOCUS).

    Some archives name a file after the queried accession while the record it
    contains belongs to a linked accession (e.g. OR947507.gb → OR947518).
    Publishing rows under the file stem would attach the wrong accession to
    the sequences, so the record accession wins.
    """
    locus = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for _ in range(80):
                line = fh.readline()
                if not line:
                    break
                line = line.rstrip("\n")
                m = re.match(r"VERSION\s+(\S+)", line)
                if m:
                    return m.group(1).split(".")[0]
                m = re.match(r"LOCUS\s+(\S+)", line)
                if m and not locus:
                    locus = m.group(1).split(".")[0]
    except OSError:
        return locus
    return locus


def _row_span_pair(row):
    s, e = row.get("start"), row.get("end")
    if isinstance(s, int) and isinstance(e, int) and e >= s:
        return (s, e)
    return None


def _row_span(row):
    pair = _row_span_pair(row)
    return pair[1] - pair[0] + 1 if pair else None


def _expected_nt_len(row):
    """Expected CDS nucleotide length: span, or the sum of join spans."""
    spans = row.get("spans") or []
    if len(spans) > 1:
        return sum(z - a + 1 for a, z in spans if z >= a)
    return _row_span(row)


def _overlap_frac(a, b):
    if not a or not b:
        return 0.0
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1)
    longer = max(a[1] - a[0] + 1, b[1] - b[0] + 1)
    return inter / longer if longer else 0.0


def _spans_match(a, b, tol=5):
    """Same CDS: identical endpoints ±5 or ≥95% reciprocal span overlap."""
    if not a or not b:
        return False
    if abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol:
        return True
    return _overlap_frac(a, b) >= 0.95


def qc_sequences(row):
    """Enforce nt/aa length invariants on one CDS row.

    Bad values are dropped (never published) and flagged with ``sequence_qc``
    instead of being silently rendered as biology.
    """
    reasons = []
    span = _expected_nt_len(row)
    nt = row.get("nt") or ""
    aa = row.get("aa") or ""
    if nt:
        if not valid_nt(nt):
            row["nt"] = ""
            nt = ""
            reasons.append("invalid_sequence")
        elif span and len(nt) != span:
            row["nt"] = ""
            nt = ""
            reasons.append("length_mismatch")
    if aa:
        if not valid_aa(aa):
            row["aa"] = ""
            reasons.append("invalid_sequence")
        elif nt and abs(len(aa) * 3 - len(nt)) > 3:
            row["aa"] = ""
            reasons.append("length_mismatch")
        elif not nt and span and abs(len(aa) * 3 - span) > 3:
            # The nucleotides were withheld; a protein whose length cannot be
            # reconciled with the row's own span must not be published either.
            row["aa"] = ""
            reasons.append("length_mismatch")
    if reasons:
        row["sequence_qc"] = ";".join(dict.fromkeys(reasons))
    return row


def _with_mat_peptides(rows, gb_cds, gb_mats, acc, stats):
    """Append GenBank mat_peptide features after their parent CDS rows."""
    if not gb_mats:
        return rows
    parents = [r for r in rows if r.get("feature_type") != "mat_peptide"]
    existing = {_row_span_pair(r) for r in rows if _row_span_pair(r)}
    emitted = []
    for mat in gb_mats:
        pair = _row_span_pair(mat)
        if not pair:
            continue
        if pair in existing:
            stats["mat_peptide_duplicate"] += 1
            continue
        parent = None
        plen = None
        for cand in gb_cds:
            cpair = _row_span_pair(cand)
            if not cpair or cpair[0] > pair[0] or pair[1] > cpair[1]:
                continue
            length = cpair[1] - cpair[0] + 1
            if plen is None or length < plen:
                parent, plen = cand, length
        rec = dict(mat)
        rec["segment"] = acc
        rec["feature_type"] = "mat_peptide"
        rec["parent_protein_id"] = (parent or {}).get("protein_id") or ""
        if not rec.get("aa") and rec.get("nt"):
            rec["aa"] = translate_nt(rec["nt"])
        qc_sequences(rec)
        emitted.append(rec)
    emitted.sort(key=lambda r: (r.get("start") or 0, r.get("end") or 0))
    stats["mat_peptide_rows"] += len(emitted)
    return parents + emitted


def match_span(row, by_span, pool):
    pair = _row_span_pair(row)
    if not pair:
        return None
    exact = by_span.get(pair)
    if exact:
        return exact
    best = None
    best_frac = 0.0
    strand = row.get("strand")
    for cand in pool:
        cpair = _row_span_pair(cand)
        if not cpair:
            continue
        if strand and cand.get("strand") and cand["strand"] != strand:
            continue
        if not _spans_match(pair, cpair):
            continue
        frac = _overlap_frac(pair, cpair)
        if frac > best_frac:
            best, best_frac = cand, frac
    return best


def attach_cds_sequences(sp_dir, acc, fl, cds, stats=None):
    """Attach validated CDS nucleotide/protein sequences to GFF3 rows.

    Provenance rules (round-2 audit):
      * sequences come only from an exact protein_id match or an exact
        (start,end) match inside *this* accession — never by FASTA row order;
      * GenBank is authoritative for parent CDS / mature peptide product and
        protein_id, and for the translation;
      * ``end-start+1 == len(nt)`` (join CDS use the sum of their spans) and
        ``abs(len(aa)*3-len(nt)) <= 3``; violations are blanked and flagged
        with ``sequence_qc``.
    """
    stats = stats if stats is not None else Counter()
    cds_name = fl.get("cds_fasta")
    protein_name = fl.get("protein_fasta")
    gb_name = fl.get("gb")
    cds_fasta = sp_dir / cds_name if cds_name else None
    protein_fasta = sp_dir / protein_name if protein_name else None
    from_fasta = cds_from_fasta(cds_fasta, protein_fasta, acc) if (cds_name or protein_name) else []

    gb_cds = []
    gb_mats = []
    gb_seq = ""
    if gb_name:
        gb_cds, gb_mats, gb_seq = parse_gb(sp_dir / gb_name)
        for row in gb_cds + gb_mats:
            row["segment"] = acc

    def index(rows):
        by_span, by_pid = {}, {}
        for r in rows:
            pair = _row_span_pair(r)
            if pair:
                by_span.setdefault(pair, r)
            pid = r.get("protein_id")
            if pid:
                by_pid.setdefault(pid, r)
        return by_span, by_pid

    gb_span, _gb_pid = index(gb_cds)
    mat_span, _mat_pid = index(gb_mats)
    fa_span, fa_pid = index(from_fasta)

    if not cds:
        rows = [dict(r) for r in gb_cds] or [dict(r) for r in from_fasta]
        for row in rows:
            row["segment"] = acc
            row.setdefault("feature_type", "CDS")
            qc_sequences(row)
            if row.get("sequence_qc"):
                stats["qc_" + row["sequence_qc"]] += 1
        stats["sequence_from_genbank" if gb_cds else "sequence_from_fasta"] += len(rows)
        return _with_mat_peptides(rows, gb_cds, gb_mats, acc, stats)

    out = []
    for row in cds:
        seg = row.get("segment") or ""
        if not seg or base_acc(seg) != base_acc(acc):
            if seg:
                stats["segment_normalized"] += 1
            row["segment"] = acc
        match = match_span(row, gb_span, gb_cds)
        if match is not None:
            gprod = match.get("product") or ""
            gspan = _row_span(match) or 0
            gff_mature = bool(MATURE_PEPTIDE_RE.search(row.get("product") or ""))
            # GenBank says polyprotein, or the GFF label is a mature peptide
            # protein_id pasted onto a >1,000 aa parent CDS.
            if POLYPROTEIN_RE.search(gprod) or (gff_mature and gspan > 3000):
                old_product = row.get("product") or ""
                if gprod:
                    row["product"] = gprod
                if match.get("protein_id"):
                    row["protein_id"] = match["protein_id"]
                if gff_mature and old_product and old_product != gprod:
                    # Keep the historical GFF label without leaving a mature
                    # peptide name on the parent CDS row.
                    row["product_note"] = "GFF product was %s" % old_product
                stats["product_relabelled"] += 1
            row["nt"] = match.get("nt") or ""
            row["aa"] = match.get("aa") or ""
            if len(match.get("spans") or []) > 1:
                row["spans"] = match["spans"]
            stats["sequence_from_genbank"] += 1
        else:
            # A GFF CDS that is itself a mature peptide annotated in the GB.
            match = match_span(row, mat_span, gb_mats)
            if match is not None:
                if match.get("product"):
                    row["product"] = match["product"]
                row["protein_id"] = match.get("protein_id") or row.get("protein_id") or ""
                row["nt"] = match.get("nt") or ""
                row["aa"] = match.get("aa") or ""
                stats["sequence_from_genbank"] += 1
            else:
                # Same protein_id, different coordinates: circular-genome CDS
                # wrap the origin (GB join(2357..2672,1..89)) while the GFF row
                # carries the linearised span (2357..2672).  Publish the
                # genome slice for the annotated span as a partial CDS rather
                # than the full join under the wrong coordinates.
                pid = row.get("protein_id") or ""
                cand = _gb_pid.get(pid) if pid and _gb_pid else None
                pair = _row_span_pair(row)
                sliced = ""
                if cand is not None and pair and gb_seq:
                    for a, z in cand.get("spans") or []:
                        if a <= pair[0] and pair[1] <= z:
                            sliced = gb_seq[pair[0] - 1:pair[1]]
                            if row.get("strand") == "-":
                                sliced = revcomp(sliced)
                            break
                if sliced and len(sliced) < 30:
                    sliced = ""
                if sliced:
                    row["nt"] = sliced
                    row["aa"] = ""
                    row["sequence_qc"] = "partial_cds"
                    stats["sequence_from_genbank_partial"] += 1
                else:
                    fr = match_span(row, fa_span, from_fasta)
                    if fr is None and pid:
                        fcand = fa_pid.get(pid)
                        if fcand is not None and _row_span_pair(fcand) == pair:
                            fr = fcand
                    if fr is not None:
                        row["nt"] = fr.get("nt") or ""
                        row["aa"] = fr.get("aa") or ""
                        stats["sequence_from_fasta"] += 1
                    else:
                        row["nt"] = row.get("nt") or ""
                        row["aa"] = row.get("aa") or ""
                        stats["sequence_unmatched"] += 1
        row.setdefault("feature_type", "CDS")
        if row.get("sequence_qc") != "partial_cds":
            qc_sequences(row)
        if row.get("sequence_qc"):
            stats["qc_" + row["sequence_qc"]] += 1
        out.append(row)
    return _with_mat_peptides(out, gb_cds, gb_mats, acc, stats)



def build_genome(resolver):
    per_slug = defaultdict(lambda: {"accessions": [], "species_dirs": []})
    if not ANN.exists():
        log("  genome_annotations not present; skipped")
        return {}
    mapped = 0
    dropped_cds = 0
    stats = Counter()
    for sp_dir in sorted(ANN.iterdir()):
        if not sp_dir.is_dir():
            continue
        slug = resolver.resolve(sp_dir.name)
        if not slug:
            continue
        mapped += 1
        entry = per_slug[slug]
        entry["species_dirs"].append(sp_dir.name)
        files = {}
        for f in sp_dir.iterdir():
            if not f.is_file():
                continue
            name = f.name
            if name.endswith(".gff3"):
                files.setdefault(name[:-5], {})["gff3"] = name
            elif name.endswith(".gb"):
                files.setdefault(name[:-3], {})["gb"] = name
            elif name.endswith("_genome.fasta"):
                files.setdefault(name[:-13], {})["genome_fasta"] = name
            elif name.endswith("_protein.fasta"):
                files.setdefault(name[:-14], {})["protein_fasta"] = name
            elif name.endswith("_cds.fasta"):
                files.setdefault(name[:-10], {})["cds_fasta"] = name
        for stem, fl in files.items():
            acc = stem
            # Prefer the accession of the record actually stored in the file.
            if fl.get("gb"):
                rec_acc = gb_record_accession(sp_dir / fl["gb"])
                if rec_acc and rec_acc != base_acc(stem):
                    stats["accession_renamed"] += 1
                    acc = rec_acc
            cds = []
            if fl.get("gff3"):
                cds = parse_gff(sp_dir / fl["gff3"])
            cds = attach_cds_sequences(sp_dir, acc, fl, cds, stats)
            kept = []
            for row in cds:
                has_span = bool(row.get("start")) and bool(row.get("end"))
                if (
                    has_span
                    or valid_nt(row.get("nt") or "")
                    or valid_aa(row.get("aa") or "")
                ):
                    kept.append(row)
                else:
                    dropped_cds += 1
            # Safety net: a mature-peptide label on a >1,000 aa row is a
            # parent polyprotein whose GFF product was overwritten.  Rename it
            # and keep the old label in product_note so the published product
            # never looks like a 1,000+ aa capsid protein.
            for row in kept:
                if row.get("feature_type") == "mat_peptide":
                    continue
                if (
                    MATURE_PEPTIDE_RE.search(row.get("product") or "")
                    and len(row.get("aa") or "") > 1000
                ):
                    old = row.get("product")
                    row["product"] = "polyprotein"
                    row["product_note"] = "GFF product was %s" % old
                    stats["cp_label_fallback"] += 1
            acc_entry = {
                "accession": acc,
                "dir": sp_dir.name,
                "files": fl,
                "cds": kept,
            }
            if acc != stem:
                acc_entry["source_stem"] = stem
            entry["accessions"].append(acc_entry)
    log(
        "  genome dirs mapped: %d / %d (empty CDS rows dropped: %d, "
        "accessions renamed to GB record: %d, CP-label fallbacks: %d, "
        "mat_peptides emitted: %d, product relabelled: %d, "
        "segment normalised: %d, length_mismatch rows: %d)"
        % (
            mapped,
            sum(1 for _ in ANN.iterdir()) if ANN.exists() else 0,
            dropped_cds,
            stats["accession_renamed"],
            stats["cp_label_fallback"],
            stats["mat_peptide_rows"],
            stats["product_relabelled"],
            stats["segment_normalized"],
            stats["qc_length_mismatch"],
        )
    )
    for slug, entry in per_slug.items():
        # The same record can be reachable through two files (e.g. a RefSeq
        # file and an archive file naming a linked accession).  Keep one row
        # per accession, preferring the file named after the accession.
        entry["accessions"].sort(
            key=lambda a: (
                base_acc(a["accession"]),
                0
                if base_acc(a.get("source_stem") or a["accession"]) == base_acc(a["accession"])
                else 1,
            )
        )
        seen = {}
        for item in entry["accessions"]:
            key = base_acc(item["accession"])
            if key in seen:
                stats["accession_duplicate"] += 1
                continue
            seen[key] = item
        entry["accessions"] = sorted(seen.values(), key=lambda x: x["accession"])
    if stats["accession_duplicate"]:
        log("  duplicate accession entries dropped: %d" % stats["accession_duplicate"])
    return per_slug



def build_structures(resolver):
    if not STRUCT.exists():
        log("  structures_index.json not present; skipped")
        return {}
    doc = load_json(STRUCT)
    per_slug = defaultdict(lambda: {"proteins": [], "source_names": [], "source": ""})
    for species in doc.get("species") or []:
        name = species.get("name")
        slug = resolver.resolve(name)
        if not slug:
            continue
        entry = per_slug[slug]
        entry["source_names"].append(name)
        if not entry.get("source"):
            entry["source"] = doc.get("source") or ""
        for p in species.get("proteins") or []:
            row = {
                "viewer_species": name,
                "fas": p.get("fas") or "",
                "acc": p.get("acc") or "",
                "product": p.get("product") or "",
                "plddt": p.get("plddt"),
                "host": p.get("host") or "",
                "src": p.get("src") or "",
                "url": p.get("url") or "",
                "fmt": p.get("fmt") or "",
                "plen": p.get("plen"),
                "coverage": p.get("coverage"),
                "full": p.get("full"),
                "n_variants": p.get("n_variants") or 0,
            }
            if p.get("variants"):
                row["variants"] = p["variants"]
            entry["proteins"].append(row)
    for entry in per_slug.values():
        entry["source_names"] = list(dict.fromkeys(entry["source_names"]))
        entry["proteins"].sort(key=lambda x: (x["product"], -(x.get("plddt") or 0)))
    log("  structure species mapped: %d" % len(per_slug))
    return per_slug


def parse_year(row):
    for key in ("Collection_Date", "Release_Date"):
        v = (row.get(key) or "").strip()
        m = re.search(r"(18|19|20)\d{2}", v)
        if m:
            return int(m.group(0))
    return None


def parse_country(row):
    v = (row.get("Geo_Location") or "").strip()
    if not v:
        v = (row.get("USA") or "").strip()
    if not v:
        return ""
    return re.split(r"[:;]", v)[0].strip()


def load_refseq():
    """Load the 8,787-record reference FASTA (40 MB) into memory."""
    if not REF_FASTA.exists():
        log("  Plant_Virus_Ref.fasta not present; reference sequences skipped")
        return {}
    out = {}
    header = None
    chunks = []
    with open(REF_FASTA, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith(">"):
                if header:
                    acc = header.split()[0]
                    out[acc] = "".join(chunks)
                    out[acc.split(".")[0]] = out[acc]
                header = line[1:].strip()
                chunks = []
            elif header:
                chunks.append(line.strip())
    if header:
        acc = header.split()[0]
        out[acc] = "".join(chunks)
        out[acc.split(".")[0]] = out[acc]
    log("  reference FASTA records: %d" % (len(out) // 2))
    return out


def build_sequences(resolver, refseq=None):
    if not FULL_TSV.exists():
        log("  Full.Info.tsv not present; skipped")
        return {}
    per_slug = defaultdict(list)
    total = matched = 0
    with open(FULL_TSV, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            total += 1
            slug = resolver.resolve(row.get("Species_ICTV")) or resolver.resolve(row.get("Species_NCBI"))
            if not slug:
                continue
            matched += 1
            try:
                length = int(row.get("Length") or 0)
            except ValueError:
                length = 0
            acc = row.get("Accession") or ""
            base = acc.split(".")[0]
            per_slug[slug].append({
                "accession": acc,
                "length": length,
                "segment": row.get("Segment_std") or row.get("Segment") or "",
                "completeness": row.get("Nuc_Completeness") or "",
                "category": row.get("Category") or "",
                "molecule": row.get("Molecule_Type2") or row.get("Molecule_type") or "",
                "topology": row.get("Topology") or "",
                "host": row.get("Host") or "",
                "country": parse_country(row),
                "year": parse_year(row),
                "title": (row.get("GenBank_Title") or "")[:400],
                "status": row.get("NCBI_Status") or "",
                "geo": (row.get("Geo_Location") or "")[:200],
                "species_ictv": row.get("Species_ICTV") or "",
                "species_ncbi": row.get("Species_NCBI") or "",
                "reference_sequence": bool(refseq and (acc in refseq or base in refseq)),
            })
    log("  Full.Info rows: %d, mapped: %d, viruses: %d" % (total, matched, len(per_slug)))
    return per_slug


# ── reference species gate ─────────────────────────────────────────────────
# GenBank's "species" label for a record is often the entity name plus a
# strain/isolate/geography decoration ("Tomato yellow leaf curl virus-Israel
# [Japan:Miyazaki]").  The old base_norm() gate required whitespace before the
# hyphen and therefore flagged 1,493 valid reference rows.  The gate below
# compares loosely normalised names and only accepts a suffix that is a known
# strain descriptor (or a region token already present in aliases).  Words
# inside the name (TYLCV *Oman* virus, TYLCV *Seychelles* virus) stay part of
# the name and are treated as a different species.
STRAIN_SUFFIXES = frozenset(
    {"israel", "mild", "iran", "il", "isolate", "strain", "variant"}
)


def loose_norm(s):
    if s is None:
        return ""
    t = unicodedata.normalize("NFKC", str(s)).casefold()
    t = t.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    for _ in range(2):
        t = re.sub(r"\s*\[[^\]]*\]\s*$", " ", t)
        t = re.sub(r"\s*\([^)]*\)\s*$", " ", t)
    t = re.sub(r"[-_/]+", " ", t)
    t = re.sub(r"[^\w\s]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _inserted_tokens(core, alias):
    """Tokens added to ``core`` to obtain ``alias`` (None if not a superset).

    Used to recognise species-level aliases such as "tomato yellow leaf curl
    *oman* virus", which must not be accepted as a strain of TYLCV.
    """
    a = core.split()
    b = alias.split()
    if not a or not b:
        return None
    if len(b) < len(a):
        return None
    extra = []
    j = 0
    for tok in b:
        if j < len(a) and tok == a[j]:
            j += 1
        else:
            extra.append(tok)
    return extra if j == len(a) else None


def build_alias_sets():
    """Per-slug accepted names: display/ICTV + non-conflicting aliases."""
    entities = load_json(INDEX)["entities"]
    alias_doc = (load_json(ALIASES).get("aliases") or {}) if ALIASES.exists() else {}
    names = defaultdict(set)
    display = {}
    ictv = {}
    for ent in entities:
        slug = ent["s"]
        display[slug] = ent.get("n") or ent.get("i") or ""
        ictv[slug] = ent.get("i") or ""
        for key in (ent.get("n"), ent.get("i")):
            if key:
                names[slug].add(loose_norm(key))
    aliases_by_slug = defaultdict(list)
    for alias, slug in alias_doc.items():
        aliases_by_slug[slug].append(alias)
    dropped = 0
    region_tokens = set()
    for slug, aliases in aliases_by_slug.items():
        core = set(names.get(slug) or ())
        for alias in aliases:
            ln = loose_norm(alias)
            if not ln:
                continue
            suffix_token = ""
            for c in core:
                if ln.startswith(c + " "):
                    rest = ln[len(c) + 1:].split()
                    if len(rest) == 1:
                        suffix_token = rest[0]
                    break
            if suffix_token:
                # "entity + region" alias: a strain synonym, and it teaches the
                # gate that this token is a region rather than a species word.
                names[slug].add(ln)
                if suffix_token not in STRAIN_SUFFIXES:
                    region_tokens.add(suffix_token)
                continue
            conflict = False
            for c in core:
                extra = _inserted_tokens(c, ln)
                if extra and any(tok not in STRAIN_SUFFIXES for tok in extra):
                    conflict = True
                    break
            if conflict:
                dropped += 1
                continue
            names[slug].add(ln)
    return names, display, ictv, frozenset(region_tokens), dropped


def species_matches_entity(species_ncbi, names, display_name, ictv_name, region_tokens=frozenset()):
    """True when an NCBI species label belongs to this entity.

    Accepts (a) an exact display/ICTV/alias name, or (b) the entity name plus
    a whitelisted strain descriptor / known region token.
    """
    s = loose_norm(species_ncbi)
    if not s:
        return True
    if s in names:
        return True
    for target in (display_name, ictv_name):
        core = loose_norm(target)
        if not core or not s.startswith(core + " "):
            continue
        rest = s[len(core) + 1:].split()
        if not rest:
            continue
        if len(rest) == 1 and (rest[0] in STRAIN_SUFFIXES or rest[0] in region_tokens):
            return True
        if rest[0] in ("isolate", "strain", "variant"):
            return True
        if all(tok in STRAIN_SUFFIXES or tok.isdigit() for tok in rest):
            return True
    return False


def trends_for(rows):
    years = Counter(r["year"] for r in rows if r.get("year"))
    countries = Counter(r["country"] for r in rows if r.get("country"))
    hosts = Counter(r["host"] for r in rows if r.get("host"))
    segments = Counter(r["segment"] for r in rows if r.get("segment"))
    completeness = Counter(r["completeness"] for r in rows if r.get("completeness"))
    return {
        "years": sorted([[k, v] for k, v in years.items()]),
        "countries": countries.most_common(),
        "hosts": hosts.most_common(),
        "segments": segments.most_common(50),
        "completeness": completeness.most_common(20),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--only", default="", help="comma-separated slug/name/ICTV subset")
    ap.add_argument("--no-genome", action="store_true")
    ap.add_argument("--no-sequences", action="store_true")
    ap.add_argument("--no-structures", action="store_true")
    ap.add_argument("--no-refseq", action="store_true", help="do not attach full reference sequences")
    args = ap.parse_args(argv)

    resolver = Resolver()
    log("entities: %d" % len(resolver.by_slug))
    only = [x.strip() for x in args.only.split(",") if x.strip()]
    only_slugs = None
    if only:
        only_slugs = set()
        for w in only:
            s = resolver.resolve_query(w)
            if s:
                only_slugs.add(s)
            else:
                log("  ! no entity: %s" % w)
        log("only: %d slugs" % len(only_slugs))

    t0 = time.time()
    log("genome annotations …")
    genomes = {} if args.no_genome else build_genome(resolver)
    log("structures …")
    structures = {} if args.no_structures else build_structures(resolver)
    log("sequences …")
    refseq = {} if (args.no_sequences or args.no_refseq) else load_refseq()
    sequences = {} if args.no_sequences else build_sequences(resolver, refseq)

    # Build per-virus reference-sequence arrays once; the metadata rows stay lean.
    names_by_slug, display_by_slug, ictv_by_slug, region_tokens, alias_dropped = build_alias_sets()
    log(
        "  species gate: %d species-level aliases ignored, %d region suffix tokens"
        % (alias_dropped, len(region_tokens))
    )
    refs_by_slug = {}
    ref_mismatch = 0
    for slug, rows in sequences.items():
        display_name = display_by_slug.get(slug) or (resolver.by_slug.get(slug) or {}).get("n") or ""
        ictv_name = ictv_by_slug.get(slug) or (resolver.by_slug.get(slug) or {}).get("i") or ""
        names = names_by_slug.get(slug) or frozenset()
        refs = []
        for r in rows:
            if not r.get("reference_sequence"):
                continue
            acc = r.get("accession") or ""
            seq = refseq.get(acc) or refseq.get(acc.split(".")[0]) or ""
            if not seq:
                continue
            mismatch = bool(r.get("species_ncbi")) and not species_matches_entity(
                r.get("species_ncbi"), names, display_name, ictv_name, region_tokens
            )
            if mismatch:
                ref_mismatch += 1
            refs.append({
                "accession": acc,
                "length": r.get("length") or len(seq),
                "segment": r.get("segment") or "",
                "title": r.get("title") or "",
                "status": r.get("status") or "",
                "species_ncbi": r.get("species_ncbi") or "",
                "species_ictv": r.get("species_ictv") or "",
                "species_mismatch": mismatch,
                "sequence": seq,
            })
        if refs:
            refs_by_slug[slug] = refs

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    seq_written = 0
    for slug, ent in resolver.by_slug.items():
        if only_slugs is not None and slug not in only_slugs:
            continue
        gen = genomes.get(slug) or {}
        st = structures.get(slug) or {}
        seqs = sequences.get(slug) or []
        acc_len = {}
        for r in seqs:
            if r.get("accession") and r.get("length"):
                acc_len[r["accession"].split(".")[0]] = r["length"]
        for acc in gen.get("accessions") or []:
            key = (acc.get("accession") or "").split(".")[0]
            if not acc.get("length"):
                acc["length"] = acc_len.get(key) or (max([c.get("end") or 0 for c in acc.get("cds") or []] + [0]))
        accs = gen.get("accessions") or []
        if accs:
            gen["length"] = max([a.get("length") or 0 for a in accs] + [0])
        if not gen and not st and not seqs:
            continue
        # Keep only protein models that can be tied to a REFERENCE-sequence CDS.
        # The viewer (structures_best.json) is the same index used for links.
        ref_keys = set(refseq)
        ref_protein_ids = set()
        all_protein_ids = set()
        def _pid(x):
            return (x or "").split(".")[0].strip()
        for acc in gen.get("accessions") or []:
            accn = acc.get("accession") or ""
            is_ref = accn.split(".")[0] in ref_keys or accn.startswith("NC_")
            for c in acc.get("cds") or []:
                pid = _pid(c.get("protein_id"))
                if not pid:
                    continue
                all_protein_ids.add(pid)
                if is_ref:
                    ref_protein_ids.add(pid)
        ref_structs = []
        for pr in st.get("proteins") or []:
            ids = {_pid(pr.get("acc"))}
            for v in pr.get("variants") or []:
                ids.add(_pid(v.get("acc")))
            if ids & ref_protein_ids:
                ref_structs.append(pr)
        # de-duplicate by protein accession / fas
        seen_struct = set()
        deduped = []
        for pr in ref_structs:
            key = (pr.get("acc") or pr.get("fas") or "")
            key = key.split(".")[0]
            if key and key in seen_struct:
                continue
            seen_struct.add(key)
            deduped.append(pr)
        ref_structs = deduped
        struct_total = len(st.get("proteins") or [])
        genome_doc = {
            "schema": "pvdb-virus-genome/1",
            "slug": slug,
            "name": ent.get("n") or "",
            "ictv": ent.get("i") or "",
            "species_dirs": gen.get("species_dirs") or [],
            "accessions": gen.get("accessions") or [],
            "structures": ref_structs,
            "structure_species": list(dict.fromkeys([p.get("viewer_species") for p in ref_structs if p.get("viewer_species")])),
            "structure_source": st.get("source") or "RVPSD structures_best",
            "structure_total": struct_total,
            "structure_other_strains": max(0, struct_total - len(ref_structs)),
            "structure_ref_protein_ids": sorted(ref_protein_ids)[:200],
            "structure_note": ("" if ref_structs else (
                "No reference-sequence protein structure in the current best-model index"
                + (" (%d models exist for other strains/segments)" % struct_total if struct_total else "")
            )),
        }
        with open(out / (slug + ".genome.json"), "w", encoding="utf-8") as fh:
            json.dump(genome_doc, fh, ensure_ascii=False, separators=(",", ":"))
        written += 1
        if seqs:
            seq_doc = {
                "schema": "pvdb-virus-sequences/1",
                "slug": slug,
                "name": ent.get("n") or "",
                "ictv": ent.get("i") or "",
                "total": len(seqs),
                "trends": trends_for(seqs),
                "references": refs_by_slug.get(slug) or [],
                "rows": seqs,
            }
            with open(out / (slug + ".sequences.json"), "w", encoding="utf-8") as fh:
                json.dump(seq_doc, fh, ensure_ascii=False, separators=(",", ":"))
            seq_written += 1
    qc_rows = 0
    mat_rows = 0
    for gen in genomes.values():
        for acc in gen.get("accessions") or []:
            for row in acc.get("cds") or []:
                if row.get("sequence_qc"):
                    qc_rows += 1
                if row.get("feature_type") == "mat_peptide":
                    mat_rows += 1
    meta = {
        "schema": "pvdb-virus-omics/1",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "entities": len(resolver.by_slug),
        "genome_bundles": written,
        "sequence_bundles": seq_written,
        "mapped_genomes": len(genomes),
        "mapped_structures": len(structures),
        "mapped_sequences": len(sequences),
        "reference_sequences": sum(len(v) for v in refs_by_slug.values()),
        "reference_bundles": len(refs_by_slug),
        "reference_species_mismatch": ref_mismatch,
        "reference_species_alias_conflicts_ignored": alias_dropped,
        "reference_region_suffix_tokens": len(region_tokens),
        "cds_rows_flagged_sequence_qc": qc_rows,
        "mat_peptide_rows": mat_rows,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    with open(out / "meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    log("done %s" % json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
