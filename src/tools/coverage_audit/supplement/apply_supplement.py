#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/apply_supplement.py

把 staging 种子转成“可合并补丁”，但不覆盖主库。

输入：
  out/supplement/seed_culcrv_hosts.tsv
  out/supplement/seed_pepmv_genotypes.tsv
  out/supplement/ncbi_accessions.tsv
  out/supplement/taxid_isolate_map.tsv

输出：
  out/merge_patch/host_additions.tsv
  out/merge_patch/genotype_additions.tsv
  out/merge_patch/sequence_additions.tsv
  out/merge_patch/taxid_map.tsv
  out/merge_patch/MERGE_INSTRUCTIONS.md
  out/merge_patch/patch_summary.json
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
SUP = ROOT / "src/tools/coverage_audit" / "out" / "supplement"
OUT = ROOT / "src/tools/coverage_audit" / "out" / "merge_patch"
OUT.mkdir(parents=True, exist_ok=True)


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path, cols: list[str], rows: list[dict]):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def main():
    summary = {}

    # ---- host additions -------------------------------------------------
    seed_hosts = read_tsv(SUP / "seed_culcrv_hosts.tsv")
    existing_rows = read_tsv(ROOT / "data" / "site" / "host_analysis" / "virus_host_range.tsv")
    existing = set()
    for r in existing_rows:
        if r.get("Species") == "Begomovirus cucurbitae":
            for h in re.split(r"[,;]", r.get("Host_List") or r.get("Num_Hosts") or ""):
                if h.strip():
                    existing.add(norm(h))
    additions = [
        r for r in seed_hosts
        if norm(r.get("host", "")) not in existing
    ]
    write_tsv(OUT / "host_additions.tsv",
              ["species", "host", "host_status", "evidence", "reference", "note"],
              additions)
    summary["host_additions"] = len(additions)

    # ---- genotype additions --------------------------------------------
    geno = read_tsv(SUP / "seed_pepmv_genotypes.tsv")
    write_tsv(OUT / "genotype_additions.tsv",
              ["species", "genotype", "genotype_name", "reference_isolate",
               "accession", "confidence", "source", "note"],
              geno)
    summary["genotype_additions"] = len(geno)

    # ---- sequence additions --------------------------------------------
    # Only new accessions (compare base accession against Ref/Full tables)
    have = set()
    for rel in ["data/site/Plant_Virus_Ref.Info.tsv", "data/site/Plant_Virus_Full.Info.tsv"]:
        for r in read_tsv(ROOT / rel):
            acc = (r.get("Accession") or "").split(".")[0]
            if acc:
                have.add(acc)
    seq_rows = read_tsv(SUP / "ncbi_accessions.tsv")
    seq_add = [r for r in seq_rows if (r.get("accession") or "").split(".")[0] not in have]
    write_tsv(OUT / "sequence_additions.tsv",
              ["requested", "accession", "version", "definition", "organism", "taxid",
               "length", "topology", "molecule", "host", "geo", "collection_date",
               "isolate", "segment"],
              seq_add)
    summary["sequence_additions"] = len(seq_add)
    summary["sequence_already_present"] = len(seq_rows) - len(seq_add)

    # ---- taxid map ------------------------------------------------------
    tax = read_tsv(SUP / "taxid_isolate_map.tsv")
    write_tsv(OUT / "taxid_map.tsv",
              ["isolate_taxid", "isolate_name", "species_taxid", "species_name",
               "evidence", "source", "note"],
              tax)
    summary["taxid_map"] = len(tax)

    # ---- instructions ---------------------------------------------------
    md = f"""# Merge instructions

这些补丁 **没有** 写入生产数据；请先复核，再按下面顺序合并。

## 1. host additions

文件：`host_additions.tsv`（{len(additions)} 行）

- 目标表：`data/site/host_analysis/virus_host_range.tsv`
- 当前该表存在列名错位 + 列表截断（只保留前 10 个宿主）。
- 建议先修生成脚本，再合并这些宿主；合并时把 `host_status` / `evidence` / `reference` 写入新的证据字段，不要只写进 `Host_List`。
- 特别注意：`Phaseolus vulgaris`（snap bean）是 CuLCrV profile 文章的标题宿主，当前主库完全没有。

## 2. genotype additions

文件：`genotype_additions.tsv`（{len(geno)} 行）

- 目标：新增 `virus_genotype` 表（当前主库没有 genotype 字段）。
- 7 条 PepMV 类型均为 **candidate**，需要核对参考分离物与 accession 的对应关系后再标为 confirmed。
- 建议字段：`species, genotype, genotype_name, reference_isolate, accession, confidence, source, note`。

## 3. sequence additions

文件：`sequence_additions.tsv`（{len(seq_add)} 行）

- 新登录号：AF256200.4、AF327559.1（CuLCrV，taxid 223261）。
- 合并前先把 `taxid_isolate_map.tsv` 的 223261→134681 映射应用到流水线，否则下次重建仍会丢。
- FASTA 见 `../supplement/ncbi_accessions.fasta`。

## 4. taxid map

文件：`taxid_map.tsv`（{len(tax)} 行）

- 223261 → 134681（CuLCrV Arizona isolate）
- 3433856 → 112229（PepMV new taxid）
- 建议写入流水线的 `taxid_alias.tsv`，在 C4/建库前统一折叠。

## 5. 不要做的事

- 不要直接把 `literature` / `DPV review_text` 候选断言标成 confirmed。
- 不要把 `in_silico_design` 引物标成“已验证 assay”。
- 不要用 `Host_List` 的 10 个宿主代表完整宿主范围；数量以 `Host_Range` 为准，完整列表需回源。
"""
    (OUT / "MERGE_INSTRUCTIONS.md").write_text(md, encoding="utf-8")
    (OUT / "patch_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"[write] {OUT}")


if __name__ == "__main__":
    main()
