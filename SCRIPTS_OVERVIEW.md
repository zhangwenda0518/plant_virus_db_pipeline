# 全仓脚本总览（SCRIPTS_OVERVIEW）

> 解读对象：`D:\桌面\C-host_classify\plant_virus_db_pipeline\`
> 生成时间：2026-10-31
> 生成方式：6 路只读分片扫描 + 246 服务器实地核查（ssh success）
> 口径数字唯一权威：`docs/data/DATA_VERSION`（本表不与它冲突，以它为准）
> 配套文档：各模块 README；`dsRNAmax/SCRIPTS_OVERVIEW.md`；`TECHNICAL_REPORT.md`（仅覆盖模块 1-13）

---

## 0. 三处位置总览

| 位置 | 角色 | 根路径 |
|---|---|---|
| **本地** | 源码 + 静态站 + 站点数据镜像 | `D:\桌面\C-host_classify\plant_virus_db_pipeline\` |
| **39.106.101.94**（阿里云 ECS 北京，root） | **Web 生产机**：nginx 静态站 + 10 个后端端口；月度增量 cron 挂在 39 | `/opt/plant_virus_db/plant_virus_db_pipeline/` |
| **202.119.189.246**（校园服务器，ssh 别名 `success`，用户 `zhangwenda`，256 核 / 629 GB） | **计算服务器**：模块 1 流水线工作区、模块 18 同源建模、SRA 监测建库、EVE 全景建库、dsRNAmax 脱靶扫描 | `~/plant_virus_db` 等（见 §5） |

第三台机器 10.202.2.241（别名 `241`，经 success 跳板）未纳入本次盘点。

---

## 1. 两台服务器分工

- **39 生产**：对外唯一出口。nginx（`plant-virus.conf`，静态根 `/opt/.../docs`）+ 反代后端端口。月度 cron `0 3 1 * *` 跑 `monthly_update.sh`（脚本内全部硬编码 /opt/plant_virus_db/...）。
- **246 计算**：跑本地/39 跑不动的活。home 下即工作区，crontab **为空**（zhangwenda 无定时任务，全部手动触发）。
- 两机互访：只有 246 → 39 方向的自动通道——`3.virus_explorer/phylogeo_offload/worker_246.py`（246 侧 worker，硬编码 `root@39.106.101.94`，拉 39 的 spool 跑 MAFFT/FastTree 再回传）。39 → 246 方向无自动通道（dsRNAmax / EVE 是本地 Windows 发起 `ssh success`）。
- dsRNAmax Web 的 `POST /api/offtarget-server` 从本地 Windows 推 SSH 到 246 跑扫描再 scp 回 TSV。

---

## 2. 全局数据流

```
NCBI/ICTV/KEGG/WUR 原始数据
   │
   ▼
模块 1（A-G 流水线，跑在 246: ~/plant_virus_db）──► docs/data/（本地与 39 各一份，月更同步）
   │                                                    │
   │  模块 2（18 种下游库）                              │
   │    ├─ 39: /opt/plant_virus_db/{ref.virus.build.metabuli_db, blast_db, ...}
   │    └─ 246: ~/plant_virus_db/5.virus.ref.build.db    │
   ▼                                                    ▼
下游模块 3-23 各自读 docs/data 衍生（RAG/文献/媒介/照片/基因/miRNA/结构/审计/疫情）
   │                                                    │
   ▼                                                    ▼
39 线上 4 类入口：静态页（docs/） · Flask/Dash/FastAPI 服务（5000/5002/5003/5004/5005/5010/8000/8050/8051/5007）
   + 246 独立计算产物回传：模块 18 模型 → 15/structures_homology → /structures3d/structures_homology/
```

---

## 3. 模块速查表

| 模块 | 定位 | 形态 | 线上路由 | 39 服务器路径 | 246 相关 |
|---|---|---|---|---|---|
| 1.Prepare_plant_virus_pipeline | 七阶段数据流水线 A-G | Shell+Python 离线 | 无独立页（产物进 docs/data） | /opt/.../1.Prepare_plant_virus_pipeline/ | **~/plant_virus_db**（工作区） |
| 2.Build_plant_virus_db | 18 种下游工具库 | Python 离线 | 无 | 库在 /opt/plant_virus_db/{ref.virus.build.metabuli_db, blast_db} | ~/plant_virus_db/5.virus.ref.build.db |
| 3.virus_explorer | Dash 数据浏览器 | Dash | /explorer/ | /opt/.../3.virus_explorer/ | phylo 卸载通道 |
| 4.virus_primer | 引物五步流水线 + Web | Flask | /primers/ | /opt/plant_virus_db/primer_design_server/ | step1-4 数据在 246 home |
| 5.host_classify | 宿主分类分析 | 离线 | 无 | 无 | ~/plant_virus_db/4.host_classify |
| 6.knowledge_rag | AI 知识库 RAG | FastAPI | /knowledge/ | /opt/.../6.knowledge_rag/ | 无 |
| 7.literature_tracker | 文献追踪 | Flask | /literature/ | /opt/.../7.literature_tracker/ | 无 |
| 8.plant-insect | 病毒-媒介-宿主库 | Flask | /vector/ | /opt/.../8.plant-insect/ | 无 |
| 9.metabuli | 宏基因组分类 Web | Flask | /metabuli/ | /opt/.../9.metabuli/ | 无 |
| 10.virus_photos | 症状图库 | 静态 | /photos/ | /opt/.../docs/ + docs/data/ | 无 |
| 11.antiviral_genes | 免疫基因图谱 | 静态 | /genes/ | /opt/.../docs/genes/ | 无 |
| 12.pamirdb | PV-miRNA 预测站 | stdlib HTTP | /pamirdb/ | **/opt/pamirdb（非镜像目录）** | 无 |
| 13.onekp_virus | 1KP 病毒 Dashboard | Dash | /onekp/ | /opt/.../13.onekp_virus/ | 无 |
| 50.sra_surveillance | SRA 植物病毒监测 | Flask | /sra/ | /opt/.../50.sra_surveillance/ | **建库在 246** |
| 14.rvpsd_structures | 蛋白结构统一入口 | 静态 | /structures3d/ | /opt/.../14.rvpsd_structures/webapp/ | 无 |
| 15.uniprot_plant_virus_structures | UniProt 结构对账 Atlas | 静态 | /structures3d/atlas/ | /opt/.../15.uniprot_plant_virus_structures/webapp/ | 无 |
| 16.fold_web | ColabFold 队列 | Flask | /foldweb/（Basic Auth） | 同仓库目录 | 无 |
| 17.genome_proteome | 蛋白组/代表聚类 | 离线 | 无独立页（经 19 API） | 无 | 无 |
| 18.homology_modeling | AF3 模板同源建模 | 离线 | 无独立页 | 无 | **跑在 246** |
| 19.api_gateway | REST API v1 | Flask | /api/v1/ | /opt/.../19.api_gateway/ | 无 |
| 20.coverage_audit | 覆盖审计+证据库 | 离线 | /coverage/ /evidence/ | 无 | 无 |
| 21.symptom_harvest | 症状采集扩增 | 离线 | /photos/ | 无 | 无 |
| 22.agent_benchmark | 155 题确定性评测 | 离线 | 打线上评测接口 | 无 | 无 |
| 51.outbreak_context | 疫情上下文采集 | 离线 | /alerts/ | 无 | 无 |
| dsRNAmax | dsRNA 抗病毒设计流水线 | Go+Python+FastAPI | 独立项目（不挂 39） | 独立项目 | **Stage 3-4 在 246** |
| docs/ | 静态站 + 数据 | 静态 | / | /opt/.../docs/ | 无 |
| deploy/ | nginx/巡检脚本 | — | — | /etc/nginx/conf.d/plant-virus.conf | 无 |
| scripts/ | 站点工具脚本 | — | — | /opt/.../scripts/ | 无 |
| tools/bio_tools | bio 工具包 | — | — | /opt/.../tools/ + venv /opt/plant_virus_db/venvs/biotools | 无 |
| oneoff_scripts/ | 一次性修复脚本 | — | — | 部分硬编码 /opt 与 39 | 无 |
| analysis/ | 研究工作区 | — | — | — | 提及 246（256 核） |
| archive/ | 历史归档（git 忽略） | — | — | — | — |

---

## 4. 逐模块详表

### 4.1 模块 1 — `1.Prepare_plant_virus_pipeline/`

**定位**：七大阶段 A-G 数据流水线（下载/清洗/聚类/分类）。现行唯一一键入口 `run_all.sh`（733 行：断点续跑、`--from F1` 强制重跑、`--audit` 只读体检、`--check` 依赖自检）。

#### 入口链

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| `run_all.sh` | A-G 全流程 + 归档 + 规范层 + 体检 | `-w` 工作目录（默认 `~/plant_virus_db`）+ 7 个原始文件（AllNucleotide.fa.gz、AllNuclMetadata.csv、VHostMetadata.tsv、virushostdb.tsv、VMR xlsx、names.dmp、nucl_gb.accession2taxid） | 工作目录骨架 1.virus-host_db / 2.plant-virus.db / 4.host_classify / 5.virus.ref.build.db + 运行期 3.final-ref-virus.db（软链归档）/ 6.logs / 7.canonical / 7.audit/<时间戳> |
| `monthly_update.sh`（128 行） | 月度增量主控（8 Phase，cron `0 3 1 * *` 挂 39） | `docs/data/incremental_status.json` 的 last_sync_date（回退 2026-07-29） | 日志 `archive/incremental_update.log`；U1 → merge_to_ref → 写回状态 → V1 → dashboard_stats → makeblastdb → metabuli 重建 → PAmiRDB 刷新 → alias 索引 → 全局索引 |
| `summarize_pipeline.py` | 从各阶段产物抓数字生成总结 | 各阶段产物 | `6.logs/pipeline_summary.txt` |
| `_check_deps.sh` | 服务器依赖自检 | 本机环境 | 控制台 |

#### 阶段 A-G

| 阶段 | 脚本 | 输入 | 输出（相对工作目录） |
|---|---|---|---|
| A1 | `A1_check_data.py` | VHostMetadata.tsv | A-merge/summary.csv |
| A2 | `A2_merge_vhost_vhdb.py` | virushostdb.tsv + VHostMetadata.tsv | A-merge/Merged.VHostMetadata.tsv |
| A3 | `A3_vhost_imputer.py` | Merged 表 | A-merge/Merged.VHostMetadata.imputer.tsv |
| A4 | `A4_add_lineage.py` | imputer.tsv + taxdump | A-merge/Merged.VHostMetadata.lineage.tsv |
| B1 | shell（xlsx2csv） | VMR xlsx | B-ictv/VMR_MSL41.tsv |
| B2 | `B1_vmr_split_by_host.py` | VMR + lineage | B-ictv/VMR_Split_By_Host/VMR_<Category>.tsv |
| C1 | `C1_virus_host_info_extract.py` | AllNuclMetadata.csv + lineage + accession2taxid | C-host_classify/host_extract/Final_Virus_Host_Lineage.tsv |
| C2 | `C2_classify_by_host.py` | Final_Virus_Host_Lineage.tsv | C-host_classify/VHostMetadata/<Category>.tsv |
| C3a/b | `C3a_algae_split.py` / `C3b_animal_subsplit.py` | Plant/Animal TSV | Algae.tsv / Animal 细分 5 表 |
| C4 | `C4_clean_all_tsvs.py` | VHostMetadata/*.tsv + VMR | C-host_classify/classified_clean/<Category>.tsv |
| D1 | `D1_extract_and_check_fasta.py` | classified_clean/Plant.tsv + AllNucleotide.fa.gz | D-sequences/Plant_Extracted_Sequences.fasta + 3 件清单 |
| D2 | `D2_download_missing.py` | missing accessions | D-sequences/Downloaded_Plant_Viruses.fasta |
| D3 | run_all 内联 | 两个 fasta | D-sequences/Plant_Virus_Full.fasta + plant.virus.id |
| E1-E4 | E1_extract_metadata / E2_fetch_topology / E3_merge_topology / E4_add_ncbi_names | plant.virus.id + metadata.csv + names.dmp | E-metadata/Plant_Virus_Full.Info.tsv |
| F1-F4 | F1_analyze_summary / F2_classify_segmented / F3_metadata_dedup / F4_seqkit_mmseqs_rescue | Info + VMR + Full fasta | F-dedup/…（元数据去重 17,998 → 双引擎 13,030） |
| G1-G3 | G1_seqid_to_taxid / G1b_add_length / G2_vclust_cluster / G3_derep_evaluate | rmdup fasta + accession2taxid | G-cluster/Plant_Virus_Ref.fasta + Info + clusters_with_LCA.tsv |
| G2b | `V1_vmr_directed_collect.py`（幂等） | VMR + Ref | 原地补收 Ref Info/FASTA |
| G4 | pyrodigal-rv + `G4_gene_coverage.py` | Ref fasta | H-virus_genes/virus.gene_pep.fasta + virus_genes_cov.tsv |
| 归档 | run_all 内联软链 | G/E/D/H 产物 | 3.final-ref-virus.db/ 软链归档 |
| 规范层 | lib/build_species_canonical.py + build_segment_canonical.py | Ref Info + VMR xlsx | 7.canonical/*.canon.tsv + *.segnorm.tsv |
| 体检 | lib/audit.py | 工作目录 + VMR | 7.audit/<时间戳>/audit_summary.md（与上一快照对比） |
| 增量 | `U1_incremental_update.py` | NCBI PDAT/MDAT 双日期 + docs/data Info | docs/data/incremental_updates/<时间戳>/ + 原地追加 Full + DATA_VERSION |
| 修复 | `R1_repair_nuc_completeness.py` | docs/data Info | 原地改写 Full/Ref Info（历史 344 条误标修复） |

#### 结果（口径以 DATA_VERSION 为准）

- **DATA_VERSION（2026-10-27）**：Ref 9,183 / Full 211,378 / 物种 5,171 / NCBI 源 2026-10-27
- 246 工作区实测：`~/plant_virus_db` 含 1.virus-host_db、2.plant-virus.db、3.final-ref-virus.db、4.host_classify、5.virus.ref.build.db、6.logs + 嵌套旧布局仓库副本（legacy）
- 本地镜像 `docs/data/`：Ref.fasta 9,183 条（实测 header 数）+ Full.fasta 211,379 headers（⚠️ 比 Info.tsv 211,378 行多 1 条孤儿）
- 本地缺：virus_genes_cov.tsv、clusters_with_LCA.tsv、G-cluster 产物（只在 246 工作目录）

### 4.2 模块 2 — `2.Build_plant_virus_db/`

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| `build_virus_db.py`（824 行） | 18 种下游工具库（核酸 13 + 蛋白 5：metabuli/kraken2/diamond/mmseqs/CAT 等） | --nuc-fasta（docs/data/Plant_Virus_Ref.fasta）+ --prot-fasta（Plant_Virus_proteins.faa）+ --tax-dir | --work-dir 下 18 个库目录 + id2taxid.map + unmapped 清单 + logs |
| `batch_class.reads.py`（619 行） | 宏病毒组批分类（多工具并行、样本级压平、断点续传） | -i FASTQ 目录 + -d 库大目录 | -o 结果根：各工具样本级结果 + logs |
| `batch_virus_depth.py`（873 行主链） | 参考基因组深度定量 V42.4（绝对覆盖度+泊松 ratio+TPM+unique reads 双轨过滤） | -i 样本 + -r Ref.fasta + --ref_info | -o: index/ bam/ pseudo_quant/ stat/ summary/all_viruses.*.tsv plots/ |

**结果与位置**：本地无库产物；39 上 `/opt/plant_virus_db/ref.virus.build.metabuli_db`（910 MB，`9.metabuli/rebuild_metabuli_db.sh` 管理）+ `/opt/plant_virus_db/blast_db/plant_virus_ref`；246 上 `~/plant_virus_db/5.virus.ref.build.db`（批分析用）。

---

### 4.3 模块 3 — `3.virus_explorer/`

**定位**：Dash 数据浏览器（8 面板 + AI 摘要 + 病毒实体页）。生产入口 `app.py`（4,599 行）→ gunicorn 127.0.0.1:8050，systemd `virus-explorer.service`，线上 `/explorer/`，39 路径 `/opt/.../3.virus_explorer`。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| `app.py` | Dash 主应用（8 面板+筛选联动+AI 摘要，导出 server） | docs/data/Plant_Virus_Full.Info.tsv + Full.fasta + primers/primer_reference.tsv + name_mapping.tsv + host_analysis + evidence.json + outbreak_context.json + 8/virus_vector_merged.json + 14 structures_index.json + 20 coverage_matrix.tsv + 7 papers.json | 页面运行时生成；本地缓存 .cache/explorer_data.pkl（88.7 MB） |
| `app_server.py` | **DEAD CODE**（文件头明写，README 误称生产版） | — | — |
| `phylogeo_offload/phylo_offload.py` | 39 侧任务投递桥（MAFFT/FastTree） | — | spool /opt/.../virus_explorer/phylo_jobs（旧目录名无 3. 前缀） |
| `phylogeo_offload/worker_246.py` | 246 侧 worker（cron，硬编码 root@39.106.101.94） | 39 的 spool | 跑树回传 |
| `virus-explorer.service` | systemd 单元 | — | gunicorn -w 1 --threads 4 127.0.0.1:8050 |
| `deploy.sh` | 旧部署脚本（/opt/virus_explorer，DEPRECATED） | — | — |

**结果**：线上 `/explorer/`、`/virus/`（301）。本地缺 `7.literature_tracker/papers.json` 和 `genome_annotations/`（仅服务器有）。
**246**：worker_246.py 在 246 侧跑。

### 4.4 模块 4 — `4.virus_primer/`

**定位**：五步引物流水线 + Flask Web（在线设计 / Agent 任务层）。线上 `/primers/`，39 路径 `/opt/plant_virus_db/primer_design_server/`，端口 5000，systemd `primer-web.service`。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|

（step1-4 默认在 246 的 $HOME 路径跑；web 与在线设计在 39。下方表为脚本清单）
| step1_parse_db.py | 解析参考库、按物种拆分 FASTA | ~/plant_virus_db/2.plant-virus.db/D-sequences + E-metadata | ~/split_species_new/（物种 FASTA + species_index.tsv） |
| step2_design_primers.py | 四引擎设计（Primer3 PCR/qPCR、varVAMP 简并、Olivar tiled、LAMP 外挂） | split_species_new | ~/designed_primers_new/all_primers.tsv |
| step3_validate_primers.py | BLAST 特异性 + 二聚体/发夹验证 | all_primers.tsv | ~/designed_primers_new/all_primers_validated.tsv |
| step4_build_database.py | 建 SQLite 三表（taxonomy/primers/validation） | validated | ~/primer_database_new.db → 部署为 39 的 primer_database.db |
| step5_web_server.py（3,580 行） | Flask Web 生产入口 | primer_database.db + docs/data 共享元数据 | HTTP；在线设计任务 design_jobs/<job_id>/ |
| design_web_routes.py | /design + /api/design/* + /api/agent/* | species FASTA | results.json/tsv |
| primer_design_service.py | DesignJobManager（子进程跑 step2） | species FASTA | design_jobs/<job_id>/ |
| agent_api.py | /api/agent/plan|run|log|trace|health，JSONL 审计 | — | ai_log.jsonl |
| agent_research.py / species_profile.py / onekp_profile.py | 有界只读研究任务 / 物种画像 / 1KP 关联 | — | — |
| design_lamp.py | 独立 LAMP 设计器（SantaLucia 热力学） | — | — |
| run_all_steps.sh | 五步一键（BIN=~/bin、DB_DIR=~/plant_virus_db/2.plant-virus.db） | 246 home 默认路径 | split_species_new → designed_primers_new → primer_database_new.db |
| deploy_prod.sh | 只上传 step5_web_server.py（⚠️ 不部署 design_web_routes/agent_api 等） | — | 39 /opt/plant_virus_db/primer_design_server/ |

**结果**：线上 `/primers/`：83,830 对去重引物 / 4,789 种 / 50 科（103,642 设计去重后合库，2026-10-16 上线）。
**注意**：`step5_web_server_PROD.py` 未被 deploy_prod.sh 使用（线上跑 step5_web_server.py）；README「设计服务 5001」说法与代码不符（设计路由挂在 5000 主 Flask）。

---

### 4.5 模块 5 — `5.host_classify/`

**定位**：12 个离线分析脚本（跨界重叠/宿主概率/contig 分类/网络图）。无端口无路由。输入=246 工作目录 `~/plant_virus_db/4.host_classify` 下 C4 的 classified_clean TSV，产物 cross_analysis/ 细表+图。本地仅有 figures/ 2 张 PNG；统计表/网络图未入库未上线。246：`~/plant_virus_db/4.host_classify`。
**246**：`~/plant_virus_db/4.host_classify`。

### 4.6 模块 6 — `6.knowledge_rag/`

**定位**：Flask :5002。`/query`（BM25 检索 + DeepSeek 生成）、`/query/stream`（SSE）、`/search`、`stats`、`/conversations`、`/research`（确定性深度报告，带引用）；外部网页证据 UA 39.106.101.94。systemd 单元 `knowledge-rag.service`（单元文件不在仓库）。线上 `/knowledge/`，39 路径 `/opt/.../6.knowledge_rag/`。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| api_server.py | Flask 主服务（/query BM25+DeepSeek、/query/stream SSE、/stats、/conversations、/research 由 research_api.py 注册） | databases/{ictv_md,dpv_md,viroiddb.json} + 7/web/data/*.json + docs/data/antivirals.json；另调 19 API（PVDB_API_URL=127.0.0.1:5010） | HTTP；会话库 /opt/plant_virus_db/knowledge_chats.db（39） |
| retriever.py | 纯内存 BM25 段落级知识库 | 同上 | 启动时建内存索引（无落盘索引） |
| research_api.py | 确定性深度研究报告（分节 BM25 → 带引用 Markdown/HTML） | 同上 + web_evidence 抓外部网页 | /research 页 + API |
| web_evidence.py | 研究报告的外部网页证据抓取（UA=39.106.101.94） | 公开网页 | 证据片段 |
| pv_rag/ 子项目 | 全栈 RAG（PostgreSQL 16 + Qdrant neblab_abstracts 193,277 vectors；CLI pv-ingest/pv-eval） | rag-db/ + OpenAlex/PubMed | PG + Qdrant + bm25s_cache/ |
| pv_rag/scripts/_index_abstracts.py | Qdrant 构建脚本（摘要分块→embedding→upsert≤200/批） | rag-db 摘要 | collection pv_chunks / neblab_abstracts |
| pv_rag/scripts/reindex_all.py | PG METADATA_ONLY 文档补索引 | PG | Qdrant |
| pv_rag/scripts/_ingest_plant_insect.py | 跨模块：读 8 的 TSV → pv_records → Qdrant | 8/virus_vector_host.tsv | pv_records |
| smoke_run.sh / pv_smoke_run.sh | 冒烟（neblab :8000 / pv :8001） | — | — |

**结果**：线上 `/knowledge/`、`/knowledge/research`；pv_rag **未上线**（本地 :8001）。
**246**：无。

### 4.7 文献追踪 — `7.literature_tracker/`

**定位**：Flask :5003，systemd `literature-tracker.service`，线上 `/literature/`，39 路径 /opt/.../7.literature_tracker/。cron 周一 06:00 跑 `pipeline.py auto`（update_cron.sh 写入 crontab，39 上）。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| api_server.py | Flask 主服务（/literature/ 页 + /literature/api/*） | papers.json + web/data | HTTP |
| pipeline.py | 编排 CLI：fetch → dedup → summarize → build → digest | 四源检索 API | data/papers.json（77 MB）+ web/data/ 85 文件 + daily/ |
| fetch_pubmed.py / fetch_preprints.py / fetch_linked_papers.py / fetch_species_papers.py / europepmc_v2.py | PubMed/bioRxiv/Crossref/OpenAlex 四源 + ELink/EuropePMC 补充 | 外部 API | raw JSON |
| dedup.py | PMID→DOI→标题 fuzz 三级去重 | raw | papers.json |
| summarize_*.py（4 个） | LLM 13 字段结构化摘要（DeepSeek，key 在 39 /opt/plant_virus_db/.env） | papers.json | 原地更新 papers.json |
| build_data.py | papers.json → 年份/统计/周刊月刊 Web 数据 | papers.json | web/data/ 85 文件 |
| digest.py | 周/月 AI Digest | papers.json | data/daily/ |
| update_cron.sh | 写 crontab：周一 06:00 auto + digest + build | — | crontab（39） |
| web/deploy_web.py | paramiko 同步到 39 | — | 39 /opt/.../7.literature_tracker |

**结果**：线上 `/literature/`、`/literature/v2/`；精选 6,525 篇（master 33,325）；本地 data/papers.json 77 MB、pubmed_records/ 8.25 GB（gitignore）。
**246**：无。

---

### 4.8 媒介-宿主库 — `8.plant-insect/`

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| scrape_wur.py | 爬 library.wur.nl 全量 | WUR 网站 | wur_virus_full.tsv（1,654 行） |
| build_vector_db.py | VH + WUR 整合主脚本（两级自动匹配） | virus_vector_host.tsv（VH，2,071 行） + WUR + name_mapping.tsv | virus_vector_merged.json（1,803 = 447 VH + 1,356 WUR-only） + vector_merge_review.tsv |
| build_lit_edges.py | 文献证据边（默认以线上 _live_lit_ref.json 10,187 边快照为基线） | papers.json + ICTV 名归一 | vector_host_lit.json（9,958 边 / 3,527 病毒 / 4,687 文献） |
| supplement/ 管线（run_supplement.py 等） | EuropePMC 全文 + Crossref 校验 → 15 列同构行 | EuropePMC | supplement_rows.tsv（2,071 行）+ supplement_evidence.tsv |
| merge_into_live.py | 带守卫原地写回主表 | patch | 原地写 virus_vector_host.tsv（备份/模式/必填守卫，临时文件+rename） |
| api_server.py | Flask :5005，/vector/ + /vector/data/<dataset>（懒加载+ETag） | merged json + vector_page.html | HTTP |
| visualize_all.py | 4 张出版图 | merged json | Fig1-4 PNG（模块目录） |

**结果**：线上 `/vector/`（1,803 病毒 / 1,375 三元组 / 1,654 WUR 记录）。
**246**：无。

### 4.9 模块 9 — `9.metabuli/`

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| metabuli_api.py | Flask :5004 | 上传 FASTA（≤100 MB）/ examples | HTTP；/classify 异步队列、/cdd、/blastn、/blastx、/genbank/<acc>（GB_CACHE_DIR=/opt/plant_virus_db/genbank_cache） |
| metabuli_page.html | SPA 5 标签 | — | — |
| primer_design/（JobManager + step2） | 引物设计任务 | species FASTA（39 primer_design_server/split_species/species） | /opt/plant_virus_db/metabuli_jobs/primer_design/<job_id>/ |
| build_taxid_lineage.py | nodes/names.dmp → 8 级谱系（22,190 taxid） | /opt/plant_virus_db/taxonomy | 39 侧 9.metabuli/taxid_lineage.tsv（gitignore） |
| fetch_examples.py | TMV/PVY/CMV/PSTVd RefSeq | NCBI efetch | metabuli_examples.json |
| rebuild_metabuli_db.sh | 重建 910 MB 库（.new → 原子换库 → .prev + 重启 metabuli-api） | Ref fasta + /opt taxonomy | /opt/plant_virus_db/ref.virus.build.metabuli_db |
| rebuild_kunpeng_db.sh | Kun-Peng 库重建 | Ref fasta | /opt/kunpeng/kp_db |
| genus_lens | 属均长表 | — | — |

**结果**：线上 `/metabuli/`；库 /opt/plant_virus_db/ref.virus.build.metabuli_db；jobs /opt/plant_virus_db/metabuli_jobs（2h TTL）；genbank_cache /opt/plant_virus_db/genbank_cache。
**246**：无（月更 Phase 6 由 39 的 cron 调 rebuild 脚本）。

---

### 4.10 模块 10 — `10.virus_photos/` 症状图库（静态）

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| scrape_eppo.js + scrape_eppo_photos.py | EPPO Playwright 抓取（caption/摄影师） | EPPO 在线 | eppo_gallery.json + TSV |
| extract_dpv.py / extract_dpv_tags.py | DPV md+images 抽图 | `D:/桌面/NEBLab/rag-db/dpv_database` | dpv_gallery.json + docs/data/dpv_images/（1,230 张） |
| extract_all_4086.py | 4,086 篇 PDF 抽图（PyMuPDF，断点/失败清单） | 7/pubmed_records | extracted/all_pdf_images/ 15,314 张 + pdf_images.tar 1.07 GB |
| extract_book/parse/rebuild | 专著 docx → 图库 | 15587070.docx | book_gallery.json + docs/data/book_images/ |
| scrape_openi.py | NIH Open-i API 检索 PMC 附图 | Open-i API | openi_gallery.json |
| build_unified_gallery.py | 五源合一 | 各源 gallery json | docs/data/unified_gallery.json（**实测 3,183 条 / 10 个 source 标签**） |
| normalize_symptoms.py | 双语症状表 | — | docs/data/symptom_table.json |
| classify_plant/color/delete_grayscale | HSV 植物/非植物分流 | — | plant/non_plant 分流 |
| build_lit_gallery.py | 文献 PDF 图 → lit entries | — | extracted/lit_gallery_entries.json |

**结果**：线上 `/photos/` fetch data/unified_gallery.json + data/symptom_table.json；21 模块回填 pdf_sym/oa_photo/oa_pdf/web_photo 标签后达 3,183 条/10 标签（README 2,975/6 已旧）。
**246**：无。

### 4.11 模块 11 — `11.antiviral_genes/` 免疫基因图谱（静态）

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| build_index.py | 读 data/*.json → index.html 仪表盘 | data/*.json | index.html（模块内） |
| build_gene_browser.py | 生成 gene_browser.html（嵌入/合并 data/gene_data.js 3.29 MB） | data/*.json | gene_browser.html |
| build_nlr_panel.py | RefPlantNLR xlsx + InterPro → refplant_nlr_data.json | Table_S1 xlsx + interpro | refplant_nlr_data.json |
| fetch_ncbi.py / fetch_ncbi_srna.py | Entrez 批量取 NLR/sRNA 基因 | NCBI（需 NCBI_EMAIL） | data/*.json |
| build_references.py / build_ups_references.py | → gene_references.json / ups_references.json | 文献 | 两个 references json |
| scrape_pvsirnadb.py | Playwright 爬 PVsiRNAdb | PVsiRNAdb 网站 | pvsirnadb_vsirna.tsv（33 MB 级） |
| count_mirna.py | miRNA 种内去重统计 | miRBase/PlantRG FASTA | miRNA_final_stats.json |
| add_nlr_virus.py | NLR 病毒关联并入 all_genes_classified.json 与 gene_data.js | 文献 | 原地更新 |

**结果**：线上 `/genes/`（NLR 415 / sRNA 11,780 / UPS 3,996 / miRNA 83,166）。模块内 build 产物与部署副本 `docs/genes/` 的 md5 不同且 docs 副本更新（另有加工环节，环节脚本不在仓库，待核）。
**246**：无。

### 4.12 模块 12 — `12.pamirdb/` PV-miRNA 预测站

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| backend/server.py | stdlib HTTPServer :8000 | pamirdb.sqlite（首启自动建库导入） | HTTP；默认优先服务 index_new.html |
| run.py | --pipeline / --all / --port | — | — |
| run_v7.sh | v7 宿主过滤管线一键（60 workers，日志 /tmp/pamirdb_logs） | miRNA + CDS | data/predictions_v7_annotated.json（218,466 条全量；核心 14,314，2026-11-17 方向修复重跑） |
| scripts/alignment.py | 自研 Smith-Waterman 引擎 | miRNA×CDS | 靶标预测 |
| scripts/pipeline_v7_host_filtered.py / virus_genes.py / generate_full_data.py / build_web_data.py | 预测/病毒 CDS 注释/全量/web 数据 | 11 面板数据 | data/web/*.js（families/genes/mirnas/predictions/species/summary/viruses） |
| scripts/deploy_prep.py | 生成 nginx conf + pamirdb.service 模板 | — | 部署到 /opt/pamirdb（User=nobody） |
| network.html | 网络页（Top 80 / 218,466 预测） | — | — |

**结果**：本地产物 pamirdb.sqlite（WAL，四表 mirnas/viruses/virus_hosts/predictions） + data/web/*.js；预测 218,466 条（核心 14,314）。
**线上**：/pamirdb/ → 39 的 /opt/pamirdb（**旧版**，2026-09-19 后未部署；线上 /api/predict 因版本错配报错）。
**246**：~/pamirdb（历史工作物料：backend/ + chunk 日志 + alignment.py.b64）。

### 4.13 模块 13a — `13.onekp_virus/`

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| onekp_app.py | Dash 应用（/onekp/，端口 8051） | 模块目录内 TSV 主数据（路径写死） | Dash 页面 + associations.csv 导出（118 条关联） |
| prep_onekp_data.py | 预处理 | 原始 TSV | .cache/onekp_data.pkl |
| enrich_onekp_data.py | 宿主富集 | onekp_data.pkl | .cache/onekp_enriched.pkl |
| analyze_full.py / analyze_novel.py | 全量/新病毒分析 | pkl | 统计表 |
| check_onekp_meta.py | 样本元数据校验 | onekp_all_samples.csv | 控制台 |
| deploy_onekp_to_prod.py | paramiko 上传代码+pickle+TSV+conf 并重启 | — | 39 的 13.onekp_virus/ |
| onekp-dashboard-prod.service | 本地留存 unit（线上名 onekp-dashboard.service） | — | — |

**结果**：线上 `/onekp/`。本地有 TSV 主数据 + .cache pickle。
**246**：无。

### 4.14 模块 13b — `50.sra_surveillance/`

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| sra_app.py | Flask 只读服务（6 板块+下钻+API） | scp 回的 .db | HTTP |
| build_surveillance.py | 在 246 跑 DuckDB 建聚合库 | 246 ~/plant_virus_mining 的 parquet 层 | 246 60_surveillance_db/sra_surveillance.db（52 MB） |
| build_detail.py | 下钻明细库（**本地缺，只在 246**） | 同上 | sra_detail.db（436 MB，6 索引） |
| sra_charts.js / sra_table.js | 前端组件 | API | 页面 |
| sra-surveillance.service | systemd（unit 不在仓库） | — | gunicorn 127.0.0.1:5007 |

**输入（246 ~/plant_virus_mining）**：00_raw/taxonomy_dim + metadata parquet、01_refs 50 科名单、02_master/plant_runs_master.parquet、04_virome 两个 parquet、15_coincidence/coin3.db + 15_v3_summary.csv。
**结果**：线上 `/sra/`。本地缺两个 .db 与 build_detail.py（只在 246 的 60_surveillance_db/；README 写的 06_surveillance 是旧路径名）。

---

### 4.15 模块 14 — `14.rvpsd_structures/`

**定位**：蛋白结构统一入口（外壳 + RVPSD/VAD/AFDB/vpSAT 查看器）。nginx alias 挂 `/structures3d/`，39 路径 `/opt/.../14.rvpsd_structures/webapp/`。核心数据 `webapp/data/structures_index.json`（4,252 种 / 53,240 模型，2026-10-27 更新）。

**本地结构目录（14 模块内）**：

| 目录 | 文件数 | 形态 |
|---|---:|---|
| structures/（RVPSD CA-trace） | 17,918 | PDB |
| structures_fullatom/（RVPSD 全原子） | 14,843 | PDB |
| _candidates/ | 4,481 | PDB |
| _domains/ | 3,250 | PDB |
| _vp/（vpSAT ESMFold） | 2,909 | PDB |
| _afdb/（AlphaFold DB 官方） | 260 | PDB |
| structures_vad/ + structures_vad_dimers/ | 2,033 + 2,009 | PDB |

**246**：无。
**注意**：统一索引 url/fmt 字段未被 rvpsd.html 查看器消费；AF3/Modeller/SELF/PDB/AFDB 条目 32,290 条无查看器分支（数据已合并、查看器未接通）。
### 4.16 模块 15 — `15.uniprot_plant_virus_structures/`

**定位**：UniProt 结构对账 Atlas，nginx alias 挂 `/structures3d/atlas/`。蛋白级索引 `structures_index.tsv`（4,810 条；BFVD 3,333 / RVPSD,BFVD 548 / AFDB,RVPSD,BFVD 258 / 空来源 220 / SELF 145 等）。线上 canonical 39.106.101.94。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| pipeline/uniprot_structure_fetch.py | UniProt 全量 TSV 拆分后批量下 PDB mmCIF / 逐条探测 AFDB（断点续跑） | UniProtKB REST 2026_03（taxonomy_id:10239 + 宿主过滤） | structures_pdb/ 218 cif + structures_alphafold/ 435 cif |
| pipeline/sifts_sweep.py | EBI SIFTS 反查 PDB 补滞后 | SIFTS | 补 4 个 PDB |
| pipeline/build_structures_index.py | 蛋白级索引（PDB/AFDB/RVPSD+BFVD 回写） | 多源 | structures_index.tsv 4,810 |
| archive/bfvd_lookup.py | BFVD API 逐条查询并回写 | BFVD API | 回写 bfvd_cluster/sources |
| pipeline/prepare_colabfold_input.py | 3,698 条 ColabFold 输入包（3,394 normal + 304 多聚） | index | colabfold_input/ |
| pipeline/prepare_alphafast_input.py | 365 条 AF3-dialect JSON | index | alphafast_input/ |
| webapp/build_data.py | 读 index + coverage → 前端 JSON（幂等） | tsv + virus_coverage.tsv | webapp/data/{stats,proteins,virus_coverage,genome,structures_index_merged}.json |
| webapp/viewer.html | 3Dmol 查看器 ?acc=&src=pdb|af|self | 结构文件 | 页面 |

**结果**：线上 `/structures3d/atlas/` 顶部横幅读 genome.json（9,022 基因组 / 29,059 蛋白 / 11,017 代表，26,788（92.2%）已有结构）。
**246**：无。
**注意**：structures_index_merged.json（与 14 的 index 逐字节相同）与 genome.json 未入 git；20 号审计仍引用 merged 且标落后 142 条 SELF。

### 4.17 模块 16 — `16.fold_web/`

**定位**：ColabFold 队列 + 手动上传入库。nginx `/foldweb/`（Basic Auth）→ 127.0.0.1:8800。仓库内无 systemd 单元。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| app.py | Flask 路由/上传/API | UniProt collector 按 accession 拉序列 | HTTP |
| foldcore.py | SQLite 任务队列 + collector + runner（colabfold_batch）+ ingest（rank_001 + mean pLDDT → structures_selffold/{acc}.pdb，index sources += SELF） | colabfold_input/ + pending lists（3,698 条） | structures_selffold/ + index 原子写回 |
| templates/index.html | 单页 UI（覆盖率/自动任务/手动上传/结果入库/队列表） | — | — |
| smoke_sandbox.py / test_stub_predictor.py | 无 GPU 沙箱冒烟 | — | — |
| no_gpu_predict.sh | 无 GPU 禁自动预测 | — | 39 无 GPU：只支持上传 FASTA / 上传 ZIP 入库 / Foldify 导出 / 统计面板 |
| models/af3.bin.zst | AF3 权重文件（1.02 GB） | — | — |
### 4.18 模块 17 — `17.genome_proteome/`

**定位**：蛋白组提取 + MMseqs2 代表聚类 + 结构覆盖对账 + 独立分子系统发育子流水线（phylo_download/ → /phylo/ 分子树）。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| oneoff_scripts/pv_proteome/fetch_all_proteins.py | 从 9,022 基因组 accession 经 NCBI efetch 拉 29,059 条蛋白（断点续跑） | docs/data/Plant_Virus_Ref.fasta | Plant_Virus_proteins.faa |
| MMseqs2 easy-cluster（50% id / cov 0.8） | 结构代表聚类（90% 档几乎不省，弃用） | Plant_Virus_proteins.faa | 11,017 结构代表 + cluster50_* 文件 |
| phylo_download/ 子流水线 | run_pipeline.sh 编排 fetch_genbank → extract_cds → build_segmap → infer_segment → plan_trees → select_markers → build_supermatrix → build_trees | GenBank CDS | results/ trees/ supermatrix/（→ /phylo/ 分子树） |
| coverage_report.tsv 等对账产物 | 一次性运行产物 | 多路对账 | coverage_report.tsv（11,017 代表逐条覆盖标记） |

**结果**：经 19 API 暴露 /api/v1/proteomes/coverage 与 /api/v1/proteomes/reps；覆盖口径进入 15 Atlas 横幅。
**246**：无。
**注意**：17 README（969/11,017，10-07）vs STRUCTURE_ACCOUNTING.md（4,159，10-24）vs HOMOLOGY_TRANSFER_REPORT.md（余额 4,469，10-28）三份文档三个口径，以 10-28 为最新。
### 4.19 模块 18 — `18.homology_modeling/`

**定位**：AF3 模板同源建模（Modeller），跑在 246。模块内只有 5 个脚本，数据全部在 246 `~/plant_virus_db_homolog/`。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| cif2pdb.py | AF3 cif → PDB（gemmi，去 altloc/氢） | AF3 cif | templates_pdb/ |
| split_seqs.py | 按 worklist 拆成员单序列 fasta | Plant_Virus_proteins.faa + model_worklist.tsv | seqs/ 16,573 fa |
| model_one.py | 单条 Modeller 建模 | seq/template | work/<idx>/model.pdb + DOPE |
| runner.sh | 单任务包装（建模→搬 models/→清理，可断点续跑） | — | models/{ID}.pdb + .dope |
| run_all.sh | xargs 并行调度（246 上 200 并行约 25 分钟） | worklist | models/ |

**输入（246 ~/plant_virus_db_homolog）**：model_worklist.tsv 16,573 行（源自 2,496 个 cluster50 簇）、templates/ 2,496 AF3 cif、seqs/ 16,573 fa、Plant_Virus_Ref.Info.tsv。
**结果**：models/ 16,564 pdb + 16,564 dope（33,128 文件，**246 实测确认**）；失败 9 条在 full_run.log ERR。本地回传镜像 `15/structures_homology/`（2.7 GB，未入 git）。
**线上**：`/structures3d/structures_homology/`（nginx alias 到 15 模块，gzip_static on）。
### 4.20 模块 19 — `19.api_gateway/`

**定位**：全站只读 REST API v1，:5010，systemd `api-gateway`，nginx `/api/v1/`（限流 120 req/min/IP）。39 路径 /opt/.../19.api_gateway/。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| app.py | Flask 路由（/api/v1/<module>/<name>[/<key>]） | registry | HTTP |
| registry.py | 数据集注册表（唯一事实源） | docs/data 与各模块产物 | 52 数据集 / 18 模块 / 30 文档透传 / 10 手写端点 |
| store.py | SQLite 懒构建查询 | 各 TSV/JSON | cache/ds_<id>.db（50+ 个，gitignore，mtime 变化自动重建） |
| openapi.py | 生成 OpenAPI 3 | registry | /api/v1/openapi.json |
| mcp_server.py | MCP 10 工具 | registry | MCP 端点 /api/agent/* |
| smoke_test.py / mcp_test.py | 冒烟测试 | 线上 39 | 控制台 |

**结果**：52 数据集（README 写 48 已过期）；本地 cache/ 有 50+ SQLite。
**246**：无。

### 4.21 模块 20 — `20.coverage_audit/`

**定位**：全库覆盖审计与补充分层（离线）。产物进 docs/data → /coverage/ /evidence/ /methods.html；apply_facts.py --apply 写回 8/virus_vector_host.tsv。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| audit_coverage.py | 主审计 | species_crosswalk.tsv + Ref/Full Info + host_analysis + primer_reference + 8 merged json + 15 merged index + dpv_md + literature data.json + pamirdb viruses_full.json + global_search_index + symptom_table | out/coverage_matrix.tsv（5,098 种 + 表头）+ coverage_summary.json（5,098 种，2026-10-27）+ gap_priority.tsv（300 行）+ unmatched_sources.tsv |
| supplement/ 管线 | DeepSeek Search/Fetch 检索断言（host 37,831 / detection 108,199 / vector 6,954 / resistance 217 / management 110 条候选） | DeepSeek API | out/assertions/ 5 类候选 + out/deepseek/ + out/supplement/ + out/merge_patch/ |
| scripts/build_insight_pages.py | 前端数据 | audit 产物 | docs/data/{coverage_matrix.json, coverage_summary.json, evidence.json, evidence_summary.json} |
| test_pipeline_offline.py | 离线测试 | — | — |

**结果**：/coverage/ /evidence/ /methods.html + API coverage.matrix / evidence.records。
**246**：无。
**注意**：README 写 5,177 种（10-25）已旧于 out/coverage_summary.json 5,098 种（10-27）。
### 4.22 模块 21 — `21.symptom_harvest/`

**定位**：症状照片与症状描述扩增（四通道采集）。产物进 docs/data → /photos/。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| extract_dpv_text.py | DPV datasheet 正文抽症状描述 | DPV pdf 358 份 | out/dpv_text/ |
| extract_pdf.py | 本地 PDF 抽图 | 7/pubmed_records/scihub_pdfs（3,799 篇） | out/pdf_all/（3,250 篇出图、15,314 张） |
| harvest_symptoms.py / harvest_oa.py | DeepSeek Search/Fetch + PLOS/Frontiers 采集症状描述 | 公开网页 | out/sym_merged/ out/oa*/ |
| index_local_symptoms.py / harvest_epmc.py / reground.py / merge_verified.py | 核对返工 | EuropePMC | out/verified/ out/rg_*/ |
| assemble_pilot.py / render_pilot.py / make_db_patch.py / finalize.py / build_batch.py / run_all.py / merge_sym.py / ingest_photos.py / ingest_oa.py | 组装/入库 | out/ 产物 | docs/data/symptom_table.json（4,324 行 / 1,529 病毒）+ unified_gallery.json（3,104→3,183）+ 图片 docs/data/pdf_symptom/ |

**结果**：1,529 病毒有症状 / 800 病毒有照片（2026-10-26 返工后口径）。
**246**：无。

### 4.23 模块 22 — `22.agent_benchmark/`

**定位**：155 题确定性领域基准（taxonomy 40 / host_vector 30 / structures 20 / onekp 25 / 6 类 multi_hop 20 / unanswerable 20，种子 42，启发式判分无 LLM judge）。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| build_dataset.py | 生成 155 题 | Ref.Info + 8/vector_host + 15 index + onekp csv + dpv_md | dataset.jsonl + dataset_summary.md |
| run_eval.py | 调线上评测（DEFAULT_BASE=39） | dataset.jsonl | out/agent_benchmark_results.json + report.md |

**结果**：out/agent_benchmark_results.json + report.md。
**246**：无。

### 4.24 模块 23 — `51.outbreak_context/`

**定位**：疫情上下文采集层（17 源：EPPO Reporting/Alert、IPPC、NAPPO、EFSA 5 个 live 适配器 + 12 个 link-only 源）。

| 脚本 | 用途 | 输入 | 输出 |
|---|---|---|---|
| run_all.py | 调度 | 公开网页/RSS | out/context.db（sources/events/event_revisions/runs）+ context_events.tsv + source_status.json + summary.json（1,633 事件） |
| sources.py / adapters.py / normalize.py / store.py（SQLite 不可变修订） / export.py / http_util.py | 17 源采集/归一化/存储/导出 | RSS/网页 | out/ 四件产物 |
| export.py | 导出 docs/data 三个 JSON | out/ 产物 | docs/data/{outbreak_context.json, outbreak_sources.json, outbreak_summary.json} |
**结果**：/alerts/ + API context.events / context.sources + explorer 实体页 Outbreak Context 面板。docs/data 三个 JSON 由 export.py 产出：outbreak_context.json / outbreak_sources.json / outbreak_summary.json。
**246**：无。

### 4.25 dsRNAmax/（独立项目，详见其自带 SCRIPTS_OVERVIEW.md）

**定位**：端到端 dsRNA 抗病毒分子设计流水线 + Web 控制台。三层：L1 Go 引擎（dsRNAmax_v115）→ L2 Python 分析栈（靶准备→覆盖度→效价→脱靶→安全评分→引物→图表，43 脚本）→ L3 FastAPI Web（5-6 端点，webapp/app.py）。

| Stage | 内容 | 位置 |
|---|---|---|
| 0 靶标准备 | prep_targets.py / prep_pstvd.py / check_conservation.py | 本地 Windows |
| 1 选窗 | cocktail_driver.py 等调 dsRNAmax_v115.exe | 本地 |
| 2 效价打分 | dsrip_scoring.py | 本地 |
| 3 脱靶库+索引 | server_fetch_concurrent.py / server_build_medium.sh（36 物种 refseq_rna + bowtie2 索引，11 大物种 SKIP） | **246** |
| 4 三档脱靶扫描 | server_run_3tier_scan.sh → server_species_scan.py -m {0,1,2} | **246** |
| 5 安全评分 | safety_scoring.py | 本地 |
| 6 引物 | primer_design.py | 本地 |
| 7 汇总出图 | build_dashboard_data.py 等 | JSON | 仪表盘+图件 |

**全部 Stage 0/1/2/5/6/7 在本地；Stage 3-4 在 246（~/dsrna_deploy + probe_out/dsRNAmax_linux 为服务器编译产物）。**

---

## 5. 246 服务器工作区实地清单（2026-10-31 实测）

| 246 路径 | 内容 | 关联模块 | 状态 |
|---|---|---|---|
| `~/plant_virus_db` | 模块 1 工作目录骨架：1.virus-host_db / 2.plant-virus.db / 3.final-ref-virus.db / 4.host_classify / 5.virus.ref.build.db / 6.logs | 模块 1/2/5 | 活跃 |
| `~/plant_virus_db/plant_virus_db_pipeline` | **旧布局仓库副本**（virus_explorer、引物设计、render.yaml/Procfile——Render/Heroku 部署尝试遗留） | legacy | **遗留副本，勿当现役** |
| `~/plant_virus_db_homolog` | 模块 18：worklist 16,573 / templates 2,496 AF3 cif→PDB / seqs 16,573 fa / models **33,128 文件（16,564 pdb + 16,564 dope）** / full_run.log ERR 9 条失败 | 模块 18 | 活跃 |
| `~/plant_virus_mining` | SRA 监测数据与建库：00_data/10_core/20_relations/30_deepening/40_cases/50_contamination/60_surveillance_db{scripts/ + sra_surveillance.db 52M + sra_detail.db} 90_admin + DATA_INDEX/INDEX/STATUS/SUPERSEDED.md | 模块 13b | Oct 19 建库 |
| `~/eve_kingdom` | EVE 全景工作区（数百个 <物种>_v1.0 目录 + web_json/ 3 个 JSON + _audit/） | docs/eve | 活跃（EVE 页面数据源） |
| `~/eve_kingdom/web_json` | eve_landscape.json / eve_dynamics.json / eve_phylo.json（Sep 23） | docs/eve | 产物 |
| `~/pamirdb` | PAmiRDB 历史工作物料（backend/ + chunk 日志 + alignment.py.b64） | 模块 12 | 历史 |
| `~/dsrna_deploy` | dsRNAmax 服务器端物料（bench_*.fa/.out/.err + dsRNAmax/ 目录） | dsRNAmax | 历史 |
| `~/virome_phylo_pipeline` `~/goji_pipeline` `~/Lycium_EVE` `~/paper_eves` `~/gsa_eve_triage` 等 | EVE/病毒组研究工作区（手动触发） | — | 手动 |
| crontab（zhangwenda） | **空** | — | 无定时任务 |

注：DATA_VERSION 只存在于本地 docs/data 与 39 的 /opt，246 嵌套 repo 内无此文件；EVE 数据构建脚本 `docs/eve/build_eve_data.py` 头注释写明在 zhangwenda@202.119.189.246 运行。

---

## 6. 端口/服务总表（39 生产）

| 端口 | 服务 | systemd 单元 | nginx 路由 | 39 服务器路径 |
|---:|---|---|---|---|
| 80 | nginx | nginx.service | / | /opt/.../docs/ |
| 5000 | 引物 Web | primer-web | /primers/ | /opt/plant_virus_db/primer_design_server/ |
| 5002 | 知识 RAG | knowledge-rag（单元文件不在仓库） | /knowledge/ | /opt/.../6.knowledge_rag/ |
| 5003 | 文献追踪 | literature-tracker | /literature/ | /opt/.../7.literature_tracker/ |
| 5004 | 宏基因组分类 | metabuli-api | /metabuli/ | /opt/.../9.metabuli/ |
| 5005 | 媒介-宿主 | vector-host | /vector/ | /opt/.../8.plant-insect/ |
| 5010 | REST API v1 | api-gateway | /api/v1/ | /opt/.../19.api_gateway/ |
| 8000 | PAmiRDB | pamirdb.service | /pamirdb/ | /opt/pamirdb（非镜像目录） |
| 8050 | Virus Explorer | virus-explorer | /explorer/ | /opt/.../3.virus_explorer/ |
| 5007 | SRA 监测 | sra-surveillance（unit 不在仓库） | /sra/ | /opt/.../50.sra_surveillance/ |
| 8800 | Fold Web | 无 systemd（手动） | /foldweb/（Basic Auth） | /opt/.../16.fold_web/ |
| — | 1KP Dashboard | onekp-dashboard | /onekp/ | /opt/.../13.onekp_virus/ |

## 7. 口径不一致与待核项

| # | 位置 | 问题 | 建议 |
|---|---|---|---|
| 1 | 根 README 数据表 | "全量序列 211,132" vs DATA_VERSION 211,378；实测 Full.fasta 211,379 headers vs Info.tsv 211,378 行（+1 孤儿） | 回填根 README；核对 +1 孤儿记录（与 U1 sync_check 护栏相关） |
| 2 | 模块 1 README | 9,022/6,534 是 2026-06-02 批次口径 | 回填 9,183/6,631（DATA_VERSION 2026-10-27） |
| 3 | 模块 2 README | "17 库 15.95 GB / 23 分钟" 为 2026-05 历史口径未标注 | 标注历史口径 |
| 4 | 模块 3 README | 行数全是字节数冒充行数（app.py 写 110,106，实际 4,599） | 改为真实行数 |
| 5 | 模块 3 | app_server.py 是 DEAD CODE（文件头明写）但 README 称其为生产版 | README 改口径 |
| 6 | 模块 4 | README 自相矛盾（顶部说 2026-10-16 已验证合库上线 vs 正文说 validation 表无有效数据）；"设计服务 5001"与代码不符；step5_web_server_PROD.py 未被 deploy_prod.sh 使用 | 以 10-16 口径为准；删 5001 说法；_PROD 标注未用 |
| 7 | 模块 5 README | split_output vs split_by_taxon 路径示例不一致 | 统一 split_by_taxon |
| 8 | 10 photos README | 2,975 张/6 标签 vs 实际 3,183 条/10 标签（21 模块回填后） | 回填 3,183/10 标签口径 |
| 9 | 11 genes | docs/genes 副本 md5 与模块内产物不同且更新（docs 副本 Oct 31 02:19） | 确认仓库外加工环节，环节脚本入库或文档注明 |
| 10 | 12 pamirdb | 线上 /opt/pamirdb 旧版（2026-09-19 后未部署），线上 /api/predict 报错；本地 12.pamirdb 未部署 | 重新部署本地版本 |
| 11 | 13 sra | 本地缺 sra_surveillance.db / sra_detail.db / build_detail.py（只在 246 60_surveillance_db/）；README 的 06_surveillance 旧路径名 | build_detail.py 从 246 拉回入库；README 改 60_surveillance_db |
| 12 | 14 rvpsd | rvpsd.html 查看器未消费 index 的 url/fmt；AF3/Modeller/SELF/PDB/AFDB 32,290 条无查看器分支；structures_af3 本地目录缺失 | 接通 initViewer 分支 + 本地补镜像或注明 |
| 13 | 15 atlas | structures_index_merged.json 与 genome.json 未入 git；20 号审计引用 merged 且标落后 142 条 SELF | 入 git 或改引用 14 的 index（两文件逐字节相同） |
| 14 | 16 fold_web | Atlas "打开预测平台"链接 :8800 直连（公网不可达）；README 3,556 是算术笔误（3,394+304=3,698） | 链接改 /foldweb/；修笔误 |
| 15 | 17 README | 969/11,017（10-07）vs 4,159（10-24）vs 余额 4,469（10-28）三口径 | 以 10-28 HOMOLOGY_TRANSFER_REPORT 为最新回填 |
| 16 | 19 README | "48 数据集" vs registry 实际 52 | 回填 52 |
| 17 | 20 README | 5,177 种（10-25）vs out/coverage_summary.json 5,098 种（10-27） | 以 out/ 为准回填 5,098 |
| 18 | deploy/nginx_full.conf | 缺 structures_af3/structures_homology alias（根 plant-virus.conf 有） | 以根配置为准同步 deploy 副本 |
| 19 | 模块 3 deploy.sh | /opt/virus_explorer 旧路径 | 标注 DEPRECATED 或删除 |
| 20 | worker_246.py | spool 路径 /opt/.../virus_explorer/phylo_jobs（旧目录名无 3. 前缀） | 与 39 实际目录对齐 |
| 21 | Full.fasta | 211,379 headers vs Info.tsv 211,378 行（+1 孤儿） | 核对孤儿记录 |
| 22 | 246 嵌套 repo | 旧布局副本（virus_explorer、引物设计、render.yaml/Procfile） | 标注 legacy，勿当现役；可归档 |

---

## 8. 辅助目录与根文件

| 目录/文件 | 一句话 |
|---|---|
| docs/ | 静态站（门户 /、参考库 /reference/、EVE /eve/、照片 /photos/、基因 /genes/、网络 /network/、关联 /association/、进化 /phylo/、覆盖 /coverage/、证据 /evidence/、警报 /alerts/、方法 /methods.html、帮助 /help/、agent-log/）+ data/ 83 项 + lib/ 本地化前端依赖（全站无 CDN） |
| scripts/ | 站点工具：build_site_meta.py（sitemap/head 注入）、build_insight_pages.py（/coverage/ /evidence/ 前端数据）、build_global_index.py（门户全局检索）、build_isolate_pages.py（PVDB-I 实体页 /i/ + sitemap）、sample_isolate_review.py（200 组人工复核抽样）、build_virus_alias_index.py、build_zh_names.py、build_virome_cloud.py、sync_numbers.py（头条数字校验）、check_live.py、check_site_quality.py、check_secrets.py |
| deploy/ | nginx_full.conf（⚠️ 落后于根 plant-virus.conf，缺 af3/homology alias）、check_api_gateway.sh、check_site_routes.py、check_reference_incremental_ui.py（Playwright）、audit_species_crosswalk.py |
| tools/bio_tools/ | wisp-science bio-tools 的 .pyc 转换包；39 上有 venv /opt/plant_virus_db/venvs/biotools；转换脚本 tools/convert_bio_tools.py |
| oneoff_scripts/ | 一次性修复/验收脚本（rvpsd_fetch/ vad_fetch/ pv_proteome/ uniprot_pdb_fetch/ fix_* patch_* merge_* cdp_navbar_check.js）；部分硬编码 /opt 与 39 |
| analysis/ | 研究工作区（audit_20261027/ dsRNA_design/ onekp_compare/ hyp_protein/ 分析脚本/ 等）；报告提及 246 为 256 核/629 GB 计算服务器 |
| tests/ | test_virus_names.py、test_zh_species_resolution.py、virus_search.test.js |
| config.py | 统一路径配置（DATA_DIR=docs/data，PVDB_* 环境变量覆盖；PIPELINE_OUTPUTS/PRIMER_OUTPUTS/HOST_OUTPUTS） |
| virus_names.py | 共享病毒名解析库（读 docs/data/virus_aliases.json，/opt 兜底） |
| 根 run_all.sh | **已废弃**（2026-10-03 标注；现行入口 1.Prepare_plant_virus_pipeline/run_all.sh） |
| SOUL.md / USER.md | 项目身份与原则 / 用户偏好与部署环境（root@39.106.101.94，凭据不入库） |
| TECHNICAL_REPORT.md | 2026-07-20 技术报告（仅覆盖模块 1-13） |
| _audit_live/ | 线上站点快照与探针产物（本地/生产对照审计） |
| _backup/ | 生产部署前备份（prod_backup_20261027_predeploy.tgz） |
| output/ | 报告流水线最新一次运行 pvdb-report-20261030-*/ |
| results/ out/ | 早期 onekp 结果 / 跨模块报告产物（agent benchmark 等） |
| data/ | 本地数据区（taxdump、name_mapping.tsv） |
| data_backups/ | docs_data_20261017 快照 |
| uploads/ | 手工截图，非流水线输入 |
| archive/ | 历史一次性脚本 + 单病毒详情页（git 忽略） |

## 9. 口径权威数字（2026-10-31）

| 数字 | 值 | 来源 |
|---|---:|---|
| 参考基因组（非冗余） | 9,183 | DATA_VERSION CLUSTER_COUNT；Ref.fasta 实测 9,183 headers |
| 全量序列 | 211,378 | DATA_VERSION RECORDS_PLANT；Full.fasta 实测 211,379 headers（+1 孤儿待核） |
| 病毒物种 | 5,171 | DATA_VERSION SPECIES_COUNT |
| 引物 | 83,830 对 / 4,789 种 / 50 科 | 2026-10-16 合库上线口径 |
| 覆盖矩阵物种 | 5,098 | out/coverage_summary.json（2026-10-27） |
| 照片/症状 | 3,183 条 / 10 标签；症状表 4,324 行 / 1,529 病毒 | unified_gallery.json / symptom_table.json 实测 |
| 结构统一索引 | 4,252 种 / 53,240 模型 | 14 structures_index.json（2026-10-27） |
| 同源模型 | 16,564 | 246 models/ 实测 33,128 文件（pdb+dope 各半） |
| 覆盖带结构代表 | 26,788 / 11,017 代表（92.2%） | 15 genome.json 横幅口径 |
| EVE 位点 | 150,136 | docs/eve 口径 |
| RAG 向量 | 193,277 | Qdrant neblab_abstracts（pv_rag，未上线） |
| 疫情事件 | 1,633 | 23 outbreak summary（live 5 源 + link-only 12 源） |
| API 数据集 | 52 | registry.py 实际（README 写 48 过期） |
| 246 上的同源模型文件 | 33,128 | 246 实测 |

---

## 10. 下一步建议（按优先级）

1. **口径回填**：根 README（211,132→211,378；卡片摘要里的照片数）、模块 1/2/17/19/20 README 数字回填到最新批次（数据单一来源是 docs/data/DATA_VERSION + NUMBERS.md）。
2. **+1 孤儿**：Full.fasta 211,379 vs Info 211,378，用 U1 的 sync_check 护栏核对孤儿记录并修复。
3. **12 pamirdb 重新部署**：线上 /opt/pamirdb 是旧版且 /api/predict 报错；本地 12.pamirdb（含 index_new.html 工作台）未上线。
4. **14 查看器接通**：rvpsd.html 的 initViewer 增加 AF3/Modeller/SELF/PDB/AFDB 分支（index 已含 url/fmt，数据已合并查看器未接通）；本地补 structures_af3 镜像。
5. **13b 拉回 build_detail.py**：从 246 的 60_surveillance_db/scripts/ 拉回入库，README 路径名改 60_surveillance_db。
6. **16 链接修复**：Atlas「打开预测平台」:8800 → /foldweb/。
7. **246 嵌套 repo 归档**：~/plant_virus_db/plant_virus_db_pipeline 是旧布局遗留副本，标注 legacy 防误用。
8. **deploy/nginx_full.conf 同步**：以根 plant-virus.conf 为准补 af3/homology alias。
