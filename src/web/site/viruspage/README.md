# `/viruspage/` — 病毒全档（五模块）

以病毒实体为核心，拆成 **5 个独立页面**，每个页面只渲染本模块的内容；切换模块时保留当前病毒。

| 入口 | 模块 | 内容 |
|---|---|---|
| `/viruspage/` | Overview · 总览 | 基本信息、AI 综述、DPV、EPPO、文献 |
| `/viruspage/sequence.html` | Sequence · 序列 | 参考序列 → GenBank CDS/PEP → RNA 二级结构 → 蛋白结构 → GenBank 记录 → 趋势 → 变异 |
| `/viruspage/dossier.html` | Dossier · 档案 | 病害 → 传播 → 媒介 → 宿主 → 症状 → 照片 |
| `/viruspage/regulation.html` | Regulation · 监管 | 各国规定 → 检疫/疫情事件 |
| `/viruspage/control.html` | Control · 防治 | 防治措施 → 抗性基因/化合物/诱导剂 → 引物与 LAMP |

URL 约定：

```
/viruspage/?v=<slug>                    # Overview
/viruspage/sequence.html?v=<slug>       # 序列模块
/viruspage/dossier.html?v=<slug>        # 档案模块
/viruspage/regulation.html?v=<slug>     # 监管模块
/viruspage/control.html?v=<slug>        # 防治模块
/viruspage/?q=CTV                       # 任意入口都支持 q= 检索
/virus/<name>                           # 兼容旧链接 → /viruspage/?q=<name>
```

页面文件：

```
docs/viruspage/
  index.html          # Overview
  sequence.html
  dossier.html
  regulation.html
  control.html
  app.css             # 五页共用样式
  app.js              # 五页共用逻辑；页面通过 window.VIRUSPAGE_MODULE 指定模块
```

## 数据层

主 bundle 仍由 `40.virus_profiles/build_profiles.py` 生成：

```
/data/virus_pages/index.json
/data/virus_pages/aliases.json
/data/virus_pages/meta.json
/data/virus_pages/<slug>.json
```

按 slug 额外加载：

```
/data/virus_omics/<slug>.genome.json      # GFF3/GB 注释 + CDS/PEP 序列 + 蛋白 3D 模型
/data/virus_omics/<slug>.sequences.json   # 全部 GenBank 记录 + reference FASTA + trends
/data/virus_variation/<slug>.json         # 预计算变异位点（可缺失）
/data/virus_rna/<slug>.json               # RNAfold dot-bracket + BPfold 末端窗口 + SVG
/data/virus_control/<slug>.json           # 化合物/诱导剂/抗性证据/RNAi 基因/全部引物/LAMP
/data/virus_ai_summaries/<slug>.<lang>.json
```

各模块只请求自己需要的文件：

- Sequence：`genome` + `sequences` + `variation` + `rna`
- Control：`virus_control`
- Overview：`virus_ai_summaries`（有缓存时）
- Dossier / Regulation：只用主 bundle

## Sequence 模块的结构层

1. **参考序列**：`sequences.json` 的 `references[]`，来自 `Plant_Virus_Ref.fasta`，可展开、复制、下载 FASTA。
2. **GenBank 结构 · CDS/PEP**：`genome.json` 的 `accessions[].cds[]`。
   - 坐标/产物/Protein ID 来自 GFF3（缺失时从 GB/FASTA 头解析）。
   - `nt` 来自 `*_cds.fasta`，`aa` 来自 `*_protein.fasta`。
   - 页面表格只显示长度；点 `View NT/PEP` 在表格下方打开序列，可复制/下载。
3. **RNA 二级结构**：`virus_rna/<slug>.json`。
   - 全长 RNAfold dot-bracket（≤1,500 nt）来自 `rna_2d_structures.json`。
   - 所有节段的 5′/3′ 末端窗口 MFE、BPfold 配对数来自 `rna_structure_full.json`。
   - 预渲染 VARNA / RNAplot SVG 来自 `rna_2d_svg_index.json` / `rna_2d_rnaplot_index.json`。
   - 前端用 dot-bracket 画弧形图、山图；>1,500 nt 的节段没有全长 2D，只展示末端窗口统计。
   - 计算预测，不是实验验证；跨病毒 RNA 结构浏览器仍在 `/features/`。
4. **蛋白结构**：`genome.json` 的 `structures[]`，来自 `14.rvpsd_structures`，链接到 `/structures3d/rvpsd.html`。

## Control 模块

`build_modules.py` 生成 `virus_control/<slug>.json`：

- `compounds`：`compound_index.json` + `antivirals.json` + `pvdcdb_compounds.json`，按病毒实体归并
- `inducers`：`inducer_index.json`
- `resistance`：`resistance_literature.json`（宿主抗性文献断言）
- `rnai`：`sirna_virus_index.json` 的 RNAi 通路基因/文献边
- `primers`：`docs/data/primers/primer_reference.tsv` 全量（不截断）
- `lamp`：`4.virus_primer/designed_lamp/lamp_sets_display.tsv` 全量（不截断）

页面把“抗性基因”拆成 RNAi 通路基因 + 宿主抗性证据；“化合物”含分子式/分子量/SMILES/PubChem/ChEMBL；“引物”含 PCR/qPCR/TILED 与 LAMP 六引物。

## 构建

```bash
# 主 bundle（4,966 个实体）
python 40.virus_profiles/build_profiles.py

# 基因组注释 + CDS/PEP + 参考序列 + 全部 GenBank 记录 + 趋势
python 40.virus_profiles/build_omics.py

# 变异预计算（Top N 或全量，耗时较长）
python 40.virus_profiles/build_variation.py --limit 500 --max-seqs 30

# RNA 二级结构 + 防治/化合物/抗性/引物
python 40.virus_profiles/build_modules.py

# 只构建几个病毒，输出到临时目录
python 40.virus_profiles/build_modules.py \
  --only "Cucumovirus CMV,Closterovirus tristezae" --out .tmp_modules
```

生成目录已在 `.gitignore` 中：

```
docs/data/virus_pages/
docs/data/virus_ai_summaries/
docs/data/virus_omics/
docs/data/virus_variation/
docs/data/virus_rna/
docs/data/virus_control/
docs/data/virus_modules_meta.json
```

## 页面约定

- 顶部 5 个彩色模块 tab；切模块保留 `?v=<slug>`。
- 左侧只显示**当前模块**的子分区；滚动时高亮当前分区。
- 只渲染有数据的 section；无数据的分区不生成空表，底部给出站内对应模块入口。
- 长表统一分页 + 过滤；序列/结构用 `<details>` 折叠，避免一次渲染过大 DOM。
- RNA 二级结构、蛋白结构、变异位点都标注“预测/未验证”口径。
- 所有外部 URL 走 `safeUrl()`；数据文本走 `esc()`。

## 验证

```bash
cd docs && python -m http.server 8080

# 五个模块
# /viruspage/?v=cucumovirus-cmv
# /viruspage/sequence.html?v=cucumovirus-cmv
# /viruspage/dossier.html?v=cucumovirus-cmv
# /viruspage/regulation.html?v=cucumovirus-cmv
# /viruspage/control.html?v=cucumovirus-cmv

# 小基因组 RNA 2D（类病毒应出现 dot-bracket/弧形图）
# /viruspage/sequence.html?v=pospiviroid-fusituberis#rna
```

## 已知口径

- RNA 二级结构是 RNAfold/BPfold 计算预测，不是实验解析结构。
- 全长 2D 只覆盖 ≤1,500 nt 的参考记录；大基因组只有末端窗口统计。
- CDS/PEP 序列来自本地 GenBank 注释文件；没有 `*_cds.fasta` / `*_protein.fasta` 的 accessions 只显示坐标表。
- 参考序列只列出 `Plant_Virus_Ref.fasta` 中能按 accession 匹配的记录，不是全部 GenBank 记录。
- 化合物/抗性证据是文献抽取层，未做湿实验复验；引用前打开 DOI/来源。
## 加载策略（2026-11-28 改版）

- 五页共享 `app.js`/`app.css`；页面只带 `window.VIRUSPAGE_MODULE`，无内联大脚本。
- 顶部使用全站 `/lib/site-nav.js`；hero 为全站同款深蓝-绿渐变。
- 重数据按 IntersectionObserver 懒加载（`rootMargin:200px`）：
  - Sequence：`references/sequences/trends` 共用 `sequences.json`，`genome/cds/structures` 共用 `genome.json`，`rna`、`variation` 各自独立；点击左侧导航会先触发对应懒加载、等内容撑开后再定位（`ensureSection → scrollToSection`）。
  - Control：`resistance/primers` 共用 `virus_control`；无 control JSON 时回退主 bundle 的 `detection.primers/lamp`。
- Plotly（3.6MB，本地 `/lib/plotly.min.js`）不在 HTML 里同步引入；图表进入可视区时 `ensurePlotly()` 注入。
- 图表（Explorer 同款）：时间分布折线、国家×时期堆叠条、世界地图（Geo_Location 名称映射，`/lib/world_110m.json`）、Top-N 国家条形、变异位点 A/T/G/C 热图 + 突变率曲线、宿主属分布柱状图 + 属/种明细表。
- 所有 ≥300 行的表都用 `pagedTable` 分页；`pagedRender` 传回原始行号，过滤后 CDS `View NT/PEP` 不会错位。
- `virus_variation` 由 `backfill_variation_reference.py` 补 `reference_sequence`，热图才能画出全长基频矩阵。

## 左侧导航

`NAV_GROUPS` 定义每个模块的多级分组（如 Sequence = 序列与结构 / 分布与变异），
渲染为可折叠 `<details class="nav-group">`；滚动高亮当前节，页面到底时高亮最后一节，
当前项会自动展开所在分组。
## 跨模块回链（2026-11-29）

- `build_profiles.py` 的 `links` 新增 `features / litmin / docking / genes` 四个深链（`/features/?q=`、`/litmin/?virus=`、`/docking/`、`/genes/`）。
- 每个分区头部自动注入 "Open in <源模块> ↗" chip（`SEC_LINKS`，多 chip 支持：抗性区 = Litmin(tab=resistance) + Genes & chemistry + Docking；CDS 区 = Explorer + ORF annotator）。
- 行级深链：CDS 行 accession→NCBI nuccore、protein_id→NCBI protein；RNA 卡片→`/features/?acc=<accession>`；宿主抗性 claim 行→`/litmin/?virus=…&tab=resistance`。
- 模块 URL 在前端有 fallback（旧 bundle 无新 links 字段时按 virus name 现场构造），服务器 17 个目标模块均已 200。

## 口径补充（2026-11-29）

### 图表分母

- 世界地图与 Top-N 国家条形图只统计**能映射到 Plotly 国家名**的 `Geo_Location`：`countryPlotName()` 先做 Explorer 同款名称映射，`Unlabeled` 与无法映射的名称跳过；副标题由 `setChartSub()` 动态写成 `n = <mapped> mapped / <total> total records`。
- 国家×时期堆叠条保留全部记录，空国家归入 `Unlabeled`，副标题写 `n = <total> records (Unlabeled kept)`。
- 所以同一病毒的地图/Top-N 分母 ≤ 堆叠条分母；三个数都是本地 GenBank 记录计数，不是官方流行率或田间发病率。

### 宿主属分布

- 宿主属分布柱状图（`hostGenusRows()`）把宿主名首词以 `-aceae` 结尾的行视为**科级**记录，单独归入 `families`，不进入属级柱状图；属图只画真正的属级行（按记录数取前 30）。
- 属/种明细表仍显示全部宿主行；需要科级汇总时看 `families`，不要把属图总和当作全部宿主记录。

### CDS `frame≠3`

- CDS 表在 `nt` 长度不能被 3 整除时，在 Product 后加 `frame≠3` chip。
- 含义：该 CDS 的核苷酸长度不是 3 的倍数，可能来自核糖体移码（如双生病毒/联体病毒的 frameshift）、GenBank `join()` 解析或注释边界；页面按注释原样展示坐标与翻译，不重新预测 ORF。

### 化合物分型

- 抗性/化合物区把 `compounds` 分成两类：带 `formula`/`smiles`/`pubchem_cid`/`chembl_id` 任一字段的记为 `chemical`（绿色 chip），其余记为 `biomolecule`（琥珀色 chip）。
- KPI 的 `chemical entries` / `biomolecule entries` 按此规则计数；分型只反映元数据完整度，不代表活性强弱或实验验证等级。

### 构建戳与 AI Summary 溯源字段

- 构建戳位置：左侧栏 `.sn-head` 的 `<small>`（`renderSubnav()` 生成，模块名下的一行），格式为 `<模块中文名> module · build YYYY-MM-DD`；日期取 `/data/virus_pages/meta.json` 的 `generated` 前 10 位。Basic Information 区另有 "Data build & match rates / 构建与匹配率" 折叠块，展示 `generated`、`entities` 与 `unmatched` 各来源计数。
- 站点级数据版本在页脚由 `/lib/site-nav.js` 读取 `/lib/site-version.js` 的 `PVDB_SITE.version`（来源 `docs/data/DATA_VERSION` 的 `VERSION`）。
- AI Summary 缓存 `/data/virus_ai_summaries/<slug>.<lang>.json` 带 `schema` / `prompt_ver` / `data_version` / `model` / `generated`：
  - `prompt_ver`：摘要 prompt/缓存结构版本，与当前版本不符时缓存失效并重新生成；
  - `data_version`：生成时读取的 `docs/data/DATA_VERSION` 版本；
  - `model`：实际使用的 LLM 标识（`PVDB_AI_SUMMARY_MODEL`/`AI_MODEL`，取不到写 `unknown`）。
  页面 AI 区块脚注会显示 `model / prompt vN / data v…`（字段存在时）。引用摘要时应同时记录这三个字段，便于回溯生成条件。

### 冒烟测试

`tests/viruspage_smoke.py` 用 Playwright（headless，1600×1000）覆盖：五页加载零 pageerror、Plotly/变异 JSON 懒加载、趋势图与变异图渲染、左侧栏定位精度、跨模块 chip、CDS 外链、390px 横向溢出：

```bash
cd docs && python -m http.server 8086          # 另开终端
python tests/viruspage_smoke.py --base http://127.0.0.1:8086
python tests/viruspage_smoke.py --base http://39.106.101.94   # 线上
python tests/viruspage_smoke.py --slow                        # 慢机器/弱网
```

全部检查通过才返回 0，每项打印 PASS/FAIL；可选 per-virus 数据 404 不算失败（除非对应检查本身依赖该数据）。- 变异区 `n_sequences < 3` 时不绘制比对矩阵/突变率曲线（只有 2 条序列时多态率只能是 0 或 0.5，无统计意义），改为琥珀色提示块 + 两条序列的差异摘要与 NCBI 链接；`≥3` 后自动恢复绘图。
## 发表级功能（2026-11-29）

- **Cite / 引用**：hero 按钮，APA 7 / GB/T 7714 / BibTeX / RIS 四种格式，含实体名、ICTV、模块 URL、数据版本、访问日期；DOI 待 Zenodo 快照。
- **Glossary / 术语**：18 个术语（ICTV、accession、isolate、segment、satellite、viroid、RNAfold/MFE、BPfold、pLDDT、pairwise、polymorphism rate、in-silico design、LAMP 六引物、TILED、degeneracy 等）。
- **导出**：引物/LAMP TSV、化合物/抗性/变异/CDS/GenBank/宿主 CSV（UTF-8 BOM）、逐条引物复制、图表 PNG/SVG。
- **Related viruses**：Overview 同属/同科实体卡（按记录丰富度排序）。
- **Methods**：`/viruspage/methods.html` 公开方法学（实体模型、序列校验、RNA、变异、证据分级、版权、覆盖率、截断、复现）。
- **Sitemap**：`/viruspage/sitemap.xml` 仅列出 6 个模板页 URL；实体页规范 URL `/virus/<slug>/` 由主 `/sitemap.xml` 枚举，robots 已登记。
- **照片缩略图**：`/data/thumbs/<stem>_320.webp|_640.webp`（9.7× 体积下降），`<picture>` + 回退原图；`build_photo_thumbs.py`。
- **AI 质量门**：缓存含 `quality`（dangling/mismatch_ratio/source_relevance）；poor/悬空时答案默认折叠、悬空引用不链接、来源按 `s.ref` 编号；en→zh 缓存回退。
- **搜索消歧**：多义词（CMV/BYDV 等）不再静默选第一个，显示全部候选；卷叶/曲叶归一；Levenshtein≤2 的 did-you-mean。
- **科学闸门**：CDS/PEP 字母表+翻译校验（坏行回退 GenBank 或隐藏）；DNA 病毒 RNA 层 not_applicable；viroid 拓扑 circular、长度指向 canonical record；媒介过滤宿主植物、viroid 无媒介；参考序列 species_mismatch 默认排除；n<3 变异不画图并显示 p-distance。
- **确定性 slug**：冲突后缀改 sha1(ictv)[:6]，跨构建稳定。
- **DPV/EPPO**：正文不再重发布，仅节标题 + 外链（版权）。
- **a11y/移动/打印**：skip link、表格 caption/scope、图表 role=img、combobox 语义、对比度修复；≤640px 顶栏不吸顶、模块 tab 单行吸顶、section strip；打印隐藏导航/KPI、展开 details。

