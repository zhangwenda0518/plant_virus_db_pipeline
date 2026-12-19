#!/usr/bin/env python3
"""Build per-Ref-virus annotation packages (FASTA + GFF3 + meta).

Input is the Evolution overview index plus the prebuilt WALRUS reference
files.  Each species becomes one annotation database with one contig per
Ref-virus representative segment:

    <out>/<db_id>/sequences.fa
    <out>/<db_id>/genes.gff3
    <out>/<db_id>/meta.json

The layout is directly usable by `snpEff build -gff3` and by
`bcftools csq -f sequences.fa -g genes.gff3`.

Usage:
    python tools/build_ref_annotation.py --out /path/ref_annotation
    python tools/build_ref_annotation.py --limit 20 --out .cache/ref_annotation
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
OVERVIEW = ROOT / "src/web/site" / "tools" / "evolution" / "overview"
DOCS = ROOT / "src/web/site"


def slug(value: str, limit: int = 80) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("_")
    return (value or "ref").strip(".")[:limit] or "ref"


def local_path(url: str) -> Path:
    return DOCS / str(url or "").lstrip("/")


def read_text_cached(cache: dict, path: Path) -> str:
    key = str(path)
    if key not in cache:
        cache[key] = path.read_text(encoding="utf-8", errors="replace")
    return cache[key]


def read_json_cached(cache: dict, path: Path):
    key = str(path)
    if key not in cache:
        cache[key] = json.loads(path.read_text(encoding="utf-8"))
    return cache[key]


def fasta_for_acc(text: str, acc: str) -> str:
    hit, seq = False, []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(">"):
            if hit:
                break
            hit = line[1:].split()[0] == acc
        elif hit and line:
            seq.append(re.sub(r"[^A-Za-z-]", "", line))
    return "".join(seq).upper()


def sanitize(value) -> str:
    s = str(value or "").strip()
    for a, b in ((";", ","), ("=", ":"), ("&", "+"), ("\t", " "), ("\n", " ")):
        s = s.replace(a, b)
    return s


def cds_phase(start: int, end: int, strand: str, genome_len: int) -> int:
    # Coordinates come from reference CDS calls; complete viral CDS start on a
    # codon boundary.  A non-zero phase here would shift every downstream codon
    # and produce spurious stop codons.
    return 0


def build_one(doc: dict, fasta_cache: dict, cds_cache: dict) -> tuple[dict | None, str]:
    reps = doc.get("representatives") or []
    ref_files = doc.get("reference_files") or {}
    contigs, cds_total = [], 0
    for rep in reps:
        acc = rep.get("acc") or ""
        rf = ref_files.get(acc)
        if not acc or not rf:
            continue
        gpath, cpath = local_path(rf.get("genome_file")), local_path(rf.get("cds_file"))
        if not gpath.exists() or not cpath.exists():
            continue
        genome = fasta_for_acc(read_text_cached(fasta_cache, gpath), acc)
        if not genome:
            continue
        cds = read_json_cached(cds_cache, cpath).get(acc) or []
        cds = [c for c in cds if isinstance(c.get("start"), int) and isinstance(c.get("end"), int)
               and c["start"] >= 1 and c["end"] >= 1 and c["end"] >= c["start"]]
        contigs.append({"acc": acc, "segment": rep.get("segment") or "", "length": len(genome),
                        "genome": genome, "cds": cds})
        cds_total += len(cds)
    if not contigs or not cds_total:
        return None, "no-usable-cds"

    db_id = "pvdb_" + slug(doc.get("slug") or doc.get("virus_name") or doc.get("display_name"))
    lines = ["##gff-version 3"]
    for c in contigs:
        lines.append("##sequence-region %s 1 %d" % (c["acc"], len(c["genome"])))
    n = 0
    for c in contigs:
        acc, genome_len = c["acc"], len(c["genome"])
        for item in sorted(c["cds"], key=lambda x: (x["start"], x["end"], x.get("protein_id") or "")):
            start, end = int(item["start"]), int(item["end"])
            if start > genome_len or end > genome_len or start > end:
                continue
            strand = "-" if item.get("strand") == "-" else "+"
            product = sanitize(item.get("product") or "CDS")
            protein_id = sanitize(item.get("protein_id") or "")
            n += 1
            gid, tid, cid = "gene:%d" % n, "transcript:%d" % n, "CDS:%d" % n
            phase = cds_phase(start, end, strand, genome_len)
            lines.append("\t".join([acc, "pvdb", "gene", str(start), str(end), ".", strand, ".",
                                    "ID=%s;Name=%s" % (gid, product)]))
            lines.append("\t".join([acc, "pvdb", "mRNA", str(start), str(end), ".", strand, ".",
                                    "ID=%s;Parent=%s;biotype=protein_coding;product=%s" % (tid, gid, product)]))
            attrs = "ID=%s;Parent=%s;product=%s" % (cid, tid, product)
            if protein_id:
                attrs += ";protein_id=%s" % protein_id
            lines.append("\t".join([acc, "pvdb", "CDS", str(start), str(end), ".", strand,
                                    str(phase), attrs]))
    if n == 0:
        return None, "no-valid-cds"

    return {
        "db_id": db_id,
        "species": doc.get("virus_name") or doc.get("display_name") or "",
        "display_name": doc.get("display_name") or "",
        "family": (doc.get("taxonomy") or {}).get("family") or "",
        "genus": (doc.get("taxonomy") or {}).get("genus") or "",
        "primary_taxid": doc.get("primary_taxid") or "",
        "contigs": [{k: c[k] for k in ("acc", "segment", "length")} for c in contigs],
        "n_cds": n,
        "fasta": "".join(">" + c["acc"] + "\n" +
                         "\n".join(c["genome"][i:i + 70] for i in range(0, len(c["genome"]), 70)) + "\n"
                         for c in contigs),
        "gff3": "\n".join(lines) + "\n",
    }, "ok"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "site" / "ref_annotation"))
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    fasta_cache, cds_cache = {}, {}
    docs = []
    report = []
    used_db_ids = set()
    files = sorted(OVERVIEW.glob("*.json"))
    if args.limit:
        files = files[: args.limit]
    for i, path in enumerate(files, 1):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        item, status = build_one(doc, fasta_cache, cds_cache)
        report.append([path.stem, doc.get("display_name") or "", status])
        if not item:
            continue
        if item["db_id"] in used_db_ids:
            item["db_id"] = item["db_id"] + "_" + path.stem
        used_db_ids.add(item["db_id"])
        db_dir = out / item["db_id"]
        db_dir.mkdir(parents=True, exist_ok=True)
        (db_dir / "sequences.fa").write_text(item["fasta"], encoding="utf-8")
        (db_dir / "genes.gff3").write_text(item["gff3"], encoding="utf-8")
        # SnpEff 5.x looks for genes.gff (GFF3 content is fine).
        (db_dir / "genes.gff").write_text(item["gff3"], encoding="utf-8")
        meta = {k: v for k, v in item.items() if k not in ("fasta", "gff3")}
        (db_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        docs.append({"db_id": item["db_id"], "species": item["species"],
                     "display_name": item["display_name"], "family": item["family"],
                     "genus": item["genus"], "primary_taxid": item["primary_taxid"],
                     "contigs": item["contigs"], "n_cds": item["n_cds"]})
        if i % 500 == 0:
            print("[write] %d/%d · %d DBs" % (i, len(files), len(docs)), flush=True)
    index = {"schema": "pvdb-ref-annotation/1", "generated": time.strftime("%Y-%m-%d"),
             "count": len(docs), "databases": docs}
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / "report.tsv").open("w", encoding="utf-8") as fh:
        fh.write("species_id\tdisplay_name\tstatus\n")
        for row in report:
            fh.write("\t".join(row) + "\n")
    print("[done] %d databases · %d skipped" % (len(docs), len(report) - len(docs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
