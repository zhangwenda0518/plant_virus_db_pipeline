#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dedupe_ref_sequences.py — build a non-redundant Ref layer (sequence-level).

Why
---
`Plant_Virus_Ref.Info.tsv` / `.fasta` are the *clustered* reference set.  After
monthly increments it can contain the same molecule twice: RefSeq (NC_) plus the
original GenBank submission, or the same isolate deposited under several
accessions/species labels.  The published "reference" view therefore shows
duplicate rows and the FASTA contains duplicate sequences.

This script removes exact sequence duplicates (md5 of the uppercased, whitespace
stripped sequence) and writes a separate non-redundant layer.  The original
files are never modified.

Keep priority (best first)
--------------------------
1. complete molecule > partial > fragment  (Category suffix)
2. current ICTV name present (Species_ICTV == VMR_Species, or Species_Canonical_Source=vmr_*)
3. RefSeq > GenBank
4. newer Release_Date
5. longer sequence
6. accession (stable tie-break)

Species labels that only exist on dropped records are merged into the keeper's
`Virus name(s)` field, so name search still finds them.

Outputs (default: docs/data)
----------------------------
Plant_Virus_Ref.nr.Info.tsv     non-redundant metadata (same columns as input)
Plant_Virus_Ref.nr.fasta        non-redundant sequences (keeper headers)
Plant_Virus_Ref.duplicates.tsv  193-style audit table (one row per duplicate group)
Plant_Virus_Ref.nr.audit.json   counts for dashboards / CI
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import sys

COMPLETENESS = {
    "Complete": 0,
    "Partial_Genome": 1,
    "CDS_Fragment": 2,
    "Other_Partial": 3,
    "Partial_taxid": 4,
}

MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def s(v) -> str:
    return (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def read_fasta(path: str) -> dict[str, str]:
    seqs: dict[str, str] = {}
    name = None
    buf: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name:
                    seqs[name] = "".join(buf).upper()
                name = line[1:].split()[0]
                buf = []
            elif name:
                buf.append(line)
    if name:
        seqs[name] = "".join(buf).upper()
    return seqs


def base_acc(acc: str) -> str:
    return re.sub(r"\.\d+$", "", s(acc)).upper()


def parse_date(v: str) -> datetime.date:
    v = s(v)
    if not v:
        return datetime.date.min
    try:
        if len(v) >= 10 and v[4:5] == "-" and v[:4].isdigit():
            return datetime.date.fromisoformat(v[:10])
        d, mon, y = v.split("-")[:3]
        y = int(y)
        y = 2000 + y if y < 100 else y
        return datetime.date(y, MONTHS[mon.upper()], int(d))
    except Exception:
        return datetime.date.min


def category_level(cat: str) -> int:
    cat = s(cat)
    suffix = cat.split("_", 1)[1] if "_" in cat else cat
    return COMPLETENESS.get(suffix, 9)


def is_current_name(r: dict) -> int:
    """0 when the row carries the current ICTV (VMR) name, else 1."""
    ictv = s(r.get("Species_ICTV"))
    vmr = s(r.get("VMR_Species"))
    if ictv and vmr and ictv == vmr:
        return 0
    src = s(r.get("Species_Canonical_Source")).lower()
    if src.startswith("vmr"):
        return 0
    return 1


def rank(r: dict, seq_len: int) -> tuple:
    refseq = 0 if "RefSeq" in s(r.get("Sequence_Type")) else 1
    d = parse_date(r.get("Release_Date"))
    return (
        category_level(r.get("Category")),
        is_current_name(r),
        refseq,
        -d.toordinal(),
        -seq_len,
        s(r.get("Accession")),
    )


def merge_alias(keeper: dict, dropped: dict) -> list[str]:
    """Append species labels that only exist on a dropped duplicate."""
    existing = s(keeper.get("Virus name(s)"))
    hay = " ; ".join([existing, s(keeper.get("Species_ICTV")), s(keeper.get("Species_NCBI"))]).lower()
    out: list[str] = []
    for key in ("Species_ICTV", "Species_NCBI", "Species_Canonical"):
        val = s(dropped.get(key))
        if not val:
            continue
        if val.lower() in hay:
            continue
        if val not in out:
            out.append(val)
    if out:
        keeper["Virus name(s)"] = "; ".join([x for x in (existing, *out) if x])
    return out


def write_tsv(path: str, cols: list[str], rows: list[dict]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, path)


def write_fasta(path: str, rows: list[dict], seq_by_acc: dict[str, str],
                fasta_name_by_acc: dict[str, str]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        for r in rows:
            acc = s(r["Accession"])
            name = fasta_name_by_acc.get(acc, acc)
            seq = seq_by_acc.get(acc, seq_by_acc.get(name, ""))
            if not seq:
                raise SystemExit(f"missing sequence for {acc}")
            fh.write(f">{acc}\n")
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")
    os.replace(tmp, path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Build non-redundant Ref Info/FASTA")
    ap.add_argument("--info", default="docs/data/Plant_Virus_Ref.Info.tsv")
    ap.add_argument("--fasta", default="docs/data/Plant_Virus_Ref.fasta")
    ap.add_argument("--out-dir", default="docs/data")
    ap.add_argument("--apply", action="store_true",
                    help="also overwrite the published Ref files (backup kept)")
    ap.add_argument("--check", action="store_true",
                    help="only report exact duplicates; exit 1 when any exist")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.info, encoding="utf-8-sig"), delimiter="\t"))
    if not rows:
        raise SystemExit("empty Info table")
    cols = list(rows[0].keys())
    seqs = read_fasta(args.fasta)
    print(f"Info: {len(rows):,} rows | FASTA: {len(seqs):,} records")

    # FASTA headers are sometimes versionless (BK123456 vs BK123456.1).
    by_acc = {s(r["Accession"]): r for r in rows}
    seqs_by_base: dict[str, str] = {}
    for name in seqs:
        seqs_by_base.setdefault(base_acc(name), name)

    fasta_name_by_acc: dict[str, str] = {}
    seq_by_acc: dict[str, str] = {}
    missing: list[str] = []
    for acc in by_acc:
        name = acc if acc in seqs else seqs_by_base.get(base_acc(acc), "")
        if not name or name not in seqs:
            missing.append(acc)
            continue
        fasta_name_by_acc[acc] = name
        seq_by_acc[acc] = seqs[name]
    if missing:
        print(f"WARNING: {len(missing)} metadata rows have no FASTA sequence; first: {missing[:5]}")
        rows = [r for r in rows if s(r["Accession"]) in seq_by_acc]

    groups: dict[str, list[dict]] = collections.defaultdict(list)
    md5_of: dict[str, str] = {}
    for r in rows:
        acc = s(r["Accession"])
        digest = hashlib.md5(seq_by_acc[acc].encode()).hexdigest()
        md5_of[acc] = digest
        groups[digest].append(r)

    dup_groups = {h: rs for h, rs in groups.items() if len(rs) > 1}
    if args.check:
        print(json.dumps({
            "records": len(rows),
            "unique_sequences": len(groups),
            "duplicate_groups": len(dup_groups),
            "records_in_duplicate_groups": sum(len(rs) for rs in dup_groups.values()),
            "redundant_records": sum(len(rs) - 1 for rs in dup_groups.values()),
        }, ensure_ascii=False, indent=2))
        sys.exit(1 if dup_groups else 0)

    drop_accs: set[str] = set()
    detail: list[dict] = []
    alias_count = 0
    i = 0
    for _md5, members in sorted(dup_groups.items(), key=lambda kv: min(s(r["Accession"]) for r in kv[1])):
        i += 1
        ordered = sorted(members, key=lambda r: rank(r, len(seq_by_acc[s(r["Accession"])])))
        keeper = ordered[0]
        dropped = ordered[1:]
        group_id = next((s(r.get("Duplicate_Group")) for r in members if s(r.get("Duplicate_Group"))),
                        f"DUP{i:04d}")

        aliases: list[str] = []
        for r in dropped:
            aliases += [a for a in merge_alias(keeper, r) if a not in aliases]
            drop_accs.add(s(r["Accession"]))
        alias_count += len(aliases)

        keeper_tax = {s(keeper.get("Taxid"))}
        dropped_tax = {s(r.get("Taxid")) for r in dropped}
        species = {s(r.get("Species_Canonical")) or s(r.get("Species_ICTV")) for r in members}
        segments = {s(r.get("Segment_std")) for r in members}
        refseq_mix = (("RefSeq" in s(keeper.get("Sequence_Type"))) or
                      any("RefSeq" in s(r.get("Sequence_Type")) for r in dropped))
        detail.append({
            "group": group_id,
            "representative": s(keeper["Accession"]),
            "n": len(members),
            "sequence_md5": md5_of[s(keeper["Accession"])],
            "sequence_len": len(seq_by_acc[s(keeper["Accession"])]),
            "keeper_taxid": s(keeper.get("Taxid")),
            "keeper_species": s(keeper.get("Species_ICTV")),
            "keeper_segment": s(keeper.get("Segment_std")),
            "keeper_category": s(keeper.get("Category")),
            "keeper_release": s(keeper.get("Release_Date")),
            "keeper_reason": "|".join([
                f"level={category_level(keeper.get('Category'))}",
                f"ictv={is_current_name(keeper)}",
                "refseq" if "RefSeq" in s(keeper.get("Sequence_Type")) else "genbank",
            ]),
            "dropped": ",".join(s(r["Accession"]) for r in dropped),
            "dropped_taxids": ",".join(sorted(t for t in dropped_tax if t)),
            "dropped_species": ",".join(sorted({s(r.get('Species_ICTV')) for r in dropped if s(r.get('Species_ICTV'))})),
            "dropped_segments": ",".join(sorted(segments - {s(r.get("Segment_std")) for r in [keeper]})),
            "cross_taxid": 1 if (dropped_tax - keeper_tax - {""}) else 0,
            "refseq_genbank_pair": 1 if refseq_mix and any("RefSeq" in s(r.get("Sequence_Type")) for r in members) and any("RefSeq" not in s(r.get("Sequence_Type")) for r in members) else 0,
            "species_conflict": 1 if len({x for x in species if x}) > 1 else 0,
            "segment_conflict": 1 if len({x for x in segments if x}) > 1 else 0,
            "aliases_merged": "; ".join(aliases),
        })

    kept = []
    for r in rows:
        if s(r["Accession"]) in drop_accs:
            continue
        if "Duplicate_Of" in cols:
            r = dict(r)
            # In the NR layer every retained row is its group's representative.
            r["Duplicate_Of"] = ""
        kept.append(r)

    # Species-level layer: one record per (canonical species, segment).  This is
    # the "one row per virus" set; the NR layer keeps additional isolates.
    def species_key(r: dict) -> tuple[str, str]:
        canon = s(r.get("Species_Canonical"))
        ictv = s(r.get("Species_ICTV"))
        name = canon or ictv or s(r.get("Species_NCBI"))
        cm = re.search(r"(\d+)\s*$", canon)
        im = re.search(r"(\d+)\s*$", ictv)
        if cm and im and cm.group(1) != im.group(1):
            name = ictv  # canonical digit-collision guard (PEVYV1 vs PEVYV10)
        return (name, s(r.get("Segment_std")))

    sp_groups: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in kept:
        sp_groups[species_key(r)].append(r)
    sp_rows = [sorted(rs, key=lambda r: rank(r, len(seq_by_acc[s(r["Accession"])])))[0]
               for rs in sp_groups.values()]
    sp_rows.sort(key=lambda r: (species_key(r)[0].lower(), species_key(r)[1],
                                s(r["Accession"])))
    os.makedirs(args.out_dir, exist_ok=True)
    info_out = os.path.join(args.out_dir, "Plant_Virus_Ref.nr.Info.tsv")
    fasta_out = os.path.join(args.out_dir, "Plant_Virus_Ref.nr.fasta")
    sp_info_out = os.path.join(args.out_dir, "Plant_Virus_Ref.species_rep.Info.tsv")
    sp_fasta_out = os.path.join(args.out_dir, "Plant_Virus_Ref.species_rep.fasta")
    dup_out = os.path.join(args.out_dir, "Plant_Virus_Ref.duplicates.tsv")
    audit_out = os.path.join(args.out_dir, "Plant_Virus_Ref.nr.audit.json")

    write_tsv(info_out, cols, kept)
    write_fasta(fasta_out, kept, seq_by_acc, fasta_name_by_acc)
    write_tsv(sp_info_out, cols, sp_rows)
    write_fasta(sp_fasta_out, sp_rows, seq_by_acc, fasta_name_by_acc)
    write_tsv(dup_out, list(detail[0].keys()) if detail else ["group"], detail)

    summary = {
        "generated": datetime.date.today().isoformat(),
        "records_in": len(rows),
        "unique_sequences": len(groups),
        "duplicate_groups": len(detail),
        "records_in_duplicate_groups": sum(d["n"] for d in detail),
        "redundant_records": sum(d["n"] - 1 for d in detail),
        "records_out": len(kept),
        "refseq_genbank_pairs": sum(d["refseq_genbank_pair"] for d in detail),
        "cross_taxid_groups": sum(d["cross_taxid"] for d in detail),
        "species_conflict_groups": sum(d["species_conflict"] for d in detail),
        "segment_conflict_groups": sum(d["segment_conflict"] for d in detail),
        "aliases_merged": alias_count,
        "species_rep_records": len(sp_rows),
        "species_rep_species": len({species_key(r)[0] for r in sp_rows}),
    }
    with open(audit_out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"-> {info_out}\n-> {fasta_out}\n-> {dup_out}\n-> {audit_out}")

    if args.apply:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        for src in (args.info, args.fasta):
            shutil.copy2(src, f"{src}.bak.dedup.{stamp}")
        shutil.copy2(info_out, args.info)
        shutil.copy2(fasta_out, args.fasta)
        print(f"applied (backup suffix .bak.dedup.{stamp})")


if __name__ == "__main__":
    main()
