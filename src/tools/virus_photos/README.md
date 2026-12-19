# 10. Virus Photos — 植物病毒症状图库与电镜照片

> 多源采集（9 类来源：EPPO / DPV / Bugwood / Plantwise / PVDive / 专著 / 文献 PDF / Open-i / Web）、双分类器过滤、**7,273 条**图库记录（实测自 `data/site/unified_gallery.json`，2026-12-11 更新）。Gallery / Dashboard / Data Table 三视图 Web 界面。

**Live**: http://39.106.101.94/photos/

---

## 架构

```mermaid
flowchart TB
    subgraph Sources["多源采集（条数/占比为 2026-10-03 实测）"]
        EPPO["EPPO Global Database<br/>scrape_eppo.js/ps<br/>925 条 · 31.1%"]
        DPV["DPV 经典图版<br/>extract_dpv.py<br/>1,230 条 · 41.3%"]
        PDF["文献 PDF 提取<br/>extract_all_4086.py<br/>4,086 篇 PDF → PyMuPDF<br/>360 条 · 12.1%"]
        BOOK["专著扫描<br/>extract_book.py<br/>414 条 · 13.1%"]
        OPENI["Open-i PMC 附图<br/>scrape_openi.py<br/>28 条 · 0.9%"]
    end

    subgraph Pipeline["图像处理流水线"]
        EXTRACT["图片提取<br/>PDF → PyMuPDF<br/>EPPO → Puppeteer"]
        COLOR["色彩过滤<br/>classify_color.py<br/>去灰度图"]
        PLANT["植物分类器<br/>classify_plant.py<br/>HSV 绿色像素 + 饱和度<br/>精度 94%"]
        NORM["病毒名归一化<br/>normalize_taxonomy.py<br/>ICTV 匹配"]
    end

    subgraph Output["输出"]
        JSON["unified_gallery.json<br/>7,273 条统一元数据"]
        WEB["photos.html<br/>三视图 Web"]
    end

    Sources --> Pipeline
    Pipeline --> Output

    style Sources fill:#e8eaf6
    style Pipeline fill:#fff3e0
    style Output fill:#e8f5e9
```

---

## 图像处理流水线

### 1. 采集阶段

| 来源 | 工具 | 方法 | 产出 |
|:-----|:-----|:-----|:-----|
| **EPPO** | `scrape_eppo.js` (Puppeteer) + `scrape_eppo_photos.py` | Web 爬虫 + 图片 URL 提取 | `eppo_virus_photos.tsv` + 图片 |
| **DPV** | `extract_dpv.py` + `extract_dpv_tags.py` | 经典图版文字提取 + 标注 | DPV 图版 + 关键词 |
| **PDF 文献** | `extract_all_4086.py` (PyMuPDF) | 4,086 篇论文 PDF ≥ 100×80px 图片提取 | `all_pdf_images/` + JSON 元数据 |
| **专著** | `extract_book.py` + `parse_book.py` | PDF 章节+图版提取 | 专著图片 + 文字关联 |
| **Open-i** | `scrape_openi.py` | NIH Open-i API 检索 PMC 论文附图 | `data/site/openi_gallery.json` |

### 2. 过滤阶段

```
原始图片 (4,086 篇 PDF)
    │
    ├── classify_color.py ──→ 过滤灰度图
    │   · 饱和度通道分析
    │   · 保留彩色图片 → color/
    │
    ├── classify_plant.py ──→ 植物/非植物分类
    │   · HSV 色彩空间转换
    │   · 绿色像素占比 ≥ 8% (H: 50°–170°)
    │   · 饱和度 ≥ 20, 明度 ≥ 20
    │   · 排除白色/灰色背景 (>85% 亮度)
    │   · 精度: 94% (精确率)
    │   · 输出: plant/ vs non_plant/
    │
    └── 去除非植物图片
        · 显微镜图 (细胞/组织切片)
        · 凝胶电泳图
        · 统计图表
        · 分子结构图
```

### 3. 归一化阶段

```
normalize_taxonomy.py
    │
    ├── 病毒名 → ICTV 规范名 (name_mapping.tsv)
    ├── 宿主名 → 拉丁学名
    └── 统一元数据格式 → unified_gallery.json
```

---

## 元数据结构

```json
{
  "virus": "Tobacco mosaic virus",
  "virus_latin": "Tobamovirus tabaci",
  "hosts": ["tobacco", "tomato"],
  "hosts_latin": ["Nicotiana tabacum", "Solanum lycopersicum"],
  "symptoms": ["mosaic", "chlorosis"],
  "parts": ["leaf"],
  "source": "EPPO",
  "caption": "TMV systemic mosaic symptoms on tobacco leaf",
  "thumb": "data/eppo_images/thumb_001.jpg",
  "full": "data/eppo_images/full_001.jpg"
}
```

---

## Web 界面 (三视图)

### Dashboard 视图

```
┌──────────────────────────────────────────────────────────┐
│  KPI 统计卡片（数值为 2026-10-03 实测）                    │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐       │
│  │ 7,273   │ │ 9 类    │       │
│  │ 图库条目 │ │ 来源    │ │ 花叶型  │ │ 叶部    │       │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘       │
│  ┌──────────────────────┐ ┌──────────────────────────┐  │
│  │ Top Host 柱状图      │ │ Top Symptom 饼图         │  │
│  │ (Chart.js)           │ │ (Chart.js)               │  │
│  └──────────────────────┘ └──────────────────────────┘  │
│  ┌──────────────────────┐ ┌──────────────────────────┐  │
│  │ Tissue 分布           │ │ Virus Family 分布        │  │
│  └──────────────────────┘ └──────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
```

> KPI 口径：花叶型 = 症状含 mosaic 的条目占比（多标签）；叶部 = 部位含"叶/leaf"的条目占比（多标签，故各类型合计 >100%）。

### Gallery 视图

- **卡片式**浏览，每张卡片包含: 缩略图 + 病毒名 + 宿主 + 症状 + 部位
- **多维筛选**: 按来源 (EPPO/DPV/Book/PDF/Open-i) / 宿主 / 症状 / 部位 / 病毒
- 单击放大: 全尺寸图片 + 完整元数据

### Data Table 视图

- 可搜索、排序、分页的完整数据表
- 列: Virus | Host | Symptom | Part | Source | Caption
- **Submit Correction**: GitHub Issue 模板提交元数据修正

---

## 数据量统计

> **实测日期 2026-11-26**，直接统计 `data/site/unified_gallery.json`（每行一条图库记录）。
> 六个来源标签归一后合计与总数一致；前端 SOURCE 徽标按分组计数（`PDF` 组 = PDF+Web+Open-i），
> 徽标数字与点击后实际显示的卡片数相同。

| 来源（source 标签） | 条数 | 占比 | 特点 |
|:-----|:----:|:----:|:-----|
| Bugwood Image Database | 3,482 | 47.9% | 2026-12-01 接入；API + CDN 采集 3,511 张病毒主题照片，剔除昆虫病毒 29 张；每张保留 photographer + citation（非商业引用许可） |
| DPV 经典图版 | 1,230 | 16.9% | 含电镜照片，历史图版 |
| EPPO Global Database | 925 | 12.7% | 标准病害照片，经济重要病害；热链到 gd.eppo.int |
| 专著扫描 (`Book`) | 325 | 4.5% | 系统教材图片；2026-11-26 感知哈希重配后仅保留 325 张症状图版（封面/页码装饰卡片已从图库移除） |
| 文献 PDF 提取 (`PDF`) | 512 | 7.0% | 论文附图；归并 `pdf` 347 + `PDF` 13 + `pdf_sym` 124 + `oa_pdf` 28 |
| 开放获取网页照片 (`Web`) | 96 | 1.3% | `oa_photo` 45 + `web_photo` 11 + GCVA 2 + 文献/APS 挖图 37 + 1 未归类 |
| Open-i (PMC 附图) | 28 | 0.4% | NIH Open-i 检索的论文附图；热链 |
| PlantwisePlus 知识库 | 524 | 7.2% | 2026-12-02 接入；402 张可归到 ICTV 种 + 122 张病害级（宿主明确、未定种）；多病害图鉴/非病毒手册已剔除；384 条 CC BY-NC-SA，其余为 CABI/机构版权 |
| PVDive (DSMZ) 宿主图库 | 151 | 2.1% | 2026-12-11 接入；gallery-explorer API 全量 151 张，含自然宿主 49 / 实验宿主 102；CC BY 4.0；本地镜像 + 640px 缩略图 |
| **合计** | **7,273** | **100%** | 多源图库（含 21 模块症状回填标签） |

> 📦 **Plantwise 非植物病毒图片归档（2026-12-07）**：`plantwise_harvest/images/` 原始
> 5,452 张中，线上只保留可归属到植物病毒的 **524 张**；其余 **4,928 张**（害虫/真菌/细菌、
> 低清小图、整页扫描、动物宿主、待人工确认、孤立文件）已移至
> `E:\网站备份\20261207_plantwise_nonvirus\`，逐文件 MD5 校验，0 错误。
> 明细见该目录 `manifest.jsonl`，说明见 `README.md`。

> ⚠️ **版权/许可提示（2026-12-11 复核）**：7,273 条中 871 条有 DOI、4,242 条有非空 `license`
> （Bugwood 3,482 非商业；Plantwise 524，其中 384 条 CC BY-NC-SA；PVDive 151 条 CC BY 4.0；Web 85）；3,031 条无 `license`
> 字段（DPV、EPPO、PDF、Book、Open-i）。EPPO 925 + Open-i 28 为热链；其余 6,320 条为本地镜像，
> 仍受上游条款约束，**不属于**平台 CC BY 4.0 授权范围。对外再分发前必须逐源确认许可。

## 病毒名口径（ICTV + NCBI，2026-11-26）

`build_virus_canon.py`（在 `build_unified_gallery.py` 之后、部署之前运行）把每条记录的
病毒名归一到种级，产出以下字段：

| 字段 | 含义 |
|:-----|:-----|
| `virus_canon` | 规范种键：ICTV 种名（crosswalk/别名索引未收录时退回 NCBI species 名，`""` = 未解析） |
| `virus_latin` | ICTV 种名（卡片主行，斜体显示） |
| `virus_ictv` | ICTV 种名（与 `virus_latin` 一致，供 API/表格消费） |
| `virus` | NCBI/通用显示名（卡片副行；同种优先选用图库内出现频次最高的通用名） |
| `strain` | 株系/分离物限定词，如 `Mild`、`Severe`、`A`（已从种名剥离，卡片以 strain 标签展示） |
| `virus_raw` | 原始标签（首轮写入，保证脚本可重复运行/可回溯） |

解析顺序：`species_crosswalk.tsv`（ICTV↔NCBI 同义词 + taxid）→ `virus_aliases.json`
（缩写/同义名；只有全部目标指向同一种才采纳，`AMV` 这类歧义缩写弃权不猜）→
`photos_virus_ncbi.tsv`（NCBI Taxonomy 兜底缓存，由 `fetch_ncbi_virus_names.py` 生成，rank=species 才收录）。
株系拆分仅在“拆出的基名仍能解析”时生效，因此 `Potato virus A` 这类真名不会被误拆。
`data/site/photos_virus_meta.json` 按种记录 ICTV 名、通用名、taxid、照片数、株系与来源分布，
前端侧栏 chip、卡片 strain 标签与弹窗（含 NCBI Taxonomy 链接）均读取该文件。

**缩写政策（2026-11-26）**：缩写只用于检索输入与溯源（`virus_raw`），不作为显示名或种键。

- chip 标签与卡片主行优先展开名；ICTV 名是 `属名+缩写` 时（如 *Cucumovirus CMV*），
  卡片主行改用通用名，ICTV 缩写留在副行/悬浮提示/弹窗；
- 纯缩写标签的展开途径（按优先级）：① 别名索引唯一目标；② `photos_virus_abbrev.tsv`
  人工审核表（仅收文献中无歧义的缩写，如 BCTV→Beet curly top virus）；③ NCBI All Names
  唯一命中；④ `photos_virus_doc_hints.tsv` 逐条记录的论文元数据线索（photo_id 键控，
  由 `fetch_title_hints.py` 生成：Crossref 标题 + PubMed 摘要；仅当论文明确写出
  `"全名" (缩写)` 且缩写与标签一致，或论文提出的唯一研究对象病毒可解析时采纳）；
  ⑤ **标签/图注内嵌名**：按 ICTV MSL41 范例名 + 跨库名索引做最长词边界匹配
  （`tobacco mosaic virus symptoms` → TMV；PDF/Open-i 直接用 caption；Book 仅当图注只提到
  一个病毒名时采用）；⑥ `photos_virus_legacy.tsv` 人工审核的 DPV/EPPO 历史名
  （无基因组序列、不在 MSL41/NCBI 的早期描述病毒，如 Beet leaf curl virus；经典
  TNV→Alphanecrovirus nicotianae、PEMV→Enamovirus PEMV 两个明确归属也在此表）；
- 多义缩写（AMV、CYMV、BPMV 类冲突）未获上游证据时一律不猜；
- 纯抓取噪声（`ICTV`、`UNIV`、`| Acronym:` 等）不再显示为病毒名，只保留在 `virus_raw`；
- 2026-11-26 复核结果：24 条 PDF 缩写记录中 **12 条定案**（1 条摘要明确写出
  `"Catharanthus yellow mosaic virus" (CYMV)`；6 条按论文提出的研究对象病毒归因：
  AYMV→Croton yellow vein mosaic virus、AYVCNV→Pouzolzia golden mosaic virus、
  BCTIV→mulberry crinkle leaf virus / sesame curly top virus、ACSV→maize streak dwarfing virus、
  BGGYV→Tomato leaf curl New Delhi virus；其余 5 条为 title 唯一命中/缩写首字母校验）；
  **7 条仍无法定案**，弹窗标注「未展开缩写」、不参与 chip 聚合：
  AVYCNV（论文暂定名 HUYMV 未入任何权威表）、AYVCV（论文未命名）、CVMV（水稻东格鲁为
  RTBV+RTSV 复合体，标签不匹配）、COMAV（Capsicum 多病毒抗性研究）、CYVMV（秋葵多病毒
  betasatellite 研究）、BBWV×2（Broad bean wilt virus 1/2 二义，逐条无证据）。
- 全库解析率（2026-12-02 接入 Plantwise 后）：**6019/7121 = 84.5%**（669 个种/病毒 chip）。
  剩余 210 条带标签无法解析：EPPO 非病毒因子（Citrus blight agent 等 32 条）、
  PDF 句子碎片（154 条，无完整病毒名）、DPV `| Acronym:` 垃圾（9 条）、Open-i 泛化描述
  （10 条）；另有 Book 图注未点名病毒的多病毒页（见下条）。
- **Book 图文配对修复（2026-11-26）**：旧 `rebuild_book.py` 用"最近图注"在混用的段落索引
  空间里配图，导致封面/页码图进入 BOOK001、后续条目整体错位。`fix_book_mapping.py` 按
  DOCX 文档顺序重配：100 个条目、436 个图片关系 → 27 张封面 + 80 张页码装饰（标
  `BOOK000`/`book_frontmatter`）+ 328 张症状图版；宿主/图注/编号全部重写，症状由正确
  图注重新抽取。多病毒页不猜单一病毒，把条目内病毒列表写入 `suspect_viruses`（前端弹窗
  显示「疑似病毒」，搜索可命中）；仅当条目只提一种病毒或图注病害名唯一对应病毒时才定种
  （如 鳢肠黄脉病 → Eclipta yellow vein virus）。Book 内容口径（2026-11-26 核对）：100 个宿主条目（与书名"100 种"一致，全部有图版）；
  条目正文点名 198 个不同病毒名（168 个可映射权威物种）；325 张图版中 50 张定到具体
  病毒、206 张带疑似列表。

症状分布（多标签占比，同一张图可有多个症状；另有 832 条（28.0%）无症状标注）:
| 类型 | 占比 |
|:-----|:----:|
| Mosaic (花叶) | 29.2% |
| Necrosis (坏死) | 17.3% |
| Yellowing (黄化) | 16.9% |
| Chlorosis (褪绿) | 15.7% |
| Lesion (病斑) | 13.0% |
| Mottle (斑驳) | 11.5% |
| Ringspot (环斑) | 6.3% |

---

## 文件结构

```
src/tools/virus_photos/
├── scrape_eppo.js              # EPPO Puppeteer 爬虫
├── scrape_eppo_photos.py       # EPPO 图片 URL 提取
├── scrape_openi.py             # Open-i (PMC 附图) 搜索+下载
├── extract_dpv.py              # DPV 图版文字提取
├── extract_dpv_tags.py         # DPV 标注/关键词提取
├── extract_book.py             # 专著章节+图版提取 (PyMuPDF)
├── parse_book.py               # 专著文本解析
├── rebuild_book.py             # 专著内容重建 (标签+图片关联)
├── extract_all_4086.py         # 全量 PDF → 图片提取 (4,086 篇)
├── extract_all_flat.py         # PDF 扁平提取变体
├── extract_all_new_virus.py    # 新病毒图片提取
├── find_new_virus.py           # 新病毒检测
├── classify_color.py           # 色彩过滤器 (去灰度)
├── classify_plant.py           # 植物/非植物分类器 (HSV, 94% 精度)
├── delete_grayscale.py         # 灰度图删除
├── filter_structured.py        # 结构化图片过滤
├── scan_all_pdfs.py            # PDF 批量扫描
├── download_ncbi_eve.py        # NCBI EVE 下载
├── build_gallery_json.py       # 生成统一图鉴 JSON
├── normalize_taxonomy.py       # 病毒名归一化 (ICTV 匹配)
├── aps_extract.js              # APS 提取
├── 15587070.pdf                # 参考专著 PDF
├── 15587070.docx               # 专著提取文本
├── eppo_virus_photos.tsv       # EPPO 图片元数据
├── extracted/                  # 提取产物
│   ├── images/                 # Web 用处理后的图片
│   ├── all_pdf_images/         # PDF 提取的全部图片
│   │   └── color/              # 彩色子集
│   │       ├── plant/          # 植物分类 (最终使用)
│   │       └── non_plant/      # 非植物 (显微镜/凝胶/图表)
│   └── new_virus_all/          # 新病毒图片
└── archive/                    # 归档原始脚本
    └── debug/                  # 调试记录
```

---

## 快速开始

```bash
# EPPO 爬取 (需要 Node.js + Puppeteer)
node scrape_eppo.js
python scrape_eppo_photos.py

# DPV 提取
python extract_dpv.py
python extract_dpv_tags.py

# PDF 全量提取 (需要 PyMuPDF)
python extract_all_4086.py

# 专著提取
python extract_book.py
python parse_book.py

# 图像分类过滤
python classify_color.py       # 去灰度
python classify_plant.py       # 植物/非植物 (94% 精度)

# 归一化 + 生成 Web 数据
python normalize_taxonomy.py
python build_gallery_json.py   # → unified_gallery.json

# 部署到 src/web/site/photos.html
```

---

## 部署

| 项目 | 配置 |
|:-----|:-----|
| **类型** | 纯静态 (Nginx 直接服务) |
| **路径** | `/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/photos.html` |
| **Nginx** | `/photos/` → alias `src/web/site/photos.html` |
| **图片** | `data/site/{source}_images/` (book/dpv/eppo/pdf) |
| **元数据** | `data/site/unified_gallery.json` |
