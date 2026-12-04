# -*- coding: utf-8 -*-
"""用 EBI SIFTS 全量映射表（pdb_chain_uniprot.tsv.gz）反查植物病毒蛋白的 PDB 结构，
补齐 UniProt 交叉引用滞后漏掉的部分。

输入：MODULE/plant_virus_uniprot_full.tsv（6,803 accession）
      MODULE/pdb_chain_uniprot.tsv.gz（SIFTS 2026-09-27，PDB 39.26 / UniProt 2026.03）
产出：MODULE/unique_pdb_ids_all.txt   # UniProt xref ∪ SIFTS 反查（下载总清单）
      MODULE/pdb_links_sifts.tsv      # SIFTS 联表结果（PDB 链级）
对比：unique_pdb_ids.txt = UniProt xref 253 个（基线）

之后运行 `python uniprot_structure_fetch.py pdb` 会按 unique_pdb_ids_all.txt 之外的
增量自动续跑（该脚本仍以 build_lists 产出的 xref 列表为准，故增量下载在本脚本内完成）。
"""
import csv
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniprot_structure_fetch import MODULE, run_pdb, log

SIFTS_GZ = MODULE / "pdb_chain_uniprot.tsv.gz"


def main():
    accs = {r["Entry"] for r in csv.DictReader(
        open(MODULE / "plant_virus_uniprot_full.tsv", encoding="utf-8"), delimiter="\t")}
    log(f"accessions: {len(accs)}")

    xref_ids = [l.strip() for l in open(MODULE / "unique_pdb_ids.txt", encoding="utf-8") if l.strip()]
    xref_set = set(xref_ids)

    rows = []
    sifts_ids = set()
    with gzip.open(SIFTS_GZ, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("#") or line.startswith("PDB\t"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 3:
                continue
            if p[2] in accs:
                pid = p[0].upper()
                sifts_ids.add(pid)
                rows.append({"pdb": pid, "chain": p[1], "accession": p[2],
                             "sp_beg": p[7] if len(p) > 7 else "", "sp_end": p[8] if len(p) > 8 else ""})
    log(f"SIFTS hit: {len(rows)} chain rows, {len(sifts_ids)} unique PDB entries")

    with open(MODULE / "pdb_links_sifts.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["pdb", "chain", "accession", "sp_beg", "sp_end"], delimiter="\t")
        w.writeheader(); w.writerows(rows)

    union = sorted(xref_set | sifts_ids)
    delta = sorted(sifts_ids - xref_set)
    with open(MODULE / "unique_pdb_ids_all.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(union) + "\n")
    with open(MODULE / "unique_pdb_ids_sifts_delta.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(delta) + "\n")
    log(f"union {len(union)} = xref {len(xref_set)} + sifts-only {len(delta)}")

    if "--download" in sys.argv:
        log(f"downloading delta {len(delta)} (manifest 覆盖 union {len(union)})...")
        run_pdb(union)


if __name__ == "__main__":
    main()
