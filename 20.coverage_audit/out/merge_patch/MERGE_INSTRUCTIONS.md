# Merge instructions

这些补丁 **没有** 写入生产数据；请先复核，再按下面顺序合并。

## 1. host additions

文件：`host_additions.tsv`（10 行）

- 目标表：`docs/data/host_analysis/virus_host_range.tsv`
- 当前该表存在列名错位 + 列表截断（只保留前 10 个宿主）。
- 建议先修生成脚本，再合并这些宿主；合并时把 `host_status` / `evidence` / `reference` 写入新的证据字段，不要只写进 `Host_List`。
- 特别注意：`Phaseolus vulgaris`（snap bean）是 CuLCrV profile 文章的标题宿主，当前主库完全没有。

## 2. genotype additions

文件：`genotype_additions.tsv`（7 行）

- 目标：新增 `virus_genotype` 表（当前主库没有 genotype 字段）。
- 7 条 PepMV 类型均为 **candidate**，需要核对参考分离物与 accession 的对应关系后再标为 confirmed。
- 建议字段：`species, genotype, genotype_name, reference_isolate, accession, confidence, source, note`。

## 3. sequence additions

文件：`sequence_additions.tsv`（2 行）

- 新登录号：AF256200.4、AF327559.1（CuLCrV，taxid 223261）。
- 合并前先把 `taxid_isolate_map.tsv` 的 223261→134681 映射应用到流水线，否则下次重建仍会丢。
- FASTA 见 `../supplement/ncbi_accessions.fasta`。

## 4. taxid map

文件：`taxid_map.tsv`（2 行）

- 223261 → 134681（CuLCrV Arizona isolate）
- 3433856 → 112229（PepMV new taxid）
- 建议写入流水线的 `taxid_alias.tsv`，在 C4/建库前统一折叠。

## 5. 不要做的事

- 不要直接把 `literature` / `DPV review_text` 候选断言标成 confirmed。
- 不要把 `in_silico_design` 引物标成“已验证 assay”。
- 不要用 `Host_List` 的 10 个宿主代表完整宿主范围；数量以 `Host_Range` 为准，完整列表需回源。
