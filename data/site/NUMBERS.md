# 数字事实表 · 当前候选 2026-12-17-rc2（HOLD）

> RC2 的表格、覆盖和证据汇总与 RC1 一致；清单所列源文件中仅 DATA_VERSION 摘要不同。冻结版日期 2026-12-07 不等于候选版日期。以 [本次清单](../../src/web/site/release/2026-12-17-rc2/manifest.json) 及 [字段定义](../../src/web/site/numbers.html#edition-contract) 为本次审核依据。下方保留历史 RC1 清点记录，切勿将候选统计当作正式发布。

## 数字事实表（2026-12-17-rc1 本地编辑清点复核；原由 `scripts/import_inducer_compounds.py` + 本表人工复核生成；勿手改数值，改数据后重算）

生成时间：2026-12-17（本地复核；冻结发布版本日期 VERSION=2026-12-07；2026-12-17-rc1 为候选清点，非正式发布）

> 数据来源：当前本地文件逐行实测（`docs/data/Plant_Virus_Ref.Info.tsv` / `.fasta`、`Plant_Virus_Ref.nr.*`、`Plant_Virus_Ref.species_rep.*`、`Plant_Virus_Full.Info.tsv` / `.fasta`；`coverage_*`、`evidence*`、`unified_gallery.json`、`VMR_MSL41.txt`），与 `docs/release/2026-12-17-rc1/counts.tsv` 及 `manifest.json` 一致（15 个源文件 SHA256 全部验证通过）。
> RC1 仍为候选清点（`Local editorial inventory, not a released dataset`），未关闭 HOLD：Ref/Full ordered identifier check failed；prior accession map rows mismatch；prior duplicate audit input/output counts mismatch。旧 `Plant_Virus_Ref.accession_map.tsv`、`Plant_Virus_Ref.duplicates.tsv`、`Plant_Virus_Ref.nr.audit.json` 为先前清点遗留产物，不用于 RC1 计数。详见 `publication/webserver-study/Release_gate.md`。
| 键 | 值 | 来源 | 产物时间 |
|---|---|---|---|
| `ref_records` | 8798 | `docs/data/Plant_Virus_Ref.Info.tsv` | 2026-12-17 |
| `ref_fasta_seqs` | 8798 | `docs/data/Plant_Virus_Ref.fasta` | 2026-12-17 |
| `ref_unique_sequences` | 8589 | `docs/data/Plant_Virus_Ref.fasta`（序列 md5 去重；与 Info.tsv `Sequence_MD5` 去重一致） | 2026-12-17 |
| `ref_duplicate_groups` | 190 | `docs/data/Plant_Virus_Ref.Info.tsv` `Sequence_MD5` 去重（当前实测；旧 duplicates.tsv 的 193 组属先前清点，RC1 排除） | 2026-12-17 |
| `ref_duplicate_group_records` | 399 | 同上（当前实测重复组内记录总数；旧审计 405 不用于 RC1） | 2026-12-17 |
| `ref_redundant_records` | 209 | 同上（= 8,798 − 8,589；旧审计 212 不用于 RC1） | 2026-12-17 |
| `ref_nr_records` | 8567 | `docs/data/Plant_Virus_Ref.nr.Info.tsv`（非冗余层） | 2026-12-17 |
| `ref_nr_fasta_seqs` | 8567 | `docs/data/Plant_Virus_Ref.nr.fasta` | 2026-12-17 |
| `ref_nr_taxids` | 6544 | `docs/data/Plant_Virus_Ref.nr.Info.tsv` | 2026-12-17 |
| `ref_nr_species_ictv` | 5183 | 同上，`Species_ICTV` 去重标签 | 2026-12-17 |
| `ref_nr_msl41_species` | 2607 | 同上，`Species_ICTV` ∩ VMR MSL41 | 2026-12-17 |
| `ref_nr_strict_plant_cover_num` | 2603 | 同上，MSL41 植物宿主物种 ∩ NR 层（分母 2,782） | 2026-12-17 |
| `ref_species_rep_records` | 7083 | `docs/data/Plant_Virus_Ref.species_rep.Info.tsv`（每物种每节段 1 条） | 2026-12-17 |
| `ref_species_rep_species` | 5166 | `docs/data/Plant_Virus_Ref.species_rep.Info.tsv`，`Species_ICTV` 去重标签（RC1 counts.tsv species_labels=5166） | 2026-12-17 |
| `ref_species_rep_species_key` | 5148 | 同上，物种键去重（`Species_Canonical` 规范名优先，回退 `Species_ICTV`；`species_key` 名称分量去重） | 2026-12-17 |
| `ref_nonplant_records` | 4 | `docs/data/Plant_Virus_Ref.Info.tsv`（`Plant_Scope=0` / `Host_Scope=nonplant`） | 2026-12-17 |
| `ref_fasta_versionless_headers` | 246 | FASTA header 无版本后缀，已由 accession_map 解析 | 2026-12-17 |
| `ref_metadata_versionless_accessions` | 62 | 元数据 accession 无版本后缀（`Accession_Versioned=0`） | 2026-12-17 |
| `ref_plant_scope_records` | 8794 | 参考层记录数减非植物记录（`Plant_Scope=1` 实测 8,794） | 2026-12-17 |
| `ref_taxids` | 6694 | `docs/data/Plant_Virus_Ref.Info.tsv` | 2026-12-17 |
| `ref_species_ictv` | 5216 | `Species_ICTV` 去重标签（含工作名，非 ICTV 物种数） | 2026-12-17 |
| `ref_msl41_species` | 2693 | `Species_ICTV` ∩ VMR MSL41（`docs/data/VMR_MSL41.txt` 唯一 `Species` 17,554） | 2026-12-17 |
| `ref_strict_plant_cover_num` | 2689 | MSL41 植物宿主物种 ∩ 参考层标签（`Host source` 含 plants，2,782 种） | 2026-12-17 |
| `ref_strict_plant_cover_pct` | 96.7% | 2689 / 2782 = 96.7% | 2026-12-17 |
| `ref_strict_plant_cover_den` | 2782 | VMR MSL41 `Host source` 含 plants 物种数 | 2026-12-17 |
| `ref_canonical` | 5113 | `Species_Canonical` 去重（82 行为空） | 2026-12-17 |
| `ref_canonical_empty` | 82 | `Species_Canonical` 空值数 | 2026-12-17 |
| `full_records` | 213194 | `docs/data/Plant_Virus_Full.Info.tsv`（元数据行；FASTA header=213,195，ordered check HOLD） | 2026-12-17 |
| `full_fasta_headers` | 213195 | `docs/data/Plant_Virus_Full.fasta`（SHA256 与 RC1 manifest 一致） | 2026-12-17 |
| `full_species_ictv` | 5453 | `docs/data/Plant_Virus_Full.Info.tsv`，`Species_ICTV` 去重标签 | 2026-12-17 |
| `full_taxids` | 6845 | `docs/data/Plant_Virus_Full.Info.tsv`，`Taxid` 去重 | 2026-12-17 |
| `coverage_entries` | 5058 | `docs/data/coverage_matrix.json`（RC1 manifest） | 2026-12-17 |
| `coverage_plant_scope` | 4928 | `docs/data/coverage_summary.json` `plant_scope_true` | 2026-12-17 |
| `evidence_entries` | 793 | `docs/data/evidence.json` / `evidence_summary.json`（beta） | 2026-12-17 |
| `photos` | 7820 | `docs/data/unified_gallery.json` | 2026-12-17 |
| `photos_doi` | 1242 | `unified_gallery.json` 中 `doi` 非空 | 2026-12-17 |
| `photos_license` | 4613 | `unified_gallery.json` 中 `license` 非空 | 2026-12-17 |
| `primer_rows` | 103642 | `docs/data/primers/primer_reference.tsv` | 2026-06-30 |
| `primer_pairs` | 83830 | 同表按 (Species,Fwd,Rev) 去重 | 2026-12-06 |
| `primer_species` | 4789 | 同表 Species 去重 | 2026-12-06 |
| `compounds` | 1697 | `docs/data/compound_index.json`（1,670 chemical + 27 inducer） | 2026-12-06 |
| `compound_virus_links` | 2082 | `compound_index.json` 中 `viruses` 条目总数 | 2026-12-06 |
| `compound_viruses` | 410 | `compound_index.json` 中唯一病毒名 | 2026-12-06 |
| `pubchem_structures` | 392 | `compound_index.json` 中 `pubchem_cid` 非空 | 2026-12-06 |
| `rvpsd_models` | 48795 | `14.rvpsd_structures/webapp/data/structures_index.json` | 2026-10-11 |
| `rvpsd_species` | 4224 | 同索引 `count_species` | 2026-10-11 |
| `structure_best_models` | 13885 | `structures_best.json` `count_models` | 2026-12-20 |
| `structure_best_species` | 4224 | 同文件 `count_species` | 2026-12-20 |
| `atlas_proteins` | 21175 | `15.uniprot_plant_virus_structures/webapp/data/stats.json`（各已注释参考节段，按蛋白登录号去重） | 2026-12-20 |
| `atlas_species` | 4517 | 同文件 `species`（已索引蛋白的名称标签） | 2026-12-20 |
| `atlas_proteins_with_model` | 13885 | 同文件 `own`（结构库有可用文件） | 2026-12-20 |
| `atlas_proteins_no_model` | 7290 | 同文件 `none` | 2026-12-20 |
| `vector_triplet_rows` | 2092 | `8.plant-insect/virus_vector_host.tsv` | 2026-12-06 |
| `vector_vh_viruses` | 682 | 同表 `Virus Name` 去重 | 2026-12-06 |
| `vector_union_viruses` | 1910 | VH ∪ WUR `wur_virus_full.tsv` 病毒名 | 2026-12-06 |
| `vector_unique_triplets` | 1768 | TSV 按 (virus, vector, host) 去重 | 2026-12-06 |
| `vector_merged_relationships` | 1795 | `8.plant-insect/virus_vector_merged.json` | 2026-12-06 |
| `control_records` | 7649 | `52.control_detection/data/control_index_v2.json` | 2026-11-03 |
| `control_relations` | 3048 | `docs/data/control_strategies.json` `summary.relations` | 2026-11-25 |
| `control_viruses` | 1284 | 同文件 `summary.viruses` | 2026-11-25 |
| `control_substantive_quotes` | 684 | 7,649 中非 design / 非 keyword 的引文 | 2026-12-06 |
| `literature_master` | 33325 | `7.literature_tracker/data/papers.json` | 2026-10-16 |
| `literature_curated` | 6525 | `7.literature_tracker/web/data/data.json` | 2026-12-06 |
| `disease_entities` | 379 | `31.disease_entities/data/disease_index_curated_v5.json` | 2026-12-06 |
| `disease_links` | 512 | 同文件 `stats.curated_links` | 2026-12-06 |
| `nlrs` | 415 | `11.antiviral_genes/data/RefPlantNLR_*AA.fasta` | 2026-12-06 |
| `srna_genes` | 11780 | `11.antiviral_genes/data/all_genes_classified.json` | 2026-12-06 |
| `ups_genes` | 3996 | 同文件 UPS 分类 | 2026-12-06 |
| `mirna_sequences` | 83166 | `11.antiviral_genes/data/miRNA_final_stats.json` | 2026-12-06 |
| `mirna_core` | 14314 | `12.pamirdb/data/predictions_v7_annotated.json` 核心过滤 | 2026-12-06 |
| `mirna_total` | 218466 | 同文件全量 | 2026-12-06 |
| `eve_loci` | 150136 | `docs/eve/data/eve_landscape.json` | 2026-12-06 |
| `eve_host_families` | 284 | 同文件 | 2026-12-06 |
| `onekp_screened` | 1341 | `docs/data/platform_stats.json` | 2026-12-03 |
| `virus_host_pairs` | 15657 | `docs/data/host_tree.json` `n_virus_links` | 2026-12-06 |
| `virus_hosts` | 3260 | 同文件 `n_hosts` | 2026-12-06 |
| `virus_host_families` | 236 | 同文件 `n_families` | 2026-12-06 |
| `qpd_taxa` | 808 | `docs/data/qpd_virus_taxa.json` | 2026-12-06 |
| `qpd_countries` | 231 | `docs/data/qpd_countries.json` | 2026-12-06 |
| `qpd_files` | 84 | 同文件 `n_with_files` | 2026-12-06 |
| `quarantine_entries` | 1954 | `34.quarantine_registry` statuses | 2026-12-06 |
| `quarantine_jurisdictions` | 33 | 同模块 | 2026-12-06 |

> 口径红线：
> 1. `ref_species_ictv=5,216` 是参考层 `Species_ICTV` 去重标签数（含 MSL41 正式种与工作/NCBI 名），不是 ICTV 物种数；`ref_msl41_species=2,693`，严格植物覆盖 `2,689 / 2,782 = 96.7%`。
> 2. `ref_records=8,798` 为当前父集元数据行 / FASTA header 计数；当前 exact-md5 实测唯一序列 `ref_unique_sequences=8,589`（190 组 / 399 行 / 209 条冗余）。发布网页与主下载使用 `ref_nr_records=8,567` 非冗余层（其 FASTA 8,567 headers、6,544 TaxID、5,183 Species_ICTV 标签、2,607 MSL41 物种；严格植物覆盖 2,603/2,782=93.6%）。父集保留旧 `Duplicate_Group`(193 标签/402 行)/`Duplicate_Of`(212 行) 标注供溯源，但该旧审计与旧 accession map（8,787 行）描述不同清点，RC1 已排除；不得把 8,798−8,567 当作已验证重复数。4 条非植物宿主以 `Plant_Scope=0` 标记。
> 3. `primer_rows=103,642` 是设计行数；`primer_pairs=83,830` 是按 (Species,Fwd,Rev) 去重后的对数，二者不可互换。
> 4. `photos=7,820` 是当前图库记录数（RC1 recount）；1,242 条有 DOI 字段，4,613 条有 license 字段，字段存在不代表授权已核实。
> 5. `compounds=1,697` = 1,670 chemical + 27 inducer；`compound_virus_links=2,082`。
> 6. 按蛋白登录号去重，纳入各参考记录中已有注释的节段。不同登录号可能对应相同序列。图谱共 21,175 个蛋白、4,517 个物种标签。3D 结构库收录其中 13,885 个蛋白（65.6%），覆盖 4,224 个物种。7,290 个蛋白暂无可核实文件，其中 1 条待核实。结构库每个有模型的蛋白只展示一个文件，多个来源不重复计数。原始归档独立统计：48,795 条模型记录、4,224 个物种（含片段），不与图谱相加。
> 7. `Ref.nr` 与 `Ref.species_rep` 有序标识检查通过；`Ref`（308 unmatched headers / 308 unmatched metadata rows）与 `Full`（1,982 unmatched headers / 1,981 unmatched metadata rows，1 个 metadata ID 重复）未通过，RC1 仅作候选清点，不是干净发布数据集。
