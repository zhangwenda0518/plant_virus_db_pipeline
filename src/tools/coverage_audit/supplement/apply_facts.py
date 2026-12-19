# -*- coding: utf-8 -*-
"""Land the reconciled coverage facts as rows of the live virus-vector-host table.

`facts_reconciled.tsv` (src/tools/coverage_audit/out/deepseek/) holds 30 curated facts: 20 for
the `vector` dimension and 10 for `detection`. They were reconciled against the project
library but never landed, so nothing downstream could see them. This applier lands the
vector facts and leaves a footprint for everything it did not land.

Decisions that belong to the data, not to this script, live in `facts_review.tsv`:

  * accept -- the fact is honest after name resolution; it is appended.
  * skip   -- with the reason: a duplicate of an existing relation, a NEGATION
              ("TASVd is not transmitted by ..."), or out of scope (Zika virus x Aedes:
              a vertebrate virus on a non-plant vector). A negation is not a vector
              relation and must never be stored as one.

Appended rows are marked `source_batch = coverage_facts_20261025` and
`evidence_status = database_only`, because they come from a curated database (EPPO /
WUR), not from a sentence audit. Their qualifier ("Potential vector" / "Known vector")
and their source URL stay in `out/facts_applied.tsv`, which is the only honest place for
them: the live table has no free-text column, and putting an EPPO URL into the DOI column
would make the next `doi_check` delete the row.

Duplicate rule: (Virus Name, Vector, DOI). These facts carry no DOI, so the key degrades
to (Virus Name, Vector, Virus Transmission Mode) -- otherwise fact 4 (PYV transmitted
semi-persistently by M. persicae) would be discarded as a duplicate of fact 2 (same pair,
"potential vector", no mode), losing the stronger claim.

Usage:  python apply_facts.py [--apply] [--no-taxonomy]
        (default is a dry run: it prints the plan and writes only the footprints)
"""
import csv
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
FACTS = os.path.join(ROOT, "src/tools/coverage_audit", "out", "deepseek", "facts_reconciled.tsv")
REVIEW = os.path.join(HERE, "facts_review.tsv")
LIVE = os.path.join(ROOT, "src/tools/plant_insect", "virus_vector_host.tsv")
OUTDIR = os.path.join(ROOT, "src/tools/coverage_audit", "out")
SUPP_DIR = os.path.join(ROOT, "src/tools/plant_insect", "supplement")

DOI_COL = "DOI for Validation Virus-Insect Relationships"
TDOI_COL = "DOI for Validation Virus Transmission Mode"
MODE_COL = "Virus Transmission Mode"
BATCH = "coverage_facts_20261025"


def read_tsv(path):
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        return list(rd.fieldnames or []), list(rd)


def write_tsv(path, cols, rows):
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, delimiter="\t",
                            extrasaction="ignore", lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)


def load_taxonomies(names):
    """name -> {taxid, family, genus, order, lineage} from NCBI taxonomy (cached).

    The live table's Lineage column is exactly the NCBI lineage minus the "Viruses" root,
    semicolon-joined (verified against an existing row: taxid 10986, Rice gall dwarf
    virus). Only an exact scientific-name match is accepted; an ambiguous or differently
    spelled hit is left blank rather than guessed.
    """
    sys.path.insert(0, SUPP_DIR)
    import vipmine as vm

    out = {}
    for name in names:
        info = {}
        for tid in (vm.tax_search(name) or []):
            t = vm.tax_get(tid) or {}
            if (t.get("name") or "").strip().lower() != name.strip().lower():
                continue
            ranks = t.get("ranks") or {}
            ll = t.get("lineage_list") or []
            info = {
                "taxid": (t.get("taxid") or "").strip(),
                "family": (t.get("family") or ranks.get("family") or "").strip(),
                "genus": (t.get("genus") or ranks.get("genus") or "").strip(),
                "order": (t.get("order") or ranks.get("order") or "").strip(),
                "lineage": "; ".join(ll[1:]) if len(ll) > 1 else "",
            }
            break
        out[name] = info
    return out


def duplicate_of(virus, vector, doi, mode, rows):
    """First row that already states this relation, or None."""
    for r in rows:
        if (r.get("Virus Name") or "").strip() != virus:
            continue
        if (r.get("Vector") or "").strip().lower() != vector.lower():
            continue
        rdoi = (r.get(DOI_COL) or "").strip()
        rmode = (r.get(MODE_COL) or "").strip()
        if doi and rdoi and doi == rdoi:
            return r
        if rmode == (mode or ""):
            return r
    return None


def main(apply=False, taxonomy=True):
    lh, live = read_tsv(LIVE)
    facts_cols, facts = read_tsv(FACTS)
    _rh, review = read_tsv(REVIEW)
    review = {int(r["src_row"]): r for r in review}
    for col in ("Virus Name", "Vector", MODE_COL, DOI_COL, TDOI_COL, "Virus TaxID",
                "Vector TaxID", "Virus Family", "Virus Genus", "Lineage", "Vector Order",
                "Vector Family", "Vector Genus", "Virus Host", "Host TaxID",
                "evidence_status", "source_batch"):
        if col not in lh:
            sys.exit("live table has no %r column -- run backfill_evidence_status.py first"
                     % col)

    n_before = len(live)
    n_v_before = len({r["Virus Name"] for r in live})
    n_vec_before = len({r["Vector"] for r in live})

    accepted, excluded = [], []
    for i, f in enumerate(facts, 1):
        if (f.get("dimension") or "").strip() != "vector":
            continue
        row_identity = {
            "src_row": i,
            "species": f.get("species", ""),
            "species_stated": f.get("species_stated", ""),
            "vector_taxon": f.get("vector_taxon", ""),
        }
        if (f.get("recon_status") or "").strip() != "new":
            excluded.append(dict(row_identity, reason="recon_status=%s (the reconciler "
                                 "already found this relation in the library)"
                                 % (f.get("recon_status") or "")))
            continue
        plan = review.get(i)
        if plan is None:
            sys.exit("facts row %d has no line in facts_review.tsv -- refusing to guess" % i)
        if plan["action"].strip().lower() != "accept":
            excluded.append(dict(row_identity, reason=plan["reason"].strip()))
            continue
        accepted.append((i, f, plan))

    print("facts_reconciled.tsv: %d rows | vector: accepted %d / excluded %d"
          % (len(facts), len(accepted), len(excluded)))

    names = sorted({p["virus_name"].strip() for _i, _f, p in accepted} |
                   {p["vector"].strip() for _i, _f, p in accepted})
    tax = load_taxonomies(names) if taxonomy else {n: {} for n in names}
    for n in names:
        t = tax.get(n) or {}
        print("  taxonomy %-42s taxid=%-9s order=%-14s family=%-18s genus=%s"
              % (n, t.get("taxid", "") or "(none)", t.get("order", ""),
                 t.get("family", ""), t.get("genus", "")))

    new_rows, applied_rows, dup_rows = [], [], []
    for i, f, plan in accepted:
        virus = plan["virus_name"].strip()
        vector = plan["vector"].strip()
        mode = plan["transmission_mode"].strip()
        dobj = duplicate_of(virus, vector, "", mode, live + new_rows)
        if dobj is not None:
            dup_rows.append({"src_row": i, "species": f.get("species", ""),
                             "species_stated": f.get("species_stated", ""),
                             "vector_taxon": f.get("vector_taxon", ""),
                             "reason": "duplicate: the live table already states %s x %s "
                                       "with the same transmission mode (%r)"
                                       % (virus, vector, mode)})
            print("  DUP  row %-3d %s x %s (mode %r)" % (i, virus, vector, mode))
            continue
        vt, et = tax.get(virus) or {}, tax.get(vector) or {}
        row = {c: "" for c in lh}
        row["Virus Name"] = virus
        row["Virus TaxID"] = vt.get("taxid", "")
        row["Virus Family"] = vt.get("family", "")
        row["Virus Genus"] = vt.get("genus", "")
        row["Lineage"] = vt.get("lineage", "")
        row["Vector"] = vector
        row["Vector TaxID"] = et.get("taxid", "")
        row["Vector Order"] = et.get("order", "")
        row["Vector Family"] = et.get("family", "")
        row["Vector Genus"] = et.get("genus", "")
        row["Virus Transmission Mode"] = mode
        row["evidence_status"] = "database_only"
        row["source_batch"] = BATCH
        new_rows.append(row)
        applied_rows.append({
            "src_row": i,
            "Virus Name": virus,
            "Vector": vector,
            MODE_COL: mode,
            "Virus TaxID": row["Virus TaxID"],
            "Vector TaxID": row["Vector TaxID"],
            "evidence_status": row["evidence_status"],
            "source_batch": row["source_batch"],
            "evidence_kind": plan.get("evidence_kind", ""),
            "species_stated": f.get("species_stated", ""),
            "source_url": f.get("source_url", ""),
            "quote": (f.get("quote", "") or "").replace("\t", " ").replace("\n", " "),
            "recon_note": f.get("recon_note", ""),
        })
        print("  ADD  row %-3d %s x %s%s" % (i, virus, vector,
                                             " [%s]" % mode if mode else ""))

    n_v_after = len({r["Virus Name"] for r in live + new_rows})
    n_vec_after = len({r["Vector"] for r in live + new_rows})
    print("\nrows             %d -> %d (+%d)" % (n_before, n_before + len(new_rows),
                                                 len(new_rows)))
    print("distinct viruses %d -> %d / distinct vectors %d -> %d"
          % (n_v_before, n_v_after, n_vec_before, n_vec_after))
    print("new rows with a blank taxid: %d / with a blank DOI: %d / blank host: %d"
          % (len([r for r in new_rows if not r["Virus TaxID"] or not r["Vector TaxID"]]),
             len([r for r in new_rows if not r[DOI_COL].strip()]),
             len([r for r in new_rows if not r["Virus Host"].strip()])))

    detection = [f for f in facts if (f.get("dimension") or "").strip() != "vector"]
    os.makedirs(OUTDIR, exist_ok=True)
    write_tsv(os.path.join(OUTDIR, "facts_applied.tsv"),
              ["src_row", "Virus Name", "Vector", MODE_COL, "Virus TaxID", "Vector TaxID",
               "evidence_status", "source_batch", "evidence_kind", "species_stated",
               "source_url", "quote", "recon_note"], applied_rows)
    write_tsv(os.path.join(OUTDIR, "facts_vector_excluded.tsv"),
              ["src_row", "species", "species_stated", "vector_taxon", "reason"],
              excluded + dup_rows)
    write_tsv(os.path.join(OUTDIR, "facts_detection_pending.tsv"), facts_cols, detection)
    print("\nfootprint written: out/facts_applied.tsv (%d) | out/facts_vector_excluded.tsv "
          "(%d) | out/facts_detection_pending.tsv (%d detection facts, not landed here)"
          % (len(applied_rows), len(excluded) + len(dup_rows), len(detection)))

    if not apply:
        print("[dry run] live table untouched. re-run with --apply")
        return 0
    write_tsv(LIVE, lh, live + new_rows)
    print("wrote %s (%d rows, %d cols)"
          % (os.path.basename(LIVE), n_before + len(new_rows), len(lh)))
    return 0


if __name__ == "__main__":
    sys.exit(main(apply="--apply" in sys.argv, taxonomy="--no-taxonomy" not in sys.argv))
