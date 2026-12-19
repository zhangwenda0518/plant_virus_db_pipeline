#!/usr/bin/env python3
"""Optional reference-guided cawlign pre-alignment for WALRUS cohorts.

WALRUS itself uses de novo Pair-HMM + POA.  This script adds an optional
cawlign path for users who want the same reference-guided codon alignment used
by the MMPV capheine pipeline:

    cawlign -t codon -r reference.fa -f refmap -s BLOSUM62 -c 1 -I cohort.fa

`refmap` output is a reference-length alignment: insertions relative to the
reference are removed and deletions are represented as gaps.  All records in
a cohort therefore have the same length and can be loaded as a pre-aligned
FASTA.  This is useful for reference-anchored comparisons, but it is NOT a
replacement for WALRUS POA when the cohort contains large insertions.

The existing unaligned cohort remains the default.  Aligned files are written
to ``<db>/aligned/<cohort>.fa`` and the index gains ``aligned`` / ``aligned_ref``
fields.  Regenerate with:

    python tools/walrus_cawlign_export.py --db src/web/site/tools/walrus/db \
        --cawlign /opt/cawlign/bin/cawlign

If cawlign is not installed, this script exits with a clear error; the WALRUS
web app continues to use its built-in POA.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile


def read_fasta(path):
    records = []
    name = None
    buf = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name is not None:
                records.append((name, "".join(buf)))
            name = line[1:]
            buf = []
        elif line:
            buf.append(line)
    if name is not None:
        records.append((name, "".join(buf)))
    return records


def write_fasta(path, records):
    with open(path, "w", encoding="utf-8") as fh:
        for name, seq in records:
            fh.write(">" + name + "\n")
            for i in range(0, len(seq), 70):
                fh.write(seq[i:i + 70] + "\n")


def run_cawlign(binary, reference_path, query_path, out_path, genetic_code):
    cmd = [binary, "-t", "codon", "-r", reference_path,
           "-f", "refmap", "-s", "BLOSUM62", "-c", str(genetic_code),
           "-I", query_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError("cawlign failed: " + (proc.stderr or proc.stdout)[-800:])
    text = proc.stdout
    if not text.startswith(">"):
        raise RuntimeError("cawlign returned no FASTA")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))), "src/web/site", "tools", "walrus", "db"))
    ap.add_argument("--cawlign", default=shutil.which("cawlign") or "/opt/cawlign/bin/cawlign")
    ap.add_argument("--genetic-code", default="1")
    ap.add_argument("--reference", choices=["longest", "first"], default="longest")
    ap.add_argument("--only", help="single cohort id (for testing)")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    if not os.path.isfile(args.cawlign) and not shutil.which(args.cawlign):
        raise SystemExit("cawlign not found: %s (install from bioconda, or use WALRUS POA)" % args.cawlign)
    index_path = os.path.join(args.db, "index.json")
    index = json.load(open(index_path, encoding="utf-8"))
    groups = index.get("groups", [])
    if args.only:
        groups = [g for g in groups if g.get("id") == args.only]
    if args.limit:
        groups = groups[:args.limit]

    aligned_dir = os.path.join(args.db, "aligned")
    os.makedirs(aligned_dir, exist_ok=True)
    ok = 0
    failed = []
    for i, group in enumerate(groups, 1):
        src = os.path.join(args.db, group["file"].replace("/tools/walrus/db/", ""))
        if not os.path.isfile(src):
            failed.append((group.get("id"), "source missing"))
            continue
        records = read_fasta(src)
        if len(records) < 3:
            failed.append((group.get("id"), "fewer than 3 sequences"))
            continue
        if args.reference == "longest":
            candidates = sorted(records, key=lambda r: len(r[1]), reverse=True)
        else:
            candidates = list(records)
        last_error = None
        aligned = False
        for ref in candidates[:5]:
            queries = [r for r in records if r is not ref]
            with tempfile.TemporaryDirectory(prefix="cawlign_") as td:
                ref_path = os.path.join(td, "reference.fa")
                q_path = os.path.join(td, "queries.fa")
                out_path = os.path.join(td, "aligned.fa")
                write_fasta(ref_path, [ref])
                write_fasta(q_path, queries)
                try:
                    run_cawlign(args.cawlign, ref_path, q_path, out_path, args.genetic_code)
                    out_records = read_fasta(out_path)
                    if len(out_records) < 3:
                        raise RuntimeError("fewer than 3 aligned records")
                    lengths = {len(s) for _, s in out_records}
                    if len(lengths) != 1:
                        raise RuntimeError("cawlign output is not equal length: %s" % sorted(lengths))
                    dst = os.path.join(aligned_dir, group["id"] + ".fa")
                    shutil.copyfile(out_path, dst)
                    group["aligned"] = "/tools/walrus/db/aligned/%s.fa" % group["id"]
                    group["aligned_ref"] = ref[0]
                    group["aligned_nt"] = lengths.pop()
                    group["aligned_mode"] = "cawlign-refmap"
                    ok += 1
                    aligned = True
                    break
                except Exception as exc:
                    last_error = exc
        if not aligned:
            failed.append((group.get("id"), str(last_error)[:240]))
        if i % 50 == 0:
            print("processed %d/%d" % (i, len(groups)), flush=True)

    index["cawlign"] = {
        "generated": "2026-12-02",
        "binary": args.cawlign,
        "mode": "refmap",
        "genetic_code": args.genetic_code,
        "reference": args.reference,
        "aligned_groups": sum(1 for g in index.get("groups", []) if g.get("aligned")),
        "failed": sum(1 for g in index.get("groups", []) if not g.get("aligned")),
    }
    with open(index_path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    print("cawlign aligned=%d failed=%d" % (ok, len(failed)))
    for item in failed[:10]:
        print("  FAIL", item[0], item[1])


if __name__ == "__main__":
    main()
