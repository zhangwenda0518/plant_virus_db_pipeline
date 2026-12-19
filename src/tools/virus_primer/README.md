# 4. Virus Primer — 植物病毒诊断引物数据库与设计平台

> 全自动五阶段引物设计流水线 + Flask Web 服务 + 在线引物设计。当前发布批次 **103,642 对设计引物，覆盖 4,789 个植物病毒物种**（2026-06-30 设计快照含 103,642 对；**2026-10-16 已在本地以修复版 step3 完成全量验证并经 step4 合库上线**：按 (物种, Fwd, Rev) 去重后 **83,830 对 / 4,789 物种 / 50 科**，历史线上库含评分/推荐等级，但其 validation 表未随本发布包提供（当前 TSV 全行 Validation_Status=not_in_release），不可从本包复算；旧线上库已备份为 primer_database.db.bak_premerge_20261016）。
>
> **2026-11-24 补 LAMP 类型**：逐物种设计 **21,740 套六引物组 / 5,353 个 ICTV 种**
> （Ref 口径 4,726 种的 99.8%；服务器 Full 口径 5,406 种的 99.0%），
> 通过 `species_alias` 让 **6,783 个 NCBI 名**中的 **6,729 个**可检索到同一套设计；
> RECOMMENDED 7,975 / USABLE 10,221 / NOT_RECOMMENDED 3,544；B3/LF 方向已修正为可订购方向。
> 已导入线上 `primer_database.db` 并上线首页 LAMP 卡片、`/lamp` 页、
> 物种页 LAMP 标签（含 GenBank CDS 区间）与 `/api/lamp`。
> 详见 `LAMP设计评估与全库补充_20261124.md`。

**Live**: http://39.106.101.94/primers/

---

## 架构总览

```mermaid
flowchart TB
    subgraph Pipeline["五阶段流水线 (run_all_steps.sh)"]
        S1["Step1 解析 DB<br/>step1_parse_db.py<br/>22,787 行"]
        S2["Step2 批量设计<br/>step2_design_primers.py<br/>72,178 行"]
        S3["Step3 引物验证<br/>step3_validate_primers.py<br/>56,909 行"]
        S4["Step4 建库<br/>step4_build_database.py<br/>21,020 行"]
        S5["Step5 Web 服务<br/>step5_web_server.py<br/>107,887 行"]
    end

    subgraph Design["设计引擎"]
        P3["Primer3<br/>PCR/qPCR 核心"]
        VAR["varVAMP<br/>简并引物"]
        OLI["Olivar<br/>平铺扩增"]
        LAMP["step2b_design_lamp.py<br/>LAMP 六引物组（修正 B3/LF 方向）"]
    end

    subgraph Validate["验证引擎"]
        BLAST["BLAST 特异性"]
        DIMER["二聚体检测"]
        HAIRPIN["发夹结构"]
    end

    subgraph Web["Web 服务 :5000"]
        HOME["首页 概览+搜索"]
        SEARCH["搜索页 多维度筛选"]
        SPECIES["物种详情 基因组覆盖度"]
        PRIMER["引物详情 序列+验证"]
        BROWSE["浏览 500物种表"]
        DOWNLOAD["下载 FASTA/CSV/SQLite"]
        API["REST API 9端点"]
        DESIGN["在线设计页"]
        AI["AI 问答助手"]
    end

    REF["参考基因组<br/>Plant_Virus_Ref.fasta<br/>参考库（见 DATA_VERSION）"] --> S1
    S1 --> S2
    S2 --> Design
    Design --> S2
    S2 --> S3
    S3 --> Validate
    Validate --> S3
    S3 --> S4
    S4 --> S5
    S5 --> Web

    style Pipeline fill:#e1f5fe
    style Design fill:#fff3e0
    style Validate fill:#fce4ec
    style Web fill:#e8f5e9
```

---

## 数据量（2026-06-30 发布快照，实测值）

| 指标 | 数值 |
|:-----|:----:|
| 引物对总数 | **103,642** |
| 覆盖病毒物种 | **4,789**（旧批次）；LAMP 批次后 taxonomy 5,362 ICTV 种 / 6,783 NCBI 名 |
| PCR 引物 | 18,101 |
| qPCR 引物 (含探针) | 14,006（其中 9,679 对带探针序列与探针 Tm） |
| Tiled 平铺扩增 | 68,920 |
| Degenerate 简并引物 | 2,615 |
| LAMP 六引物组 | 21,740 套 / 5,353 种（2026-11-24 补充；含 Full 补缺 + NCBI 按登录号补序列） |
| 设计引擎分布 | Olivar 37,696 / Tiled_Primer3 27,661 / Primer3 18,101 / Primer3_qPCR 14,006 / varVAMP_tiled 3,563 / varVAMP 2,615 / LAMP 批量 21,740 |

> **当前线上库（2026-10-16 合库验证后）**：83,830 对去重引物 — TILED 49,165 / PCR 18,089 / qPCR 13,961 / DEGENERATE 2,615；
> 本发布包不含 step3 validation 表（TSV 全行 Validation_Status=not_in_release）；历史线上库的推荐等级不可从本包复算。上表为 2026-06-30 设计快照（去重前）。

### 当前发布数据说明（重要）

本批次为**设计产物快照**，各字段的实际覆盖情况：

| 字段 | 覆盖率 | 说明 |
|:-----|:------:|:-----|
| 引物/探针序列、产物长度、位置 | 100% | 所有引擎产出 |
| Fwd/Rev Tm | 63.6% | Olivar 路径（37,696 对）未输出 Tm |
| GC% | 列齐全 | 但 Olivar/varVAMP 路径的 43,874 行为占位 0，非实测值 |
| Segment（节段归属） | 21.7% | 仅多节段病毒 |
| 简并度（Fwd/Rev/Total_Degeneracy） | 0% | 简并引物的简并度未导出 |
| **验证字段（评分/推荐级别/二聚体/BLAST 特异性/覆盖度）** | **无** | **本批次未运行 step3，`validation` 表无有效数据，推荐级别不可用** |

> ⚠️ **使用提示**：当前批次请将本库作为**设计引物目录**使用（按物种/类型/方法筛选序列与参数），不要按"推荐级别"选择引物。运行 `step3_validate_primers.py`（需本地 NCBI nt ≥200 GB）并重建数据库后，验证字段与推荐级别才会生效。

---

## 五阶段流水线详解

### Step 1: 解析参考数据库 (`step1_parse_db.py`)

从 `Plant_Virus_Ref.fasta`（当前 8,787 条非冗余基因组，以 `data/site/DATA_VERSION` 为准）中提取物种信息、构建基因组索引，为后续引物设计准备模板序列。

- 输入: `Plant_Virus_Ref.fasta` + `Plant_Virus_Ref.Info.tsv`
- 输出: 按物种组织的基因组模板目录
- 去冗余: 同一物种选择代表性基因组作为设计模板

### Step 2: 批量引物设计 (`step2_design_primers.py`)

四引擎并行设计，针对不同应用场景选择合适的工具：

| 引擎 | 适用场景 | 输出类型 |
|:-----|:---------|:---------|
| **Primer3** | 标准 PCR / qPCR | 引物对 + 探针 |
| **varVAMP** | 高变异区简并引物 | 简并引物对 |
| **Olivar** | 全基因组平铺扩增 | Tiled amplicon |
| **step2b_design_lamp.py** | 环介导等温扩增 | LAMP 6 引物组（逐物种批量） |

- 并行度: 按物种并发（run_all_steps.sh 默认 60 线程，可配）
- 内存需求: ≥ 16 GB
- qPCR 探针: 自动设计 TaqMan 探针（Tm 目标比引物高 5-10°C）

### Step 2b: LAMP 六引物组（`step2b_design_lamp.py` + `lamp_core.py`）

站点原缺 LAMP 类型；2026-11-24 补上逐物种 LAMP 设计：

- 分组：`(Species_ICTV, Segment)`；每组最多 30 条（优先 complete，按长度分层取样）。
- 对齐：≥2 条且有 MAFFT 时做比对 → 共识 + 逐列保守分；否则取最长序列。
- 设计：保守窗口（默认 3×400bp）内枚举 F3/F2/F1/B1/B2/B3，可选 LF/LB；
  Tm 默认用 LAMP 盐条件（50 mM K⁺ / 8 mM Mg²⁺ / 0.8 mM dNTP / 200 nM
  primer）与 60/62/64°C 目标；AT/GC 极端靶标自动回退到平台口径。
- 方向修正（平台 1.0.0 的真实缺陷）：B3 与 LF 输出为可订购的反向互补；
  F1/B2 作为独立引物时同样取反向互补；FIP = F1c+TTTT+F2、BIP = B1+TTTT+B2c。
- 覆盖度：每套引物在全部分离株上做位点匹配（≤1 错配），输出 `cov_min`/`cov_mean`。
- 产物：`designed_lamp/lamp_sets.tsv`（每套一行）、`lamp_species_summary.tsv`、
  `lamp_failures.tsv`、`lamp_summary.json`；`--resume` 可断点续跑。
- 展示增强：`augment_lamp_display.py` 补 3'DG 与 ±200bp 序列上下文；
  `/lamp` 为 uni-shine 风格设计卡片，`/lamp/<id>` 为详情页（chips + 引物表 +
  Sequence View 双链着色）。

数据库侧：`step4_build_database.py` 自动建 `lamp_primers` 表并导入
`designed_lamp/lamp_sets.tsv`；Web 端新增 `/lamp` 浏览页、物种页 LAMP 标签页、
`/api/lamp`、`/api/lamp/<id>`、`/api/all_primers?type=LAMP&format=fasta|csv`。

### Step 3: 引物验证 (`step3_validate_primers.py`)

> **注意：当前发布批次未运行本步骤**——下述验证能力已在管线中实现（2026-10-03 修复后经验证），但其结果（评分/推荐级别/二聚体/BLAST 特异性/覆盖度）**不包含在现有发布数据中**。

三道验证（运行 step3 后对每条引物执行）：

```
引物对
  │
  ├── 1. BLAST 特异性验证
  │     ├── 对 NCBI nt 库进行 BLASTN
  │     ├── 计算特异性分数 (期望只有目标物种命中)
  │     └── 标记交叉反应风险
  │
  ├── 2. 二聚体分析
  │     ├── 自身二聚体 (Self-dimer)
  │     ├── 交叉二聚体 (Cross-dimer)
  │     └── 3' 端互补警告
  │
  └── 3. 发夹结构检测
        ├── 引物内部发夹
        └── 探针发夹 (qPCR 专用)
```

- BLAST 依赖: 需要本地 NCBI nt 数据库 (≥ 200 GB)
- 综合评分: 0-100 分，加权特异性 + 二聚体 + 发夹 + 覆盖度

### Step 4: 构建 SQLite 数据库 (`step4_build_database.py`)

将引物数据写入 SQLite 三表结构（`validation` 表结构如下，当前批次该表无有效数据行）：

```mermaid
erDiagram
    taxonomy {
        text species_name PK
        text genus
        text family
        int priority
        int genome_length
    }
    primers {
        text primer_id PK
        text species_name FK
        text primer_type
        text pair_id
        text fwd_sequence
        text rev_sequence
        text probe_sequence
        int product_size
        text design_method
        real gc_fwd
        real gc_rev
        int fwd_position
        int rev_position
        real fwd_tm
        real rev_tm
        real probe_tm
    }
    validation {
        text primer_id PK
        int overall_score
        text recommendation
        text dimer_warning
        text probe_warning
        real blast_specificity_score
        real coverage_avg
        int coverage_total_seqs
        real fwd_coverage_pct
        real rev_coverage_pct
        text cross_dimer_3prime
        real probe_hairpin_tm
        real probe_self_dimer_dg
    }
    taxonomy ||--o{ primers : "species_name"
    primers ||--o| validation : "primer_id"
```

**推荐级别（管线内置分级规则）**：

> ⚠️ 当前发布批次未生成推荐级别，本表仅为 step3 运行后的分级定义，请勿用于当前数据的选择依据。

| 级别 | 分数 | 含义 |
|:-----|:----:|:-----|
| RECOMMENDED | ≥ 80 | 高特异性，无二聚体警告 |
| USABLE | 60–79 | 可用，可能有轻微二聚体风险 |
| CAUTION | < 60 | 有可用性但需谨慎 |
| NOT_RECOMMENDED | < 60 | 严重二聚体或交叉反应 |

### Step 5: Web 服务 (`step5_web_server.py`)

Flask 全功能 Web 应用，Bootstrap 5 前端。

---

## Web 路由表

| 路由 | 方法 | 功能 | 说明 |
|:-----|:----:|:-----|:-----|
| `/` | GET | 首页 | 数据库概览 KPI + 快速搜索框 |
| `/search` | GET/POST | 引物搜索 | 按物种/属/科/类型/评分/方法多维筛选 |
| `/species/<name>` | GET | 物种详情 | 所有引物列表 + 基因组覆盖度可视化 (Chart.js) |
| `/primer/<id>` | GET | 引物详情 | 序列/Tm/GC%（二聚体/BLAST 字段当前批次为空） |
| `/browse` | GET | 物种浏览 | 500 物种分页表格 |
| `/download` | GET | 数据下载 | FASTA / CSV / SQLite 三种格式 |
| `/api/species` | GET | API | 物种列表 JSON |
| `/api/species/<name>` | GET | API | 物种引物 JSON |
| `/api/primer/<id>` | GET | API | 单引物详情 JSON |
| `/api/search?q=&type=&score=` | GET | API | 参数化搜索 |
| `/api/stats` | GET | API | 数据库统计 |
| `/api/taxonomy` | GET | API | 分类学树 |
| `/api/download/<format>` | GET | API | 程序化下载 |
| `/primers/design` | GET/POST | 在线设计 | PCR / qPCR / LAMP / 简并 / 平铺 / 共识，上传 FASTA 或选择物种 |
| `/primers/vhir` | GET/POST | VHIRPrimerLab 完整应用 | Design / Pick by gene / Check my primers |
| `/primers/consensus` | GET | 重定向 | 302 → `/primers/vhir` |
| `/primers/design/status/<job_id>` | GET | API | 设计任务状态查询 |

---

## 在线引物设计工作流

```mermaid
sequenceDiagram
    actor User
    participant Web as Web UI
    participant Service as primer_design_service.py
    participant P3 as Primer3
    participant BLAST as BLAST+

    User->>Web: 上传 FASTA / 选择物种
    Web->>Service: POST /primers/design
    Service->>Service: 解析序列, 选择区域
    Service->>P3: 调用 Primer3 设计
    P3-->>Service: 候选引物对
    Service->>BLAST: 特异性验证
    BLAST-->>Service: 特异性分数
    Service->>Service: 评分 + 排序
    Service-->>Web: 设计结果 JSON
    Web-->>User: 交互式结果表 + 下载
```

**支持六种模式**:
| 模式 | 说明 | 产物 |
|:-----|:-----|:-----|
| PCR | 标准 PCR 引物对 | 1 对引物，250-1000bp |
| qPCR | TaqMan 探针法 | 引物对 + 探针，80-200bp |
| **LAMP** | **六引物组（lamp_core，修正 B3/LF 方向）** | **F3/B3/FIP/BIP + 可选 LF/LB，120-220bp** |
| Degenerate | 简并引物 (varVAMP) | 多序列比对保守区简并 |
| Tiled | 全基因组平铺 (Olivar) | 多对重叠扩增子 |
| **Consensus** | **共识引物 (VHIRPrimerLab)** | **双池平铺扩增子，逐序列校验 3′ 错配，支持 IUPAC 简并** |

> Consensus 模式依赖外部 GPL-3.0 工具 VHIRPrimerLab，独立 venv 子进程调用，
> 不并入本仓库源码。解释器默认 `/opt/plant_virus_db/vhirprimerlab-venv/bin/python`，
> 可用 `PVDB_VHIR_PYTHON` 覆盖；超时 `PVDB_VHIR_TIMEOUT`（默认 900s）。
> 页面上的 `Amplicons` = 扩增子数量，产物长度由基因组长度自动分配，
> `Prod Min/Max` 在该模式下不生效。

### VHIRPrimerLab 完整应用（`/primers/vhir`）

`static/vhir.html` 复刻上游 Web App 的三条工作流，全部调用服务器端 VHIRPrimerLab CLI
（GPL-3.0 外部 venv；未复制其前端/WASM 代码）：

| 工作流 | CLI 模式 | 说明 |
|:-----|:-----|:-----|
| Design primers | `-n` / `--region` | 全基因组双池平铺；Advanced 可切到指定区间（primer3 区间设计） |
| Pick by gene | `--tile-region` | 选已知物种 / NCBI 注释 / GenBank，点击基因后按 `--amplicon-len` 平铺；支持 “Find the best match” |
| Check my primers | `check --primers` | 已有引物对逐序列校验，输出 check.tsv；支持 CSV/TSV/XLSX |

- 完整参数：`reference_id`、Tm/GC/长度、错配与 3′ 窗口、简并、reaction conditions、
  background FASTA、aligner；Basic 只暴露推荐默认值。
- 结果：双池覆盖图、扩增子/校验表，以及 `primers.tsv` / `amplicons.tsv` / `pairs.tsv` /
  `scheme.bed` / `check.tsv` / `report.txt` / `alignment.fasta` 原始文件下载。
- API：`/api/vhir/submit|status/<id>|results/<id>|download/<id>/<file>`、
  `/api/vhir/species`、`/api/vhir/species-fasta/<name>`、
  `/api/vhir/ncbi?q=`、`/api/vhir/ncbi/<acc>`、`/api/vhir/genbank`、
  `/api/vhir/best-match`、`/api/vhir/primers-parse`
  （GenBank 解析 + 磁盘缓存；best-match 用 21-mer 包含度排序）。
- 限额：≤500 条序列、≤35 kb/条、≤200 amplicons、background ≤10 Mb。
- 部署：`deploy_prod.sh` 额外上传 `vhir_routes.py`、`static/vhir.html`、
  `static/vhir_example.fasta`。

#### 官方浏览器内构建镜像（`/tools/vhir-app/`）

- `src/web/site/tools/vhir-app/` 是上游 GitHub Pages `/VHIRPrimerLab/app/` 的**逐字节镜像**
  （41 个文件，23 MB：Pyodide 0.27.7、Biopython/numpy/micropip/packaging、
  MAFFT wasm、primer3 与 vhirprimerlab wheel），未做修改。
- 首次打开约加载 20 MB 工具；序列完全在浏览器内处理，不上传。
- 许可与来源：同目录 `LICENSE`（GPL-3.0-or-later）与 `SOURCE.md`
  （上游 commit `737bd84`，源码/构建说明链接）。
- 与 `/primers/vhir` 的关系：后者是本站自写的服务器端实现，两者互相独立。

---

## LAMP 工具集 (lamp_tools/)

集成了 15 个环介导等温扩增 (LAMP) 相关工具的代码：

| 工具 | 语言 | 说明 |
|:-----|:-----|:-----|
| **LAMP-Forge** | Python (Flask + RQ) | 完整 LAMP 面板设计平台，含 Web UI |
| **LAMPrimers-iQ** | Python (Tkinter) | GUI 桌面 LAMP 引物设计 |
| **LAMP-Primers** | Python | LAMP 引物设计核心算法 |
| **LAMP-Primer-Hairpin** | Python | 发夹结构检测与可视化 |
| **primd** | TypeScript (biome) | 现代 LAMP 引物设计 |
| **SimCycle** | Python | LAMP 扩增动力学蒙特卡洛模拟 |
| **lampshade** | R | 引物可视化 R 包 |
| **lamp-virus** | R | 病毒 LAMP 检测 R 包 |
| **lava-dna** | Conda | LAMP 分析 conda 环境包 |
| **GLAPD** | Python + CUDA | GPU 加速 LAMP 引物设计 |
| **AnalysePrimer** | Python | LAMP/PCR 引物分析 |
| **Multiplexed_Coverage_Analysis_v3** | Python | 多重覆盖度分析 |
| **LAMProject** | JavaScript (Electron) | 跨平台桌面应用 |
| **LAMP_primer_hairpin_detector_and_debugger** | JavaScript | Web 版发夹检测 |
| **R-LampPrimerAnalyzer** | R | R 语言全套 LAMP 分析脚本 |

---

## 工具脚本 (tools/)

| 脚本 | 行数 | 功能 |
|:-----|:----:|:-----|
| `export_primers_static.py` | 8,925 | 导出引物数据为静态 JSON (供 src/web/site/primers/) |
| `patch_olivar_positions.py` | 3,025 | 修复 Olivar 平铺引物位置标注 |
| `test_blast_batch.py` | 12,074 | BLAST 批量验证测试 |
| `varvamp_workflow.py` | 16,109 | varVAMP 简并引物设计工作流 |

---

## 快速开始

```bash
# 一键运行全流程 (需先有 Plant_Virus_Ref.fasta)
bash run_all_steps.sh

# 或分步运行:
python step1_parse_db.py          # 解析参考数据库
python step2_design_primers.py    # 批量引物设计 (需 Primer3 + BLAST)
python step3_validate_primers.py  # 引物验证 (需 NCBI nt ≥200GB)
python step4_build_database.py    # 构建 SQLite 数据库
python step5_web_server.py        # 启动 Web 服务 → :5000
```

## 生产部署

```bash
# Gunicorn 生产模式 (Linux)
gunicorn -w 4 -b 127.0.0.1:5000 step5_web_server:app

# Windows 开发模式
waitress-serve --port=5000 step5_web_server:app

# 在线设计服务 (独立进程)
python primer_design_service.py --port 5001
```

---

## 部署注意

| 项目 | 说明 |
|:-----|:-----|
| **服务器路径** | `/opt/plant_virus_db/primer_design_server/` (非本地 `src/tools/virus_primer/`) |
| **systemd** | `primer-web.service` → :5000 |
| **Nginx** | `/primers/` → proxy_pass :5000 |
| **数据库** | `primer_database.db` (SQLite, 约 80 MB) |
| **BLAST 依赖** | step3 需要本地 NCBI nt ≥ 200 GB |
| **Python** | 3.10–3.12, 优先 `pixi run` |
| **Primer3** | Linux: 系统 `primer3` 二进制; Windows: `primer3-py` |
