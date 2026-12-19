# PVDP 数据来源汇总（2026-12-12）

> 基线：`DATA_VERSION=2026-12-07`；站点口径清理日 2026-12-11。
> 本文把所有外部来源、内部派生层、最终计数和口径红线放在一处。
> **先看第 0 节的口径表，再看来源清单**；否则 42/81、200/210/212 会继续打架。

---

## 0. 先把口径钉死

### 0.1 四个不同的“数”

| 层 | 定义 | 当前值 | 用途 |
|---|---|---:|---|
| **ICTV 植物病毒基线** | MSL41 `Host source=plants` + 种级例外 + 本地补充 | **44 科 / 201 属 / 2,645 种** | 论文、方法、分类树 |
| **参考层记录** | `Plant_Virus_Ref.Info.tsv` / `.fasta` | **8,787 条聚类父集 / 8,575 条 NR / 7,091 条 species-rep / 6,698 TaxID** | 参考序列、下载、统计 |
| **参考层名称标签** | `Species_ICTV` 去重 | Ref **5,232** / NR **5,189** / species-rep **5,172**（冻结台账 5,154） | 名称索引、覆盖统计 |
| **站点实体** | `virus_directory.json` | **4,952 物种**；覆盖矩阵 **5,084** 行；crosswalk **5,058** 行 | 网站页面、检索、API |

### 0.2 为什么 7,091 不是物种数

- `Plant_Virus_Ref.species_rep.Info.tsv` = **每个物种每个节段 1 条代表记录**；
- 分节段病毒一个物种会占多行，所以 7,091 是**记录数**，不是 7,091 个物种；
- 物种标签仍是 **5,172**（现库重算）/ **5,154**（2026-12-07 冻结台账）。

### 0.3 为什么 4,952 不是 ref 被砍

- 2026-12-11 只从**站点目录/覆盖矩阵/crosswalk** 移除了 **14 条**非植物/昆虫/真菌/细菌混入；
- `Plant_Virus_Ref.Info.tsv`、`Plant_Virus_Ref.fasta`、`Full.Info.tsv`、`Full.fasta` **没有动**；
- 所以 8,787 / 8,575 / 7,091 全部保留，4,952 只是网站实体口径。

### 0.4 为什么 44 / 82 / 83 不是一回事

| 数 | 含义 |
|---:|---|
| **44** | ICTV 植物病毒基线科（含 Discoviridae 种级例外与 Flaviviridae 7 个本地种） |
| **82** | `/taxa/` 的科级条目：44 基线科 + 18 其他正式科 + 19 `unclassified X` 标签 + 1 个 `Unassigned` 桶 |
| **83** | 旧 explore 索引 = 82 标签 + 1 个 `Unassigned` 桶；已废弃 |
| **201 / 216 / 212 / 202** | 基线属 / 目录属标签 / Ref 原始 `VMR_Genus` / Ref ∩ 站点物种 |

**对外统一写 44 科 / 201 属；82/216/212/202 只作内部标签或字段统计。**

---

## 1. 核心参考层（真正进入主库）

| 来源 | 提供 | 接入点 / 规模 | 版本 |
|---|---|---|---|
| **NCBI GenBank**（FTP `AllNucleotide.fa.gz` ~277 GB + 元数据） | 全量病毒核酸与元数据 | 全量层 213,112 条 → 聚类父集 8,787 → NR 8,575 | NCBI 2026-11-10 |
| **NCBI VHostMetadata.tsv** | 自动病毒-宿主标注 | 1,824 条植物相关；与 KEGG 合并 | 同上 |
| **NCBI Taxonomy**（taxdump、names.dmp、`nucl_gb.accession2taxid` ~50 GB） | 9 级谱系、名称、accession→TaxID | A/B/C 阶段全程 | — |
| **NCBI E-utilities**（efetch/elink/esummary） | 补序列、GenBank 元数据、宿主兜底 | 217,722 条 `rettype=gb` | live |
| **ICTV VMR MSL41** | 分类/命名权威、Host source | 17,554 种；严格植物 2,638 种；44 科/201 属（含种级例外） | MSL41 (2026-03-20) |
| **KEGG Virus-Host DB**（`virushostdb.tsv` ~1.5 GB） | 文献溯源宿主 | 2,555 条植物相关；VHDB 优先 | 2026-05 |
| **EPPO Global Database** | 人工审核宿主、病害、照片、防控、检疫 | 宿主界定 + 病害/图库/防控 | live |
| **RefSeq viral** | 参考优先选择 | NR 层：完整 > 当前 ICTV 名 > RefSeq > 新日期 > 长序列 | 随 NCBI |

### 仅作对照/基准（不并入主库）

`VirusDetect V267`（2025-08，128,956 序列）、`PlantVirusBase`（2025-05，3,353 种 / 9,010 宿主关联）、`PVirDB`（2022-06，4,463 种 / 50,611 序列）、`Virtool ref-plant-viruses v1.5.0`（2,084 种 / 4,783 组装）、`ViralZone Virosaurus`（2020-03，1,230 种 / 6,038 序列）、`DPVweb`（37,076 序列）、`PhytoPipe`（3,253 TaxID）、`QPD`（808 taxa / 231 国 / 84 文件，仅检疫对照）。

---

## 2. 文献与全文

| 来源 | 提供 | 规模 |
|---|---|---|
| **PubMed E-utilities** | 9 类主题检索 | master **33,325** 篇；AI 精选 **6,525** 篇 |
| **bioRxiv / arXiv / Crossref / OpenAlex / NCBI ELink** | 预印本、DOI、引文、accession 关联 | 与 PubMed 合并，PMID→DOI→标题三级去重 |
| **Europe PMC** | siRNA 文献句级证据 | 14 条查询，12 条触顶 1,200；仅题录+摘要 |
| **CNKI** | 中文题录/摘要，10 个主题词 | **5,651** 条；**3,071** 条映射到植物病毒；**3,070** 条进入 RAG；DOI 2,292；2026-12-01 |
| **DPV 全文镜像** | 植物病毒描述 | 363 篇 md（RAG 421 docs） |
| **ViroidDB** | 类病毒全文 | 9,691 docs |
| **ICTV Report** | 科属描述、官方分子树 | 192 docs；38 棵树 / 25 科 / 3,341 序列 |
| **Wikipedia / ViralZone** | 科属描述回退 | 种级缺 DPV 时使用 |
| **PMC / Unpaywall / PLOS / Frontiers / MDPI / Springer / IEEE / Copernicus** | 全文、许可、OA 图片 | `47.literature_gapfill` 抓取层；Wiley/Elsevier 需凭据 |

### 生产 RAG 语料

- **49,713 docs / 137,227 passages**：Papers 36,813、ViroidDB 9,691、Antivirals 1,670、CountryRegs 926、DPV 421、ICTV 192。
- CNKI 集成后：**+3,070 docs / +4,820 passages**，预计 **52,783 docs / 142,047 passages**（生产实测为准）。
- `pv_rag` 独立系统另计：193,277 Qdrant chunks，不与生产 passages 混用。

---

## 3. 蛋白结构

| 来源 | 提供 | 规模 |
|---|---|---|
| **PDB / RCSB mmCIF** | 实验结构、MODELLER 模板 | 218 个 mmCIF（554 MB）；SIFTS 2,598 链级映射 |
| **RVPSD** | AlphaFold2 RNA 病毒蛋白结构 | 48,795 模型 / 4,224 种 |
| **VAD** | 全病毒类型 AF2，补 RVPSD 之外 | 植物病毒代表 3,942，有结构 2,033 |
| **AlphaFold DB / AF3 / ESMFold2 / SELF / ColabFold** | 预测模型 | best 14,508 / 4,067 种；Atlas 13,519 / 4,448 种（12,734 有模型） |
| **UniProtKB REST** | 每物种代表基因组蛋白 | release 2026_03，抓取 2026-10-01；16,869 → 13,519 蛋白 |
| **BFVD** | 待预测/补充结构 | 3,333 条仅 BFVD 覆盖 |
| **GCVA** | AF3 补充模型 | 6 个 |
| **Foldify** | 在线 AF3/AF2/ColabFold/OmegaFold/ESMFold | 外链，≤600 aa 人工提交 |

---

## 4. 功能注释、基因与免疫

| 来源 | 提供 | 规模 |
|---|---|---|
| **RefSeq viral + Swiss-Prot viruses + RVDB v31 + 自有 CDS** | 参考蛋白集 | 1,540,875 → MMseqs2 90%/0.9 → **712,070** representatives |
| **Pfam / VOG / VFAM / CDD / DIAMOND nr / core_nt** | 结构域与功能注释 | 基因调用 `pident≥40`、`aln/min(qlen,slen)≥0.6`、`E≤1e-5`；HMMER `i-Evalue≤1e-5` |
| **NCBI Gene/Protein** | sRNA 通路、UPS | sRNA **11,780**；UPS **3,996** |
| **RefPlantNLR**（Zenodo 3936022） | 人工校验 NLR | **415** / 73 物种 |
| **miRBase + PlantRG + NCBI** | 植物 miRNA | **83,166** / 799 物种；PlantRG `http://plantrg.bio2db.com` |
| **PVsiRNAdb** | vsiRNA | **322,214** / 12 种植物 / 20 病毒条目 |
| **ViralMap**（ESM-2 多标签，MIT） | 残基级预测轨道 | 适配器就绪，推理待跑 |
| **LucaProt / ESM-2 3B** | RdRp 判别 | 包镜像 `http://47.93.21.181/Benchmark/LucaProtApp/` |

---

## 5. 化学与活性

| 来源 | 提供 | 规模 |
|---|---|---|
| **PubChem PUG-REST** | CID、InChIKey、SMILES、理化 | 392 CID；Morgan r=2 / 2048 bit |
| **ChEMBL** | 化合物-靶标-活性 | 267 映射 / 255 分子 / 97,398 清洗活动行 / 5,655 关系；**无植物病毒蛋白级靶标** |
| **PVDCDB** | 小分子总库、病害-症状 | 24,982 分子（387 `plant_virus_direct` + 24,595 通用背景）；4,831 病害 / 4,870 症状映射 |
| **avMpNp（UFMG）** | 抗病毒天然产物 | 217 记录 → 209 分子 |
| **AVPCD** | 植物记录 → PubChem 结构 | 323 植物记录 → 418 分子 |
| **免疫诱导剂 Excel** | 诱导剂实体 | 99 行 → 50 实体 / 79 记录 |

主库：**1,697** 化合物条目（1,670 chemical + 27 inducer）/ **2,082** 化合物-病毒关联 / 1,041 显式活性句。

---

## 6. 病害、症状与图像

| 来源 | 提供 | 规模 |
|---|---|---|
| **DPV** | 病害条目、图版、症状正文 | 346 md；2,797 图；342/358 有症状正文 |
| **EPPO** | 官方病害、俗名、datasheet、照片 | 925 图；248 条 EPPO 俗名并入 v5 |
| **PlantPAD**（`https://plantpad.samlab.cn`） | 病害详情、18 模块、图片 | 46 条病毒病 / 1,459 图片明细 |
| **PVDCDB** | 15 类症状、12,937 病毒-病害 | 4,870 条为 `disease_name_rule_mapping`，不是观察 |
| **Bugwood** | 症状照片 | 3,482（非商业许可） |
| **PlantwisePlus** | 知识库照片 | 524（384 条 CC BY-NC-SA） |
| **PVDive / DSMZ** | 宿主图库 | 151（CC BY 4.0） |
| **Open-i** | PMC 附图 | 28（热链） |
| **专著 / 文献 PDF / 开放网页** | 教材与论文图 | Book 325、PDF 512、Web 96 |

图库合计 **7,273**；病害实体 **379 / 512 链接**；症状文本 **3,128** 条 / 51 标签。

---

## 7. 媒介与传播

| 来源 | 提供 | 规模 |
|---|---|---|
| **VH / VIP-DB** | 实验验证病毒-媒介-宿主三元组 | 2,092 行 / 682 病毒 / 100 媒介种（原始 164 名称）/ 380 宿主种 |
| **WUR** | 全渠道传播记录 | 1,654 行 / 1,633 唯一名 / 31 媒介类别 / 9 途径 |
| **名称映射** | ICTV↔NCBI | 45,176 条 |

合并后：**1,910 病毒名 / 184 标准化媒介 / 1,795 关系 / 1,768 唯一三元组 / 15 类传播标签**；441 个病毒同时有 VH+WUR，241 仅 VH，801 严格 WUR-only。

---

## 8. 检疫与疫情

| 来源 | 提供 | 规模/说明 |
|---|---|---|
| **QPests**（`https://qpests.insect-genome.com`） | 国家管制名录索引 | 27 个 NPPO 辖区；只读 Viruses/Viroids |
| **QPD** | 检疫状态基准 | 808 taxa / 231 国 / 84 文件；状态不合并 |
| **IPPC** | 官方害虫报告、联系点 | 30+ 国家，每国最近 40 条 |
| **NAPPO**（`https://www.pestalerts.org/`） | Official Pest Reports / Emerging Alerts | live |
| **EPPO Reporting Service / Alert List** | 月报、警报 | live |
| **EFSA RSS** | 植物健康关键词 | live |
| **WTO ePing / SPS docs** | 贸易监管通报、法规原文 | ePing 需免费 API key |
| **ProMED** | 快速信号 | link-only |
| **FAOLEX / EUR-Lex / 各国 NPPO** | 法规原文 | 按辖区逐一追溯 |

核心法源：EU 2019/2072 Annexes；中国 MARA 862/2007 + 845/2024；日本 Plant Protection Act；韩国 APQA；美国 APHIS；加拿大 CFIA。
检疫层：冻结 **1,954 条 / 33 辖区**；本地最新 **3,658 条 / 79 辖区 / 867 病毒**。

---

## 9. 监测与组学

| 来源 | 提供 | 规模 |
|---|---|---|
| **NCBI SRA** | Run 元数据、STAT k-mer | 3,110,873 植物 Run / 839,628 昆虫 Run；50 科种子 |
| **LOGAN（`logan-pub` S3）** | SRA 预组装 contigs/reads | 2,598 contigs |
| **ENA** | Run 外链/交叉核对 | live |
| **Serratus v230110** | RdRP 远程同源扫描 | 325,249 candidates / 9,048 OTUs / 1,134 novel |
| **1KP / OneKP** | 1,341 植物转录组 | 经 **CNGB FTP**（`ftp://ftp.cngb.org`）获取 |
| **plantGIR** | 1,527 植物基因组包 | EVE：150,136 位点 / 284 宿主科 |
| **U-RVDB v32.0** | 植物转座子/内源病毒 | TE 层 2026-09-23 下线；TE 1,161 条仅管理员 |

---

## 10. 运行期外部依赖（不落冻结快照）

NCBI `core_nt`/`nr`（live BLAST）、ICTV TaxaBLAST（`https://app.ictv.global` + 本地 Podman 镜像 `curtish/ictv_taxablast` 1.28 GB）、Metabuli 参考库（910 MB）、UniProt REST、PubChem API、SRA RunInfo、DeepSeek API（RAG/摘要/翻译）、Foldify 外链、NCBI Gene/Protein。

---

## 11. 清理与排除（2026-12-11）

从 515 个空 `family` 条目逐条回查 GenBank `host`/`isolation_source` 后：

- **不再保留 14 条**：7 条动物/昆虫/细菌（Paenilisteria、Riboviria sp.、Astroviridae、Phenuiviridae、Statovirus sp.、Delotococcus aberiae tombusvirus 1、Reovirus sp.）+ 5 条真菌病毒（Actinidia fungus 1/2、Grapevine mycovirus 1/2/3）+ 2 条混合宿主（Wuhan insect virus 21、Astroviridae sp.）。
- **恢复待复核 4 条**：Aphis glycines virus 1、Bactericera cockerelli picorna-like virus、Bactericera cockerelli tymo-like virus、Tetranychus urticae-associated picorna-like virus 1——GenBank host 是植物，名称像昆虫/螨，需文献核实。
- 清单：`docs/data/nonplant_drop_20261211_nonplantdrop.tsv`（含 `verdict`/`action`）。

同步后的站点层：

| 文件 | 前 | 后 |
|---|---:|---:|
| `coverage_matrix.json` | 5,098 | **5,084** |
| `species_crosswalk.tsv` | 5,072 | **5,058** |
| `virus_directory.json` | 4,966 | **4,952** |
| `nonplant_species.tsv` | 79 | **93** |
| `explore_index.json` | 5,512 / 82 / 215 | **4,952 / 42 / 200**（另有 81 family labels / 210 genus labels） |

**原始 Ref/Info/FASTA 未动**；14 条仍留在 8,787 / 8,575 / 7,091 里，只是被排除出站点口径。

---

## 12. 与代表性库的对比（同单位才可相减）

| 维度 | 我们 | 对照 |
|---|---:|---|
| 病毒/亚病毒记录 | 5,172 名称标签 / 4,952 站点实体 | PVDCDB **5,013** AVD-V；PVDive 2,832 名称 |
| 参考序列 | 8,575 NR / 213,112 全量 | PVirDB 50,611；VirusDetect 128,956；PVDCDB 38,272 accession |
| 宿主关系 | **15,657** | PVDCDB 9,004；PlantVirusBase 9,010 |
| 媒介关系 | **1,795 / 2,092 三元组 / 184 媒介** | PVDCDB 1,101–1,301 链接 / 14 类别 / 0 三元组 |
| 病害关系 | 512 | PVDCDB **12,937**（我们远小） |
| 防控关系 | 3,048 | PVDCDB 2,156（+ EPPO 455） |
| 化合物 | 1,697 | PVDCDB **25,380**（24,595 通用背景；387 植物病毒直接） |
| 照片 | **7,273** | EPPO 925 / PVDive 151（单一库无同单位总量） |
| 结构 | 48,795 模型 | PVDCDB 4,962 结构（单位不同） |

**口径红线**：PVDCDB 的 5,013 是记录层；其唯一名称 5,010、primary TaxID 4,959、species 字段 4,197。不要用 5,013 直接对我们的 8,575 或 7,091。

---

## 13. 许可与复现边界

- 自建代码 MIT；自建表格 CC BY 4.0；署名 IMPLAD/CAMS + 快照版本。
- Bugwood 非商业；Plantwise 多为 CC BY-NC-SA；PVDive CC BY 4.0；AF3 权重禁止转分发；DPV/EPPO/论文图片按上游条款。
- 277 GB `AllNucleotide` 原始输入未归档 SHA256；primer DB、PAmiRDB v7、SRA DB、同源模型未随仓库完整发布；每次运行的 URL/日期/manifest 仍缺。

---

## 14. 服务器同步（必须遵守）

**不要覆盖服务器上的**：

- `docs/data/Plant_Virus_Ref.Info.tsv`
- `docs/data/Plant_Virus_Full.Info.tsv`
- `docs/data/Plant_Virus_Ref.fasta` / `Plant_Virus_Full.fasta`
- `VMR_MSL41.txt`

服务器只合入：

1. `nonplant_species.tsv` 的 14 条追加（不要整文件覆盖）；
2. `20.coverage_audit/audit_coverage.py` 的 `nonplant_species.tsv` 覆盖补丁；
3. 页面文案/脚本改动。

然后在服务器用**它当前的 Ref/Info** 重新生成：

```bash
python 20.coverage_audit/audit_coverage.py
python scripts/build_insight_pages.py
python scripts/build_virus_directory.py
python 46.explore_hub/build_index.py
python scripts/build_global_index.py
python scripts/build_static_api.py
python scripts/build_virus_static.py
python scripts/build_virus_alias_index.py
python scripts/build_site_meta.py
python scripts/sync_numbers.py
```

本地 `coverage_matrix.json` / `virus_directory.json` / `explore_index.json` 只是预览；服务器有新增量时，最终数字会略高。
