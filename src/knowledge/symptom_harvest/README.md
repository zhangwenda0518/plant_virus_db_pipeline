# src/knowledge/symptom_harvest — 症状照片 / 症状描述 扩增

目标是补上库里最缺的两样东西：**病毒引起的症状照片** 和 **症状的文字描述**。
现状（`data/site/species_crosswalk.tsv` 的 in_photo_db / in_symptom_db）：5,177 个病毒里
只有 371 个有照片、350 个有症状描述，**4,732 个两者都没有**。

本目录把四条能真正跑出数据的通道做成脚本，并且已经用 20 个病毒跑完小样验收。

## 四条通道与实测产出

| 通道 | 脚本 | 输入 | 实测产出 | 状态 |
|---|---|---|---|---|
| 本地论文库抽图 | `extract_pdf.py` | `src/knowledge/literature_tracker/pubmed_records/scihub_pdfs` 3,799 篇 | 3,250 篇出图、**15,314 张图**、过闸 3,216 张、**症状图注 405 张 / 155 个病毒** | 全量跑完 |
| DPV datasheet 正文 | `extract_dpv_text.py` | `src/knowledge/rag/pv_rag/rag-db/dpv_database/pdf` 358 份 | **358/358 解析成功，342 份有症状正文**，平均 1,756 字符 | 全量跑完 |
| DeepSeek 检索 | `harvest_symptoms.py` | 病毒名 | 32 个病毒**全部拿到 10–15 条症状句**，单病毒 2–40s | 小样跑完 |
| 开放获取期刊图 | `harvest_oa.py`（PLOS + Frontiers） | 病毒名 | 对热门病毒每篇 1–6 图；冷门病毒常为 0 | 已验证，未放量 |

EPPO 通道已排除：`https://gd.eppo.int/photos/virus` 全站只有 125 个病毒 taxon，
与库内已有的 123 个基本重合，**无法带来新病毒**，只能把现有 925 条外链热链落地。

## 小样验收（20 病毒，`out/pilot/`）

- 12 个"有图的"热门病毒 + 8 个长尾病毒
- **54 张照片，14/20 有照片，20/20 有症状描述**
- 验收材料：`out/pilot/report.md`、`out/pilot/contact_1.png`（1–24）、`out/pilot/contact_2.png`（25–48）
- 可直接并库：`out/pilot/patch/unified_gallery_patch.json` + `symptom_table_patch.json`，
  图片已拷到 `data/site/pdf_symptom/`

**抽检结论**：图级闸门 `caption and (photo_like or plant_ratio>=0.12)` 下，24 张抽样里
约 21 张是真症状照片（混入的 3 张是柱状图/电泳图），症状句抽样 7/7 全是真描述。

## 无法解决的缺口（要提前说清）

8 个长尾病毒里有 6 个照片为 0。这不是脚本问题：
冷门病毒（如 tomato leaf curl Joydebpur virus）在公开网络和本地论文库里就是没有症状照片。
已排除的做法：EPPO（只有 125 个 taxon）、Bugwood/CABI/Plantwise（403）、PMC 图片直链（403/404）、
Wikimedia 图片字节（连接重置）、中文农业站点（图片多为已失效的老文件）。
**照片覆盖率的天花板大约是"再补 300–600 个病毒"，做不到 4,732 个全覆盖；症状描述可以做到接近全覆盖。**

## 放量方法

```bash
cd src/knowledge/symptom_harvest
# 1) 补症状描述：按 crosswalk 的 ref_records 从高到低批量跑（可多进程分发）
python harvest_symptoms.py --auto 200 --tag b1 --fetches 2
# 2) 抽图（已完成全量，语料更新后可 resume）
python extract_pdf.py --limit 0 --tag pdf_all --workers 8 --resume
# 3) 组装 + 验收材料 + 补丁表
python assemble_pilot.py --tag pilot --per-virus 4 --viruses "A|B|C"
python render_pilot.py pilot
python make_db_patch.py pilot
```

## 文件说明

- `common.py`：会话（curl_cffi chrome 指纹）、重试 GET、图片质量统计（绿像素/饱和度/白色占比/唯一色数）、
  下载校验（大小/边长/PIL/sha1）、jsonl 读写、症状/器官/否定词三档词表、`is_symptom_caption`。
- `extract_pdf.py`：PDF 位图抽取 + 邻近图注匹配（下方优先、上方惩罚、水平重叠校验）+ 多进程 resume。
- `extract_dpv_text.py`：DPV datasheet 小节切分（`rfind` 规避目录同名标题）+ 元信息正则。
- `harvest_symptoms.py`：DeepSeek Search/Fetch，句子级过滤（抹掉所有 "… virus" 组合名、缩写、登录号，
  拒罗列句/表行/测序话术），产出可直接引用的症状原句+SHA+来源。
- `harvest_oa.py`：PLOS（`figure/image?id=<fid>&size=inline`，只有 inline 稳定）+ Frontiers（内部目录 ID 必须从 `/full` 解析）。
- `assemble_pilot.py` / `render_pilot.py` / `make_db_patch.py`：组装、人工验收联系表、并库补丁。

---

## 全量症状描述补库（2026-10-26 完成）

目标：`data/site/species_crosswalk.tsv` 里 `in_photo_db=0 且 in_symptom_db=0` 的 4,732 行 →
经 `name_mapping.tsv` 换俗名、清洗地名/分离物标记后 **4,688 个病毒**，按 `ref_records` 降序。

### 结果

| 指标 | 数值 |
| --- | --- |
| 有症状描述的病毒 | **4,441 / 4,688（94.7%）** |
| 症状句（清洗前 → 后） | 46,071 → 30,323 |
| 每病毒句数中位数 | 8 |
| 溯源置信度 高 / 中 / 低 | 1,487 / 2,649 / 305 |
| 自动出中文症状标签 | 4,291 个病毒 |
| 来源站点数 | 1,719 |
| 入 `data/site/symptom_table.json` | **4,012 条**（仅 高/中 置信度 且抽到症状标签） |

表内总行数 3,818 → **7,830**。原始基线备份在 `data/site/symptom_table.base3818.json`。

### 两轮跑法（重要的成本经验）

1. **第一轮 `--fetches 0`**：只吃 Search 摘要，1.2–2 s/病毒，24 分片约 **4 分钟**跑完 4,688 个。
2. **第二轮 `--fetches 2`**：只对第一轮句数 ≤2 的 654 个补全文抓取，~28 min。
   全文 fetch 只贡献 3.5% 的句子，却是全部耗时的来源——**先用摘要铺满，再对低产病毒补全文**，比一开始就 fetch 快 20 倍以上。

### 命令

```bash
python build_batch.py                    # crosswalk → batch/all_uncovered.json
python run_all.py full 24 0              # 第一轮：24 分片、fetches=0
python merge_sym.py full                 # 合并 + 抽检（part）
python build_retry.py 2                  # 句数 ≤2 的进 batch/retry.json
# 第二轮：12 个进程 --batch-file batch/retry.json --fetches 2 --tag retry
python finalize.py [--apply]             # 清洗/置信度/补丁表/报告；--apply 写入 docs 表
```

### 文件

- `build_batch.py` → `batch/all_uncovered.json`（4,688 个，含 rank/score）
- `run_all.py`：N 分片并发启动器，参数 `prefix nshards fetches`，每 60 s 写 `out/full_progress.json`
- `merge_sym.py`：合并 `sym_<prefix>*/symptoms.jsonl`（同病毒取句多者）
- `build_retry.py`：挑出低产病毒做第二轮
- `finalize.py`：去垃圾句/近似重复（每病毒≤8 句）、算溯源置信度、出 `symptom_table_patch.json`、`report.md`、`sample_review.md`
- 产出目录：`out/sym_merged/`（`symptoms_final.jsonl` 每病毒一条 + 逐句 url/site/title/via 证据链、`stats.json`、`report.md`、`sample_review.md`）

### 置信度口径

- **high**：证据的 title/url/句子中出现**完整病毒名**（去 virus 尾缀、去 associated/like 虚词）
- **medium**：只命中名称里的实词（如 "cassava" "mosaic" 这类宿主/株系词）
- **low**：都不命中，仅同页相关 → 留在 jsonl，**不入库**；另：抽不到任何症状词的 124 条也不入库

### 已知短板

- 245 个病毒两轮都 0 句（多为刚发表的分离物/未培养病毒，如 "Sanya tombus-like virus 4"）。
- medium 里仍有"同页多病毒"混入（如 Sanya 的句子实为 TSWV 描述）；下游用前建议按 `confidence` 过滤。
- 症状标签是**从句子自动抽词**（`花叶 mosaic; 褪绿 chlorosis`），偏"宁可多给"，未做人工收敛。

---

## 可核对重建（第二轮：用户质疑后的返工）

上一轮用 DeepSeek Search 的 `snippet`/`summary` 凑了 4,012 条症状，其中约 27% 来自
搜索服务**生成的摘要**而不是原文，抽查只有 26.7% 能逐字对上页面 → 整批撤库，
隔离在 `out/verified/quarantine_deepseek.jsonl`。

### 三条可核对通道

| 脚本 | 来源 | 证据 | 等级 |
| --- | --- | --- | --- |
| `index_local_symptoms.py` | 本地 3,799 篇论文 PDF | PDF 文件名 + 页码 + 原文句子 | `A_pdf` |
| `harvest_epmc.py` | EuropePMC 开放全文 XML | PMC 全文链接 | `A_epmc`（低产，3%） |
| `reground.py` | 搜索只取 URL → 回源抓 HTML/PDF | 页面 URL + 原文句子 | `B_web_high` / `C_web_ctx` / `C_web_page` |

```bash
# 本地 PDF（8 进程，约 1 分钟）
python index_local_symptoms.py --workers 8
# 回源重建（分片并行）
python reground.py --tag rgC0 --batch-file batch/rg_rest.json --shard 0/24 --max-pages 3 --timeout 20
# 汇总 + 写库
python merge_verified.py                  # 只生成 patch/stats/report/review
python render_verified_review.py --n 60   # 抽样复核页 out/verified/review.html
python merge_verified.py --apply          # 删 4,012 条 deepseek_search、写 verified 行
```

### 2026-12-06 复核：撤库没有撤干净

上一轮“整批撤库”后，仍有未被核验的 `deepseek_search` 行留在下游文件里。本次已物理隔离：

| 文件 | 保留 | 隔离 |
|---|---:|---:|
| `data/site/symptom_table.json` | 4,390 | 1,208 → `symptom_table_quarantine.json` |
| `data/site/symptom_records.json` | 2,717 | 3,464 → `symptom_records_quarantine.json` |
| `symptom_supplement*.json` | 3,466 条候选 | 全部标 `verify_status=unverified`，不再进入默认鉴别索引 |

`src/tools/symptom_differential/build_index.py` 只读 `symptom_table.json`，重建后 `symptom_differential.json` 为 1,924 条记录 / 923 种，`source_counts={'symptom_table': 1924}`，不含 `deepseek_search`。

### 结果（2026-10-26）

| 指标 | 数值 |
| --- | --- |
| 待补病毒 | 4,688 |
| 拿到可核对症状的病毒 | **516（11.0%）** |
| 症状句 | 749（中位 1 句/病毒） |
| 分级 | `C_web_ctx 306 / A_pdf 87 / C_web_page 90 / B_web_high 30 / A_epmc 3` |
| 入库 | `data/site/symptom_table.json` 3,818 → **4,324 行；1,023 → 1,529 个病毒** |

### 为什么覆盖只有 11%

页面级统计（1,151 个病毒 / 5,174 次抓取）：html 2,355、pdf 149、**403 共 1,023**、
timeout 297、404 140 —— 一半以上的页面根本打不开；能打开的里面**只有 26% 真的提到该病毒名**。
两个瓶颈叠加，剩下的不是"没努力"，是文献本身没有。

### 照片

| 通道 | 脚本 | 增量 |
| --- | --- | --- |
| 本地 PDF 抽图 | `ingest_photos.py --apply` | 84 张 / 66 病毒 |
| PLOS + Frontiers | `run_oa.py` → `ingest_oa.py --apply` | **45 张 / 41 病毒**（严格归属，见下） |

图库 `unified_gallery.json`：2,975 → **3,104 行**，不同病毒 694 → **800**。
图片端点按站点分化：PLOS / Frontiers / `ars.els-cdn.com` / RHS 通，PMC `/bin/`、EuropePMC、
APS、Wiley 403/404，代理站全废。

OA 那条通道第一版出了 613 张 / 438 病毒，抽查发现**归属错得离谱**（一篇文章被多个查询命中，
同一张 Alfalfa 图挂到 17 个病毒头上；还混进真菌/细菌论文的图和地图、电泳图）。
现在的 `pick()` 要求：该文章只有一个待补病毒，或标题/图注点名该病毒；图注出现
`map/phylogen/gel/blot/pathway/bar chart` 等词直接丢；文章标题提到
`Colletotrichum/Dickeya/Rhizoctonia/...` 等别的病原也丢。收紧后只留 45 张。

