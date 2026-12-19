<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# tools — 分析工具

| 子模块 | 原目录 | 职责 |
| :--- | :--- | :--- |
| `virus_explorer/` | 3.virus_explorer | Dash 交互式数据浏览器（/explorer/） |
| `virus_primer/` | 4.virus_primer | 诊断引物五阶段流水线与 Web 服务（/primers/，含 LAMP） |
| `plant_insect/` | 8.plant-insect | 病毒-媒介-宿主关系库（/vector/） |
| `identify/` | 9.identify | 宏基因组分类器 Identify |
| `virus_photos/` | 10.virus_photos | 多源症状图库与采集管线（/photos/） |
| `antiviral_genes/` | 11.antiviral_genes | 抗病毒基因图谱（NLR/sRNA/UPS/miRNA） |
| `pamirdb/` | 12.pamirdb | PV-miRNA 靶标预测（/pamirdb/） |
| `onekp_virus/` | 13.onekp_virus | 1KP 转录组病毒 Dashboard |
| `rvpsd_structures/` | 14.rvpsd_structures | RVPSD 蛋白 3D 结构查看器（/structures3d/） |
| `uniprot_structures/` | 15.uniprot_plant_virus_structures | UniProt/代表基因组结构对账 Atlas |
| `fold_web/` | 16.fold_web | ColabFold 批量预测平台 |
| `homology_modeling/` | 18.homology_modeling | Modeller 同源建模批量流水线 |
| `coverage_audit/` | 20.coverage_audit | 全库覆盖审计与补充分层 |
| `agent_benchmark/` | 22.agent_benchmark | Agent 评测集与运行器 |
| `lucaprot/` | 25.lucaprot | LucaProt RdRP 判别 |
| `serratus_explorer/` | 26.serratus_explorer | Serratus SRA 植物病毒探索器 |
| `acvirus_plant/` | 27.acvirus_plant | ACVirus 植物病毒参考库对照实现 |
| `chemistry/` | 29.chemistry | 化学与活性层（/chem/） |
| `docking/` | 30.docking | 化合物 × 病毒蛋白分子对接 |
| `immunity_inducers/` | 32.immunity_inducers | 免疫诱导剂结构化层 |
| `mirna_targets/` | 33.mirna_targets | miRNA 靶标与宿主链 |
| `rna_structure/` | 36.rna_structure | RNA 二级结构层 |
| `symptom_differential/` | 38.symptom_differential | 宿主+症状→候选病毒鉴别 |
| `genome_maps/` | 41.genome_maps | 基因组圈图/线图（SVG） |
| `wasm_consensus/` | 42.wasm_consensus | 浏览器内共识序列生成（WASM） |
| `sdt_wasm/` | 43.sdt_wasm | SDT 序列分界工具（WASM/JS） |
| `phylo_synteny/` | 44.phylo_synteny | 进化树 + 基因组共线性查看器 |
| `taxablast/` | 45.taxablast | ICTV TaxaBLAST 接入 |
| `virus_globe/` | 48.virus_globe | 植物病毒 k-mer 3D 星图 |
| `marker_phylo/` | 49.marker_phylo | Marker 基因系统发育 |
| `sra_surveillance/` | 50.sra_surveillance | SRA 植物病毒监测 |
| `control_detection/` | 52.control_detection | 防治与检测层 |

各工具的数据位于 `data/modules/<模块名>/` 与 `data/site/`。

[返回项目首页](../../README.zh-CN.md) · [维护说明](../../docs/MAINTENANCE.zh-CN.md)
