# src/tools/symptom_differential — 宿主 + 症状 → 候选植物病毒

面向农技 / 植保用户的鉴别视图：用户给出**宿主**和**田间症状**，返回能侵染该宿主、
且症状证据吻合的候选植物病毒，并附科属、置信度、原文摘录和参考库链接。

这不是浏览页：宿主是硬约束；选择症状后，记录还必须至少命中一个症状，命中数参与打分；结果按证据广度与科/属多样性排序。

## 产物

| 文件 | 作用 |
|:--|:--|
| `build_index.py` | 构建索引 + 命令行查询 |
| `data/site/symptom_differential.json` | 页面/API 共用的索引（约 5.8 MB，< 20 MB 上限） |
| `src/web/site/explore/differential.js` / `differential.css` | 已并入 `/explore/symptoms/` 的内嵌鉴别工具（原生 JS/CSS，无 CDN） |
| `tests/test_symptom_differential.py` | 数据口径 / 索引完整性 / 查询回归测试 |
| `src/web/api_gateway/app.py` | 追加 `/api/v1/differential/lexicon` 与 `/api/v1/differential/search` |

## 构建

```bash
python src/tools/symptom_differential/build_index.py
```

当前构建结果：

- 记录 **6,594** 条（去重后；输入 9,064 行，重复 1,387 行）
- 涉及病毒种 **4,335** 个（全部落在 `plant_scope` 的 5,098 种内）
- 宿主 **2,854** 个
- 症状词典 **51** 个标签（31 个主标签 + 20 个数据中实际出现的扩展标签）
- 未匹配病毒名 **1,083** 行 / **443** 个不同名称；其中 387 行是空病毒名，其余 696 行不在植物病毒口径内
- 输出 **约 5.8 MB**

### 命令行查询

```bash
python src/tools/symptom_differential/build_index.py \
  --query "Solanum lycopersicum" --symptoms mosaic,yellowing --limit 20
```

- `--query` 支持拉丁名、属名、英文俗名（tomato）、中文名（番茄）
- `--symptoms` 支持标签（`mosaic`）、中文（`花叶`）或混合，逗号分隔
- `--include-review` 纳入 `needs_review=true` 的待复核记录
- 不带 `--query/--symptoms` 时只构建并写 JSON

## 数据来源

| 来源 | 输入 | 说明 |
|:--|--:|:--|
| `data/site/symptom_table.json` | 5,598 行 | DPV/EPPO/文献/图注症状表；3,128 条去重记录 |
| `data/site/symptom_supplement.json` | 1,125 行 | `evidence_ok=true` 的补充证据；1,125 条 |
| `data/site/symptom_supplement_needs_review.json` | 2,341 行 | 待复核补充证据；`needs_review=true`，默认排除 |
| `data/site/host_analysis/virus_host_range.tsv` | 4,755 种 | 记录缺宿主时补寄主范围 |
| `data/site/host_analysis/host_name_bridge.tsv` | 2,501 行 | 俗名/别名 → 拉丁宿主 |
| `data/site/virus_directory.json` | 4,966 种 | 仅用于 ICTV 双名缺常用名时的展示名 |

病毒名统一经 `scripts/plant_scope.resolve()` 落到 5,098 个 ICTV 植物病毒种；
`family` / `genus` 一律取 `plant_scope` 的分类，不采用症状表自带的 `family` 字段。
映射失败的病毒名进入 `unmatched`，不静默丢弃。

### 宿主规范化

- 去作者名、栽培种引号、括号内容；只保留属 + 种（+ `subsp./var./f.`）
- 过滤 `Homo` / `Mus` / `Rattus` 等动物宿主、科名（`*aceae`）、`unidentified plant`
- `host_latin` 按 `;` / `,` / `and` / `/` 拆分并去重
- `host_cn` 先查 `host_name_bridge.tsv`，再查内置的中文宿主名表（45 个数据内名称 + 常见作物）
- 记录缺宿主时用 `virus_host_range.tsv` 补齐；寄主范围按“被多少病毒报道”排序后取前 80 个，
  避免字母序截断丢掉番茄等主栽寄主
- 记录字段 `host_source` 标记宿主来源：`record` / `record+range` / `range` / `none`

### 症状词典

51 个标签，按 `leaf` / `stem` / `fruit` / `whole_plant` / `latent` 分组。
31 个主标签为：mosaic、mottle、yellowing、chlorosis、vein_clearing、vein_banding、
leaf_curl、leaf_roll、necrosis、wilting、stunting、dwarfing、malformation、blistering、
ringspot、streak、stem_pitting、fruit_malformation、seed_discoloration、latent、
symptomless、enation、mosaic_yellow、oak_leaf、shoestring、fern_leaf、big_bud、
phyllody、wilt、rot、mosaic_mottle。扩展标签覆盖数据中实际出现的 spot、lesion、
blotch、puckering、vein_yellowing、dieback、decline、gall、bunchy_top、bronzing、
rugose、stripe、rosette、etch、line_pattern、reddening、scorch、canker、yellow_spot、
systemic。

每个标签带中英文和同义词（`zh_aliases` / `en_aliases`）。解析顺序：整段精确匹配 →
英文精确 → 中文精确 → 唯一子串回退。数据中 99.99% 的症状 token 已覆盖，仅剩 1 个
孤立的 `severe` 未映射。

## JSON 结构

```json
{
  "meta": {"generated_at": "...", "scope": "plant_virus", "records": 6594,
           "species_with_record": 4335, "hosts": 2854, "symptoms": 51,
           "unmatched": 1083, "source_counts": {}, "host_fill": {},
           "review_records": 2438, "taxonomy_missing_records": 520},
  "lexicon": [{"key": "mosaic", "zh": "花叶", "en": "mosaic", "category": "leaf",
               "zh_aliases": [], "en_aliases": []}],
  "hosts": [{"name": "Solanum lycopersicum", "key": "solanum lycopersicum",
             "count": 929, "cn": ["tomato"]}],
  "host_aliases": {"tomato": "solanum lycopersicum", "番茄": "solanum lycopersicum"},
  "records": [{
    "id": "r0001", "virus": "Cucumovirus CMV", "display": "Cucumber mosaic virus",
    "family": "Bromoviridae", "genus": "Cucumovirus",
    "hosts": ["Solanum lycopersicum"], "hosts_cn": ["tomato"],
    "symptoms": ["mosaic", "mottle"], "symptom_text": "花叶; 斑驳",
    "evidence": "EPPO #CMV000: mosaic | 宿主: pepper; cucumber",
    "source": "symptom_table", "source_file": "symptom_table",
    "confidence": "probable", "needs_review": false, "verify_status": "",
    "host_source": "record+range", "taxonomy_missing": false, "source_url": ""
  }],
  "symptom_index": {"mosaic": ["r0001"]},
  "host_index": {"solanum lycopersicum": ["r0001"]},
  "unmatched": [{"virus": "Broad bean wilt virus", "count": 11,
                 "source_counts": {"symptom_table": 11}, "reason": "not_in_plant_scope"}]
}
```

索引只存记录 id；记录数 = `symptom_index` 与 `host_index` 覆盖 id 的并集。

## 打分与排序

- 宿主命中：**+3**
- 每个症状命中：**+2**
- 置信度：established **+1**，probable **+0.5**，contested **+0**

查询逻辑：

- 输入宿主时，宿主是硬约束；同时选择症状时，记录还需至少命中一个症状（症状之间取并集），命中数参与打分。
- 未输入宿主时，按所选症状的并集检索。
- 默认排除 `needs_review=true`；`include_review=True` 才纳入。
- 同分先按独立记录数（证据广度），记录数相同再按科/属多样性、名称排序。
- 返回字段含 `matched_host` / `matched_hosts` / `matched_symptoms` / `score` / `why`。

```python
import importlib.util
spec = importlib.util.spec_from_file_location("bd", "src/tools/symptom_differential/build_index.py")
bd = importlib.util.module_from_spec(spec); spec.loader.exec_module(bd)
bd.query("Solanum lycopersicum", ["mosaic", "yellowing"], include_review=False, limit=20)
```

## API（只读）

### `GET /api/v1/differential/lexicon`

返回 `meta`（口径/计数/生成时间）和 `data.lexicon`、`data.hosts`（前 500）、`data.categories`。

### `GET /api/v1/differential/search`

| 参数 | 说明 |
|:--|:--|
| `host` | 拉丁名 / 俗名 / 中文名；可省略（只按症状查） |
| `symptoms` | 逗号分隔的标签或中文，如 `mosaic,yellowing` |
| `limit` | 默认 50，最大 200 |
| `include_review` | `0`/`1`，默认 `0` |

响应：

```json
{"meta": {"query": {...}, "total": 228, "returned": 20,
          "host_match_type": "exact", "resolved_symptoms": ["mosaic"],
          "unresolved_symptoms": [], "pool_records": 794},
 "data": [{"display": "Cucumber mosaic virus", "virus": "Cucumovirus CMV",
           "score": 7.5, "matched_host": "Solanum lycopersicum",
           "matched_symptoms": ["mosaic"], "why": "..."}]}
```

索引文件缺失或损坏时返回 **503**，并提示运行构建脚本。

## 页面

- 地址：`/explore/symptoms/#differential`（独立 `/differential/` 已 301 到这里；旧查询参数原样保留）
- 实现：`src/web/site/explore/differential.js` 在症状维度页注入原鉴别 UI，数据仍读 `data/site/symptom_differential.json`
- 宿主输入框带 Top 500 宿主 datalist；症状 chips 按叶/茎/果/整株/潜伏分组
- 支持 URL 参数：`?host=Solanum%20lycopersicum&symptoms=mosaic,yellowing&review=1`
- 结果表：排名、病毒（常用名 + canonical）、科/属、命中宿主、命中症状、置信度、
  证据摘录、参考库链接
- “包含待复核”开关；空结果给出明确提示
- 链接到现有参考库 `../reference_index.html?q=<名称>`（仓库没有独立物种页；
  `src/web/site/viruses/index.html` 会跳到 `/reference/segmented.html`）

## 验证

```bash
python src/tools/symptom_differential/build_index.py
python src/tools/symptom_differential/build_index.py \
  --query "Solanum lycopersicum" --symptoms mosaic,yellowing --limit 10
python -m pytest tests/test_symptom_differential.py -q
python -c "import ast; ast.parse(open('src/web/api_gateway/app.py',encoding='utf-8').read())"
```

## 已知口径 / 限制

1. `symptom_table.json` 有 387 行空病毒名（图注级记录），无法归属到物种，进 `unmatched`。
2. 补充层没有宿主字段；5,037 条记录纯靠寄主范围补宿主，`host_source=range`，
   置信度最高只到 probable。页面对这类记录显示“宿主含寄主范围”。
3. 寄主范围表是“该病毒可侵染的宿主集合”，不等于该条症状记录的原始宿主；
   需要严格宿主证据时请优先看 `host_source=record` / `record+range`。
4. 520 条记录在 `plant_scope` 中 `taxonomy_missing=true`（family 为空），页面标“分类未定”。
5. 本页是鉴别线索，不是诊断结论；最终确诊仍需分子检测（PCR/qPCR/测序）。
