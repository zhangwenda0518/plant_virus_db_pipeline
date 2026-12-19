#!/usr/bin/env python3
"""Annotate a VCF against a PlantVirusDB Ref-virus annotation package.

Three backends:
  * bcftools csq  (GFF3 + FASTA, no Java)
  * SnpEff        (prebuilt pvdb_* database)
  * builtin       (small Python codon annotator, no external tools)

Examples:
    python tools/variant_annotate.py --vcf test.vcf --acc NC_001497.2 \
        --annotation-dir ~/pvdb/ref_annotation --method bcftools -o test.csq.vcf
    python tools/variant_annotate.py --vcf test.vcf --db-id pvdb_caulimovirus-tessellobrassicae \
        --method snpeff --snpeff-jar ~/biosoft/snpEff/snpEff.jar \
        --snpeff-config ~/pvdb/snpeff/snpEff.config -o test.snpeff.vcf
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CODON = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L", "TCT": "S", "TCC": "S", "TCA": "S", "TCG": "S",
    "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*", "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W",
    "CTT": "L", "CTC": "L", "CTA": "L", "CTG": "L", "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q", "CGT": "R", "CGC": "R", "CGA": "R", "CGG": "R",
    "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M", "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T",
    "AAT": "N", "AAC": "N", "AAA": "K", "AAG": "K", "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V", "GCT": "A", "GCC": "A", "GCA": "A", "GCG": "A",
    "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E", "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}


def first_existing(*paths: str) -> str:
    for p in paths:
        if p and Path(os.path.expanduser(p)).exists():
            return str(Path(os.path.expanduser(p)))
    return os.path.expanduser(paths[0]) if paths else ""


def java_bin() -> str:
    return os.environ.get("PVDB_JAVA") or first_existing(
        "/opt/plant_virus_db/pvdb_annotation/jre21/bin/java", "java")


def revcomp(seq: str) -> str:
    comp = {"A": "T", "T": "A", "G": "C", "C": "G", "N": "N"}
    return "".join(comp.get(c, "N") for c in reversed(seq.upper()))


def translate(codon: str) -> str:
    return CODON.get(codon.upper(), "?")


def parse_fasta(path: Path) -> dict[str, str]:
    out, name, buf = {}, None, []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith(">"):
            if name:
                out[name] = "".join(buf).upper()
            name = line[1:].split()[0]
            buf = []
        elif line and name:
            buf.append(line)
    if name:
        out[name] = "".join(buf).upper()
    return out


def parse_cds(gff3: Path) -> list[dict]:
    rows = []
    for raw in gff3.read_text(encoding="utf-8").splitlines():
        if raw.startswith("#") or not raw.strip():
            continue
        p = raw.split("\t")
        if len(p) < 9 or p[2] != "CDS":
            continue
        attrs = {}
        for item in p[8].split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                attrs[k] = v
        try:
            start, end = int(p[3]), int(p[4])
        except ValueError:
            continue
        rows.append({"chrom": p[0], "start": start, "end": end,
                     "strand": "-" if p[6] == "-" else "+",
                     "product": attrs.get("product") or attrs.get("Name") or "CDS",
                     "protein_id": attrs.get("protein_id") or ""})
    return rows


def load_db(annotation_dir: Path, db_id: str = "", acc: str = "") -> dict:
    index = json.loads((annotation_dir / "index.json").read_text(encoding="utf-8"))
    for d in index.get("databases") or []:
        if db_id and d["db_id"] == db_id:
            return d
        if acc and any(c.get("acc") == acc for c in d.get("contigs") or []):
            return d
    raise SystemExit("annotation DB not found for db_id=%s acc=%s" % (db_id, acc))


def builtin_annotate(vcf: Path, db: dict) -> list[list[str]]:
    db_dir = Path(db["db_dir"])
    genomes = parse_fasta(db_dir / "sequences.fa")
    cds = parse_cds(db_dir / "genes.gff3")
    out = []
    for raw in vcf.read_text(encoding="utf-8").splitlines():
        if raw.startswith("#") or not raw.strip():
            continue
        p = raw.split("\t")
        if len(p) < 5:
            continue
        chrom, pos, ref, alt = p[0], int(p[1]), p[3].upper(), p[4].upper()
        genome = genomes.get(chrom)
        if not genome or len(ref) != 1 or len(alt) != 1:
            continue
        hits = []
        for c in cds:
            if c["chrom"] != chrom or not (c["start"] <= pos <= c["end"]):
                continue
            minus = c["strand"] == "-"
            off = (c["end"] - pos) if minus else (pos - c["start"])
            k = off // 3
            positions = ([c["end"] - 3 * k - 2, c["end"] - 3 * k - 1, c["end"] - 3 * k]
                         if minus else [c["start"] + 3 * k, c["start"] + 3 * k + 1, c["start"] + 3 * k + 2])
            if min(positions) < 1 or max(positions) > len(genome):
                continue
            ref_codon = "".join(genome[x - 1] for x in positions)
            if minus:
                ref_codon = revcomp(ref_codon)
            idx = 2 - off % 3 if minus else off % 3
            alt_base = revcomp(alt) if minus else alt
            alt_codon = ref_codon[:idx] + alt_base + ref_codon[idx + 1:]
            aa1, aa2 = translate(ref_codon), translate(alt_codon)
            if aa1 == aa2:
                cons = "synonymous_variant"
            elif aa2 == "*":
                cons = "stop_gained"
            elif aa1 == "*":
                cons = "stop_lost"
            elif k == 0 and aa1 == "M":
                cons = "start_lost"
            else:
                cons = "missense_variant"
            hits.append("%s|%s|%s|%s|%s" % (c["product"], ref_codon + ">" + alt_codon,
                                             aa1 + ">" + aa2, cons, c["protein_id"]))
        out.append([chrom, str(pos), ref, alt, ",".join(hits) or "intergenic"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vcf", required=True)
    ap.add_argument("--annotation-dir", default=first_existing(
        os.environ.get("PVDB_ANNOTATION_DIR", ""),
        "~/pvdb/ref_annotation", "/opt/plant_virus_db/pvdb_annotation/ref_annotation"))
    ap.add_argument("--db-id", default="")
    ap.add_argument("--acc", default="")
    ap.add_argument("--method", choices=["auto", "bcftools", "snpeff", "builtin"], default="auto")
    ap.add_argument("--bcftools", default=shutil.which("bcftools") or "bcftools")
    ap.add_argument("--snpEff-jar", dest="snpeff_jar", default=first_existing(
        os.environ.get("PVDB_SNPEFF_JAR", ""),
        "~/biosoft/snpEff/snpEff.jar", "/opt/plant_virus_db/pvdb_annotation/bin/snpEff.jar"))
    ap.add_argument("--snpEff-config", dest="snpeff_config", default=first_existing(
        os.environ.get("PVDB_SNPEFF_CONFIG", ""),
        "~/pvdb/snpeff/snpEff.config",
        "/opt/plant_virus_db/pvdb_annotation/snpeff/snpEff.config.local"))
    ap.add_argument("-o", "--out", default="")
    args = ap.parse_args()

    adir = Path(args.annotation_dir).expanduser()
    db = load_db(adir, args.db_id, args.acc)
    db["db_dir"] = str(adir / db["db_id"])
    method = args.method
    if method == "auto":
        # Prefer SnpEff when its jar is available: the system bcftools on 246
        # is 1.6, which is too old for the transcript: GFF3 dialect.
        method = "snpeff" if Path(os.path.expanduser(args.snpeff_jar)).exists() else "builtin"
    out = args.out or (str(Path(args.vcf).with_suffix("")) + "." + method + ".vcf")

    if method == "bcftools":
        cmd = [args.bcftools, "csq", "-f", os.path.join(db["db_dir"], "sequences.fa"),
               "-g", os.path.join(db["db_dir"], "genes.gff3"), "-Ov", args.vcf]
        with open(out, "w", encoding="utf-8") as fh:
            subprocess.run(cmd, stdout=fh, check=True)
        print("wrote", out)
        return 0

    if method == "snpeff":
        cfg = Path(args.snpeff_config).expanduser()
        if not cfg.exists():
            lines = ["data.dir = %s" % Path(os.path.expanduser("~/pvdb/snpeff/data"))]
            lines += ["%s.genome : %s" % (d, d) for d in [db["db_id"]]]
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = [java_bin(), "-jar", os.path.expanduser(args.snpeff_jar), "-c", str(cfg),
               "-noLog", "-noStats", db["db_id"], args.vcf]
        with open(out, "w", encoding="utf-8") as fh:
            subprocess.run(cmd, stdout=fh, check=True)
        print("wrote", out)
        return 0

    rows = builtin_annotate(Path(args.vcf), db)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("CHROM\tPOS\tREF\tALT\tPVDB_ANNOTATION\n")
        for row in rows:
            fh.write("\t".join(row) + "\n")
    print("wrote", out, "(%d variants)" % len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
