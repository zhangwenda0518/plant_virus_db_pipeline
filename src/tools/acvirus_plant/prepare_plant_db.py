#!/usr/bin/env python3
"""为 ACVirus 准备植物病毒参考库（custom 模式）。

输入：
  analysis/acvirus_plant/db/taxa_genome.tsv     genome -> family/genus/species（7,309 条）
  src/db_builder/orf_annotation/static_data/reference_genomes.fna
输出（默认 D:/tmp/acvirus_db）：
  taxa.txt         Family,Genus,Species,Accession
  all_virus.fna    仅保留参考库基因组，header 保持原 accession（带版本）

用法：
  python src/tools/acvirus_plant/prepare_plant_db.py [--outdir D:/tmp/acvirus_db]
"""
import argparse
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
TAXA = os.path.join(ROOT, "data/analysis", "acvirus_plant", "db", "taxa_genome.tsv")
GENOMES = os.path.join(ROOT, "src/db_builder/orf_annotation", "static_data", "reference_genomes.fna")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="D:/tmp/acvirus_db")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    rows = list(csv.DictReader(open(TAXA, encoding="utf-8"), delimiter="\t"))
    keep = {r["genome"] for r in rows}
    with open(os.path.join(args.outdir, "taxa.txt"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Family", "Genus", "Species", "Accession"])
        for r in rows:
            w.writerow([r["family"], r["genus"], r["species"], r["genome"]])

    written = 0
    out_fna = os.path.join(args.outdir, "all_virus.fna")
    with open(out_fna, "w", encoding="utf-8") as out:
        write = False
        for line in open(GENOMES, encoding="utf-8"):
            if line.startswith(">"):
                acc = line[1:].split()[0]
                write = acc in keep
                if write:
                    written += 1
            if write:
                out.write(line)

    print(f"taxa rows {len(rows)}  genomes written {written}  -> {args.outdir}")


if __name__ == "__main__":
    main()
