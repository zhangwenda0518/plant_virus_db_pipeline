# -*- coding: utf-8 -*-
"""Add `evidence_status` + `source_batch` to the live table and backfill them.

The supplement batch (696 rows merged 2026-10-26) was independently re-checked in
`audit_published.json`, but its verdict lived in a sidecar file: the published table
itself could not say which rows were re-read in full text, which were only checked
against an abstract, and which the audit could not re-check at all. Anyone querying the
live table saw 2,071 equally authoritative rows.

This script writes that verdict INTO the table:

  evidence_status = verified_fulltext | verified_abstract | weak
                    | legacy_unverified  | database_only
  source_batch    = baseline_20260707 | supplement_20261026 | coverage_facts_20261025

  * legacy_unverified -- the 1,375 baseline rows. They were never part of this audit and
    must not be presented as if they were.
  * verified_fulltext -- a source card with a PMCID: the audit re-read the paper and found
    the evidence sentence naming both virus and vector (504 rows).
  * verified_abstract -- no PMCID; title+abstract only (76 rows).
  * weak              -- the audit could not re-check the row (no PMCID / full text
    unavailable / no vector-bearing sentence), reported separately, never counted as a
    failure (116 rows).
  * database_only     -- landed by `apply_facts.py` from a curated database (EPPO / WUR),
    not from a sentence audit.

`source_batch` is also what makes `audit_published.py` position-free: it replaces the
hardcoded `n_old=1375` slice, so inserting or deleting a row elsewhere cannot change
which rows the audit covers.

Rows that already carry both columns (e.g. the coverage-facts rows) are left untouched,
so the script is safe to re-run.

Usage:  python backfill_evidence_status.py [--apply]
        (default is a dry run: it prints every number and writes nothing)
"""
import collections
import csv
import io
import json
import os
import sys

import supplement_index as S


def main(apply=False):
    lh, live = S.read_table(S.LIVE)
    bh, bak = S.read_table(S.BAK)
    sh, supp = S.read_table(S.SUPP)

    cols = S.orig_cols(lh)
    if cols != S.ORIG_COLS:
        sys.exit("unexpected live header (identity columns changed):\n  %s" % cols)
    if S.orig_cols(sh) != cols:
        sys.exit("supplement_rows.tsv no longer matches the live identity columns")
    if S.orig_cols(bh) != cols:
        sys.exit("backup no longer matches the live identity columns")

    live_h = S.hash_multiset(live, cols)
    bak_h = S.hash_multiset(bak, cols)
    supp_h = S.hash_multiset(supp, cols)
    # Only rows that could BE supplement rows take part in the set-diff: once another
    # batch (the coverage facts, source_batch = coverage_facts_20261025) has landed, the
    # raw live-minus-backup difference legitimately exceeds the supplement set.
    cand = [r for r in live
            if (r.get("source_batch") or "").strip() in ("", S.SUPPLEMENT_BATCH)]
    diff = S.hash_multiset(cand, cols) - bak_h
    print("live rows %d / backup rows %d / supplement_rows.tsv rows %d"
          % (len(live), len(bak), len(supp)))
    print("set-diff(live - backup) %d  vs  supplement_rows.tsv %d  ->  %s"
          % (sum(diff.values()), sum(supp_h.values()),
             "identical" if diff == supp_h else "DIFFERENT"))
    if diff != supp_h:
        sys.exit("refusing to tag rows: the supplement set is no longer well defined")

    audit = json.load(io.open(S.AUDIT, encoding="utf-8"))
    weak = collections.Counter(((a[0] or "").lower(), (a[1] or "").lower())
                               for a in audit.get("weak") or [])
    print("audit_published.json: checked=%s fulltext=%s abstract=%s weak=%d"
          % (audit.get("checked"), audit.get("verified_fulltext"),
             audit.get("verified_abstract"), sum(weak.values())))

    cards_idx, cards_by_doi = S.load_cards()
    print("card index: %d (species,doi) keys / %d dois"
          % (len(cards_idx), len(cards_by_doi)))

    # ── classify every live row ────────────────────────────────────────────────
    remaining_supp = collections.Counter(supp_h)
    remaining_bak = collections.Counter(bak_h)
    manifest = []
    counts = collections.Counter()
    untagged = 0
    known = 0

    for r in live:
        h = S.row_hash(r, cols)
        status = (r.get("evidence_status") or "").strip()
        batch = (r.get("source_batch") or "").strip()
        if status and batch:            # already tagged (e.g. a facts row): keep
            counts[status] += 1
            known += 1
            r["evidence_status"], r["source_batch"] = status, batch
            if batch == S.SUPPLEMENT_BATCH:   # keep the manifest complete on a re-run
                remaining_supp[h] -= 1
                manifest.append({
                    "row_hash": h,
                    "Virus Name": r.get("Virus Name", ""),
                    "Vector": r.get("Vector", ""),
                    "Virus Host": r.get("Virus Host", ""),
                    "DOI for Validation Virus-Insect Relationships":
                        r.get("DOI for Validation Virus-Insect Relationships", ""),
                    "evidence_status": status,
                    "source_batch": batch,
                })
            continue
        if remaining_supp.get(h, 0) > 0:            # a supplement row
            remaining_supp[h] -= 1
            doi = (r.get("DOI for Validation Virus-Insect Relationships") or "").strip()
            vk = ((r.get("Virus Name") or "").strip().lower(), doi.lower())
            if weak.get(vk, 0) > 0:
                weak[vk] -= 1
                status = S.STATUS_WEAK
            else:
                cands = S.find_cards((r.get("Virus Name") or "").strip(), doi,
                                     cards_idx, cards_by_doi)
                if not cands:
                    sys.exit("no source card for supplement row %r / %r -- the audit "
                             "counts would not add up; stopping" % (r.get("Virus Name"), doi))
                status = S.status_for_row(r, cands)
            batch = S.SUPPLEMENT_BATCH
            manifest.append({
                "row_hash": h,
                "Virus Name": r.get("Virus Name", ""),
                "Vector": r.get("Vector", ""),
                "Virus Host": r.get("Virus Host", ""),
                "DOI for Validation Virus-Insect Relationships":
                    r.get("DOI for Validation Virus-Insect Relationships", ""),
                "evidence_status": status,
                "source_batch": batch,
            })
        elif remaining_bak.get(h, 0) > 0:           # a baseline row
            remaining_bak[h] -= 1
            status, batch = S.STATUS_LEGACY, S.BASELINE_BATCH
        else:
            untagged += 1
            status, batch = status or "", batch or ""
        r["evidence_status"], r["source_batch"] = status, batch
        counts[status or "(untagged)"] += 1

    # ── the audit's own totals must be reproduced exactly ──────────────────────
    print("\nbackfilled evidence_status:")
    for k, v in sorted(counts.items()):
        print("  %-20s %d" % (k, v))
    expect = {
        S.STATUS_FULLTEXT: audit.get("verified_fulltext"),
        S.STATUS_ABSTRACT: audit.get("verified_abstract"),
        S.STATUS_WEAK: len(audit.get("weak") or []),
    }
    ok = True
    for k, want in expect.items():
        got = counts.get(k, 0)
        flag = "OK " if got == want else "!! "
        ok = ok and got == want
        print("  %s %-18s backfilled %d / audit %s" % (flag, k, got, want))
    if not ok:
        sys.exit("backfilled statuses do not reproduce audit_published.json -- not writing")
    if untagged:
        print("  !! %d rows are neither baseline nor supplement nor pre-tagged" % untagged)

    print("\ncolumns: %d -> %d (%s)" % (len(cols), len(cols) + len(S.BOOKKEEPING),
                                        ", ".join(S.BOOKKEEPING)))
    print("manifest rows %d" % len(manifest))
    if not apply:
        print("\n[dry run] nothing written. re-run with --apply")
        return 0

    # ── write: live table, supplement_rows.tsv (same header), manifest ─────────
    header = cols + S.BOOKKEEPING
    with io.open(S.LIVE, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=header, delimiter="\t",
                            extrasaction="ignore", lineterminator="\n")
        wr.writeheader()
        wr.writerows(live)
    print("wrote %s (%d rows, %d cols)" % (os.path.basename(S.LIVE), len(live), len(header)))

    by_hash = {}
    for r in live:
        by_hash.setdefault(S.row_hash(r, cols), r)
    missing = 0
    for r in supp:
        src = by_hash.get(S.row_hash(r, cols))
        if src is None:
            missing += 1
            r["evidence_status"], r["source_batch"] = "", ""
        else:
            r["evidence_status"] = src["evidence_status"]
            r["source_batch"] = src["source_batch"]
    with io.open(S.SUPP, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=header, delimiter="\t",
                            extrasaction="ignore", lineterminator="\n")
        wr.writeheader()
        wr.writerows(supp)
    print("wrote %s (%d rows, %d cols, %d rows had no live counterpart)"
          % (os.path.basename(S.SUPP), len(supp), len(header), missing))

    with io.open(S.MANIFEST, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(manifest[0].keys()), delimiter="\t",
                            lineterminator="\n")
        wr.writeheader()
        wr.writerows(manifest)
    print("wrote %s (%d rows)" % (os.path.basename(S.MANIFEST), len(manifest)))
    return 0


if __name__ == "__main__":
    sys.exit(main(apply="--apply" in sys.argv))
