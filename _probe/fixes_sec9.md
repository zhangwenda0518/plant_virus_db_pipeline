## 9. 2026-10-27 夜：照片覆盖扩张（用户要求"补照片、检索文献"）

### 9.1 结果
| 指标 | 修复前 | 修复后 | 说明 |
|---|---|---|---|
| `unified_gallery.json` 行数 | 3,104 | **3,155** | +51 张（PDF 缺口 51 + 网页 11 − 剔除图表 11） |
| 图库覆盖病毒数 | 801 | **837** | +36 |
| 覆盖审计 `has_photo` | 495 | **528** | 分母 5,098 → 10.4% |
| `gap_photo` | 4,603 | **4,570** | −33 |

### 9.2 三条通道与实际产出
1. **本地 PDF 缺口重映射**（投入产出比最高）：`21.symptom_harvest/out/pdf_all/manifest.jsonl` 共 15,363 张，`is_symptom=true` 仅 635 张；用 `docs/data/Plant_Virus_Ref.Info.tsv` 的 `Species_NCBI→Species_ICTV`（6,630 条）把 `virus_guess` 映射回 5,098 物种轴，落在"无照片"物种上的只有 35 病毒 / 62 张 → 并入 **51 张 / 34 病毒**（4 张重复）。脚本 `_probe/ingest_pdf_gaps.py`，候选清单 `21.symptom_harvest/batch/pdf_gap_candidates.json`。**结论：本地 PDF 库已吃干。**
2. **网页 `<figure>`**：复用症状语料已抓过的页面池（`_probe/pool_photo_urls.py` 建出 4,560 病毒 / 43,513 URL / 30,323 症状句），`_probe/harvest_figures_urls.py` 抓取；产出 34 行 / 16 病毒。
3. **Wikimedia Commons + en.wikipedia**：`_probe/harvest_wikimedia2.py`，定向池 1,044 病毒（无照片且 ref_records≥3 或 n_papers>0）；归属证据 = **文件名或分类里点名病毒**。产出 16 行 / 11 病毒。

三条通道汇总后经清洗入库 **11 张 / 8 病毒**（`source="web_photo"`）。

### 9.3 精度：为什么只收"图注点名"
逐条读 caption 发现通道一/二的兜底规则误挂率高，实测 6 例：
- `papaya leaf curl China betasatellite` ← 玫瑰上的 apple mosaic / prunus necrotic ringspot 图；
- `cotton leaf curl virus - Rajasthan` ← "geminivirus 在印度次大陆分布图"（地图）；
- `opuntia virus X` ← CVX（cactus virus X）；
- `African cassava mosaic Burkina Faso` ← 拉丁美洲病毒的图；
- `East African cassava mosaic Malawi` ← 安哥拉超伸长病茎；
- `cereal yellow dwarf` ← BYDV。
**缩略图肉眼看不出错**（`_probe/sheet_full_1.png` 联系表上全部"像症状图"），只能靠图注点名。故 `_probe/ingest_web_photos.py` 定为三重门禁：
1. 图型 HARD 正则（map / distribution / phylogenetic / gel / blot / micrograph / genome annotation / bar chart / box plot…，词尾允许复数）；
2. 介体 VECTOR 正则（aphid / whitefly / thrips / vector of / cast skins / mycelium / conidia…）——BBTV 的两张图其实是蚜虫介体图；
3. 症状词 + 植物部位（leaf / fruit / tuber / field…）或显式 "symptom"；
匹配键只允许 **整名 / 去尾缀名 / ICTV 双名的种加词**；禁止常见名末词（`dwarf` 会命中 Barley yellow dwarf）。

另外人工剔掉 11 张非症状图（柱状图、电泳、检出法示意图、GO 富集图），并把 70 张"PNG/WebP 字节 + .jpg 扩展名"的图统一转成真 JPEG。

### 9.4 为什么上限就在这
`gap_photo` 的 4,570 种里：`ref_records>=20` 只有 27 种、`>=10` 60 种、`>=5` 186 种、`>=1` 4,594 种。也就是说**剩下的缺口绝大多数是文献里就没有照片的冷门病毒**。要再上量只能放宽到"页面级归属"（页面标题点名即可），会重新引入 9.3 那些错挂，故本轮不采用。

### 9.5 已部署
`docs/data/{unified_gallery.json,platform_stats.json,site_stats.json,species_crosswalk.tsv,global_search_index.json}` + `docs/data/web_symptom/`（11 张）+ `docs/data/pdf_symptom/`（新增 51 张）+ `docs/photos.html` + `docs/index.html` 已随 `_probe/deploy2.tgz` 上线；线上 `/photos/` 200、`/data/platform_stats.json` 里 `symptom_photos=3155`、`/photos/data/web_symptom/…jpg` 200。
