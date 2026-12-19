# PhageScope 2.0 / PhaBOX2 / PhageAgent-MCP 审读与 PVDB 借鉴清单

> 审读日期：2026-12-18
> 材料：
> - 论文 `PhageScope2.pdf`（NAR 2026, gkag1226, doi:10.1093/nar/gkag1226，Database issue；CityU，Shuaicheng Li 组）
> - 论文 `PhaBOX2.pdf`（NAR 2026, 54:W169–W176, gkag382, doi:10.1093/nar/gkag382，Web Server issue；CityU/CUHK，Yanni Sun / Jiayu Shang 组）
> - 源码/文档仓库：`deepomicslab/PhageScope`、`yiyabo/phageagent-mcp`、`KennthShang/PhaBOX`（已浅克隆到 `.cache/ref_repos/`，日期 2026-12-18）
> 关联旧文：`PHABOX_SITE_REVIEW_20261217.md`（PhaBOX 站点逐页拆解；其中 `/analyze/`、参数 schema、Output Formats、`/examples/`、`/help/implementation.html` 等当时建议现已基本落地，本文不重复）

---

## 0. 先说结论

1. **三份材料对我们最有价值的不是"再抄一个功能"，而是三块我们当前还缺的"数据产品层"**：
   - **PhageScope 2.0 的蛋白家族层（family page）+ 结构整合/结构搜索**：它用 `MMseqs2 linclust 50%/30% + 80% coverage` 把 1.31 亿蛋白压成 1,261 万 family / 1,557 万 subfamily，然后以"家族"为实体聚合功能注释、基因邻域/共线性、结构、结构搜索（Foldseek + ProstT5）和序列→结构相似性预测（TM-Vec）。我们已经有 17/24/23/14/15/18/26/41/44 这些**原料**，但没有面向用户的**家族实体页 + 结构搜索入口**——这是最像 NAR Database issue 卖点、也最容易补的缺口。
   - **PALACE 式"从 reads 恢复病毒 contig → 注释"的读长入口**：我们已有 SRA 监测（13）、metabuli（9）、taxablast（45）、wasm-consensus（42）和 ORF 注释的细胞器/污染模式（24 organelle_mode），但它们是分散工具；把"上传 reads/contigs → 组装/回收 → 植物病毒筛查 → 共识 → ORF/宿主/进化"编排成一条链，是植物病毒诊断用户真正会用的入口。
   - **PhageAgent-MCP 的"面向 AI Agent 的托管服务契约"**：远端 Streamable-HTTP MCP + 个人令牌（90 天过期、可吊销）+ 每日字节配额 + 统一 `provenance/snapshot/retrieved_at/limits/truncated/notes(null≠0)` 信封 + `invalid_arguments` 错误码 + CI 校验 `tools/list ↔ 文档工具表` + Claude Code/Codex/Hermes 插件与官方 MCP Registry 分发。我们的 `19.api_gateway/mcp_server.py` 已有 20 个工具、6 资源、3 prompt，但以 stdio 为主、缺令牌配额/统一信封/对外分发；照这个补一遍，等于多一个免费分发渠道和可写进论文的"agent-native database"亮点。
2. **PhaBOX2 的"glass-box"证据链、置信门控、污染/宿主区段切除、vOTU（物种/属）聚类、marker 基因树、混合蛋白注释阈值**，大多是"方法学与结果呈现规范"，不需要新模型；其中**污染检测（切除宿主区段）**和**按属特异分界阈值的聚类**是植物病毒场景下可以直接升级为差异化的两点（植物病毒有 ICTV 属特异性种/属分界标准，可做得比噬菌体 95% ANI 一刀切更严谨）。
3. **不需要抄的**：PhageScope 的 Django + PostgreSQL + Vue 3 技术栈（其 GitHub 仓只有教程/图，没有服务端源码）；PhaBOX 的 GPL-3.0 代码（许可会传染，只借设计/文档/阈值口径）；噬菌体专属概念（lifestyle lytic/lysogenic、Caudoviricetes 5 marker、95% ANI vOTU 默认值）不能直接套到植物病毒（RNA/DNA、分节段、病毒/类病毒/卫星、ICTV 属特异分界）。
4. **对论文最直接的帮助**：PhageScope 2.0 给了 NAR Database 审稿人一套现成的"该报什么数字"模板——family/subfamily 数、注释覆盖度与一致性、singleton 比例、混合注释家族数、结构覆盖率（蛋白/家族/非单例家族三档）、mapped vs annotated 分离、vOTU 稳健性（循环置换/与 CheckV-MGV 的 ARI）、URL/ID 稳定性。我们只要把自家的家族层和结构搜索做出来，就能按同一套表格/图给出**可横向比较的 Results**，并自然形成"植物病毒版"的差异化叙事。

---

## 1. 三份材料分别提供了什么

### 1.1 PhageScope 2.0（论文 + 仓库）

| 维度 | 事实（来自论文 2026-12-18 版） |
|---|---|
| 规模 | 26 个来源（14 旧 + 12 新环境/宏基因组）；2,576,925 条序列 = 1,350,636 注释记录 + 1,226,289 映射到代表；可检索记录 +194.9%，注释记录 +54.6% |
| 蛋白/家族 | 注释记录 71,971,209 蛋白 + 映射序列 59,538,098 蛋白 = 131,509,307 条；去重后 130,061,523 个家族成员 ID；12,610,425 family / 15,570,596 subfamily；subfamily=50% aa id，family=30% id（代表间），均 80% target coverage，MMseqs2 linclust；singleton family 48.3%；1,131,260 个家族"部分成员有功能注释、部分没有"；4,577,813 个家族全由映射序列蛋白组成（无功能注释） |
| 功能注释覆盖 | 注释记录蛋白中 44,440,909（61.7%）有功能注释（product description/功能类/KO/Pfam）；功能类别由 product description 关键词映射 |
| 结构 | 58,314,540 个蛋白有结构（占 130,061,523 蛋白 44.8%）；76.4% 的蛋白属于"至少有一个结构"的家族；非单例家族中 33.6% 至少一个成员有结构；来源：ESMFold、BFVD、MetaVR、VAD、GMPS、PhaRBP、Phold DB、Viro3D、PDB；默认结构优先级：实验 > AF3 > AF2 > ColabFold > ESMFold > Modeller，Cα-only 仅当无全原子并显式标注；无预计算者可请求 ESMFold/Boltz-2 |
| 结构搜索 | Foldseek v10（E≤1e-3）对"每个非单例家族取一个全原子代表结构"的库；序列查询用 ProstT5 转 3Di；结构查询额外报 qTM/tTM/LDDT；200 个家族的非代表成员 ESMFold 查询中 144 个 top hit 为同家族或同 fold（qTM≥0.5） |
| 序列→结构相似性 | TM-Vec 从序列 embedding 预测对 UniProtKB/Swiss-Prot 的 TM-score，可选 DeepBLAST 比对 |
| 基因组聚类 | vOTU 按 MIUViG：vclust v1.3.1 LZ-ANI ≥95% ANI、≥85% AF（较短基因组）+ Leiden → 607,395 vOTU；另 MMseqs2 90% nt id / 75% cov 成 subcluster，代表间 50% id / 75% cov 成 cluster（567,556 cluster / 776,343 subcluster）；用 1000 条 RefSeq 噬菌体做循环置换拷贝测试：vclust 1000/1000 与原聚一起，MMseqs2 仅 174；10,923 条分离株上与 CheckV/MGV 的 blastn 方法 ARI 0.92 → 推荐 vOTU 作为物种级分组 |
| 读长流程 | PALACE：双端 reads 质控/组装 → 从组装图路径恢复候选噬菌体基因组 → viralVerify 分类 + CheckV 质量评估 → 进入同一套注释/比较模块 |
| 预测交叉核对 | CHERRY（宿主）、PhaTYP（生活方式）、PhaGCN（分类）在线预测结果与已存注释并列显示，冲突高亮；并明确提醒"一致可能因为共享预测器/参考，不等同统计验证" |
| 质量口径 | CheckV 评估 11 个新来源，MetaVR 保留来源标签；**注释状态与基因组质量独立**（低质量也可被注释） |
| 工程 | Django + PostgreSQL + TypeScript/Vue 3；web + API + 按来源下载（元数据/FASTA/GFF）；v1 URL/ID 保持稳定；mapped 下载索引 1,222,788 条，其中 1,218,597（99.4%）可取 FASTA |
| 仓库实况 | `deepomicslab/PhageScope` 仅 README + Figures + `Tutorial/`（DB/Ana/Vis 文档与图），**无服务端/流水线源码**；LICENSE 为 MIT（文档仓） |

### 1.2 PhaBOX2（论文 + 仓库）

| 维度 | 事实 |
|---|---|
| 定位 | 从噬菌体专用 → 全病毒（原核/古菌/真核 DNA 病毒、NCLDV、RNA 病毒）；"glass-box"：alignment 特征 + ML，同时给中间证据 |
| 识别 | PhaMer 在 NCBI Viral RefSeq 上重训；DNA 病毒用序列组成+基因排列 Transformer，RNA 病毒用蛋白比对到 RefSeq |
| 质控/污染 | 内置 marker DB（细菌/古菌/前噬菌体特征）；先注释基因再滑窗找 viral/host 断点，输出切除宿主区段后的高质量病毒序列与质量分级（high/medium/low） |
| 聚类 | vOTU：物种级 BLASTN 全对全，≥95% ANI 且 ≥85% AF；属级蛋白共享网络：DIAMOND E<1e-5，AAI≥75% 且（≥80% 基因共享 或 ≥20 共享基因），MCL；与 ICTV 属级分类同质性 ~95.5% |
| 分类 | PhaGCN 全 lineage（superkingdom→species）；未分类序列用同一 AAI 网络聚类成 "Candidate Genus Clusters"（簇大小>1 给唯一编号） |
| 系统发育 | Caudoviricetes 专用：从 77 个候选里筛出 5 个核心 marker（terminase large subunit、portal、major head、baseplate、endolysin），标准：属内 ≥85% id 且 ≥85% cov；≥75% 已知 Caudoviricetes 基因组存在；输出拼接 MSA（MAFFT），本地版可 FastTree 建树 |
| 宿主 | CHERRY 多信号（CRISPR、tRNA、前噬菌体同源、k-mer、序列相似）+ 权重优化；每条预测给具体证据（某 CRISPR hit/tRNA match）；输出完整宿主 lineage 且兼容 GTDB；支持用户 MAG（本地版）；真核/RNA 病毒仅参考同源推断，并明确提示 RNA 病毒宿主预测仍困难 |
| 生活方式 | PhaTYP 更新库；与 taxonomy 联动，仅对标记为 Prokaryotic Viruses 的序列建议跑 |
| 蛋白注释 | 混合：比对命中（query/ref coverage 均 >50%，E<1e-5）用最佳 hit；未达阈值用 PhaVIP（CGR + ViT）给功能类 |
| 输出分层 | ①标准表（`*_prediction.tsv`、`final_prediction_summary.tsv`）②交互可视化（可排序/搜索表、饼图、contig 蛋白注释图、前噬菌体区段图）③原始中间文件（`*_supplementary/`：alignment_results.tab、gene_annotation.tsv、network edges/nodes、marker MSA 等） |
| 性能与门限 | 默认拒绝 <3000 bp 或无显著蛋白比对的序列并给 warning（可调）；112 核 vs 8 核，~80% 提速，200MB 输入 10–15 分钟端到端；基准：完整基因组识别 F1=0.98（非病毒错误率<0.02%）、属级分类 F1=0.90、宿主种级 0.77（原核）/0.71（真核 DNA）、科级 0.90/0.94、lifestyle 0.98；按 RefSeq 发布日期切分（2022 前训练，4,062 条留出，片段化 1–10 kb 测试） |
| 工程 | Flask web（线程池+SQLite 队列），结果页先文件树再 Visualize；Bioconda 本地版 + Docker（quay.io）；Wiki 参数/输出文档；v2.2 数据库更新至 NCBI Taxonomy 2026-03 |
| 仓库实况 | `KennthShang/PhaBOX` 是真实源码（~3.9k 行 Python `src/phabox2/*.py` + models + scripts + `ICTV_challenge/` 复现包 + 5.6MB `example_contigs.fa`）；外部依赖通过 shell 调用（prodigal-gv、DIAMOND、BLASTN、MCL、MAFFT、FastTree、CRT/ARAGORN 等）；LICENSE **GPL-3.0**（注意：网页曾写 Academic Free License，以仓库为准） |

### 1.3 PhageAgent-MCP（仓库 = 接入文档/插件/注册表，服务端私有）

- 远端 MCP：`https://phageagent.deepomics.org/mcp`（Streamable HTTP），`Authorization: Bearer gpsk_...` 个人令牌；注册/登录后创建，90 天过期、可吊销、可列举/删除（`/phagescope-mcp/tokens`）。
- 21 个工具：13 个只读数据工具（`catalog_overview`、`search_phages`、`cohort_report`、`aggregate_phages`、`get_phage`、`get_sequence`、`search_proteins`、`search_families`、`family_members`、`query_features`、`get_structures`、`similarity_search`、`get_similarity_result`）+ 分析/本地工具（`list_local_tools`、`plan_local_analysis`、`submit_analysis`、`get_analysis_status`、`get_analysis_result`、`reply_analysis`、`cancel_analysis`、`list_analyses`）。
- 契约细节：
  - 统一信封：`{tool, data, provenance:{source, snapshot:{checked_on}, retrieved_at}, limits:{returned_rows, truncated}, notes}`；**null 表示未知，不是 0**。
  - 错误：`{error:{code,message}}`，参数错误固定 `invalid_arguments`，`isError:true`；401 带帮助链接；429 带 `Retry-After`。
  - 配额：数据读取 2 GB/token/天；测试期分析任务无配额。
  - `tools/list` 是唯一事实源；`scripts/check_tools_doc.py` 在 CI 与每日任务里比对 README 工具表/“N tools”措辞与实时 `tools/list`，不一致即失败（标准库实现）。
  - 分发：Claude Code 插件市场、Codex 插件、Hermes 目录草稿、官方 MCP Registry（`io.github.yiyabo/phageagent`）、`npx mcp-remote` 桥接；`docs/` 是无依赖中文落地页 + `intro-zh.md`，不接受 token、不调用服务。

---

## 2. 对照 PVDB 现状：我们已有什么（2026-12-18 本地核查）

| 层 | 现状（模块/文件） | 与两份 Phage 材料的相对位置 |
|---|---|---|
| 参考库/覆盖 | 213,194 条植物病毒记录；5,216 物种；8,589 条非冗余参考（8,567 NR / 5,183 ICTV 物种）；`20.coverage_audit` 5,058 物种×94 列、10 维缺口矩阵 | 与 PhageScope 的"参考 + mapped + vOTU"相比，我们强在分类/宿主/媒介/检疫/证据/覆盖审计，弱在**家族层与结构层的数据产品化** |
| 分析工作台 | `docs/analyze/` + `docs/data/analysis_tools.json` 驱动 10 个工具（end_to_end、taxablast、metabuli、orfann、primers、evolution、sdt、phylo、consensus、walrus）；`docs/examples/end_to_end/` 已有 summary.tsv / blocks.json / orfs.tsv / closest_hits.tsv / tree.newick / uncertain/reasons.json + sha256 manifest | 已吸收 PhaBOX 的 4 步向导、schema 单一事实源、置信门控落盘；下一步是补"证据交叉核对/污染切除/家族与结构" |
| 文档体系 | `docs/help/`：parameter-wiki、output-formats、implementation、tutorial-zh、api、api-tools、各模块帮助；`/methods.html` | 与 PhaBOX Wiki 对等甚至更全；需补 MCP/Agent 文档与基准表 |
| 蛋白注释 | `24.orf_annotation`（六框 ORF、DIAMOND+hmmscan Pfam/VOG/VFAM/RVDB、17+ 列证据链、tbl/fsa 导出、`organelle_mode` 细胞器预设）；`23.protein_annotation`；`25.lucaprot` RdRP 判别；`17.genome_proteome` 29,059 蛋白→MMseqs2 50% 聚类 11,017 代表（969 有结构 8.8%，10,048 缺口） | **原料全齐**，缺"家族页 + 家族级注释聚合/一致性/树/共线性"的公开消费层；缺公共结构搜索 |
| 结构 | `14.rvpsd_structures`（best 索引 3,831 物种/23,119 蛋白/50,172 候选；全原子 14,843+2,909 vpSAT+260 AFDB+4,481 候选）；`15.uniprot...`（13,519 蛋白/4,448 物种，94.2% 有≥1 模型）；`16.fold_web`（ColabFold 队列+上传预测+ZIP 入库）；`18.homology_modeling`（16,564 Modeller 模型）；`30.docking/structure_api`（RCSB→Modeller API）；`analysis/mpact_plant42`（37 科/188 属，CP/RdRP/Replicase/Rep 四面板，TM-score + Foldseek 3Di 全对全） | 结构与分析资产远超 PhageScope 的植物病毒对应物（其结构库是噬菌体的，对植物病毒不可用），但**没有面向用户的 Foldseek/结构相似性检索**，也没把 16/47 的"按需预测"挂到家族/蛋白页 |
| 进化/聚类 | `43.sdt_wasm`（两两 identity、阈值聚类、UPGMA）、`44.phylo_synteny`（MUSCLE/FastTree wasm + Archaeopteryx + 47 科/245 属/8,475 参考 + 基因组轨道/共线性）、`41.genome_maps`（4,726 物种/8,465 GB→6,293 SVG+914 panel）、`26.mpact`（科级可分性 AUC/单系性；Rep 面板 AUC 0.949–0.977） | 已有聚类/共线性/树和"哪个 marker 适合科级"的实证（CP 不可通用、RdRP/Rep 强）；缺**属特异 ICTV 分界阈值驱动的物种/属聚类 + candidate genus cluster 输出**、缺**基于 marker 面板的自动建树向导** |
| 读长/监测 | `50.sra_surveillance`（5,586 病毒×宿主域；28,751 植物-病毒；7,204 昆虫-病毒；共现 236,438/43,707；候选样本按 A–E 分级）；`9.metabuli`；`45.taxablast`；`42.wasm_consensus`（reads/contigs→分段共识）；`24` organelle/污染质检 | 已有"公共 SRA 读长挖掘"的规模优势；缺**用户上传 reads 的一条龙回收/注释入口**（PALACE 的角色） |
| 宿主/媒介 | `/relations/`、`/hosts/`（3,260 宿主/226 科/15,657 关联）、`/vector/` | 强于记录层；缺"上传序列→最近参考推断宿主"的**预测标签 + 证据 + 明确区分 curated vs predicted** |
| API / Agent | `19.api_gateway`（75 数据集 + 34 文档端点 + 60 手写端点；OpenAPI；120 req/min/IP；SQLite 懒建）；`mcp_server.py` 20 工具 + 6 资源 + 3 prompts（stdio 默认，可 `PVDB_MCP_TRANSPORT=streamable-http :5020`）；`22.agent_benchmark` 155 题 6 类 | 工具数量/覆盖面已不输 PhageAgent；差在**托管 MCP 的令牌/配额/可吊销、统一 provenance 信封、`tools/list` 文档 CI、插件/Registry 分发与 MCP 落地页** |
| 证据/版本 | `20` 证据库（quote/自动检查/复核状态）、`DATA_VERSION`（2026-12-07，RC 清点中）、`/printable` 文档、`PVDP_Methods` | 与 PhaBOX "glass-box" 同向且更强（我们已有证据状态而非仅中间文件）；需要把"证据字段"贯穿到所有分析结果与家族/结构页 |

---

## 3. 值得借鉴的清单（按优先级）

### P0-1 蛋白家族层：把 29k 蛋白变成"家族实体页"（最高优先级）

- **PhageScope 怎么做**：1.31 亿蛋白 → MMseqs2 linclust：subfamily 50% aa id / family 30% id，均 80% target coverage → 12.61M family / 15.57M subfamily；家族页聚合成员 product descriptions、功能类别分布、KO/Pfam 交叉引用、注释覆盖度（有功能类成员占比）与一致性（最常见类占比）、family tree、synteny/邻域、结构可用性；并给出 singleton 48.3%、混合注释家族 1,131,260、映射-only 家族 4,577,813 等可审计口径；案例（gp25/gpW 家族）展示"序列关系 + 基因邻域 + 结构比对"三证据如何给 hypothetical protein 提功能假设。
- **我们的原料**：`17.genome_proteome`（29,059 蛋白 → 11,017 代表，cluster50 文件已在）；`24.orf_annotation/static_data/reference_cds.tsv`（42 科 20,631 CDS，29,053 条 `pv_all_cds.faa`）；`23.protein_annotation` 的 Pfam/VOG/VFAM/RVDB/DIAMOND 证据；`14/15/18` 结构映射；`41` 基因组图；`44` 共线性；`25.lucaprot` RdRP 分数。
- **建议落地**：
  1. 建 `49.protein_families/`（或并入 17/24）：以 `pv_all_cds.faa` + 参考库全蛋白为输入，`MMseqs2 linclust` 两档（50% / 30%，cov 0.8）生成 subfamily/family、代表序列、成员表、每家族注释聚合（Pfam 域频次、VOG/VFAM/RVDB、DIAMOND 最佳 hit、product 关键词功能类、KO 若有）、注释覆盖度/一致性、结构覆盖（`members_with_structure / members`）、singleton 标志。
  2. 前端家族页 `/families/<id>/`（或 `/protein-family/<id>/`）：家族摘要卡（member 数、来源科/属、注释覆盖度/一致性、结构覆盖）、成员表（可跳 `/virus/<slug>/`、ORF 注释、结构查看器）、family tree（MUSCLE/NJ 或预计算）、synteny/邻域（复用 `44` 的 Archaeopteryx overlay 或 `41` 的 SVG 轨道）、"有结构成员"入口与结构叠合。
  3. 家族级 diff 入口：`/families/` 列表按注释覆盖度/一致性、结构覆盖、科属分布筛选——直接对应 PhageScope 的"annotated relatives suggest function"用法。
  4. 论文口径（照 PhageScope Table 1 / Fig 1 的报法，算我们自己的）：总蛋白数、family/subfamily 数、singleton %、混合注释家族数、功能注释覆盖率、结构覆盖三档（蛋白 %、属至少一结构家族 %、非单例家族有结构 %）。
- **收益**：这是"数据库"从"序列集合"升级为"可比较的蛋白家族资源"的关键一步；也是结构搜索、按需预测、家族树、synteny 的统一挂载点。**审稿人几乎必问"你们和 PhageScope 的 family 层比如何"**——植物病毒专属家族层（含 RNA 病毒 RdRPs/CP/MP/Rep、多聚蛋白切割、类病毒/卫星）是差异化，不是重复。
- **工作量**：中（主要是 MMseqs2 集群 + 聚合脚本 + 静态页/API/MCP 工具；可复用 17 的 cluster 产物先出 MVP）。

### P0-2 公开的结构搜索 + 序列→结构相似性（Foldseek / 3Di；谨慎用 TM-Vec）

- **PhageScope 怎么做**：Foldseek v10 对"每个非单例家族一个全原子代表结构"建库，E≤1e-3；序列查询用 ProstT5 转 3Di；结构查询报 qTM/tTM/LDDT；200 家族测试 144 top-1 同家族或同 fold（qTM≥0.5）；TM-Vec 序列→Swiss-Prot TM-score 预测（可选 DeepBLAST 比对）。
- **我们的原料**：`analysis/mpact_plant42` 已经实跑过 Foldseek `structureto3didescriptor` + `needle` 3Di 矩阵和 TM-align 全对全，有修复过的调用脚本；`14` 有 ~23k 最优结构 + 全原子集；`17` 11,017 代表中 969 有结构；`_esm_segments.tgz` 有 ESM 分段 embedding。
- **建议落地**：
  1. 新增 `50.structure_search/`：以家族代表结构（非单例家族取一个全原子模型，参考 PhageScope 的"首选成员"策略）建 Foldseek 库；提供 `POST /api/structure-search`（PDB 文件或序列；序列侧若装 ProstT5 则转 3Di，否则先用 ESMFold/ColabFold 预测后搜，并标注路径）与静态检索页 `/tools/structure-search/`；命中结果链接到蛋白/家族/病毒实体页，展示 E-value/identity/qTM/tTM/LDDT（结构查询）。
  2. 序列→结构相似性：**不要直接自称 TM-score 预测**（TM-Vec 是训练过的模型）。两条可选：①引入 TM-Vec 预训练权重并引用原文；②先用 ESM embedding 余弦近邻 + 命中结构，标注为"embedding 近邻（非 TM-score）"，作为轻量版先上线。
  3. 结构页（`/structures3d/`、`/virus-structure/`）与家族页加"搜相似结构"按钮；`/help/output-formats.html` 给结果列说明 + 下游用法（Mol* 叠合/下载 PDB/TSV）。
- **收益**：直接补上植物病毒"序列低同源但结构保守"场景（PhageScope 的 gp25/gpW 论证方式）；也是我们现有 14/15/18/26 资产的变现入口，能把"结构数据库"从展示变成"查询工具"。
- **工作量**：中（Foldseek 库 + API/静态页 + 少量前端；可先基于 26 的 3Di 脚本）。

### P0-3 按需结构预测挂到蛋白/家族页

- **PhageScope 怎么做**：无预计算结构的蛋白可请求 ESMFold/Boltz-2，结果进蛋白页，按来源优先级选默认结构，Cα-only 标注。
- **我们的现状**：`16.fold_web` 已有 ColabFold 队列/手动 FASTA/结果 ZIP 入库；`30.docking/structure_api` 有 RCSB→Modeller（DOPE）；`18` 有批量 Modeller 模型。
- **建议**：蛋白页/家族页加 "Predict structure" 按钮 → 走 `16.fold_web` 队列（或 `47` 同源建模，按序列长度/是否有模板自动推荐），返回 job ID + 完成后自动挂到 `structures_index.tsv`；同时把"按需预测"任务纳入统一 Analyze job 体系与 provenance（模型来源/版本/日期/pLDDT）。**避免**把 Modeller 模型标成 AlphaFold/实验结构；沿用 `14` 的 best-selection 审计思路。
- **收益**：把"10,048 结构缺口"从论文里的 limition 变成可持续补齐的服务能力；对用户是明确价值。

### P0-4 "预测 vs 已存注释"交叉核对卡（glass-box 展示规范）

- **PhageScope/PhaBOX2 怎么做**：PhageScope 在线预测（CHERRY/PhaTYP/PhaGCN）与库内已有 host/lifestyle/taxonomy 并列，冲突高亮并说明"一致≠独立验证"；PhaBOX2 每条预测附证据列（alignment hit、CRISPR/tRNA hit、network edges），低置信/非目标不进入下游，单独落盘。
- **我们的现状**：`end_to_end` 已有 `uncertain/reasons.json`、`closest_hits.tsv`、`blocks.json`；`virus_profile`/`/api/v1` 有 `coverage + provenance`；证据库/覆盖审计已有证据状态。
- **建议**：
  1. 在 Analyze 结果页与 `virus_profile` 加 "Cross-check" 区块：每个输入序列列出 ①本库最近参考（accession/物种/identity/coverage）②ICTV 分类 ③宿主/媒介记录 ④检疫状态 ⑤不一致标记与原因（如"ANI 低于属特异分界""分类为 legacy label""宿主仅文献证据"）。不要叫"validation"，叫 "annotation cross-check / agreement flags"。
  2. 在 `end_to_end` 结果 `summary.tsv` 增加 `evidence_status`/`agreement` 列，所有数字附 `data_version`、`tool_version`、`snapshot_date`（对齐 PhageAgent 的 `provenance` 信封）。
  3. 所有 Analyze 工具输出统一含：最终预测表 + `*_supplementary/` 中间证据（比对命中、marker 表、网络边）+ `manifest.json`（版本/参数/校验和）——`output-formats.html` 已有框架，逐工具补齐。
- **收益**：几乎零新算法，纯展示与契约统一；能把我们"证据优先"的定位从数据层延伸到分析层，直接回应审稿人对"预测可靠性"的质疑。

### P0-5 植物病毒版"读长入口" + 污染/宿主区段质检

- **PhageScope/PhaBOX2 怎么做**：PALACE 从双端 reads 质控/组装→组装图路径回收候选病毒基因组→viralVerify + CheckV→进入注释/比较；PhaBOX2 用 host/viral marker DB + 滑窗找断点、切除宿主污染区段并给 high/medium/low 质量分级。
- **我们的现状**：`50.sra_surveillance` 是数据库尺度 SRA 挖掘（已有 28,751 植物×病毒、7,204 昆虫×病毒、候选分级）；`42.wasm_consensus` 支持 reads/contigs→分段共识；`9.metabuli`（contig 8 级分类）、`45.taxablast`；`24.orf_annotation/organelle_mode` 已有 plastid/mito/virus/viroid 预设、ncRNA 扫描（tRNAscan/ARAGORN/barrnap）、植物线粒体 RNA editing 检查与 QC gate。
- **建议**：
  1. `end_to_end` / 新 `analyze` 任务 "virome"：上传 reads 或 contigs → 轻量 QC（长度/质量）→ 植物病毒筛查（metabuli/taxablast）→ 共识（wasm_consensus）
  2. 增加 **contamination/host-region 检查**：对 contig 用 `24` 的细胞器预设 + 植物 rRNA/叶绿体/线粒体 marker + 细菌/真菌核糖体蛋白 marker 做注释，滑窗标出 host-like 区段与断点，输出 `contamination_report.tsv` + 可选切除后的 `clean_contigs.fa`；质量分级（complete/partial/contaminated）与 ORF 注释联动（类似 PhaBOX2 的 high/medium/low）。
  3. 明确区分：`50.sra_surveillance` 是"公共数据监测"，新入口是"用户样本分析"，两边共享筛查/分类逻辑但不混数据。
- **收益**：补上"诊断/监测"闭环，给植物病毒研究者的实际用例（田检、宏转录组、苗木/种子带毒检测）；也是与 `13` 数据资产联动的论文故事线。

### P0-6 属特异分界阈值的物种/属聚类 + Candidate Genus Clusters

- **PhageScope/PhaBOX2 怎么做**：vOTU=MIUViG（vclust LZ-ANI ≥95% ANI/≥85% AF + Leiden）；PhaBOX2 另给属级（AAI≥75% + 基因共享≥80% 或 ≥20 共享基因，MCL），并给未分类聚类 "Candidate Genus Clusters"；PhageScope 用循环置换拷贝/分离株 ARI 证明 vclust 优于 MMseqs2，并据此选择方法。
- **我们的现状**：`DATA_VERSION` 有 `CLUSTER_COUNT=8798`、5,216 物种；`43.sdt_wasm` 两两 identity/聚类；`26.mpact` 多指标（identity/TM/3Di/ML）与科级可分性；`44.phylo` 树。
- **建议**：
  1. 建统一 `clustering` 模块：默认 **ICTV 属特异种分界标准**（从 MSL41/ICTV 报告/参考 taxonomy 抽阈值，如某属 nt identity/CP aa identity；无明确阈值的属回退"95% ANI/85% AF"并标注"generic fallback"）；属级用 AAI/基因共享网络（可复用 17 的 MMseqs2 + MCL，或 26 的 MPACT 指标）。
  2. 对未匹配已知种的簇给 "Candidate Genus/Species Cluster" 编号（输入=用户序列时可作为"新病毒候选"输出），并在结果里给最近已知属/种及分界差距（margin）。
  3. **稳健性测试（论文加分项）**：像 PhageScope 的 S8/S9 一样，做片段化/分节段/重组/循环置换模拟，对比不同聚类工具（SDT vs MMseqs2 vs vclust 若可装）与 ARI；报告分节段植物病毒（DNA-A/DNA-B、RNA1/2/3）不能按单条序列硬聚的处理规则。
- **收益**：把"植物病毒 ICTV 分界体系"做成方法论卖点——比噬菌体数据库一刀切 95% 更符合分类学；同时为 SDT/phylo/家族页提供一致的"种/属"口径。

### P0-7 Marker 基因面板驱动的进化树向导

- **PhaBOX2 怎么做**：从 77 候选→5 个 Caudoviricetes marker（属内 ≥85% id/≥85% cov、≥75% 基因组存在）；输出 marker 命中统计 + 拼接 MSA，本地 FastTree/推荐 IQ-TREE。
- **我们的现状**：`analysis/mpact_plant42` 已实证四面板（CP 134 属、RdRP 95 属、Replicase 44 属、Rep 54 属）的科级 AUC/top-1/单系性（identity 最稳 AUC 0.918/0.914；3Di 0.883、TM 0.870；Rep 面板最干净 0.949–0.977；CP 不可作通用科级 marker）；`44.phylo` 已有 MUSCLE/FastTree wasm + 参考序列抽样；`/tools/evolution/` 有 MAFFT+FastTree+TreeTime。
- **建议**：
  1. 按科（42 科）计算/固化一套 **植物病毒 marker 面板**（CP、RdRP、Rep、MP、Replicase、多聚蛋白切段等），用 PhaBOX2 式显式守恒标准（科/属内 identity & coverage、基因组出现率）给出每科推荐 marker 与"该 marker 仅适用于 X 属"的警告（把 26 的结论产品化）。
  2. Analyze 的 `phylo`/`evolution` 向导增加 "marker-based tree" 模式：选/自动选 marker → 命中统计表（未命中序列单列，不静默丢）→ MSA（MAFFT）→ FastTree/IQ-TREE → 树 + marker 覆盖审计；结果附 `marker_stats.tsv`（参照 PhaBOX2 `tree_supplementary/`）。
  3. 结果页给 "哪棵 marker 树可信" 的说明链接到 `analysis/mpact_plant42/REPORT.md` 的实证表——这是我们把内部方法学变成公开可信度的好例子。
- **收益**：直接强化 `44/26/evolution` 的差异化；让"系统发育"从单工具变成有方法学依据的工作流。

### P0-8 上传序列的宿主/媒介推断（明确区分 predicted vs curated）

- **PhaBOX2 怎么做**：原核宿主用多信号（CRISPR、tRNA、前噬菌体、k-mer、序列相似）+ 每条证据；真核/RNA 病毒只做参考同源推断，并坦承 RNA 病毒宿主预测困难；输出完整宿主 lineage，与 GTDB 兼容。
- **我们的现状**：`hosts/`（3,260 宿主/15,657 关联）、`relations/`、`vector/`（VH+WUR）；`virus_profile` 返回 curated 宿主/媒介/证据状态；但没有"给定未知序列 → 最近参考 → 推断宿主/媒介"的明确输出。
- **建议**：在 `end_to_end` / `virus_profile` 增加 "Predicted host/vector (nearest reference)" 字段：基于最近参考（identity/coverage/物种距离），引用 1-NN 参考物种的 curated 宿主/媒介，标注 `prediction_method=nearest_reference`、`reference_accession`、`identity`、`coverage`、`evidence_level=predicted`，并与 curated 记录分列；对低 identity/跨科命中给 "low confidence / no call"（学 PhaBOX 的置信门控与不确定落盘）。可加入 `22.agent_benchmark` 的评测看是否被模型误当 curated。
- **收益**：让"宿主-媒介"知识从静态库延伸为可计算属性，同时不混淆证据等级——正好呼应我们 `evidence` 层的定位。

### P1-1 托管 MCP 服务：令牌、配额、统一信封、错误码、文档 CI

- **PhageAgent 怎么做**：见 1.3；尤其 ①个人令牌（90 天过期/吊销/创建/列举 HTTP API）②2 GB/token/天 + 429 Retry-After ③统一信封（tool/data/provenance{source,snapshot,retrieved_at}/limits{returned_rows,truncated}/notes；null=unknown）④`invalid_arguments` + `help_url` + `isError` ⑤`check_tools_doc.py` 在 CI/每日比对 `tools/list` 与 README 工具表 ⑥插件/Registry/中文落地页。
- **我们的现状**：`mcp_server.py` 20 工具覆盖数据检索+agent+phylo，但 ①stdio 默认、可选 streamable-http 无鉴权/配额 ②各工具返回格式不完全统一（`virus_profile` 有 coverage/provenance，其它未必）③缺 `tools/list` 与文档表自动比对 ④无 MCP 落地页/插件/Registry。
- **建议**：
  1. 在 `19.api_gateway` 增 `/mcp`（Streamable HTTP）对外端点 + `pvdb_tokens` 表（沿用账号/SSO 创建，前缀 `pvdb_`/`pvdb_tk_`，过期/吊销/最后使用时间）；按 token 字节/请求日配额（nginx/网关限流 120 req/min + 每日上限），429 带 Retry-After；对外只读工具默认开放，`agent_run`/`phylo` 写任务需确认与更严配额。
  2. 统一返回信封（所有工具）：`tool`、`data`、`provenance{source:"PVDP API v1", snapshot:{checked_on:DATA_VERSION}, retrieved_at}`、`limits{returned_rows,truncated}`、`notes`（缺失=unknown 不是 0）；工具错误 `{"error":{"code":"invalid_arguments","message":...,"help_url":...}}`，MCP `isError:true`。
  3. 写 `tools/check_mcp_docs.py`（标准库/纯 Python）解析 MCP `tools/list` 对比 `README`/`/help/mcp.html` 的工具表与工具数量，纳入 `tests/` 与 CI；再加一个测试断言所有工具返回信封字段。
  4. 分发：`/help/mcp.html` + `/mcp/` 中文落地页（接入指南、token 步骤、客户端 JSON 片段、curl 示例、隐私说明）；`registry/server.json`（官方 MCP Registry）；`.claude-plugin` / `codex` 插件清单（可选）；`npx mcp-remote` 说明。
  5. 补齐 PhageAgent 式"typed 工具"缺口（见 P1-2）。
- **收益**：AI Agent 已是数据库类 NAR 论文的新分发/引用渠道；我们的数据+证据层比噬菌体库更丰富，但需要"可发现、可接入、可配额、可审计"才能被真正用起来。工作量中低（复用现有 FastMCP + API 网关）。

### P1-2 给 MCP 补几类高价值 typed 工具

对照 PhageAgent 的 21 工具与我们的 20 工具，建议新增（都包现有 API/任务）：

| 工具 | 作用 | 我们的底座 |
|---|---|---|
| `aggregate(query)` | 按 1–3 维分组计数（科/属/宿主/介体/国家/年份/检疫状态/有结构等） | `dataset_query` 已有 filter；加 group-by 聚合端点或本地聚合 |
| `cohort_report(filters)` | 过滤队列的规模、组成分布、样例行、覆盖/缺口摘要 | `coverage_audit` + `dataset_query` |
| `search_proteins` / `family_members` | 蛋白/家族检索与成员列举（P0-1 之后） | 新家族层 API |
| `query_features(virus/accession, feature_type)` | 引物、症状、结构、化合物、抗性基因、检疫、媒介等特性查询 | 已有 dataset_query；加语义化封装 |
| `similarity_search(seq)` + `get_similarity_result(id)` | 异步 MMseqs2/BLAST 相似性检索（避免长请求超时） | 可包 `taxablast`/metabuli 任务队列或新序列搜索服务 |
| `submit_analysis(tool, params)` / `get_analysis_status` / `get_analysis_result` / `cancel_analysis` / `list_analyses` | 把 `/analyze/` 10 个工具与 job 生命周期暴露给 Agent | `analyze` 后端任务 API + `19.api_gateway` |
| `plan_local_analysis(goal)` | 给"本地/离线运行"的 curl/CLI/WASM 步骤（按数据规模） | `/help/api.html`、`/tools/wasm-consensus/`、examples；生成可复制命令 |

- **注意**：不要为每个 REST 路径造一个工具（我们现有 `dataset_query` 的"catalog→query"设计是对的）；新增工具只覆盖 Agent 高频、需要语义化/异步/聚合的场景。

### P1-3 数据下载与口径：学 PhageScope 的"可审计数据产品"

- **PhageScope 的做法**：mapped vs annotated 明确分栏；注释状态与质量独立；按来源下载元数据/FASTA/GFF；下载索引给出可下载率（1,218,597/1,222,788 = 99.4%）；v1 URL/ID 稳定；论文 Table 1 报每一版的增减（+54.6% / +194.9% 等）。
- **我们的现状**：`download.html` 已有数据集卡片/计数；`DATA_VERSION` 有口径；`PVDB-I` 内容哈希 ID；`/reference/` 有提交/下载；但：
  1. 建议在 Download 页把"参考集 Ref vs 全量 Full vs 去重 NR vs 物种代表"分栏并给差集解释（与 DATA_VERSION 一致），每项加：版本、条数、格式、大小、SHA-256、许可、引用、下载计数、最近更新。
  2. 给每类实体提供"可下载率/覆盖率"统计（如序列可下载 99.x%、结构覆盖、引物覆盖、症状照片覆盖），放 `/statistics/` 或 `/numbers.html`——PhageScope 用这个建立可信度。
  3. 检查 URL/ID 稳定性：`PVDB-I` 是内容哈希，需在文档明确"内容不变则 ID 不变；内容修订升版"；`/virus/<slug>/` slug 规则与旧链接 301；API `v1` 路径冻结承诺。
  4. 此外，PhageScope 的"mapped sequences 与 annotate 解耦 + 仅映射不重复注释"启示：我们的 213k 记录 vs 8.6k 非冗余参考，应该明确哪些是"参考/代表（有完整注释）"、哪些是"同源映射记录（继承注释并标注来源与方法）"，避免把推断注释当原始注释。

### P1-4 论文层面的基准与复现包

- **PhageScope/PhaBOX2 的做法**：PhageScope 给每版数字对比表、vOTU 方法对比（循环置换/ARI）、结构搜索召回测试（200 家族 144 top-1）与 gp25/gpW 完整案例；PhaBOX2 按发布日期切训练/留出（4,062 条）报告 F1/acc/F1 分模块、给 200MB→10–15 min 性能、GitHub 带 `ICTV_challenge/` 复现包。
- **建议**：
  1. 在 manuscript/补充材料加一张 **"PVDB vs 现有植物/噬菌体数据库"对比表**（数据层、家族/结构、分析入口、API/MCP、证据/版本、证明方式），明确不比较不可比口径。
  2. 加 **端到端性能表**（本机/服务器实测：1 / 10 / 100 条序列或 1MB/10MB 输入，各工具耗时、内存、线程）；`docs/examples/manifest.json` 已有输入/输出大小与 sha256，可直接扩展成 benchmark 脚本。
  3. 加 **留出验证**：按 accession 发布日期（如 2025-01 前 vs 后）或用 `24.orf_annotation/validation/` 的基准，报告我们对分类/ORF/结构/引物的命中率；注意 22.agent_benchmark 的 README 已提醒"115/155 走查表，accuracy 1.0 不是 QA 验证"——论文中不要把查表准确率当模型验证。
  4. 仿 `ICTV_challenge/` 建 `validation/` 或 `challenge/` 目录：输入 FASTA + 金标准 + 运行命令 + 输出检查脚本，供审稿人复现（我们已有 tests/ 与 examples/ 基础）。
  5. 把 `analysis/mpact_plant42/REPORT.md` 的"哪个 marker 适合科级"（CP 不可通用、RdRP/Rep 强、3Di/TM 略低于序列 identity、单系性差）写成正式 Results/补充图——这是别人没有的、能直接引用我们平台方法学的科学结论。

### P2（可选/长期）

- **PhageScope 的"来源按生境/来源筛选"**：我们的记录来源是 GenBank/ICTV 等；可加 `source_dataset / host habitat / plant family` 的浏览轴（部分已有），让"按作物/科/地域浏览病毒组"更像资源库。
- **PhageScope 的"mapped 序列"1000 万级扩展**：我们的 213k 是植物病毒全量 GenBank 记录，不含宏基因组/环境序列；若未来接入 Serratus/OneKP/SRA 的植物病毒 contig 层（已有 `13.sra`/`26.serratus_explorer`/`13.onekp_virus`），可做"观测序列 → 映射到参考代表"的同样结构，但需先统一质量/注释口径，慎重。
- **PhageScope 的 Django/PostgreSQL/Vue**：不是必须；我们静态 + Flask/FastAPI + SQLite 懒建在成本/部署上有优势；只需借鉴其 API 与 URL/ID 稳定策略。
- **TM-Vec / Boltz-2**：若引入，先做小规模基准与引用合规；不要为了"新技术"引入无法维护的依赖。
- **PhageScope 的统计页/社区/团队页**：我们已有门户/统计/下载；只差"服务使用统计（匿名）+ 引用分层"（旧 review 已列 P1/P2）。

---

## 4. 明确不要照搬 / 风险提示

1. **许可证**：`KennthShang/PhaBOX` 是 **GPL-3.0**；复制其代码进我们 MIT 仓库会改变分发义务。只借"方法学思路、参数阈值口径、输出结构、文档写法"，不复制代码/模型/数据；若要复用某段实现，单独隔离并咨询许可。`deepomicslab/PhageScope` 仓库本身 MIT（仅文档），论文是 CC-BY-NC 4.0——引用/描述无碍，不能直接搬图/表数据。
2. **PhageScope 源码不可得**：它的 GitHub 只有教程与图，服务端/流水线未开源；因此"照它的源码改"不可行，只能参考论文 Methods + 网站行为 + 教程文档（特别是 `Tutorial/Ana_docs/Analysis_introduction.md` 里对每个分析模块所用工具与阈值的详细描述）。
3. **噬菌体阈值/本体不能硬套**：
   - 95% ANI/85% AF vOTU 是 MIUViG 的噬菌体种级近似，植物病毒（尤其 RNA、分节段、重组频繁）有 ICTV 属特异种/属分界标准；必须按属或科分别处理并标明 fallback。
   - PhaBOX2 的 lifestyle（lytic/lysogenic）、Caudoviricetes 5 marker、原核宿主 CRISPR/tRNA 预测不适用于植物病毒；植物病毒对应概念是传播方式/介体持久性/种传、寄主范围、媒介（我们有 `/vector/`、`/relations/`），且"宿主"应为植物/介体而非细菌门。
   - PhageScope 的"功能类别关键词"体系（lysis/integration/packaging/assembly/…）与我们植物病毒的 function 体系不同；不要直接并表。
4. **"cross-validation" 不是验证**：PhageScope 自己写明预测与已有注释一致可能因共享预测器/参考，不是统计交叉验证。我们做 cross-check 卡时命名和文案要避免被审稿人抓"过度宣称"。
5. **TM-Vec 不是普通 embedding 近邻**：没有训练权重与基准验证就不要把任何序列-结构分数叫 TM-score；先用 ESM embedding 就明确标注"embedding similarity (not TM-score)"。
6. **不要把平台缩成单一表单**（旧 review 结论仍成立）：PhaBOX 是"提交→预测"，我们是"资源 + 证据 + 多模块 + 分析工作台"；新功能都应作为可被门户/实体页/API/MCP 消费的一层，而不是新孤岛。
7. **数据口径一致性**：`DATA_VERSION` 明确当前 RC 清点存在 HOLD（Ref/Full ordered identifier check failed 等），在把家族/结构搜索数字写入论文或页面卡片前必须先冻结版本并对齐 `/numbers`、Download、API、MCP 快照字段，避免"一个页面一个数"。

---

## 5. 对论文写作/审稿人视角的直接帮助

### 5.1 可能被问到的比较问题与建议回答

| 审稿人可能的比较点 | PhageScope 2.0 / PhaBOX2 的做法 | 我们的回答/待补 |
|---|---|---|
| 规模与注释深度 | 2.58M 序列、12.6M 家族、58.3M 结构；注释覆盖 61.7%、结构覆盖 44.8% | 我们不是"更大"，是"植物病毒全层"：5,216 物种、213k 记录、ICTV MSL41 对齐、宿主/媒介/检疫/症状/化合物/结构/证据/覆盖审计多层。可补：若做家族层，给出同等口径的成员/结构覆盖数字 |
| "结构库有什么不同" | 噬菌体蛋白结构（ESMFold/BFVD/VAD/…）+ Foldseek + TM-Vec | 我们有植物病毒专属结构集（RVPSD 23,119 best / 全原子 14.8k + vpSAT 2.9k + AFDB + Modeller 16.5k）+ 同源模板 + 按需预测；补公共 Foldseek 搜索与结构相似性页面后即可对等回应 |
| "有没有从 reads 开始的分析" | PALACE reads→contigs→注释；PhaBOX2 contig 质控/污染/vOTU/树 | 我们已有 SRA 监测 + 共识 + metabuli/taxablast；补"用户 reads/contigs → 筛查→共识→注释"一条龙与污染/宿主区段质检即可 |
| "AI/Agent 可访问性" | PhageAgent 远端 MCP（21 工具、令牌、配额、插件/Registry）；PhaBOX2 在展望里说正在接 LLM+RAG | 我们已有 `/knowledge/` RAG、门户 AI 助手、20 工具 MCP、155 题 agent benchmark——**已领先**；补托管 MCP 令牌/信封/文档 CI/落地页后可作为亮点明确写进论文 |
| "怎么证明分析结果可信" | glass-box 中间证据 + 置信门控 + uncertain 文件；显式阈值 | 我们已有证据库、证据状态、`uncertain/reasons.json`、threshold schema；补 cross-check 卡与每个工具的证据文件/版本 manifest |
| "可复现与版本" | 稳定 v1 URL/ID、按版本增减表、复现包 | 我们有 `DATA_VERSION`、PVDB-I 内容哈希 ID、examples manifest sha256、`tests/`；补冻结版本、下载口径、benchmark 表与 challenge 复现包 |
| "与已有植物病毒数据库差异"（PV Dive / PlantVirDisConDB / QPD / ZOVER 等，旧 review 已含） | — | 强化"证据/版本/检疫/宿主-媒介/结构-家族-分析-MCP"一体化；避免只比数据量 |

### 5.2 建议新增的图表/补充材料（直接可写）

1. **Data/catalog 图**：仿 PhageScope Fig. 1 + Table 1，给 PVDB 版本对比表（当前 vs 上一版：记录、物种、参考序列、宿主/媒介/引物/照片/结构/化合物/文献、缺口维度）。
2. **家族-结构层图**（若做 P0-1/P0-2）：家族注释覆盖度/一致性分布 + 结构覆盖三档（蛋白/家族/非单例家族）+ 一个真实植物病毒案例（如某 hypothetical protein 的家族成员、基因组邻域/共线性、Foldseek/结构叠合给功能假设——叙事完全对标 PhageScope gp25/gpW 案例，但用植物病毒例子）。
3. **end_to_end 工作流图**：输入（序列/reads/accession）→ 质控/污染 → 分类/注释 → 宿主/媒介 → 检疫/症状 → 引物/SDT/树 → `summary.tsv` + 证据块 + `uncertain/` + 版本 manifest；标注每步"数据库记录 vs 计算预测 vs 文献证据"三色（这是我们相对 PhaBOX 的差异化）。
4. **Benchmark 表**：示例输入规模 vs 各工具耗时/内存（含 1/10/100 条序列或 1/10 MB 输入），附测试日期/服务器规格/并发。
5. **Agent/MCP 可用性表**：工具数、资源/提示、鉴权（token）、配额、错误码、文档 CI、客户端集成（Claude Code/Codex/通用 JSON+HTTP）、中文落地页；引用 PhageAgent 作对比。
6. **验证/复现包**：`validation/challenge/`（输入 + 金标准 + 脚本 + 输出 diff），至少覆盖分类/ORF 注释/家族-结构搜索三项；在 Data Availability 写出。

### 5.3 写作 positioning 一句话建议

> PhageScope 2.0 与 PhaBOX2 分别在"家族/结构整合"与"可解释的宏基因组病毒分析"上树立了 2026 年 NAR 的标杆；PVDB 的定位不是复刻其中任一，而是**以植物病毒分类/寄主-媒介/检疫法规/证据与版本为核心，把"序列集合—家族与结构—可追溯分析工作台—Agent 接口"连成一条植物病毒专属的证据链**。补齐家族层、公共结构搜索/按需预测、reads 入口与宿主区段质检、托管 MCP 四块后，我们同时具备"Database issue 资源深度"和"Web server 分析闭环 + AI-native 分发"，且每一项都有比噬菌体库更严格的口径（ICTV 属特异分界、证据状态、数据版本、null≠0、predicted vs curated 分离）。

---

## 6. 行动清单（按投入产出排序）

| 优先级 | 动作 | 落点/依赖 | 验收（可检查） | 估计 |
|---|---|---|---|---|
| P0-1 | 蛋白家族层 MVP：MMseqs2 linclust（50/30%，cov 0.8）基于现有 29k 蛋白/20,631 CDS；家族聚合表 + 家族页 + API/MCP | `49.protein_families/`（新）复用 `17`/`24`/`23`/`14`/`15` 数据；`docs/families/` + `/api/v1` | 家族数/subfamily 数/singleton/混合注释/注释覆盖率/结构覆盖数字出表；随机抽 20 家族人工核对注释聚合；页面可按覆盖度/一致性筛选、跳成员/结构/共线性 | 中 |
| P0-2 | Foldseek 结构搜索（家族代表全原子库）+ 序列→3Di（ProstT5 可后置，先支持 PDB/已有结构查询 + 序列先预测后搜）+ `/tools/structure-search/` | 复写 `26.mpact` 的 3Di 调用；`14`/`15` 结构；`50.structure_search/` | 用 26 的 200 家族子集做 top-1 同家族/同 fold 命中测试并报数；结果链接到家族/蛋白/病毒页；API 文档/输出格式齐全 | 中 |
| P0-3 | 按需结构预测按钮（ColabFold 队列 / Modeller 同源两种路径），结果回写 `structures_index` + provenance | `16.fold_web`、`30.docking/structure_api`、`14` | 从蛋白页发起 → 有 job 状态 → 完成后结构出现在蛋白/家族页并带来源/日期/pLDDT；不冒充实验/AF 结构 | 中低 |
| P0-4 | Cross-check 卡 + 统一 evidence/provenance 字段 + 中间证据文件补全（output-formats） | `docs/analyze/`、`19.api_gateway/virus360.py`、`docs/help/output-formats.html` | 每个 Analyze 工具结果含 `summary.tsv` + `*_supplementary/` + `manifest.json`；`virus_profile` 返回 agreement flags（非 validation 命名）；测试覆盖 | 低 |
| P0-5 | 读长/污染入口：contamination/host-region 检查（细胞器/rRNA/核糖体 marker 滑窗）+ reads→筛查→共识编排 | `24.orf_annotation` organelle_mode、`42.wasm_consensus`、`9.metabuli`、`45.taxablast`、`13.sra` | 输入 3–5 个真实植物病毒 contig（含 1 个带宿主污染模拟）→ `contamination_report.tsv` + `clean_contigs.fa` + 质量分级；端到端 job 可跑通 | 中 |
| P0-6 | 属特异分界阈值聚类模块 + Candidate Genus/Species Cluster + 稳健性测试 | `43.sdt_wasm`、`26.mpact`、`17` cluster 产物、ICTV MSL41 | 对 42 科/若干属跑"已知种内聚/属间分开"检查；输出阈值来源表 + fallback 标注 + 模拟片段化/分节段 ARI 报告 | 中 |
| P0-7 | Marker 面板产品化：按科固化 marker 守恒表 + `phylo` 向导 marker 模式 + `marker_stats.tsv` | `26.mpact/REPORT.md`、`44.phylo_synteny`、`tools/evolution` | 每科至少 1 个推荐 marker（或说明无）；未命中序列单列；MSA/树可下载；页面链接到 26 的实证 | 中 |
| P0-8 | 宿主/媒介 nearest-reference 推断（predicted vs curated 分列 + 置信/无 call 规则） | `relations/`、`hosts/`、`vector/`、`end_to_end`/`virus_profile` | 测试 10 个已知病毒：预测字段不污染 curated 字段；低 identity 给 no call；`evidence_level=predicted` | 低 |
| P1-1 | 托管 MCP：`/mcp` HTTP + token 表/过期/吊销 + 每 token 配额 + 429 Retry-After + 统一信封/错误码 + 审计 | `19.api_gateway/mcp_server.py`、`app.py`、`registry.py`、nginx | 申请 token → 客户端 JSON 配置 → 调用成功；过期/吊销 401；超配额 429 带 Retry-After；所有工具返回规范信封 | 中 |
| P1-2 | MCP 补 typed 工具：aggregate / cohort_report / similarity_search+poll / submit_analysis 系列 / plan_local_analysis | 复用 analyze job API、dataset_query、metabuli/taxablast 队列 | `tools/list` 与 `/help/mcp.html` 同步；每个新工具含示例调用与测试 | 中 |
| P1-3 | `tools/check_mcp_docs.py` CI + `/help/mcp.html` + `/mcp/` 中文落地页 + `registry/server.json` + 插件清单 | `tests/`、CI、`docs/` | 改一个工具名未改文档 → CI 失败；落地页可直接复制客户端配置；Registry schema 校验通过 | 低 |
| P1-4 | 下载中心/统计口径补齐 + URL/ID 稳定性测试 + 数据版本冻结 | `docs/download.html`、`/numbers.html`、`DATA_VERSION`、`PVDB-I` | 每数据集卡片字段齐全；ID 稳定性回归测试；RC 清点 HOLD 项清零后冻结写入论文 | 中低 |
| P1-5 | Benchmark + challenge 复现包 + 对比表/案例图 | `docs/examples/`、`22.agent_benchmark/`、`26.mpact`、manuscript | 端到端耗时表；留出验证脚本可跑；`challenge/` 自带金标准与检查脚本；manuscript 加入对比表与案例 | 中 |

---

## 7. 附录：三份仓库关键事实速查

### 7.1 PhaBOX 源码结构（`KennthShang/PhaBOX`, GPL-3.0, v2.2）

- `src/phabox2/phabox2.py`：argparse CLI；`--task {end_to_end,phamer,phagcn,phatyp,cherry,phavip,contamination,votu,tree}`；`end_to_end` 依次跑 phamer（可 `--skip Y`）→phagcn→cherry→phatyp，并合并 `final_prediction_summary.tsv`；`--len 3000`、`--cov 50`、`--reject 10`、`--aai 75`、`--share 15`、`--pcov 80`、`--cpident 90`、`--ccov 90`、`--ani 95`、`--tcov 85`、`--mpident 25`、`--mcov 50`、`--marker terl portal` 等；`--reuse` 复用输出目录（防覆盖/重跑）。
- 模块：`phamer.py`（识别）、`phagcn.py`（分类/网络）、`phatyp.py`（lifestyle）、`cherry.py`（宿主/多证据）、`phavip.py`（蛋白注释）、`contamination.py`（marker 滑窗+断点+质量分级）、`votu.py`（ANI/AAI 聚类）、`tree.py`（5 marker + MAFFT + 可选 FastTree）。
- 输出：所有结果在 `final_prediction/`：`*_prediction.tsv` + `*_supplementary/`（`all_predicted_contigs.fa`、`all_predicted_protein.fa`、`alignment_results.tab`、`gene_annotation.tsv`、`*_network_{edges,nodes}.tsv`、`CRISPRs_alignment_DB.tsv`、`tRNA_MAGs.tsv`、`marker_stats_db.tsv` 等）；`tree_supplementary/found_marker_*`。
- 依赖外部二进制通过 `run_command(f"...")` 直接调：`prodigal-gv`、`diamond`、`blastn`、`mcl`、`mafft`、`fasttree`（少量）、`CRT`/`ARAGORN`（通过脚本）；模型在 `src/phabox2/models/`（Cherry/PhaGCN/phamer/CAPCNN）。
- `ICTV_challenge/`：`validate_entries.py`、`convert_original_results_to_temperate_format.py`、`ICTV_classification.csv`、`MSL39v4_valid_names_per_taxa.json`、`phagcn_prediction.tsv`——可复现的分类基准样例（注意其 NOTE：用 NCBI Taxonomy 会与 ICTV 命名有差异）。

### 7.2 PhageScope 文档仓库

- `README.md`（1.0 时代功能/数量）；`Tutorial/PhageScope_tutorial.md`；`Tutorial/Ana_docs/Analysis_introduction.md`（分析模块与引用工具：CheckV、BLASTN+DeepHost、Graphage、Prodigal、eggNOG-mapper、MMseqs、TransTermHP、ARAGORN/tRNAscan-SE、Anti-CRISPRdb+AcRanker、CRISPRCasFinder、VFDB、CARD、TMHMM、Alfpy+NJ 等）；`Tutorial/Ana_docs/Analysis_explore.md`、`Tutorial/DB_docs/*`、`Tutorial/Vis_docs/*`。**无服务端源码**。
- 2.0 新增能力以论文为准：PALACE、viralVerify/CheckV、Foldseek/ProstT5、TM-Vec、ESMFold/Boltz-2、Mol*、vclust v1.3.1、MMseqs2 linclust、Django/PostgreSQL/Vue 3。

### 7.3 PhageAgent-MCP 仓库

- `README.md`（接入/工具表/错误/配额）；`docs/index.html` + `docs/intro-zh.md`（中文落地页，静态无依赖）；`registry/server.json`；`.claude-plugin/marketplace.json`、`codex/phageagent/.mcp.json`、`hermes/manifest.yaml`；`scripts/check_tools_doc.py`（标准库，解析 `<!-- tools:begin -->...<!-- tools:end -->` 表、工具数与实时 `tools/list` 对比）；`PRIVACY.md`。服务端源码私有。

---

*（完）*
