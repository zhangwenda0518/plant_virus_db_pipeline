# -*- coding: utf-8 -*-
"""Shared, position-free identification of the supplement rows.

Why this module exists
----------------------
`audit_published.py` used to pick the supplement rows with a slice:

    n_old = <rows in virus_vector_host.tsv.bak_before_supplement>   # 1375, hardcoded
    added = rows[n_old:]

Any later edit that is not an append -- a row deleted by a QC sweep, a row inserted by
another batch, a re-sorted table -- silently moves that boundary, which is how the same
"696 supplement rows" were reported as 683 / 704 / 696 / 712 at different times. The
number was stable only as long as nobody touched the file.

The supplement set is therefore defined by CONTENT, never by position, with three
independent definitions that must agree:

  1. manifest   -- `supplement_manifest.tsv` (written once by backfill_evidence_status.py)
                   holds the sha1 of each supplement row's original 15 columns, in
                   live-table order.
  2. marker     -- every supplement row carries source_batch == SUPPLEMENT_BATCH in the
                   live table, so a row keeps its identity even if its content is edited.
  3. set diff   -- multiset(live) - multiset(bak_before_supplement); the original, slow
                   definition, kept as a cross-check.

Callers print all three counts. A disagreement is reported loudly instead of quietly
auditing a different set of rows.
"""
import collections
import csv
import hashlib
import io
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(os.path.dirname(HERE), "virus_vector_host.tsv")
BAK = LIVE + ".bak_before_supplement"
SUPP = os.path.join(HERE, "supplement_rows.tsv")
MANIFEST = os.path.join(HERE, "supplement_manifest.tsv")
AUDIT = os.path.join(HERE, "audit_published.json")

# the 15 columns the supplement was merged under; the two bookkeeping columns added by
# the 2026-10-27 fix are deliberately outside the row identity (they are metadata about
# the row, not part of what the row claims).
ORIG_COLS = [
    "Virus Family", "Virus Genus", "Virus Name", "Virus TaxID",
    "Vector Order", "Vector Family", "Vector Genus", "Vector", "Vector TaxID",
    "Virus Host", "Host TaxID",
    "DOI for Validation Virus-Insect Relationships",
    "Virus Transmission Mode",
    "DOI for Validation Virus Transmission Mode",
    "Lineage",
]
BOOKKEEPING = ["evidence_status", "source_batch"]

SUPPLEMENT_BATCH = "supplement_20261026"
BASELINE_BATCH = "baseline_20260707"
FACTS_BATCH = "coverage_facts_20261025"

STATUS_FULLTEXT = "verified_fulltext"
STATUS_ABSTRACT = "verified_abstract"
STATUS_WEAK = "weak"
STATUS_LEGACY = "legacy_unverified"
STATUS_DB_ONLY = "database_only"


def read_table(path):
    """(fieldnames, rows). utf-8-sig so a BOM cannot hide inside the first column name."""
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        return list(rd.fieldnames or []), list(rd)


def orig_cols(header):
    """The 15 identity columns of this table, dropping any bookkeeping columns."""
    return [c for c in header if c not in BOOKKEEPING]


def row_hash(row, cols):
    """sha1 over the identity columns -- same row content, same hash, wherever it sits."""
    blob = "\t".join((row.get(c) or "") for c in cols)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def hash_multiset(rows, cols):
    return collections.Counter(row_hash(r, cols) for r in rows)


def load_manifest():
    """[(hash, virus, vector, host, doi, status)] in live-table order."""
    if not os.path.exists(MANIFEST):
        return []
    _h, rows = read_table(MANIFEST)
    return rows


def manifest_hashes():
    return collections.Counter(r["row_hash"] for r in load_manifest())


def select_supplement(rows, header, bak_rows, verbose=True):
    """Return (selected_rows, info).

    selected_rows keeps live-table order. `info` carries every count a caller needs to
    prove which definition it used:

      by_marker / by_manifest / by_diff   -- size of each definition
      selected                            -- rows returned (marker OR manifest, live order)
      disagree                            -- list of human-readable disagreements
    """
    cols = orig_cols(header)
    # The content set-diff may only consider rows that could BE supplement rows: a row
    # carrying another batch marker (e.g. the coverage-facts rows, source_batch =
    # coverage_facts_20261025) is by definition not one, and counting it here would make
    # every later batch look like a disagreement.
    candidates = [r for r in rows
                  if (r.get("source_batch") or "").strip() in ("", SUPPLEMENT_BATCH)]
    live_h = hash_multiset(candidates, cols)
    bak_h = hash_multiset(bak_rows, cols)
    diff = live_h - bak_h
    manifest = manifest_hashes()

    sel, by_marker, by_manifest = [], 0, 0
    seen_manifest = collections.Counter()
    for r in rows:
        marker = (r.get("source_batch") or "").strip()
        h = row_hash(r, cols)
        hit_marker = marker == SUPPLEMENT_BATCH
        # a manifest hash may legitimately cover several identical rows: consume it
        hit_manifest = seen_manifest[h] < manifest.get(h, 0)
        if hit_marker:
            by_marker += 1
        if hit_manifest:
            by_manifest += 1
            seen_manifest[h] += 1
        if hit_marker or hit_manifest:
            sel.append(r)

    disagree = []
    if sum(diff.values()) != sum(manifest.values()):
        disagree.append("set-diff %d rows vs manifest %d rows"
                        % (sum(diff.values()), sum(manifest.values())))
    if by_marker and sum(diff.values()) != by_marker:
        disagree.append("set-diff %d rows vs marker %d rows" % (sum(diff.values()), by_marker))
    if not manifest and not by_marker:
        disagree.append("no manifest and no source_batch marker: falling back to set-diff")

    info = {
        "cols": cols,
        "live_rows": len(rows),
        "bak_rows": len(bak_rows),
        "by_marker": by_marker,
        "by_manifest": by_manifest,
        "by_diff": sum(diff.values()),
        "selected": len(sel),
        "manifest_entries": sum(manifest.values()),
        "disagree": disagree,
    }
    if verbose:
        print("supplement selection: live %d / bak %d | marker %d | manifest %d | "
              "set-diff %d => selected %d"
              % (len(rows), len(bak_rows), by_marker, sum(manifest.values()),
                 sum(diff.values()), len(sel)))
        for d in disagree:
            print("  !! %s" % d)
    if not sel:
        # last-resort fallback for an old table with neither marker nor manifest
        for r in rows:
            if diff.get(row_hash(r, cols), 0) > 0:
                diff[row_hash(r, cols)] -= 1
                sel.append(r)
        if verbose and sel:
            print("  -> fallback selected %d rows by content set-diff" % len(sel))
    return sel, info


def load_cards():
    """(species, doi) -> cards, and doi -> cards. Same index audit_published.py built."""
    import glob
    idx, by_doi = {}, {}
    for p in (glob.glob(os.path.join(HERE, "cards", "cards_*.jsonl")) +
              glob.glob(os.path.join(HERE, "hold_round1", "*.jsonl"))):
        for line in io.open(p, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except ValueError:
                continue
            doi = (c.get("doi") or "").strip().lower()
            if not doi:
                continue
            idx.setdefault((c.get("species", "").lower(), doi), []).append(c)
            by_doi.setdefault(doi, []).append(c)
    return idx, by_doi


def find_cards(virus, doi, idx, by_doi):
    """The cards that can evidence this row -- identical to audit_published.py's lookup,
    including the isolate-tag fallback ("Okra enation leaf curl virus [India:...]")."""
    doi_l = (doi or "").strip().lower()
    cands = idx.get(((virus or "").lower(), doi_l), [])
    if cands:
        return cands
    base = re.sub(r"\s*\[[^\]]*\]\s*", "", virus or "").strip().lower()
    if base and base != (virus or "").lower():
        cands = idx.get((base, doi_l), [])
        if cands:
            return cands
        cands = [c for c in by_doi.get(doi_l, [])
                 if base in [n.lower() for n in (c.get("names") or [])]
                 or base == (c.get("species") or "").lower()]
        if cands:
            return cands
    return [c for c in by_doi.get(doi_l, [])
            if (virus or "").lower() in [n.lower() for n in (c.get("names") or [])]
            or (virus or "").lower() == (c.get("species") or "").lower()]


def status_for_row(row, cards):
    """verified_fulltext when a source card has a PMCID (the audit could re-read the
    paper), verified_abstract when it could only see title+abstract. 'weak' rows are
    decided by the audit result itself, not here."""
    if any((c.get("pmcid") or "").strip() for c in cards):
        return STATUS_FULLTEXT
    return STATUS_ABSTRACT
