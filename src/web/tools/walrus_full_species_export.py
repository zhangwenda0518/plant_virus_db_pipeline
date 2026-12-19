#!/usr/bin/env python3
"""Expand one intraspecific WALRUS cohort with full-database isolates.

This is the batch/server counterpart of the browser cawlign Extract page:
for a selected species + protein family, take the reference genome/CDS, map
additional complete genomes of the same species with cawlign nucleotide
(`-S linear`), project the reference CDS, and write an expanded cohort.

Example:
    python tools/walrus_full_species_export.py \
      --cohort Wheat_mosaic_virus__F000125 \
      --cawlign /opt/cawlign/bin/cawlign \
      --max-extra 24 \
      --out src/web/site/tools/walrus/db/species_full

Inputs:
    data/site/Plant_Virus_Ref.fasta
    data/site/Plant_Virus_Full.fasta
    data/site/Plant_Virus_Ref.Info.tsv
    data/site/Plant_Virus_Full.Info.tsv
    src/db_builder/orf_annotation/static_data/reference_cds.tsv
    src/web/site/tools/walrus/db/species/index.json

Output:
    <out>/groups/<cohort>.fa
    <out>/index.json
"""

import argparse
import collections
import csv
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from vgv_export import extract_cds, read_fasta, translate  # noqa: E402

REF_FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.fasta")
FULL_FASTA = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.fasta")
REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")
FULL_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
CDS = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv")
SPECIES_INDEX = os.path.join(ROOT, "src/web/site", "tools", "walrus", "db", "species", "index.json")
OUT = os.path.join(ROOT, "src/web/site", "tools", "walrus", "db", "species_full")


def iter_fasta(path, wanted=None):
    name = None
    buf = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                if name is not None and (wanted is None or name in wanted):
                    yield name, "".join(buf)
                name = line[1:].split()[0]
                buf = []
            elif line:
                buf.append(line)
    if name is not None and (wanted is None or name in wanted):
        yield name, "".join(buf)


def rc(seq):
    return seq.translate(str.maketrans("ACGTNacgtn", "TGCANtgcan"))[::-1]


def positions(start, end, length):
    if start <= end:
        return list(range(start, end + 1))
    return list(range(start, length + 1)) + list(range(1, end + 1))


def project(ref_aln, query_aln, start, end, ref_len, strand):
    mapping = {}
    rp = 0
    for r, q in zip(ref_aln, query_aln):
        if r != "-":
            rp += 1
            if q != "-":
                mapping[rp] = q.upper()
    seq = ""
    missing = 0
    for p in positions(start, end, ref_len):
        b = mapping.get(p)
        if b:
            seq += b
        else:
            missing += 1
    if strand == "-":
        seq = rc(seq)
    if seq[-3:] in ("TAA", "TAG", "TGA"):
        seq = seq[:-3]
    return seq, missing


def run_cawlign(binary, ref_path, q_path, out_path):
    cmd = [binary, "-t", "nucleotide", "-r", ref_path, "-f", "refmap",
           "-R", "silent", "-S", "linear", "-I", q_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout)[-600:])
    text = proc.stdout
    if not text.startswith(">"):
        raise RuntimeError("cawlign returned no FASTA")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cohort", required=True)
    ap.add_argument("--cawlign", default="/opt/cawlign/bin/cawlign")
    ap.add_argument("--max-extra", type=int, default=24)
    ap.add_argument("--reference-acc", help="force a reference accession")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    idx = json.load(open(SPECIES_INDEX, encoding="utf-8"))
    group = next((g for g in idx["groups"] if g["id"] == args.cohort), None)
    if not group:
        raise SystemExit("cohort not found: " + args.cohort)

    # Reference genome + CDS coordinates for this species/family.
    ref_seq = read_fasta(REF_FASTA)
    ref_rows = list(csv.DictReader(open(CDS, encoding="utf-8"), delimiter="\t"))
    candidates = []
    for r in ref_rows:
        if (r.get("species") or "").strip() != group["species"]:
            continue
        if (r.get("family_id") or "").strip() != group["family_id"]:
            continue
        acc = r["genome"]
        if acc not in ref_seq:
            continue
        try:
            nt = extract_cds(ref_seq[acc], int(r["start"]), int(r["end"]),
                             r.get("strand", "+"), r.get("length"))
        except Exception:
            continue
        if len(nt) % 3:
            continue
        aa = translate(nt)
        if "*" in aa[:-1]:
            continue
        if aa.endswith("*"):
            nt = nt[:-3]
        candidates.append((len(nt), r, acc, nt))
    if not candidates:
        raise SystemExit("no clean reference CDS for cohort " + args.cohort)
    if args.reference_acc:
        candidates = [c for c in candidates if c[2] == args.reference_acc]
        if not candidates:
            raise SystemExit("reference accession has no clean CDS: " + args.reference_acc)
    candidates.sort(key=lambda x: -x[0])
    _, ref_row, ref_acc, ref_cds = candidates[0]
    ref_genome = ref_seq[ref_acc]
    ref_meta = {}
    for r in csv.DictReader(open(REF_INFO, encoding="utf-8"), delimiter="	"):
        if (r.get("Accession") or "").strip() == ref_acc:
            ref_meta = r
            break
    def norm_seg(value):
        value = (value or "").strip().lower()
        return value[3:] if value.startswith("rna") else value

    ref_segment = norm_seg(ref_meta.get("Segment"))

    # Full-database complete genomes of the same species AND segment.
    wanted_names = {group["species"].lower()}
    full_meta = {}
    for r in csv.DictReader(open(FULL_INFO, encoding="utf-8"), delimiter="\t"):
        sp = (r.get("Species_ICTV") or r.get("Species_NCBI") or "").strip()
        if sp.lower() not in wanted_names:
            continue
        if (r.get("Nuc_Completeness") or "").lower() != "complete":
            continue
        seg = norm_seg(r.get("Segment"))
        if ref_segment and seg != ref_segment:
            continue
        acc = (r.get("Accession") or "").strip()
        if not acc or acc == ref_acc:
            continue
        full_meta[acc] = r
    wanted = set(full_meta)
    print("reference", ref_acc, "CDS", len(ref_cds), "full_db_candidates", len(wanted), flush=True)

    queries = {}
    for acc, seq in iter_fasta(FULL_FASTA, wanted):
        queries[acc] = seq
        if len(queries) >= args.max_extra:
            break

    records = [(ref_acc, ref_row.get("protein_id") or ref_acc, ref_cds)]
    qc = []
    with tempfile.TemporaryDirectory(prefix="full_species_") as td:
        ref_path = os.path.join(td, "ref.fa")
        with open(ref_path, "w", encoding="utf-8") as fh:
            fh.write(">" + ref_acc + "\n" + ref_genome + "\n")
        for i, (acc, seq) in enumerate(queries.items(), 1):
            q_path = os.path.join(td, "q.fa")
            out_path = os.path.join(td, "out.fa")
            with open(q_path, "w", encoding="utf-8") as fh:
                fh.write(">" + acc + "\n" + seq + "\n")
            try:
                run_cawlign(args.cawlign, ref_path, q_path, out_path)
                recs = read_fasta(out_path).items()
                ref_aln = next((s for n, s in recs if n.split()[0] == ref_acc), None)
                q_aln = next((s for n, s in recs if n.split()[0] == acc or n.split()[0] == acc + "|RC"), None)
                if not ref_aln or not q_aln:
                    raise RuntimeError("missing aligned record")
                cds, missing = project(ref_aln, q_aln, int(ref_row["start"]), int(ref_row["end"]),
                                       len(ref_genome), ref_row.get("strand", "+"))
                aa = translate(cds)
                stops = aa[:-1].count("*")
                ok = len(cds) >= 90 and len(cds) % 3 == 0 and missing == 0 and stops == 0
                qc.append((acc, missing, len(cds), stops, ok))
                if ok:
                    records.append((acc, ref_row.get("protein_id") or acc, cds))
            except Exception as exc:
                qc.append((acc, -1, 0, 0, False))
                print("skip", acc, str(exc)[:160], flush=True)
            if i % 10 == 0:
                print("mapped", i, "/", len(queries), flush=True)

    groups_dir = os.path.join(args.out, "groups")
    os.makedirs(groups_dir, exist_ok=True)
    path = os.path.join(groups_dir, args.cohort + ".fa")
    with open(path, "w", encoding="utf-8") as fh:
        for acc, pid, seq in records:
            fh.write(">%s|%s %s\n" % (acc, pid, acc))
            for j in range(0, len(seq), 70):
                fh.write(seq[j:j + 70] + "\n")
    out_group = dict(group)
    out_group.update({
        "scope": "species",
        "source": "full_db",
        "n_isolates": len(records),
        "n_seqs": len(records),
        "median_nt": sorted(len(s) for _, _, s in records)[len(records) // 2],
        "file": "/tools/walrus/db/species_full/groups/%s.fa" % args.cohort,
    })
    index = {
        "schema": "pvdb-walrus-species-full-v1",
        "scope": "species",
        "source": "reference + Plant_Virus_Full.fasta via cawlign nucleotide",
        "groups": [out_group],
    }
    json.dump(index, open(os.path.join(args.out, "index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("wrote", path, "records", len(records), "qc_pass", sum(1 for x in qc if x[4]), "/", len(qc))
    print("qc", qc[:10])


if __name__ == "__main__":
    main()
