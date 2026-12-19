#!/usr/bin/env python3
"""01_orf_gold.py - build the GOLD V1 genome panel and its gold CDS intervals.

Selects 60 COMPLETE genomes (length >= 3 kb) stratified across the top-20
families (by number of eligible complete genomes), 3 per family, spanning each
family's length distribution (15% / 50% / 85% quantiles, deterministic).
Writes:

  gold_genomes.fna   the 60 genome sequences (plain FASTA, header = accession)
  gold_cds.tsv       one row per GenBank CDS on those genomes, with parsed
                     interval segments, strand, partial flags and provenance
  gold_panel.tsv     the panel manifest (accession, family, length, n_cds)

GenBank location strings are parsed for the forms actually present in
pv_cds_meta.tsv: `a..b`, `complement(a..b)`, `join(...)`,
`complement(join(...))`, and partial markers `<` / `>`.

Run:  python -I 01_orf_gold.py
"""

import csv
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
INFO = os.path.join(REPO, "docs", "data", "Plant_Virus_Full.Info.tsv")
FASTA = os.path.join(REPO, "docs", "data", "Plant_Virus_Full.fasta")
META = os.path.join(REPO, "analysis", "hyp_protein", "pv_cds_meta.tsv")

MIN_LEN = 3000
PER_FAMILY = 3
TOP_N_FAMILIES = 20


# ---------------------------------------------------------------- location parse
def parse_location(loc):
    """Return (strand, [(s,e), ...], partial_flag) from a GenBank location string.

    1-based inclusive coordinates.  Segments are returned in rising coordinate
    order regardless of strand (the caller only needs the covered intervals).
    """
    loc = loc.strip()
    if not loc:
        return None
    strand = "-" if loc.startswith("complement(") else "+"
    body = loc
    if body.startswith("complement("):
        body = body[len("complement("):]
        if body.endswith(")"):
            body = body[:-1]
    partial = 0
    if "<" in body or ">" in body:
        partial = 1
    body = body.replace("<", "").replace(">", "").replace(" ", "")

    segs = []
    if body.startswith("join("):
        inner = body[len("join("):]
        if inner.endswith(")"):
            inner = inner[:-1]
        for part in inner.split(","):
            m = re.match(r"^(\d+)\.\.(\d+)$", part)
            if not m:
                return None
            a, b = int(m.group(1)), int(m.group(2))
            segs.append((min(a, b), max(a, b)))
    else:
        m = re.match(r"^(\d+)\.\.(\d+)$", body)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2))
        segs.append((min(a, b), max(a, b)))
    segs.sort()
    return strand, segs, partial


def covered_len(segs):
    return sum(e - s + 1 for s, e in segs)


# ---------------------------------------------------------------- sampling
def quantile_pick(items, k):
    """Deterministic length-quantile pick of k items from a length-sorted list."""
    n = len(items)
    if n <= k:
        return list(items)
    if k == 1:
        return [items[n // 2]]
    idx = sorted({round((n - 1) * i / (k - 1)) for i in range(k)})
    while len(idx) < k:  # de-duplicate by nudging
        for cand in range(n):
            if cand not in idx:
                idx.append(cand)
                break
        idx = sorted(set(idx))
    return [items[i] for i in idx[:k]]


def main():
    info = {}
    with open(INFO, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            info[r["Accession"]] = r

    meta = {}
    with open(META, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            meta.setdefault(r["accession"], []).append(r)

    eligible = []
    for acc, r in info.items():
        if r.get("Nuc_Completeness", "").strip() != "complete":
            continue
        L = r.get("Length", "").strip()
        if not L.isdigit() or int(L) < MIN_LEN:
            continue
        fam = r.get("Family", "").strip()
        if not fam:
            continue
        cdss = meta.get(acc, [])
        parsed = []
        for c in cdss:
            p = parse_location(c["location"])
            if p is None:
                continue
            # skip intervals that run past the recorded genome length
            if p[1][-1][1] > int(L):
                continue
            parsed.append((c, p))
        if not parsed:
            continue
        eligible.append({"acc": acc, "family": fam, "length": int(L),
                         "species": r.get("Species_NCBI", ""),
                         "cds": parsed})

    by_fam = {}
    for e in eligible:
        by_fam.setdefault(e["family"], []).append(e)
    top = sorted(by_fam.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:TOP_N_FAMILIES]

    panel = []
    for fam, items in top:
        items.sort(key=lambda x: (x["length"], x["acc"]))
        panel.extend(quantile_pick(items, PER_FAMILY))

    panel.sort(key=lambda x: (x["family"], x["acc"]))
    want = {e["acc"] for e in panel}

    # ---- stream the 412 MB pool and keep only the panel
    os.makedirs(HERE, exist_ok=True)
    fna = os.path.join(HERE, "gold_genomes.fna")
    got = {}
    name, chunks, length = None, [], 0

    def flush():
        if name in want:
            got[name] = "".join(chunks)

    with open(FASTA, "r", encoding="ascii", errors="replace") as fh, \
            open(fna, "w", encoding="ascii", newline="") as out:
        for line in fh:
            if line.startswith(">"):
                flush()
                name = line[1:].split()[0].strip()
                chunks = []
            else:
                chunks.append(line.strip())
        flush()

    # rewrite in panel order for reproducibility
    with open(fna, "w", encoding="ascii", newline="") as out:
        for e in panel:
            seq = got.get(e["acc"])
            if not seq:
                print("[warn] missing sequence for %s" % e["acc"], file=sys.stderr)
                continue
            out.write(">%s\n" % e["acc"])
            for i in range(0, len(seq), 70):
                out.write(seq[i:i + 70] + "\n")

    # ---- gold CDS table
    cds_rows = []
    man_rows = []
    for e in panel:
        if e["acc"] not in got:
            continue
        n_ok = 0
        for c, (strand, segs, partial) in e["cds"]:
            segstr = ",".join("%d-%d" % (s, t) for s, t in segs)
            cds_rows.append({
                "genome": e["acc"], "family": e["family"],
                "protein_id": c["protein_id"], "product": c["product"],
                "hyp": c["hyp"], "strand": strand, "segments": segstr,
                "n_segments": len(segs), "nt_len": covered_len(segs),
                "partial": partial, "location_raw": c["location"],
            })
            n_ok += 1
        man_rows.append({"accession": e["acc"], "family": e["family"],
                         "species": e["species"], "length": len(got[e["acc"]]),
                         "info_length": e["length"], "n_cds": n_ok})

    with open(os.path.join(HERE, "gold_cds.tsv"), "w", encoding="utf-8", newline="") as out:
        cols = ["genome", "family", "protein_id", "product", "hyp", "strand",
                "segments", "n_segments", "nt_len", "partial", "location_raw"]
        out.write("\t".join(cols) + "\n")
        for r in cds_rows:
            out.write("\t".join(str(r[c]) for c in cols) + "\n")

    with open(os.path.join(HERE, "gold_panel.tsv"), "w", encoding="utf-8", newline="") as out:
        cols = ["accession", "family", "species", "length", "info_length", "n_cds"]
        out.write("\t".join(cols) + "\n")
        for r in man_rows:
            out.write("\t".join(str(r[c]) for c in cols) + "\n")

    summary = {
        "eligible_complete_ge3kb": len(eligible),
        "families_with_eligible": len(by_fam),
        "top_families": [{"family": f, "n_eligible": len(v)} for f, v in top],
        "panel_genomes": len(man_rows),
        "panel_cds": len(cds_rows),
        "target_cds_len": sum(1 for r in cds_rows if r["nt_len"] >= 300),
    }
    with open(os.path.join(HERE, "gold_panel.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=1)
    print(json.dumps(summary, indent=1)[:1200])
    print("[01_orf_gold] wrote gold_genomes.fna / gold_cds.tsv / gold_panel.tsv", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
