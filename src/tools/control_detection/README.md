# src/tools/control_detection — 防治与检测层

`/control/` 的数据构建。页面是**策略优先**的两视图：防治（12 类策略卡片 + 抽屉）与检测（方法卡片 + 按病毒查检测能力，直连 `/primers/`）。

## 构建

```bash
python src/tools/control_detection/build_strategies.py
```

输出：

| 文件 | 用途 |
|---|---|
| `data/site/control_strategies.json` | 页面运行时数据（策略 + 病毒 + 检测方法） |
| `src/tools/control_detection/data/control_strategies.json` | 同内容副本，随模块留档 |
| `src/tools/control_detection/data/strategy_audit.tsv` | 每个策略的证据等级计数 |

`src/web/site/control/index.html` 是手写单页，直接 `fetch` 上面的 JSON，不存在模板生成步骤。

## 12 类策略

| ID | 策略 | 主要证据 |
|---|---|---|
| S01 / S02 | 媒介昆虫综合治理 / 媒介监测与预警 | 病毒–媒介库；DPV 传播段落原文 |
| S03 | 工具与接触传播消毒 | DPV 机械/汁液/接触传播原句 |
| S04 | 清除病株与田间卫生 | DPV Ecology and Control 原句 |
| S05 / S07 | 认证种子与种植材料 / 种子批次检测 | DPV 种传原句；EPPO datasheet 认证/取样句 |
| S06 | 无病毒繁殖材料 | DPV 脱毒/无毒材料句；EPPO 认证 |
| S08 / S11 | 土壤与线虫风险管理 / 作物轮作与残茬管理 | 线虫媒介记录；DPV 土传原句 |
| S09 | 寄主与杂草库管理 | 宿主范围 ≥10（规则，逐条标注）；DPV 杂草/越冬原句 |
| S10 | 嫁接材料测试 | DPV 嫁接传播原句；EPPO 认证 |
| S12 | 诊断监测 | EPPO 诊断/检验句；有 EPPO code 且有引物的物种 |

## 证据分级

`official_status` > `eppo_quote` > `dpv_text` > `vector_db` ≈ `assay` > `rule`

- `rule` 行必须写出推断规则（宿主数、土传/线虫），页面不把它伪装成文献证据。
- 旧的 `data/site/control_index_v2.json`（7,649 条记录）仍是审计底表，页面不再直接展示它。

## 数据源（全部只读）

- `data/site/control_index_v2.json` — EPPO/DPV/引物/文献证据行
- `data/site/primers/primer_reference.tsv` — PCR/qPCR/tiled 设计行
- `src/tools/virus_primer/designed_lamp/lamp_sets_merged.tsv` — LAMP 引物组（每物种每 accession 取 rank 1）
- `src/tools/plant_insect/virus_vector_merged.json` — 病毒–媒介与传播方式
- `src/knowledge/rag/databases/dpv_md/*.md` — DPV 条目正文
- `data/site/host_analysis/virus_host_range.tsv` — 宿主数
- `data/site/eppo_gallery.json` + `src/tools/virus_photos/eppo_virus_photos.tsv` — EPPO code 映射

名称归一：ICTV 双名、DPV 英文名、EPPO `virus_latin`、媒介库 `canonical_name` 通过并查集聚成同一实体；引物计数按 `Pair_ID` 去重，LAMP 按 rank 1 计。
