# PVDP 材料与方法（更新稿）

- **文档版本**：2026-12-10
- **数据基线**：`DATA_VERSION=2026-12-07`；最近增量边界 2026-11-12
- **结构**：六个方法小节；附投稿前待统一口径表
- **说明**：本稿在六节重排稿基础上，补入参考集非冗余闸门、注释门槛、引物参数、RAG 评测版本、病害与媒介证据分层、分类器评估边界、SRA 监测、PVDB-I 实体层、隐私与任务保留实现，以及分层许可。本文档不覆盖线上 `docs/methods.html`。

---

## 2. 材料与方法

PVDP 是一项植物病毒数据资源与分析平台构建研究。方法体系包括公共数据获取、名称与分类对账、参考序列构建、计算注释、结构与引物资源整合、文献与病害防控信息策展、分析工具封装、服务部署和检索评估。研究不产生新的湿实验数据，也不将数据库收录、文献提及或计算输出视为实验验证。

平台以规范化病毒名称和分类键连接序列、蛋白、结构、宿主、媒介、病害、症状、法规、疫情、防控、文献和工具结果。各数据层保留来源文件、来源机构、accession 或 DOI、匹配方式、审核状态及可用日期。证据按类型分别记录，包括源数据库策展记录、GenBank 提交元数据、文献提取、规则映射、计算预测、模型摘要和人工复核记录。不同证据类型不合并为单一真值，也不以“存在”替代“质量”。

方法执行遵循四项边界。第一，预测 RNA 或蛋白结构均标注为计算模型，不与实验结构混同。第二，引物推荐等级是设计期质控信号，不等于湿实验验证。第三，文献提及、宿主或媒介关联、化合物活性句和法规列名分别保留其原始语义，不自动提升为因果结论、媒介能力、田间疗效或疫情发生证明。第四，RAG 的检索评估与答案正确率分别处理，检索命中不作为答案事实正确的证据。

### 2.1 数据来源、参考构建与版本，参考注释、结构与引物

#### 2.1.1 数据来源与版本管理

参考集由 NCBI GenBank 完整病毒核酸快照 `AllNucleotide.fa.gz`（约 277 GB）、核酸元数据 `AllNucleotide.csv`（约 2 GB）、NCBI 宿主表 `VHostMetadata.tsv`（约 500 MB）、KEGG Virus-Host DB `virushostdb.tsv`（约 1.5 GB）、ICTV Virus Metadata Resource MSL41 和 NCBI Taxonomy（约 50 GB）整合[5–7,23,24,43]。分类对账使用 MSL41，谱系注释使用 NCBI Taxonomy，宿主信息使用 VHDB 优先、KEGG 补充的合并策略。数据溯源记录分别保存 ICTV、KEGG 和 NCBI 的来源日期，不将不同来源日期伪装为同一快照。

当前发布版本为 2026-12-07，最近增量边界为 2026-11-12；其中 NCBI 来源日期为 2026-11-10，ICTV 来源为 MSL41（2026-03-20），KEGG 来源月份为 2026-05。发布版本日与各外部数据源的抓取或发布日期分别记录，不将发布日解释为所有来源的统一快照日。

发布层与实时展示层分开管理。冻结构建以 2026-11-12 的增量状态为来源，发布页面标注版本日期 2026-12-07；主稿另记录 live 站点截至 2026-12-07 的状态。仓库当前 `DATA_VERSION` 将发布版本与最近增量分列，但仍保留旧的全量总数和物种代表计数。因而，本版在方法中固定“冻结发布口径”和“live 展示口径”两个字段，不将 live 计数回填冻结发布文件；二者的全量记录总数及物种代表物种数尚待统一。

#### 2.1.2 参考集构建、参考层级与更新

参考构建由 `run_all.sh` 调度，分为七个带检查点的阶段，支持单阶段续跑和增量更新。A 阶段合并 NCBI 与 KEGG 宿主表，以 VHDB 为优先来源，按 TaxID 和病毒名补全缺失宿主字段，并使用 TaxonKit 注释谱系[24]。B 阶段按宿主来源解析 ICTV VMR 记录，对仅以拉丁双名表示的宿主字符串进行 rescue，将可解析名称归入规范化宿主字段。C 阶段在 accession 表、本地 `nucl_gb.accession2taxid` 索引和 NCBI E-utilities 三个层次交叉引用宿主，形成病毒—宿主映射。C4 使用拉丁双名分类器将记录划入十个宿主类别，得到植物宿主 accession 集合。

D 阶段使用 SeqKit 哈希连接从本地核酸库提取植物病毒序列，并通过 NCBI efetch 补取缺失记录[23]。E 阶段使用 Biopython 解析 GenBank 记录，富集 CDS、蛋白产物、分子类型、拓扑、节段信息、核苷酸完整性和采集元数据[39]。F 阶段先区分分节段与非分节段记录，再执行元数据瀑布去重、序列完全相同去重和 MMseqs2/vclust 聚类。SeqKit 的 `--by-seq` 用于识别完全重复分子；MMseqs2 使用 `--cluster-mode 2 --cov-mode 1 --min-seq-id 0.98 -k 11 --split-memory-limit 32G`。vclust 预过滤、比对和聚类分别使用 `min-ident=0.98`、`ANI=0.98` 和 `query coverage=0.95`，聚类算法为 cd-hit。参考序列选择遵循 RefSeq 优先规则[21,23]。G 阶段进行聚类诊断和基因覆盖度计算，并按物种与节段选择代表记录。

参考数据保留四个相互关联但不可互换的层级：全量 GenBank 记录层、聚类父集层、无精确重复分子（NR）层和物种代表层。全量层用于描述性统计与覆盖审计；聚类父集用于追溯聚类和重复关系；NR 层是网页浏览与下载的默认分子集合；物种代表层按物种和节段各保留一条记录，是物种级分析单元。分节段病毒的不同节段可分别贡献代表记录，因此代表记录数不等于物种数。

当前冻结发布口径中，聚类父集为 8,787 条；按序列 MD5 进行完全去重后，NR 层为 8,575 条。完全重复涉及 193 组、405 条记录，其中 212 条为冗余记录。NR 层保留记录的优先级依次为：完整分子优先于部分或片段、当前 ICTV 名优先于非当前名、RefSeq 优先于 GenBank、较新 Release_Date 优先、较长序列优先，最后以 accession 稳定决胜。被移除重复记录独有的物种名合并保留在 keeper 的 `Virus name(s)` 字段中，因此 NR 层的 `Species_ICTV` 标签数由父集的 5,232 降至 5,189。父集不删除，重复关系通过 `Duplicate_Group` 与 `Duplicate_Of` 字段回溯，不静默丢弃重复来源。

宿主归属依据分类谱系和宿主元数据，而非仅依据序列相似性。质量控制移除明确归属于非植物宿主的记录，同时保留并标记少量残余非植物记录，使过滤结果可审计。每条记录保留规范化节段、分子类型、拓扑、完整性、采集信息和 `Plant_Scope` 标记。accession 映射表保留 8,787 行；312 条 FASTA 无版本后缀和 66 条元数据无版本 accession 均已解析，当前 unmatched 为 0。`Segment_raw` 与 `Segment_std` 分离，`RNA1/1`、`DNA-A/DNA A` 等表达归入标准化字段；仍有 181 条跨族或无法解析的节段名保留在规范化报告中，不宣称全部节段自动标准化完成。

物种代表层存在两个快照口径：2026-12-07 冻结台账为 5,154 个物种，2026-12-09 对现库 `Plant_Virus_Ref.species_rep.Info.tsv` 的重算为 5,172 个物种，二者均对应 7,091 条代表记录。本版暂以 5,172 为正文工作口径，并在数字台账中保留 5,154 的冻结来源，标注“待统一”。MSL41 全病毒物种、`Host source=plants` 的严格植物病毒宇宙、参考集 `Species_ICTV` 标签数和 `Species_Canonical` 分别统计，不互换使用。已发表的 `Species_Canonical` 列及部分聚类记录产生于当前聚类流程之外，现有仓库不能完整重生成，因而该列只作为辅助索引，不作为参考构建的必需输入。

月度更新使用增量流程，对新增序列、分类变化和扫描任务设置检查点。更新任务由每月 1 日 03:00 的定时任务触发，并通过 `flock` 防止并发写入；上游更新或合并失败时不写入月卡、不推进 `last_sync` 水位线。完整性修复对 completeness 字段执行双向校正，定向补收后重新运行 NR 闸门，dashboard 和浏览器分片改读 NR 层。月卡中的 `new_plant_sequences` 表示新增植物病毒序列数，`new_taxids` 表示窗口内首次出现的 TaxID 数，二者不互换。18 个本地分类器目标中，CAT 未纳入当前批次，其余 17 个由参考快照重建。BLAST 验证调用 live NCBI `core_nt` 和 `nr`，注释依赖 RVDB、Pfam 与 VOG，因此“同一快照”仅适用于本地参考序列和本地分类器，不适用于全部外部验证数据库。

#### 2.1.3 基因组与蛋白注释

CDS 和蛋白产物从 GenBank 注释解析，并对 ORF 进行六框扫描。功能注释使用 DIAMOND、Pfam、VOG 和 RVDB，结合结构域命中、序列一致性和证据来源进行分级[20,36,44]。服务器重路径使用 DIAMOND `--very-sensitive` 和 hmmscan；基因调用门槛为 DIAMOND `pident ≥40`、`aln/min(qlen,slen) ≥0.6`、`E ≤1e-5`，或 HMMER 任一 domain `i-Evalue ≤1e-5`，或自有 curated CDS `identity ≥95%`、`coverage ≥0.9`。Web 轻量路径始终先在本地进行六帧 ORF 预测，再回退到约 15,000 蛋白的 lite reference，不在 Web 进程运行完整 Pfam/VOG/RVDB HMM。

参考蛋白集由 RefSeq viral、Swiss-Prot viruses、RVDB v31 external-accession 和自有 CDS 构成，共 1,540,875 条输入蛋白；MMseqs2 按 90% identity 和 0.9 coverage 聚类，并移除已知细菌染色体污染后得到 712,070 条 representatives。注释流程校正起始密码子、拆分融合 ORF、标记分节段蛋白，并记录名称冲突。蛋白功能规范化采用显式证据级联：有信息量的 GenBank product 优先保留为 `verbatim/high`，即使与簇共识冲突也不覆盖；placeholder 才依次使用簇共识、species sibling、RVDB、Swiss-Prot/virus-NR、domain、structure homology 和 FEDKEA。名称冲突单独保留。

假定蛋白只有在获得可追溯证据后才写入功能注释；未获得证据的条目继续保留为 hypothetical 或 ORF 编号，不因进入统一目录而视为功能已解决。名称规范化和空注释审计与功能注释分开报告。基因组图谱由本地 GenBank 注释生成，用于展示基因顺序、节段和蛋白产物，不作为表达或蛋白互作证据。

#### 2.1.4 RNA 二级结构

长度不超过 1,500 nt 的 RNA 记录使用 RNAfold 生成全长二级结构预测。更广的 RNAfold/BPfold 层按滑窗组织预测，保存配对、窗口统计和二维结构视图；ScanFold 2.0 用于滑窗扫描和结构特征展示。各层分别保留记录数、窗口数、模型来源和参数版本，不将窗口预测拼接解释为实验验证的完整折叠。

当前 RNA 结构层为 10 条精选序列的小规模计算预测试点，以 RNAfold 与 BPfold 配对交集作为 high consensus。4 条 5′ 端实体与 3′ 端共享 RNAfold 文件，已标记为 `caution`，不纳入一致性结论。所有 RNA 结构在界面和下载文件中标注为计算预测，未使用 SHAPE、DMS 或实验结构进行验证。

#### 2.1.5 蛋白三级结构与模型对账

蛋白结构资源整合 RVPSD、AlphaFold、ESMFold、SELF、ColabFold 输出和同源建模结果[46,47,49,50]。每条模型保留蛋白 accession、物种、来源、pLDDT 元数据和模型文件。主三维浏览器按蛋白—物种对选择最优模型；Atlas 视图每个物种选择一个代表基因组，对多来源模型进行覆盖对账，并单列无模型蛋白。RVPSD 原始索引、主浏览器 best 索引和 Atlas 覆盖审计是三种不同数据视图，不相互替代。当前可报告口径分别为 RVPSD 48,795 个蛋白/4,224 个物种、best 14,508 个模型/4,067 个物种、Atlas 13,519 个蛋白/4,448 个物种，其中 Atlas 12,734 个蛋白有模型。

ColabFold 使用 `mmseqs2_uniref_env`、3 models、3 recycles 和 `alphafold2_ptm`，按 pLDDT 排序，入库取 `rank_001`。同源建模 API 使用 RCSB 模板，经 MODELLER 10.8 建模并按 DOPE 排序；本地实现以 AF3 CIF 转 PDB 为模板，`align2d(max_gap_length=60)`，每个目标构建 1 个 model。所有预测模型保留来源标签，不与 PDB 实验结构混称。best 索引当前按 `pLDDT + source bonus + length bonus` 排序；PDB/Modeller 无 pLDDT 时使用默认值，Modeller B-factor 不作为 pLDDT 解析。全长和 coverage=1 的结构域切片可获得相同长度加分，因此不将 best 排名解释为严格的“全长优先”或跨来源质量排名。当前 Atlas 尚未完整合并 PDB、AFDB、BFVD 和 VAD 来源，结构覆盖缺口在 Atlas 中显式保留。

#### 2.1.6 引物与内源性病毒元件

参考引物由 Primer3、varVAMP 和 Olivar 设计[26–28]。普通 PCR 的 Primer3 参数为引物 18–23 nt、最佳 21 nt，Tm 52–63 °C、最佳 60 °C，GC 含量 40–60%，两端 Tm 差不超过 3 °C；qPCR 的 Tm 范围为 54–61 °C、GC 含量 45–55%、Tm 差不超过 2 °C，并启用内部寡核苷酸探针及二级结构热力学比对。varVAMP 用于简并引物，Olivar 用于平铺扩增子。LAMP 默认盐条件为 50 mM K⁺、8 mM Mg²⁺、0.8 mM dNTP 和 200 nM primer，F3/B3、F2/B2、F1/B1 目标 Tm 分别为 60/62/64 °C；默认使用 3 个 400 bp 窗口、步长 40 bp、窗口保守度 0.9，FIP/BIP 连接子为 TTTT。LAMP 推荐等级要求 score ≥80、`cov_min ≥0.9` 且最大 self/cross dimer 指标 <60；`USABLE` 要求 score ≥60、`cov_min ≥0.8`。

设计流程按物种组织，原始设计行按物种、正向引物和反向引物去重。在线设计支持 PCR、qPCR、LAMP、简并、平铺和共识六种模式，并返回 FASTA、CSV 或 JSON。普通引物验证使用 BLASTN `blastn-short`、`word_size=7`、`evalue=100`、`max_target_seqs=50`，评分从 100 分扣减二聚体、GC、Tm 差、探针二聚体/发夹、覆盖度、植物脱靶和 3′ 错配惩罚；推荐等级为 `RECOMMENDED ≥80`、`USABLE ≥60`，其余为 `NOT_RECOMMENDED`。

设计期质控包括靶标命中、二聚体分析和覆盖度评估等步骤，但发布批次的逐对验证状态为 `not_in_release`，可下载 TSV 不含验证列。2026-10-16 的设计期评分保存在服务数据库，未执行植物脱靶筛查，覆盖度字段也未计算。因此，本版只将评分作为设计质量信号，不报告评分比例，不将推荐等级表述为实验验证。LAMP 六引物套数与常规引物对数分别统计，不相加。

内源性病毒元件（EVE）层使用 U-RVDB 与 NCBI 检索构建。当前扫描以 1,527 个 plantGIR 植物基因组为输入，使用 SeqKit 50 kb 窗口、DIAMOND blastx 检索 722,738 个 NCBI 病毒 RefSeq 蛋白，并通过植物/病毒混合库双向 bitscore 判定、RVDB v31 LCA 注释和 nr 补救。原始 `viral_supported` 为 205,873 个位点，去除 phiX174 污染 55,737 个后发布 150,136 个位点，其中 93,226 个仅归到病毒级，16,836 个为噬菌体样。EVE 位点表示基因组中的病毒相关序列，不直接等同于活跃病毒感染；位点数不是病毒种数。EVE 聚类采用 MMseqs2 95% identity，旧转座子库不再与 EVE 层混写。

### 2.2 病毒档案、文献、RAG、AI 助手与系统发育

#### 2.2.1 病毒档案、名称归一化与分类

病毒名称、缩写、别名和同义词对 ICTV MSL41、NCBI Taxonomy 和本地映射表进行归一化，形成跨模块共用的分类键。档案页面聚合序列、蛋白、结构、引物、宿主、媒介、病害、照片、症状、化合物、防控、检疫、疫情和文献链接。空字段表示当前快照未收录，不表示自然界不存在。

可检索物种条目、植物范围病毒档案和分类条目分别统计。修正版首页口径为 5,512 个分类条目、4,966 个植物范围病毒档案；覆盖审计保留 5,098 个可检索物种条目，其中 132 个为植物范围之外条目。上述指标分别对应分类、档案和搜索实体，不互换使用。科属级描述来自 ICTV Report、ViralZone 和 Wikipedia，种级描述来自 DPV、EPPO、Wikipedia 和标注过的 AI 摘要[5,6,15,16,35]。缺少科属页时回退至科级描述，缺少 DPV 全文时生成结构化合成描述并明确标注。DPV 全文覆盖与合成描述覆盖分开记录。

#### 2.2.2 系统发育资源与本地重建

分类视图整合 ICTV 分类树和 Report 官方最大似然分子树，分别展示分类地位与分子进化关系。分类树来自 MSL41 层级，当前植物病毒基线为 44 科、201 属、2,645 种（含 Discoviridae 的 Orthodiscovirus oryzae 种级例外与 Flaviviridae 的 7 个本地植物相关种）；植物判定使用 VMR `Host source` 种级标注并加科级黑名单，`plants (S)` 表示分离来源，不等于感染植物。Report 分子树从正文 Fig. 1–6 提取，共 38 棵树，覆盖 25 个科、3,341 条序列，保留枝长、支持率、科级索引和树文件；树叶可能为基因片段或蛋白登录号，也可能包含外群。该分子树属于章节插图，不保证全科完整物种覆盖。

本地分子系统发育使用 MAFFT 比对、FastTree 构树和 TreeTime 时间推断[51–53]。分类树、Report 分子树和本地重建树分别标注来源，不将分类层级当作分子支持率。

#### 2.2.3 文献追踪与结构化摘要

文献追踪整合九类 PubMed 检索以及 bioRxiv、arXiv、Crossref 和 OpenAlex。九类主题为新病毒、分子特征、检测、宿主互作、抗性基因、传播流行病、防控、多样性生态和生物技术。记录按 PMID、DOI 和标题模糊匹配去重，保留来源标识、出版日期和全文链接。精选层按十个类别组织，使用 AI 从标题和摘要生成十三字段结构化摘要；缺失字段填“未提及”，不允许推测，并提供每日抓取、每周和每月报告。

冻结文献主表为 33,325 篇，AI 精选子集为 6,525 篇，二者不混称。AI 摘要只覆盖精选子集，标题、摘要和全文中的表述不自动提升为已验证结论。冻结主表与实时首页的文献总数不同，分别为 33,325 和 33,546，标注“待统一”。本版固定冻结主表、精选层和 RAG 语料三个对象，不以实时首页计数改写冻结语料规模。

#### 2.2.4 RAG 语料、检索与生成

仓库包含两套 RAG 实现。生产系统采用 Flask、内存 BM25 和 bge-m3；独立 `pv_rag` 采用 PostgreSQL、Qdrant、BM25S、Qwen3 embedding/reranker。两套系统的语料切分、向量数量和评估对象不同，不能将 `pv_rag` 的 193,277 个 Qdrant chunks 与生产系统的 137,227 个 passages 混为同一指标。本文评估对象为生产系统。

生产 RAG 语料包含 49,713 篇文档和 137,227 个段落，来源包括 Papers 36,813、ViroidDB 9,691、Antivirals 1,670、CountryRegs 926、DPV 421 和 ICTV 192。文档按约 1,100 字符切分，并尽量以 Markdown 标题为边界，携带 `section` 字段；文档与段落保存来源、标题、章节和稳定标识，向量存储使用 Qdrant[30]。Papers 文档源计数不等于文献追踪 master 的 33,325 篇。

生产检索采用 BM25 top-50 与 bge-m3 dense top-25 的混合候选，经倒数排名融合（RRF，k = 60），每个文档最多保留两个段落，并进行结构化扩展和证据检查[29,31]。冻结生产配置未启用 cross-encoder；ONNX MiniLM 仅作为回退。源码默认 RRF 两腿权重均为 0.5，DPV/ICTV 另有多保留一个段落的 cap bonus；structured expand/lookup 在源码默认关闭，生产是否开启取决于环境配置。修正版首页描述当前服务包含重排步骤，而 2026-11-29 评估产物记录生产配置为 `rerank=false`。该配置差异标注“待统一”，在统一前不将归档评估结果归因于当前重排服务。

生成由 DeepSeek 系列模型承担。提示词要求回答仅依据检索段落，引用在生成后与检索结果核对；证据不足时返回“未找到”，不用模型常识补全。中文查询先由 DeepSeek 翻译为英文，`temperature=0`、超时 4 秒，随后使用原语言生成答案；该流程是翻译辅助检索，不是原生跨语言召回评估。

检索评估集包含 596 题，按 CountryRegs、DPV、ICTV 和 Papers 四个来源分层。四个来源各最多选择 120 个 section，共 480 个 section；easy-dataset 1.7.3 按 2,500–4,000 字符切块，DeepSeek `deepseek-chat` 生成问题和答案，再由同一模型审计 answerable、supported 和 complete。596 题中 594 题通过，属于同模型自审，不是独立人工标注。后续修复版删除 12 道歧义题，形成 582 题 clean set；投稿时需固定采用 596、594 或 582 题版本。

每题由单一来源段落生成，命中要求 gold 的“来源、标题、章节”三元组进入检索前列。R@10 指任一 gold `(source, title, section)` 进入 top-10 即命中，MRR 取首个命中位置的倒数。该方法属于自洽性检查，不是独立人工标注的真实任务评估；基准未包含不可答题，也未评估答案正确率和幻觉率。检索指标、排序指标、分来源结果和延迟均在结果部分报告。端到端评测使用 DeepSeek `temperature=0` 作为单模型 judge，无人工复核和重复测量，因此 grounded 与 hallucination 结果仅作为系统自评报告。

Beta 证据层保存候选断言及其引文句、规则检查、置信度和复核状态。纳入表示引文支持所抽取的断言，不表示断言已被独立复现；待复核条目与已对账条目分别展示。

#### 2.2.5 AI 助手与受控任务执行

全站 AI 助手支持普通 Chat、知识库问答和 Task 三种模式。普通 Chat 结合当前页面上下文返回物种字段、统计表、图片、论文和跨库链接。知识库问答使用流式输出、行内引用、来源列表和引用异常提示。Task 模式将自然语言请求转换为任务计划，用户点击 Run 后才调用鉴定、引物设计、TreeTime 或导出等工具。API Key 和模型名保存在浏览器本地存储，服务不自动执行未经确认的工具任务。AI 助手是访问层，不是独立于主知识库的第二套证据来源。

Agent 接口区分 `agent_plan` 与 `agent_run`：前者只生成计划，无副作用；后者必须显式 `confirm=True`，否则在本地拒绝。执行仅接受白名单工具，不接受用户提供的 URL、SQL 或 shell；计划单次使用，默认有效期约 30 分钟。返回结果包含 `prompt_sha256`，审计记录请求标识、事件、任务类型、计划标识、工具、状态和耗时，不保存 FASTA、序列、页面正文或密钥。模型解释与确定性数值结果分离，AI 字段不得覆盖原始分类、定量和统计结果。

Agent benchmark 包含 155 题、六个任务族，gold 由本仓库表格自动生成，正确性采用启发式匹配，citation faithfulness 采用 token overlap。其中 115/155 路由到 `species_lookup` 结构化查表，因此 1.000 accuracy 是开卷查表功能测试，不是独立问答能力验证，也不作为“智能体准确率 100%”的证据。

### 2.3 宿主、媒介、病害与症状整合，免疫、化学、防控、法规与疫情

#### 2.3.1 宿主关联

宿主记录整合策展宿主范围、GenBank 元数据、KEGG Virus-Host DB 和文献提取结果。宿主名称对 NCBI Taxonomy 归一化，并按栽培/野生、作物用途、科和物种组织。作物用途类别是导航规则，不是官方分类。宿主树保留病毒—宿主关联、来源和规范化名称，用于按宿主、科和物种筛选。

宿主关联表示源数据支持该病毒与宿主之间存在记录，不单独证明感染、致病或田间流行。宿主分类概率来自记录频率和熵置信度，不是 `P(感染|序列)`；0.8/0.4 阈值未做校准，也没有独立 held-out AUC/ECE。宿主范围与参考集构建中的植物宿主判定分别处理，前者描述生态关联，后者用于参考数据过滤。

#### 2.3.2 媒介与传播

媒介数据合并 VH 文献策展数据库与 WUR 植物病毒传播数据库[11]。VH 实验三元组与 WUR 传播记录分开保存，WUR-only 条目标为待匹配补充。名称经 ICTV/NCBI 映射表规范化后，按精确规范名、ICTV 名和模糊匹配三级对账；模糊相似度 ≥0.90 只进入复核清单，不直接合并。每条记录保留来源、匹配置信度和冲突标记。传播方式按持久性、机制和途径三个维度记录，形成十五个标签，涵盖非持久性、半持久性、持久性、循环性、增殖性以及种子、汁液、繁殖材料、土壤、水、花粉、嫁接和菟丝子等途径。

修正版首页采用 3,812 条文献论断、1,692 个病毒—媒介—宿主三元组和 184 个媒介的口径。底层审计同时保留 2,092 个三元组行、1,768 个唯一三元组、1,795 个合并关系、682 个 VH 病毒和 1,910 个 VH∪WUR 病毒名。旧补充说明的 1,866 个结构化媒介相关病毒与上述单位不同，标注“待统一”，不与首页三元组和媒介数互换。65.7% 的历史行为标记为 `legacy_unverified`，因此不将全部行称为实验验证。媒介中检出不等于媒介具备传播能力，三元组也不证明媒介与宿主在田间实际接触。

#### 2.3.3 症状照片

症状照片来自 Bugwood、DPV、EPPO、Plantwise、开放获取 PDF、参考教科书、网络集合和 Open-i 八类来源。PDF 图片使用 PyMuPDF 提取，并以饱和度与绿色像素比例构成的双特征分类器过滤非植物图像。图片按 ICTV 规范化病毒名、宿主、症状、组织和来源标注，并保留来源页回链。图库记录 DOI 和许可字段，但不同页面的 DOI 计数不一致，本版不固定 DOI 数量，标注“待统一”。无记录许可的图片不推断为开放许可。

#### 2.3.4 病害与症状实体

病害实体整合 DPV、EPPO、PlantPAD 和 PVDCDB。PlantPAD 通过公开 JSON API 解析，PVDCDB 使用规则型名称映射并保留映射标签。候选层从 DPV、EPPO 图注和 33,325 篇文献摘要获得 469 个候选病名和 10,830 条候选链接；G1–G7 规则门控后分为 171 supported、193 candidate 和 10,466 rejected。对 364 条 supported+candidate 逐条复核后，supported 精度为 88.9%，candidate 精度为 28.5%。当前发布 v5 包含 379 个病害和 512 条链接，其中 211 条为人工复核，248 条为 EPPO 官方俗名并入；EPPO 俗名层已从 `curated` 拆为 `eppo_common_name`，不全部称为人工复核。

默认病害视图采用人工复核的策展子集，展示病毒—病害—宿主—症状—组织关系；补充病名和规则映射结果作为独立层显示，不混入已复核实体数。PVDCDB 的 15 类症状和 4,870 条映射属于 `disease_name_rule_mapping`，不是独立观察。病毒—病害关联是证据链接，不构成因果结论；规则型症状映射不是独立观察。本地症状表与线上 JSON 尚未完全同步，页面展示以同步状态标注，计数口径标注“待统一”。

#### 2.3.5 宿主免疫、sRNA 通路与 miRNA 靶标预测

NLR 序列来自 RefPlantNLR，并保留 TIR、CC、NB-ARC、LRR 和 RPW8 结构域注释[12]；其中 415 条为人工校验集。sRNA 通路和 UPS 基因通过 NCBI 批量查询获得，按结构域分类；`validated` 表示 NCBI 收录标记，不等于平台完成实验验证。miRNA 序列整合 miRBase、PlantRG 和 NCBI，并在物种内去重[13]；vsiRNA 来自 PVsiRNAdb[14]。siRNA 文献层保留 2,696 条边、1,241 条句级证据、464 条可引用核心集、133 条双证据和 345 条通路解释；Europe PMC 的 14 条查询中有 12 条达到 1,200 条上限，且仅使用题录和摘要。免疫图谱分别保存基因、序列、物种、结构域和来源，不将基因存在解释为抗病毒活性。

PAmiRDB 使用自研 Smith–Waterman 引擎，评分参数为 Watson–Crick 配对 +5、G:U 摆动配对 +2、错配 −3、gap 开放 −9 和延伸 −4，seed 为 2–8 个配对碱基，随后进行启发式复核[32–34]。该实现不调用外部 miRNA 靶标工具。能量估计在安装 ViennaRNA 时计算，并明确标注为估计值，不是实测结合能。

网页核心层要求 MEDIUM 状态、7/7 Watson–Crick seed 配对、不超过一个错配、identity 至少 80%、MFE 不高于 −25 kcal/mol、gap 不超过四个且覆盖率至少 90%。全量预测与核心层分别导出。全量预测的展示物种范围与 2026-11-17 方向修复重跑的输入物种范围不一致，标注“待统一”。所有 PAmiRDB 结果均标注为计算预测，不等于实验验证。

#### 2.3.6 抗病毒化合物与防控措施

化合物记录从具有明确活性句的文献中抽取，并导入经策展的免疫诱导物。当前包含 1,697 个化合物条目，其中 1,670 个 chemical、27 个 immunity inducer，以及 2,082 条化合物—病毒关联；392 个条目具有 PubChem 结构。每条记录保存化合物名、病毒关联、证据句、可用的 PubChem CID、SMILES 和理化字段。活性行要求同句出现端点、数值和单位，全部标记为 `literature_snippet/unverified`。PubChem 仅确认化学身份，不确认抗病毒活性。Morgan 指纹半径 2、2048 bit，仅用于相似性检索；QSAR 预测已主动放弃。ChEMBL 病毒靶标关系中植物病毒比例有限，且没有植物病毒蛋白级靶标，因此“化合物→PVDB-T→结构”闭环当前无法闭合。化合物收录表示文献中存在相关活性表述，不代表田间药效，也不构成治疗建议。

防控记录从摘要、datasheet 和全文抽取，并通过审计表区分实质性措施、设计提及和关键词命中。证据层级为 `official_status > eppo_quote > dpv_text > vector_db ≈ assay > rule`。策略关系保留 EPPO、DPV、媒介库证据或规则推断标签，检测方法连接 PCR、qPCR 和 LAMP 引物库。7,649 是审计底表，页面实际消费 3,048 条策略—病毒关系和 1,284 个病毒，实质引文约 684 条；`in_silico_design`、标题关键词和规则推断不能计为实质防控证据。平台不宣称所列策略已经证明有效，也不将检测引物设计等同于检测性能验证。

#### 2.3.7 检疫法规注册表

检疫注册表以官方法律和 programme 文本、QPests 索引及 NPPO 补充材料为来源[55]。每行保存辖区、官方原始措辞、规范化状态组、年份、条款和来源 URL。QPD 仅用于基准比较和来源发现，其状态值不合并。缺失记录不解释为非管制。

检疫层存在三个不同口径：冻结注册表和线上旧 JSON 为 1,954 条、33 个辖区；本地最新逐条注册表为 3,658 条、79 个条目辖区；本地镜像覆盖为 1,954/3,658。79 个辖区包含 QPD benchmark，排除后为 78 个，3,658 条中亦包含 QPD 记录。33 个辖区口径中，6 个核心辖区来自官方法规或 programme 文本，27 个 NPPO 辖区主要使用 QPests 索引；QPests 不是法律原文替代。上述口径标注“待统一”，本版分别定义为注册表版本、展示辖区和镜像覆盖，不把 1,954/33 静默替换为 3,658/79，也不把镜像分子误作注册表版本号。

#### 2.3.8 疫情上下文

疫情上下文层收集 IPPC、NAPPO、EPPO Reporting Service、EPPO Alert List、EFSA、WTO ePing 和 ProMED 等官方报告、警报、通报与快速信号[56–60]。记录分为 official report、official alert、regulatory、signal 和 reference，分别保存观察日期、报告日期和发布日期，并标记 confirmed、suspected 或 unknown 状态。状态不因第二篇报道自动升级，计数不跨源相加。部分来源仅建立链接而未完整入库，入库与链接状态分开显示。疫情上下文是审计与监测入口，不计算风险评分，也不替代官方疫情确认。MaxEnt 当前为 BLOCKED 预检，没有 AUC 或阈值，不属于已实现的风险模型。

### 2.4 分析工具与工作流

分析工具作用于同一基因组对象，并将结果返回同一病毒档案。任务采用异步队列执行，结果默认保留三天。工具使用已发表算法，平台贡献在于共享参考层、共享标识符和步骤间交接，不将工具封装表述为新的分类或诊断算法。

#### 2.4.1 宏基因组分类与验证

Virus-Identify 使用 Metabuli 对 FASTA contig 分类，植物病毒参考库约 910 MB，采用 seq-mode 3，本地数据库构建参数 k = 31[19]。服务接受纯 FASTA 及 gzip、zstd、bzip2 和 xz 压缩文件，按 magic bytes 识别格式，解压后输入上限为 100 MB。分类结果返回 Realm 至 Species 八级谱系、置信度、Krona 和 Sankey 图，并按 0.8–1.2 倍属平均长度标记近完整基因组。

CDD、BLASTN、BLASTX 和 TaxaBLAST 是独立分析标签，不构成统一 validation。CDD 使用六框翻译检索保守结构域；BLASTN 对 live NCBI `core_nt` 检索；BLASTX 对 live `nr` 检索[17,44,61]。TaxaBLAST 使用 ICTV VMR MSL41 exemplar，本地容器为默认后端，远端模式会将序列发送至 ICTV。单任务最多提交 100 条纯 FASTA。当前分类流程未执行统一的 score/coverage 后过滤，低丰度、嵌合或复杂 contig 需要人工复核。本版本不报告独立敏感度或特异度 benchmark。

ACVirus/自建分类器以 44 科植物病毒为基线，参考层包含 20,621 个蛋白和 7,309 个基因组；判类主信号为命中参考基因组数量和类群覆盖度，identity 为次级确认。评估采用按种留出的 5 折，并在 200 条公平比较中先剔除所属种，避免自匹配。现有审计同时指出，HMM 冲突解决器训练集包含测试基因组，存在泄漏；开集属级 false-call 为 46%–54%，57 个属种界仍为兜底。因此，现有属级 91% 左右的结果不能写成独立泛化准确率。

#### 2.4.2 ORF 注释、共识与序列比较

Virus Annotation 接受 FASTA 或 GenBank 输入，使用 Prodigal/pyrodigal 进行六框 ORF 调用，并以 DIAMOND、Pfam、VOG 和 RVDB 注释[20,25,36,44]。工具提供 fast、full 和 plant 参考层，执行起始密码子校正、融合 ORF 拆分和证据门控，输出 GFF3、FASTA、TSV 和 GenBank。基因调用门槛与 2.1.3 一致。以 GenBank 注释为参照，100 个完整基因组、382 个 CDS 的 exact 一致率为 66.0%，recall90 为 79.3%，locus 为 92.7%；全量 7,319 个基因组、20,631 个 CDS 的 exact 为 59.5%，recall90 为 73.4%，locus 为 89.7%。这些指标表示与 GenBank 注释的一致率，不是绝对真值。

Virus Consensus 在浏览器本地以参考引导方式从 FASTQ reads 或 contigs 生成共识序列；reads 使用 ViralConsensus，contigs 使用 CIGAR 多数票，支持多病毒组合、按 segment 输出，并报告覆盖度、一致性和 N 比例。该工具不是从头组装，浏览器本地执行时序列不上传。Virus SDT 在浏览器 WebAssembly 中运行 MUSCLE 3.8.1551，支持 pairwise、已比对 nt 和密码子 nt/aa 三种模式，输出 identity 矩阵、热图和聚类结果[54]。identity 按 `1−差异数/(比对长度−双 gap 列)` 计算；NJ 仅用于矩阵排序，不是系统发育推断，UPGMA 仅在 codon 模式提供。SDT 与历史 MAFFT `--localpair` 结果存在最大 0.0339 的差异，边界阈值可能翻转。

#### 2.4.3 系统发育、进化与遗传分析

Virus tree 接受 Newick 和 overlay JSON，展示基因组轨道、属色带和同源 ribbon。FASTA 输入经 MUSCLE、gap filter 和 FastTree WebAssembly/NJ 处理，单任务限制为不超过 60 条序列、250 kb。该工具不使用 trimAl，WebAssembly FastTree 为单精度实现。

Virus-Evolution 使用 MAFFT、FastTree 和 TreeTime 进行变异分析、构树和定年[51–53]。进化分析仅支持同一节段；定年要求至少三条带日期序列，迁移分析要求至少两个地区。TreeTime 在日期缺失时按月和日分别补 7 月 15 日，并使用 `Release_Date` 回退，结果需报告 `release_date_tips`。服务端比对会上传所选序列，界面在执行前说明数据去向。

Virus-Genetics 基于 WALRUS，支持跨物种基因家族、种内 isolates 和 genome→CDS 分析，结合 de novo POA、cawlign refmap 和 WebAssembly 比对。跨物种 cohort 数不等于病毒数，种内 cohort 的 25/26 两种文档口径标注“待统一”。

#### 2.4.4 结构、对接与 miRNA 预测

Virus Structure 使用 ScanFold 2.0 进行 RNA 滑窗扫描，并使用 RCSB MMseqs2 模板检索、MODELLER 同源建模和 DOPE 评估生成蛋白模型[49]。ScanFold 阈值需要针对具体数据校准，模型均标注为计算预测，可送入对接工作台。同源建模 16,564/16,573 的完成率是流程完成率，不是模型可用率；模板 identity 和 DOPE 阈值分布尚需报告。

Virus-Docking 使用 Anyone Can Dock 和 AutoDock Vina 1.2.7，接受 PDB/mmCIF 受体以及 SDF、MOL、MOL2 或 SMILES 配体，支持批量对接、序列同源建模、二维互作和三维复合物展示[48]。Vina 打分用于候选排序，不是实验结合亲和力。346×40 是规划规模，当前实际报告仅为 10 个化合物×1 个受体的小规模结果。Virus-miRNA 提供 PAmiRDB 数据库检索和自定义 miRNA 实时预测，边界与 2.3.5 一致。

#### 2.4.5 引物设计与 NCBI 提交准备

在线引物设计按分类结果或用户指定序列调用 Primer3、varVAMP 和 Olivar，返回引物序列、靶标位置、扩增子信息和设计评分。引物结果可下载为 FASTA、CSV 或 JSON，并通过 REST API 获取。按需设计沿用参考引物库的证据边界，不因来自用户 contig 而提升验证等级。

Virus-Submission 整合鉴定、注释、accession 导入、批量出包、gbk2tbl、BankIt/table2asn 和验证报告，生成 fsa、tbl、sqn 和 BankIt 数据包。工具只完成提交准备，不自动提交 NCBI；作者信息和元数据仍需人工核对。

#### 2.4.6 SRA 监测

SRA 监测层覆盖 3,110,873 个植物 Run 和 839,628 个昆虫 Run。植物病毒以 50 个科为种子，沿 NCBI 分类树扩展；旧名通过 `parent_id` 递归映射到最近 species 祖先，不使用不可靠的 `ileft/iright`。标准档要求种级 spots ≥10，严格档 ≥100，材料侧 spots ≥1,000。spots 是 SRA STAT k-mer 命中数，不等于感染确认；该层用于监测和审计入口，不单独承担生物学验证。

### 2.5 门户、治理与程序化访问

#### 2.5.1 门户与访问层

门户以规范化病毒名和分类键组织病毒档案、参考序列、蛋白、结构、引物、宿主、媒介、病害、症状、化合物、防控、检疫、疫情、文献和分析工具。公共数据无需注册即可访问；账号用于跨设备任务、提交和后台管理。页面同时提供中英文界面，并对计算预测、文献提取、规则映射和人工复核记录使用区分性标签。

站点工程采用 37 页注册表作为 canonical、标题和描述的单一事实源；构建脚本注入 head 元数据并生成 sitemap 和 site-version，质量检查覆盖 head、sitemap、robots、版本一致性、内链、部署根卫生和 JSON。前端依赖本地化，不依赖 CDN；页脚版本从 `DATA_VERSION` 自动注入。

#### 2.5.2 数据治理、覆盖审计与实体解析

平台通过公共提交入口接收序列、照片、结构和引物，提交进入 pending 队列，由管理员 approve、reject 或 reopen。审核通过不会自动修改参考库，仍需入库流程读取审核结果。私有任务按账号 UID 或 `pvdb_guest` cookie 鉴权，文件按用户分目录，避免任务间串读。开发者控制台提供服务健康、任务队列、API 目录、覆盖审计和数字台账。

覆盖审计以 5,098 个物种条目为行、十个维度为列，包括序列、完整基因组、宿主、媒介、引物、结构、照片、症状文本、DPV 和文献；其中 4,966 个为 plant-scope。`Present` 仅表示至少一条记录，`Missing` 仅表示本快照未找到，均不是质量评级。优先级由缺失维度数量和现有证据量共同计算，是数据补全 triage，不是科学排名。人工覆盖层保存 `value/confidence/absence_kind/was/why/by/at`，只改审计矩阵，不改主库。

PVDB-I 分离物实体层以“物种+GenBank 分离物/株系编号”为键，要求至少 2 条 accession。当前包含 12,008 个实体，其中 11,845 个 active、163 个 review，成员 accession 共 33,636 个。ID 为 `PVDB-I` 加 SHA1-base32 内容哈希，注册表 append-only，消失组标记为 `retired`。单国家、机构码、通用编号和跨物种编号等排除规则已实现；证据级别固定为 `sequence_derived`，不是保藏凭证，也不暗示材料可索取。实体精度仍待随机 200 组人工复核。

数字台账记录冻结计数、层级定义、快照版本和引用说明，但不等于对每条记录执行生成时查询审计。权威顺序为 `NUMBERS.md` → `DATA_VERSION` → `platform_stats.json` → 页面。中英文静态文案和动态数据尚未完全同步，方法中按数据对象和快照分别引用，不以页面文案替代底层文件。

#### 2.5.3 REST API、MCP 与 agent skills

数据与工具通过 REST/OpenAPI 网关、MCP 服务器和三个 agent skills 暴露。API 目录包含 75 个数据集、34 个文档端点和 60 个手写端点，采用统一分页、CORS 和 OpenAPI 3 描述。数据集首次请求时从 TSV/CSV/JSON 懒构建 SQLite，临时文件后原子替换，并按源文件 mtime 重建；序列端点按需建立 FASTA 偏移索引。统一响应使用 `meta/data` envelope，提供 `X-Total-Count`、字段裁剪和 ETag/304。公开 REST API 为只读，写操作仍由各业务服务管理。

MCP 服务器提供 13 个工具、6 个 resources 和 3 个 prompts。MCP `page_size ≤100`、单次结果 ≤60k 字符、目录 ≤80k、序列批量 ≤20。查询工具标为 read-only，`agent_*` 标为有副作用；`agent_run` 必须显式确认，审计日志只保存参数键名，不保存 FASTA、序列、正文或密钥。三个 agent skills 分别为数据访问、证据评价和工作流组合，版本均为 1.0.0，规定目录优先检索、证据分级、快照口径、六类多步研究流程及交付模板。旧补充说明中的 API 数量与首页当前口径不同，本版采用当前注册表口径，不混用旧路由计数。

### 2.6 部署、隐私、复现与许可

#### 2.6.1 部署与技术栈

PVDP 部署于单台阿里云 ECS（北京，Ubuntu 22.04，4 vCPU、16 GiB 内存、80 GiB 存储）。Nginx 提供统一反向代理，systemd 管理后端服务和静态站点。前端使用 Bootstrap 5、Chart.js、Plotly.js/Dash 和集中式中英文 i18n 层[45]。公共数据无需注册即可访问，账号用于跨设备任务、提交和后台管理。

生产 Nginx 配置将 HTTP 308 跳转至 HTTPS，启用 TLS 1.2/1.3、Let’s Encrypt IP 证书和 HTTP/2；API、LLM 和 agent 的限流分别为 120、30 和 240 req/min。SSE 关闭缓冲，并设置 HSTS、nosniff、SAMEORIGIN、Referrer-Policy 和 Permissions-Policy。API 服务由 Gunicorn 2 workers × 4 threads 运行，绑定 127.0.0.1:5010，超时 120 s；MCP 以独立 `pvdb` 用户运行 streamable HTTP :5020，并启用 `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome` 和 `PrivateTmp`。当前为手工部署脚本加 systemd 管理，不是容器化部署，也没有统一 Compose、镜像 tag、全站健康检查或自动回滚。

#### 2.6.2 隐私与序列数据流向

上传序列的访问控制限于提交者和授权服务。平台配置了默认三天的任务结果保留策略，但不同工具的清理实现和文件生命周期并不完全一致：Primer、Fold、Docking、TaxaBLAST 和 Evolution 会检查任务状态，Metabuli、ORF 和 NCBI packages/batches 的部分清理主要按目录 mtime；Fold 的 DELETE 只删除完成或失败任务记录，不删除 `jobs/` 文件。retention 脚本、service 和 timer 当前尚未纳入发布仓库，因此不将“三天删除”表述为全站统一且已完全复现的保证。

浏览器本地执行的 Consensus、SDT、Phylo 和 WALRUS 不上传序列；远端 BLAST、远端 TaxaBLAST 和服务端进化分析会向外部服务发送序列，相关工具在执行前显示数据去向。AI 助手的 API Key 和模型名保存在浏览器本地存储；未经用户点击 Run，服务不自动执行工具任务。

RAG 会话另行持久化到 `knowledge_chats.db`，单条内容截断为 20,000 字符；浏览器 `pvdb_cid` cookie 为 HttpOnly、SameSite=Lax，有效期可达 10 年，登录后匿名会话认领到 SSO uid。系统提供按所有者校验的 DELETE，但未发现自动过期清理。用户问题会发送至第三方 DeepSeek API，可使用用户自带 key 或服务器 key；生成参数为 `temperature=0.2`、`max_tokens=2500`、超时 150 s。仓库未找到独立 privacy policy，因此不声称“数据不离开服务器”。Agent 审计日志不保存 FASTA、序列、正文或密钥，但公开脱敏审计页和日志接口仍属于可读访问面。

#### 2.6.3 发布与复现边界

流水线、源代码、部署配置和 systemd 单元随 GitHub 仓库发布。参考 FASTA 与元数据从参考中心和下载页获取，机器可读版本从 `DATA_VERSION` 获取，数字定义从 `NUMBERS.md` 获取。代码采用 MIT 许可，策展表采用 CC BY 4.0，第三方图片、文本和软件遵循上游许可。

复现以冻结输入、检查点脚本、数据版本和评估产物为边界。A–G 流程可由 `run_all.sh` 重建，17 个本地分类器数据库可由参考快照重建；live NCBI 数据库、外部 API、远端 TaxaBLAST 和在线模型服务不属于冻结快照。RAG 评估集、检索配置和运行产物保存于仓库 `6.knowledge_rag/eval/`。当前尚缺每次运行的输入 URL、日期、SHA256、完整命令、工具版本、seed 和输出 hash manifest；277 GB AllNucleotide 原始输入未归档校验，primer DB、PAmiRDB v7 DB、SRA DB 和同源模型等关键产物未随仓库完整发布，部分缓存仍按“文件存在”跳过而非输入 hash。

运行环境存在分裂：pixi 清单声明 Python ≥3.10、<3.13，部分生产服务仍使用 Python 3.8；MMseqs2、VClust、DIAMOND、HMMER、ColabFold 和 Modeller 未在仓库依赖清单中给出精确版本。`Species_Canonical` 的非当前流程记录、未同步的线上 JSON、未进入发布包的逐对引物验证列和未统一的数据计数均在复现说明中保留为已知缺口。测试结果来自不同日期和范围，投稿前需形成统一的最终测试快照。

#### 2.6.4 许可

自建代码采用 MIT 许可，自建覆盖矩阵、实体档案和防控证据等表格层采用 CC BY 4.0，署名要求包括 IMPLAD/CAMS 和快照版本。第三方数据和软件不纳入统一许可：NCBI、ICTV、DPV、EPPO、Bugwood、Plantwise、论文图片和 AFDB 等按上游条款；DPV、EPPO 和论文/图书图片不作统一再分发声明。Bugwood 为非商业使用，Plantwise 多为 CC BY-NC-SA；AF3 权重禁止转分发。

第三方软件按各自许可证独立分发：ViralWasm-Consensus 为 GPL-3.0，VHIRPrimerLab 为 GPL-3.0-or-later，BPfold 权重为 AGPL-3.0，FastTree 为 GPL-2.0-or-later，trimAl 为 GPL-3.0-or-later，Archaeopteryx.js 为 LGPL-3.0-or-later。图片和文本记录保留来源与许可字段；无记录许可的图片不推断为开放许可。Zenodo DOI 尚未铸造，不将尚未存在的 DOI 写入数据可用性声明。

---

## 附表 1. 投稿前待统一口径

| 项目 | 当前口径或冲突 | 定稿建议 |
|---|---|---|
| 物种代表数 | 冻结台账 5,154；现库重算 5,172；均对应 7,091 条代表记录 | 固定一个快照，另一个仅在台账保留 |
| 参考序列数 | 8,787 为聚类父集；8,575 为 NR 层 | 正文分别标注“父集”和“NR 层” |
| RAG 主指标 | 冻结生产 JSON 为 R@10 0.9362；README 0.9513 为扩展前结果 | 以冻结 JSON 为准，标明配置和日期 |
| RAG 题集 | 596 / 594 / 582 三个版本 | 全文固定一个版本，并保留题集哈希 |
| RAG 模型名 | DeepSeek V4 Pro、`deepseek-chat`、`deepseek-v3.2` 并存 | 以生产环境变量和调用日志确认 |
| RAG 服务管理 | README 与报告对 nohup、systemd、Gunicorn/Flask 描述不一致 | 以线上 systemd 单元和进程快照确认 |
| API 数据集数 | 文档中仍有 66 / 72 / 75 | 以当前 registry 实测值 75 为准并注明日期 |
| 结构计数 | RVPSD 原始、best、Atlas 三套口径 | 结果中分视图报告，不合并 |
| 任务保留 | 文档称 3 天；部分实现按 mtime，且脚本未入库 | 修正表述，并将 retention 配置纳入发布 |
| Python 环境 | pixi ≥3.10；部分生产服务仍为 3.8 | 明确各服务解释器，统一锁定版本 |
| 方法页版本 | `docs/methods.html` 仍残留 2026-11-29 快照 | 以 2026-12-07 台账重写或退役旧页 |
| 端到端评测 | 单模型 judge、无人工复核 | 明确标为系统自评，不作为独立验证 |

## 附表 2. 主要内部证据索引

| 主题 | 主要依据 |
|---|---|
| 版本与数字口径 | `docs/data/DATA_VERSION`；`docs/data/NUMBERS.md` |
| 参考集去重 | `scripts/dedupe_ref_sequences.py`；`reports/REF_DUPLICATE_AUDIT_20261207.md` |
| 聚类参数 | `1.Prepare_plant_virus_pipeline/G2_vclust_cluster.py`；`F4_seqkit_mmseqs_rescue.py` |
| 注释门槛 | `24.orf_annotation/annotate_engine.py`；`README_REFSET.md` |
| 引物设计 | `4.virus_primer/step2_design_primers.py`；`lamp_core.py`；`lamp_qc.py` |
| RAG 评测 | `6.knowledge_rag/eval/kb_eval_20261129.json`；`eval/README.md`；`repair_report.md` |
| 病害实体 | `31.disease_entities/README.md` |
| 媒介证据 | `8.plant-insect/README.md` |
| 防控与化学 | `52.control_detection/README.md`；`29.chemistry/README.md` |
| 分类器评估 | `analysis/acvirus_plant/README.md`；`27.acvirus_plant/pipeline/REVIEW.md` |
| SRA 监测 | `50.sra_surveillance/README.md` |
| API/MCP/Skills | `19.api_gateway/README.md`；`mcp_server.py`；`skills/README.md` |
| 部署与隐私 | `plant-virus.conf`；`tools/pvdb_retention.py`；`6.knowledge_rag/api_server.py` |
| 许可 | `LICENSE`；`docs/license.html` |
