# 9. Identify — 植物病毒宏基因组分类器 Web

> 上传 contig 序列，基于 910 MB 植物病毒参考库进行 k-mer 分类。8 级 NCBI→ICTV 谱系注释。六大分析标签: Identify 分类 + CDD 保守域 + BLASTN（Local DB / NCBI 双模式）+ BLASTX 比对 + TaxaBLAST（ICTV 谱系）+ Primer 引物设计 + GenBank 基因可视化。

**Live**: https://39.106.101.94/identify/

---

## 架构

```mermaid
flowchart TB
    subgraph Input["输入"]
        UPLOAD["上传 FASTA / .gz / .zst<br/>或粘贴序列<br/>≤ 100 MB（解压后）"]
        EXAMPLES["快速填充示例<br/>TMV/PVY/CMV/PSTVd/Mix<br/>全长基因组 JSON"]
    end

    subgraph Engine["分类引擎"]
        IDENTIFY["Identify classify<br/>seq-mode 3<br/>910 MB 植物病毒 DB"]
        TAXLIN["taxid_lineage.tsv<br/>22,190 taxid<br/>NCBI→ICTV 8 级谱系"]
    end

    subgraph Verify["五大分析标签"]
        IDENTIFY_TAB["① Identify<br/>k-mer 8 级分类<br/>Sankey + Krona + VSC 表"]
        CDD_TAB["② CDD<br/>NCBI Conserved Domain<br/>6-frame 翻译<br/>蛋白域架构"]
        BLASTN_TAB["③ BLASTN<br/>NCBI core_nt 核酸比对<br/>完整 nt 库（无病毒限定）"]
        BLASTX_TAB["④ BLASTX<br/>NCBI nr 蛋白比对<br/>完整 nr 库<br/>远缘病毒检测"]
        PRIMER_TAB["⑤ Primer<br/>Primer3 + varVAMP<br/>一键引物设计<br/>+ GenBank 基因可视化"]
    end

    Input --> Engine
    Engine --> IDENTIFY_TAB
    IDENTIFY_TAB --> Verify

    style Input fill:#e8eaf6
    style Engine fill:#e1f5fe
    style Verify fill:#e8f5e9
```

---

## 五大分析标签详解

### ① Identify — k-mer 分类

> 输入文件支持纯 FASTA，也支持 gzip（`.gz`/`.gzip`/`.bgz`）、zstd（`.zst`/`.zstd`）、
> bzip2（`.bz2`）与 xz（`.xz`）压缩，服务端按 magic bytes 自动解压；解压后上限仍是 100 MB。
> 六个提交入口（classify / cdd / blastn / blastx / taxablast / primer_design）一致适用；BLASTN 内含
> Local DB / NCBI online 两种模式（原 DB BLAST 标签已并入 BLASTN；`/identify/local_blast`
> 路由保留兼容，旧 `?tab=localblast` 深链自动回落到 BLASTN + Local DB）。TaxaBLAST 与其它标签
> 共用同一输入卡/提交卡，结果直接渲染在本页（不再内嵌 `/taxablast/` iframe）。

```
┌──────────────────────────────────────────────────────────┐
│  输入: FASTA contigs (≤100 MB)                           │
│                                                          │
│  Identify classify (seq-mode 3)                          │
│       ↓                                                  │
│  910 MB 植物病毒参考库                                   │
│       ↓                                                  │
│  8 级分类: Realm → Kingdom → Phylum → Class             │
│             → Order → Family → Genus → Species           │
│       ↓                                                  │
│  ┌─────────────────────────────────────────────────┐    │
│  │ 分类表 (每 contig 一行)                          │    │
│  │ Contig | Length | Realm..Species | Score | Flag │    │
│  └─────────────────────────────────────────────────┘    │
│  ┌──────────────────────────┐ ┌──────────────────────┐  │
│  │ Sankey 图 (前5种过滤)    │ │ Krona 图 (交互式)    │  │
│  └──────────────────────────┘ └──────────────────────┘  │
│  ┌─────────────────────────────────────────────────┐    │
│  │ 病毒 contig 表 (VSC)                             │    │
│  │ · 显示 ICTV 物种名 (NCBI→ICTV 自动转换)          │    │
│  │ · 宿主类别 (ICTV 级联 种→属→科→目) + 置信度      │    │
│  │ · 近完整基因组高亮 (绿色)                        │    │
│  │ · 0.8 ≤ length/genus_avg ≤ 1.2 标注              │    │
│  │ · Analyze 列四件套: CDD / BLASTN / BLASTX / Primer│    │
│  └─────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────┘
```

### ② CDD — 保守域搜索

- 对选中的 contig 进行 6-frame 翻译
- 提交 NCBI CDD (Conserved Domain Database)
- 返回: 域名称、E-value、位置、描述
- 用途: 确认病毒蛋白域架构 (如 RdRp pfam00978)

### ③ BLASTN — 核酸比对

- 对选中的 contig 提交 NCBI BLASTN
- 数据库: NCBI **完整 nt 库**（`core_nt`）——**未加病毒 Entrez 限定**（代码 `BLAST_ENTREZ=""`，`identify_api.py`），结果可能命中非病毒序列，需自行判读
- Top 50 hits, 含 accession/description/identity/coverage/e-value
- 提交携带 `tool=PVDB-identify`；联系邮箱取自环境变量 `NCBI_EMAIL`（未设置时只带 tool 并打警告日志）

### ④ BLASTX — 翻译蛋白比对

- 6-frame 翻译后对 NCBI nr 进行 BLASTX
- 数据库: NCBI **完整 nr 库**（`nr_cluster_seq`），同样**未加病毒限定**（`BLAST_ENTREZ=""`）
- 远缘病毒检测: 蛋白比对灵敏度优于核酸

### ⑤ Primer — 引物设计 ✨ NEW (2026-07-23)

```mermaid
flowchart LR
    CONTIG["病毒 Contig<br/>NCBI taxon"] --> P3["Primer3<br/>PCR/qPCR 核心"]
    CONTIG --> VAR["varVAMP<br/>保守区策略"]
    P3 --> SCORE["质量评分<br/>Penalty 4 位小数"]
    VAR --> SCORE
    SCORE --> RESULT["引物结果页"]
    RESULT --> GB["GenBank 注释<br/>NCBI 自动拉取 + 缓存"]
    GB --> VIZ["基因组位置 SVG<br/>CDS/gene/mat_peptide/UTR 轨道"]
    RESULT --> LINK["链接 /primers/<br/>完整详情页"]
```

**功能亮点**:
- 对分类出的病毒 contig 一键设计 PCR/qPCR 引物
- **NCBI→ICTV 物种名转换**: 自动查物种索引显示规范名
- **质量评分**: Penalty 精度 4 位小数 (修复了之前全零的 bug)
- **基因组位置可视化**: 引物结合位点叠加在 GenBank 注释轨道上
- **GenBank 缓存**: 自动从 NCBI 拉取 .gb 文件并按 accession 缓存
- **跨模块联动**: 结果链接到 `/primers/` 引物数据库完整详情页

### ⑥ TaxaBLAST — ICTV 谱系比对 ✨ NEW (2026-12-06)

- 独立服务：`src/tools/taxablast/`，systemd `taxablast.service`，监听 `127.0.0.1:5031`
- 页面以同源 iframe 懒加载嵌入：`/taxablast/?embed=1`（隐藏重复页头/说明）
- 参考库：ICTV VMR **MSL41 exemplar**（20,978 条序列 / 6.3 亿碱基）
- 输出：每条 query 的 BLAST hits + 完整 ICTV 谱系（realm→species）、CSV/HTML/JSON
- 后端默认 `local`（Podman 镜像，序列不出服务器）；可切 `ictv` 外接公共服务
- 前端改动：`identify_page.html` 增加 `data-tab="taxablast"` 按钮、
  `#taxablastCard` + `#taxablastFrame`，`switchTab()` 里懒加载 iframe

---

## 分类工作流

```mermaid
sequenceDiagram
    actor User
    participant Web as identify_page.html
    participant API as identify_api.py :5004
    participant Meta as Metabuli binary
    participant DB as 910 MB DB
    participant NCBI as NCBI BLAST/CDD

    User->>Web: 上传 FASTA 或粘贴序列
    Web->>API: POST /api/classify
    API->>Meta: subprocess: metabuli classify
    Meta->>DB: k-mer 搜索 + LCA 分类
    DB-->>Meta: 分类结果 TSV
    Meta-->>API: 完成
    API->>API: 查询 taxid_lineage.tsv<br/>生成 8 级谱系
    API->>API: 提取病毒 contig<br/>计算 genus_avg_len
    API-->>Web: 分类结果 JSON
    Web-->>User: 渲染分类表 + Sankey + Krona

    Note over User,NCBI: 可选: 验证 + 引物设计
    User->>Web: 点击 CDD/BLASTN/BLASTX/Primer
    Web->>API: POST /api/blast 或 /api/primer_design
    API->>NCBI: 提交 BLAST/CDD 或拉取 GenBank
    NCBI-->>API: 结果
    API-->>Web: 结果 JSON
    Web-->>User: 弹窗显示 / 引物结果 + 基因图
```

---

## 文件结构

```
src/tools/identify/
├── identify_api.py            # Flask 服务 (:5004)
│                              #   - 异步 Identify 分类（Metabuli 引擎）
│                              #   - BLASTN/BLASTX/CDD 提交 + 轮询
│                              #   - Primer 设计 (import primer_design/)
│                              #   - GenBank 特征提取 + NCBI 缓存
│                              #   - taxid_lineage.tsv 内存缓存
│                              #   - Job 管理 (3 天自动清理)
├── identify_page.html         # 前端 SPA (~2500 行 JS)
│                              #   - 5 个分析标签页
│                              #   - Plotly Sankey + Krona iframe
│                              #   - 引物基因组位置 SVG + GenBank 基因轨道
│                              #   - 快速填充示例 + 上传进度
├── primer_design/             # 引物设计引擎 (从 src/tools/virus_primer 归档)
│   ├── primer_design_service.py   # Web-facing wrapper + Job 管理
│   └── step2_design_primers.py    # Primer3 + varVAMP 设计核心
├── build_taxid_lineage.py     # 生成 taxid→ICTV 8 级谱系表
├── taxid_lineage.tsv          # 预生成映射 (22,190 taxid, gitignore)
├── fetch_examples.py          # NCBI efetch 生成示例
├── identify_examples.json     # TMV/PVY/CMV/PSTVd 全长基因组 JSON
├── identify-api.service       # systemd 服务配置
└── README.md
```

---

## 病毒 Contig 表 (VSC) 特性

```
┌──────────────────────────────────────────────────────────────┐
│ 病毒 Contig 分类结果                                         │
│ ┌──────────┬────────┬─────────┬──────┬──────────┬──────────┐│
│ │ Contig   │ Length │ Species │ Host │ 属均长   │ 完整性   ││
│ ├──────────┼────────┼─────────┼──────┼──────────┼──────────┤│
│ │ NODE_12  │ 9,247  │ Novel   │ Plant│ 10,200   │ 🟢 0.91x ││  ← 近完整
│ │ NODE_5   │ 6,395  │ TMV     │ Plant│ 6,400    │ 🟢 1.00x ││  ← 参考质量
│ │ NODE_33  │ 1,200  │ PVY     │ Plant│ 9,700    │   0.12x  ││  ← 片段
│ └──────────┴────────┴─────────┴──────┴──────────┴──────────┘│
│  🟢 绿色高亮 = 0.8 ≤ length/genus_avg ≤ 1.2                │
│  Host 徽章: Plant / Insecta / Fungi / Bacteria / …          │
│  Analyze 列: [CDD] [BLASTN] [BLASTX] [Primer]              │
└──────────────────────────────────────────────────────────────┘
```

### 宿主类别（Host）

每条病毒 contig 在 ICTV 8 级谱系之外，附一个宿主类别徽章：

- **方法**：与 `src/db_builder/host_classify` / 植物病毒分析平台 ④宿主预测同一套 ICTV 概率级联——
  按 种 → 属 → 科 → 目 依次查 `host_prob/{species,genus,family,order}_host_probability.tsv`，
  取层级最深、`Integrated_Confidence` 最高者。四级表共 5.9 万条目，由
  `src/db_builder/host_classify/3_host_probability.py` 从 ICTV 分类 × 宿主记录交叉统计生成。
- **类别**：Plant / Insecta / Arachnida / Fungi / Bacteria / Archaea / Human /
  Mammalia / Aves / Animal_other / Protist / Oomycetes / Algae / Unknown。
- **输出**：VSC 表新增 `Host` 列（悬停显示置信度等级、判定层级、Integrated_Confidence、P_max）；
  结果顶部显示宿主类别分布计数；`virus_classification.tsv` 末尾追加
  `host_category / host_confidence_level / host_integrated_confidence / host_p_max /
  host_determination_level` 五列。
- **部署**：`host_prob/` 四个 TSV 随模块放置（约 9.6 MB）；可用环境变量
  `HOST_PROB_DIR` 指向其他目录。表缺失时不影响分类，只是 Host 显示 `Unknown`。

### 属平均长度（Genus avg length）

VSC 表的 `属平均长度` 与 `completeness_ratio` 来自 `genus_lens`：

- **来源**：`data/site/genus_length_summary.tsv`（`oneoff_scripts/genus_length_v3.py` 生成，
  仅统计 complete 记录）。非节段属取 `NonSeg_AvgLen`；节段属取 `Seg_Genome_AvgLen`
  （每物种按段求和后的属内平均全基因组长度）。
- **重建**：`python src/tools/identify/build_genus_lens.py`（从 summary 重新生成 `genus_lens`）。
- **缺失**：没有 complete 记录的属不写入，页面显示空值，`submission_route` 退化为 `sra_review`。
- **历史问题（2026-12-11 修复）**：旧 `genus_lens` 直接沿用 MMPV v1 的 min/污染表，
  Caulimovirus 被写成 936,740 bp（正确 7,888 bp，约 118 倍），导致该属 contig 的
  完整度比值全部接近 0。不要再用旧表覆盖。

---

## 关键参数

| 参数 | 值 | 说明 |
|:-----|:---|:-----|
| Metabuli 模式 | seq-mode 3 | 适合 assembled contig |
| 参考库 | 910 MB | 由 `src/db_builder/build_databases/build_virus_db.py` 构建 |
| 最大输入 | 100 MB | 可配置 `MAX_SIZE` |
| 分类耗时 | 3-5 分钟 | 典型输入大小 |
| 数据库 taxid | 22,190 | 覆盖 ICTV 全部病毒分类单元 |
| 宿主概率表 | 5.9 万条 | `host_prob/` 四级（种/属/科/目），本地加载约 9.6 MB |
| Job 保留时间 | 3 天 | 自动清理（成功/失败/超时一致；`IDENTIFY_JOB_TTL_SEC` 可覆盖） |
| BLAST/CDD 等待 | ≤ 50 分钟 | 轮询间隔 10s（`BLAST_TIMEOUT=CDD_TIMEOUT=3000s`） |
| GenBank 缓存 | 持久化 | 按 accession 存储 .gb 文件 |

---

## 快速开始

```bash
# 生成 taxid→ICTV 8 级谱系表 (一次性)
python build_taxid_lineage.py

# 生成演示示例
python fetch_examples.py

# 启动 Web 服务
python identify_api.py         # :5004
```

## 数据库依赖

| 文件 | 路径 | 来源 |
|:-----|:-----|:-----|
| Metabuli DB | `/opt/plant_virus_db/ref.virus.build.metabuli_db` | `src/db_builder/build_databases/build_virus_db.py` |
| NCBI Taxonomy | `/opt/plant_virus_db/taxonomy/nodes.dmp` + `names.dmp` | NCBI FTP |
| Metabuli binary | `/usr/local/bin/metabuli` | 系统安装 |
| Primer3 | `primer_design_server/step2_design_primers.py` | `src/tools/virus_primer/` 模块 |

---

## 部署

| 项目 | 配置 |
|:-----|:-----|
| **systemd** | `identify-api.service` → :5004 |
| **Nginx** | `/identify/` → :5004, `client_max_body_size 110m`, `proxy_read_timeout 600s` |
| **内存** | ~500 MB (分类进程 + taxlin 缓存) |
| **磁盘** | 910 MB (Metabuli DB) + ~50 MB (Job 临时文件) |
| **Python** | 3.10+, sys.path 需含 `/opt/plant_virus_db/primer_design_server` |
| **环境变量** | `NCBI_EMAIL`（NCBI 提交/Entrez 联系邮箱，政策要求真实可联系；未设置时请求只带 `tool=PVDB-identify` 并打警告日志） |

> ⚠️ **安全边界（重要）**：本服务自身**无任何鉴权**——classify / blastn / blastx / cdd /
> primer_design 等 POST 接口对可达网络开放（:5004，`host="0.0.0.0"`），存在算力白嫖、
> 以服务器名义向 NCBI 提交任务、以及 Job 目录被反复写入的滥用面。
> **必须依赖 nginx 层限流（`limit_req` / `limit_conn`）、来源 IP 白名单或网络隔离**，
> 不要把 :5004 直接暴露到公网；`NCBI_EMAIL` 需设为真实可联系邮箱（NCBI 政策要求）。

## 本地库 / NCBI 双模式（2026-11）

CDD、BLASTN、BLASTX 三个标签页都支持 `Local DB` 与 `NCBI online` 两种模式，默认 Local；
页面上方的 `Database` 选择器可切换。前端通过 `GET /identify/capabilities` 判断本地库是否可用，
不可用时自动回落到 NCBI 并给出提示。

| 工具 | Local 后端 | NCBI 后端 | 说明 |
|:-----|:-----------|:----------|:-----|
| CDD | `rpsblast` + NCBI CDD PSSM 库 | Batch CD-Search CGI | 该 CGI 现已启用 reCAPTCHA，服务器端自动提交会失败，Local 是唯一可靠方式 |
| BLASTN | `/opt/plant_virus_db/blast_db/plant_virus_ref`（12,184 条植物病毒基因组） | `core_nt` | 本地结果直接带 ICTV 物种 / 科属 / 宿主 |
| BLASTX | `refprot.dmnd`（DIAMOND，712,070 条病毒代表蛋白）或预建 `refprot` BLAST 库 | `nr_cluster_seq` | 本地结果附带 `refprot.desc.tsv` 描述、`refprot.source.tsv` 来源，以及 `analysis/protein_annotation/cds_annot.tsv` 中的功能 / 结构域 / EC |

本地 BLASTX 的参考蛋白集来自 `src/db_builder/orf_annotation` 的 A-refset（RefSeq viral 283,734 /
RVDB 423,856 / Swiss-Prot 1,639 / 自有 CDS 2,841 条代表序列），合并 mmseqs 90% 聚类后
712,070 条。`Local DB` 命中 `our_cds` 代表序列时，`Function (our CDS)` 列直接显示
canonical function、domain architecture 与 EC 号。

初始化脚本：

```bash
# CDD PSSM 库（~1.8 GB 下载，装到 /opt/plant_virus_db/blast_db/cdd）
sudo bash setup_local_cdd.sh

# 蛋白参考库（有 diamond 就建 refprot.dmnd；否则用 makeblastdb 建 BLAST 蛋白库）
bash setup_local_protein.sh
```

路径可用环境变量覆盖：`REF_PROT_DIR`、`REF_PROT_DMND`、`REF_PROT_FAA`、`REF_PROT_DESC`、
`REF_PROT_SOURCE`、`REF_PROT_BLAST_DB`、`CDS_ANNOT_TSV`、`CDD_DB`、`CDD_ID_TBL`、
`RPSBLAST_BIN`、`DIAMOND_BIN`。改完重启 `identify-api`。

前端行为：在 Identify 结果表点某个 contig 的 `CDD/BLASTN/BLASTX` 按钮，会跳到对应标签页并把
该 contig 序列填入输入框，**不会自动提交**；先选 Local/NCBI，再点运行。输入框下方新增
`📋 Copy sequence` 按钮，一键复制当前序列（HTTP 下自动回退到 `execCommand`）。

## 最近修复 (2026-07-23)

| 问题 | 修复 |
|:-----|:-----|
| i18n.js 语法错误 | 删除无效翻译条目 `'的': ''s'` |
| HTML JS 转义断裂 | `5\'\''->3\'\''` → `&#39;→3&#39;` |
| Primer Score 全零 | `round(penalty,2)` → `round(penalty,4)` |
| Primer Results 不显示 | `primer_status` 无 results → 自动 fetch `/primer_results` |
| 服务器磁盘满 (100%) | 清理 3.4G i18n 备份 + 240MB tar.gz |

## NCBI 提交导出

`_extract_virus` 生成的 `{job_id}_virus_classification.tsv` 在原有列（`contig … genus_avg_len`）之后追加 4 列，
旧列名与列序不变：

| 列 | 含义 |
|:---|:-----|
| `organism_proposed` | 拟定物种名，取现有 `ncbi_name` 值 |
| `completeness_ratio` | `length / genus_avg_len`，保留 2 位小数；`genus_avg_len` 无效或为 0 时为空串 |
| `submission_route` | `completeness_ratio` ≥ 0.9 → `genbank_direct`；0.5 ≤ ratio < 0.9 → `review_partial`；< 0.5 或无参考长度 → `sra_review` |
| `needs_new_species` | taxid 无效（空/0）或 `ncbi_name` 为空 → `true`，否则 `false` |

同一组字段也写入 `job["virus_contigs"]`，可通过端点导出 JSON：

```
GET /identify/submission_export/<job_id>
→ {"summary": {"total": n, "genbank_direct": n, "review_partial": n,
               "sra_count": n, "needs_new_species": n},
   "contigs": [ ...病毒 contig 行（含上述 4 列）... ]}
```

- job 不存在 → HTTP 404；job 存在但无病毒 contig → `summary` 全 0、`contigs` 为空数组。
- 前端病毒 contig 结果区提供「NCBI 提交包 →」按钮，新标签页打开
  `/ncbisub/?identify_job=<job_id>`，由提交包页面消费该导出。

