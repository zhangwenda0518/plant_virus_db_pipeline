# PlantPAD 病害模块层（2026-11-09）

数据源：[PlantPAD](https://plantpad.samlab.cn)（贵州大学植物病害图谱平台）。
目标：把该站对**病毒病**的整理内容并入 PVDB-D 病害实体层，补上原库缺失的
“病害内容模块”（症状、传播、发病环境、越冬、防控、检测、侵染机制等）。

## 1. 抓取范围与接口

站点页面由 Vue 渲染，数据来自公开 JSON API；本项目直接调用 API，不解析 HTML 页面。

| 接口 | 内容 | 本次 |
|---|---|---|
| `GET /api/disease/type` | 全部病害分类树（5 类 309 条） | 1 次 |
| `GET /api/disease/findById/{id}` | 病害记录（15 个正文模块 + 图片 + 3 组参考文献） | 46 次 |
| `POST /api/disease/image/diseaseId/{id}` | 单病害图片清单 | 46 次 |
| `POST /api/disease/image/{img_id}` | 单图明细（颜色/纹理/形态标注 + 图注 + 3 个补充模块） | 1,459 次 |
| `GET /config/morphologys.json` | 表型标签字典 | 1 次 |
| `GET /config/all_label_data.json` | 标签→病害索引 | 1 次 |

- 抓取脚本：`fetch_plantpad.py`（缓存 + 断点续传 + 重试；`--images` 抓图片明细）。
- 缓存目录：`src/knowledge/disease_entities/data/plantpad/raw/`。
- 图片本体不落盘：记录 COS URL（`https://plant-1302037000.cos.na-siliconvalley.myqcloud.com/data/{slug}/{file}`），
  需要离线镜像时按 URL 批量下载即可。

## 2. 模块清单（18 个）

| key | 中文 | 填充/46 | 总字符 |
|---|---|---:|---:|
| `definition_types` | 定义与类型 | 45 | 12,271 |
| `structure_mode` | 病原结构与传播方式 | 45 | 26,140 |
| `mode_of_transmission` | 传播途径（图注明细补充） | 45 | 16,592 |
| `period_environmental` | 发病期与环境条件 | 45 | 25,854 |
| `environmental_conditions` | 环境条件（补充） | 45 | 13,182 |
| `development_process` | 病程发展（补充） | 45 | 9,552 |
| `overwintering` | 越冬方式 | 45 | 10,360 |
| `symptoms` | 症状 | 45 | 20,639 |
| `signs` | 病征 | 46 | 19,232 |
| `resistance_level` | 抗性水平 | 42 | 22,003 |
| `infection_mechanism` | 侵染机制 | 44 | 32,277 |
| `genes_bacteria` | 病原/寄主基因 | 42 | 20,116 |
| `apid_detection` | 检测方法 | 43 | 18,130 |
| `type_of_disease` | 病害类型（补充） | 45 | 7,311 |
| `chemical_control` | 化学防治 | 45 | 14,410 |
| `physical_measures` | 物理防治 | 46 | 11,340 |
| `biological_control` | 生物防治 | 44 | 10,662 |
| `agricultural_control` | 农业防治 | 43 | 13,292 |

每个模块保留：PlantPAD 原文（去 HTML 标签、保留段落）、行内引文（`<a href>` 与编号）、
字符数。参考文献分三组保留：`section1_refer`（定义/结构/环境/越冬）、
`section2_refer`（症状/病征/抗性）、`section3_refer`（检测/侵染/基因）。
全层共 **362 条去重引用**。

## 3. 数据质量处理

### 3.1 PlantPAD 的 `type` 标签不可信

站点把 46 条都标为 `virus`。用正文（定义 + 病害类型句，剔除否定句后）重新判定：

| 判定 | 条数 |
|---|---:|
| virus | 33 |
| fungus | 6 |
| bacterium | 4 |
| viroid | 1 |
| unknown | 2 |

11 条与站点标签不一致，逐条保留 `taxon.claimed` / `taxon.resolved` / `taxon.evidence`
（命中的原句），不做静默改写。

### 3.2 非病毒记录隔离

9 条正文明确写为真菌/细菌、但被站点归入 virus 的记录（柑橘溃疡病、水稻稻瘟病、
草莓叶焦病等）**不进入病毒病害实体层**，放入 `disease_index_curated_v4.json` 的
`plantpad_offscope`，保留全部模块与原因。

### 3.3 正文错配隔离

`corn_dwarf_mosaic_virus_disease`（271）的正文实际写的是“南瓜白粉病”
（pumpkin powdery mildew）。`build_plantpad.py` 用病名核心词做正文一致性校验，
命中错配 → `plantpad_quarantine`，不生成实体、不并入任何现有实体。
另有 `ginger_mosaic_virus_disease` 正文为空（`definition_empty`），保留记录但不参与病毒链接。

### 3.4 PlantPAD 模板句

PlantPAD 正文含大量模板句（“The pathogenic fungus of this disease is not applicable…”），
即使病毒病也会出现 `fungus` 字样。分类器因此只读定义与病害类型句，并丢弃含否定词的句子；
防治/基因等模板段不参与分类。

## 4. 与现有病害实体的合并

匹配策略（保守）：

1. 病名规范化 → 去掉 `disease/diseases/virus/viruses/of/the` 等通用词 → 去掉宿主词
   （宿主取 PlantPAD 自己的 `crop` 字段）；
2. 仅当两边的核心词集合**完全相等且唯一命中**时才并入现有实体；
3. 其余一律新建实体；病毒共现只作为 `plantpad_cross_refs` 交叉引用，不做模糊合并。

结果：

| 动作 | 条数 | 说明 |
|---|---:|---|
| 并入现有实体 | 8 | Tomato yellow leaf curl / Tomato mosaic / Tobacco mosaic / Blueberry red ringspot / Wheat mosaic / Soybean mosaic / Leaf roll / Peach latent mosaic |
| 新建实体 | 28 | 如 tobacco potato y virus disease、citrus huanglongbing（另见 §3.2 隔离） |
| 范围外隔离 | 9 | 真菌/细菌记录 |
| 错配隔离 | 1 | corn dwarf mosaic（正文是南瓜白粉病） |

新建实体带 `confidence = "plantpad_record"`，病毒链接 `evidence_status = "plantpad"`
（默认视图可见；与人工复核的 `curated` 区分）。病毒名只从本地词典匹配
（v3 链接 + `Plant_Virus_Ref.Info.tsv`），最长匹配优先，不做名称生成。

## 5. 图像与表型

- **1,459 张**症状图（46 条记录，1,459 个唯一 URL），字段：COS URL、宽高、体积、格式、`label_id`。
- **770 张**带表型标注（颜色 1–7 / 纹理 1–5 / 形态 1–6），**1,202 张**带图注。
- 病害级表型标签来自 `config/morphologys.json`，存为 `phenotype`。
- 接口：`/api/v1/plantpad/{id}/images`。
- 本地镜像（可选，不入 git）：`mirror_plantpad_images.py` 下载到
  `src/tools/virus_photos/data/plantpad_images/{slug}/`，映射写入 `data/site/plantpad_image_mirror.json`。
  本次实测 **1,457/1,459 成功（406 MB）**，2 个 URL 在源站即 404（cherry_mosaic 的 DSC04273.JPG、
  chinese_cabbage 的 200404309P7292575umce-951x713.jpg），无法镜像；API 的 `local_path`
  仅在镜像存在时返回。URL 已做百分号编码（COS 键含空格/括号），可直接用于 HTTP 客户端。

## 6. 产出文件

| 文件 | 内容 |
|---|---|
| `data/site/plantpad_diseases.json` | 46 条完整记录（18 模块 + 引用 + 表型 + 图片 + 源信息），发布层 |
| `data/site/disease_index_curated_v4.json` | 379 病害 / 512 链接；并入/新建实体的 `plantpad` 块，含 `plantpad_offscope` 与 `plantpad_quarantine` |
| `src/knowledge/disease_entities/data/plantpad_diseases.tsv` | 一病害一行的覆盖度审计 |
| `src/knowledge/disease_entities/data/plantpad_modules.tsv` | 一病害×模块一行的全文（人工复核用） |
| `src/knowledge/disease_entities/data/plantpad_images.tsv` | 图片清单 + 表型 + 图注 |
| `src/knowledge/disease_entities/data/plantpad_audit.json` | 分类分歧、正文一致性、模块填充 |
| `src/knowledge/disease_entities/data/plantpad_merge.tsv` | 每条 PlantPAD 记录的去向（merged / created / offscope / quarantined） |

## 7. API

| 端点 | 说明 |
|---|---|
| `GET /api/v1/plantpad` | 46 条记录的模块覆盖度列表；参数 `q / host / taxon / module / page / page_size` |
| `GET /api/v1/plantpad/stats` | 模块填充、图像、引用、分类分歧 |
| `GET /api/v1/plantpad/{id}` | 单条记录全文（18 模块 + 引用 + 表型） |
| `GET /api/v1/plantpad/modules/{key}` | 某个模块在全层 46 条记录中的扁平视图（供防控/症状页面直接消费；不改动 src/tools/control_detection 的 12 类口径） |
| `GET /api/v1/plantpad/{id}/images` | 单条记录的全部症状图 |
| `GET /api/v1/diseases/{PVDB-D id}` | 已并入/新建实体返回 `plantpad` 块 |

## 8. 复现

```bash
python src/knowledge/disease_entities/fetch_plantpad.py --type virus            # 详情 + 图片清单
python src/knowledge/disease_entities/fetch_plantpad.py --type virus --images   # 图片明细（1,459 次）
python src/knowledge/disease_entities/build_plantpad.py --taxa virus            # 清洗 + 模块化
python src/knowledge/disease_entities/merge_plantpad_v4.py                      # 合并 v3 → v4
python src/knowledge/disease_entities/mirror_plantpad_images.py                 # 可选：图片本地镜像
```

## 9. 局限

1. PlantPAD 自身存在错标与错配（§3.1–3.3），本项目只做**发现与隔离**，不修改源数据；
2. 正文英文由原站生成，部分句子存在语法/术语瑕疵，已原样保留，未做机器改写；
3. 图片仍托管在原站 COS，长期可用性依赖上游；
4. 引用只保留链接与编号，未做 DOI/PMID 解析（PlantPAD 未提供）；
5. 覆盖仅 46 条病毒病记录，不等于植物病毒病害全集；现有 DPV/EPPO/文献层仍是主来源。
