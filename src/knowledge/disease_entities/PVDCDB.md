# PVDCDB 症状层（2026-11-09）

数据源：PlantVirDisConDB（PVDCDB，<https://dpai.ccnu.edu.cn/PVDCDB>，NAR 2026，
DOI `10.1093/nar/gkag1094`）。

## 0. 先回答：症状“描述”有没有

**没有。** 实测 PVDCDB 的公开 API：

- 没有症状实体接口（`symptom_full/*`、`integrated_symptom/*` 全部 404）；
- 病害详情 `integrated_disease_full/get_item_show` 只有名称、图片 URL 和
  病毒/宿主/症状计数，**没有症状正文**；
- 病毒/宿主详情同样没有症状描述段落；
- 症状层实际是 **15 个标准症状类**（`AVD-S00002`–`AVD-S00016`）+ **4,870 条
  病害–症状映射**，且每条映射的 `symptom_assignment_method` 都是
  `disease_name_rule_mapping`（按病名规则推断，不是田间观察）。

所以“症状描述”这种文字内容只存在于 PlantPAD（已吸收进 `plantpad` 块，18 个
模块含 `symptoms` / `signs` 正文）。PVDCDB 能补的是**标准化症状类 + 广覆盖的
病害–症状映射**，本次已吸收。

## 1. 抓取

| 接口 | 行数 |
|---|---:|
| `integrated_disease_full/get_public_data_list` | 4,831 病害 |
| `integrated_disease_symptom_relations/get_public_data_list` | 4,870 映射 |
| `integrated_virus_disease_relations/get_public_data_list` | 12,937 病毒–病害 |

- 脚本：`fetch_pvdcdb.py`；缓存 `data/pvdcdb/raw/`。
- 必须带浏览器 User-Agent / Referer，否则 403（裸 urllib 实测被拒）。
- `page_size=5000` 可用；再大容易超时。

## 2. 症状类（15 个实际出现）

| PVDCDB ID | key | 中文 | 映射数 | 对齐本平台标准词 |
|---|---|---|---:|---|
| AVD-S00002 | symptom_bunchy_top | 束顶 | 13 | — |
| AVD-S00003 | symptom_chlorosis | 褪绿 | 112 | 褪绿 chlorosis |
| AVD-S00004 | symptom_dwarf_stunting | 矮缩/矮化 | 173 | 矮缩 stunting / 矮化 stunting |
| AVD-S00005 | symptom_leaf_curl | 卷叶 | 529 | 卷叶 leaf curl |
| AVD-S00006 | symptom_leaf_deformation | 叶片畸形 | 60 | 畸形 distortion |
| AVD-S00007 | symptom_mosaic | 花叶 | 1,047 | 花叶 mosaic |
| AVD-S00008 | symptom_mottle | 斑驳 | 271 | 斑驳 mottle |
| AVD-S00009 | symptom_necrosis | 坏死 | 103 | 坏死 necrosis |
| AVD-S00010 | symptom_ringspot | 环斑 | 130 | 环斑 ringspot |
| AVD-S00011 | symptom_spot_blotch | 斑点/病斑 | 80 | 病斑 lesion / 斑点 spot |
| AVD-S00012 | symptom_streak_stripe | 条纹/条斑 | 176 | 条纹 streak / 条斑 stripe |
| AVD-S00013 | symptom_unspecified | 未指明 | 1,757 | — |
| AVD-S00014 | symptom_wilt | 萎蔫 | 8 | 萎蔫 wilt |
| AVD-S00015 | symptom_yellowing | 黄化 | 403 | 黄化 yellowing |
| AVD-S00016 | symptom_yield_or_fruit_loss | 产量/果实损失 | 8 | — |

- 站点 `entity_counts` 声明 **16** 类；实际出现在关系里的只有 **15** 类，
  `AVD-S00001` 没有任何映射，如实记录在 `stats.pvdcdb_symptom_class_note`。
- `std_terms` 是本平台 76 词症状词表（`data/site/symptom_table.json`）中的
  对应条目；没有对应的（束顶/产量损失/未指明）留空，不做强行映射。

## 3. 质量口径（重要）

| 指标 | 数值 |
|---|---:|
| 病害–症状映射 | 4,870 |
| 映射方法 | 100% `disease_name_rule_mapping` |
| `unspecified` 占比 | 36.08%（1,757 条） |
| 对 PVDB-D 的精确病名匹配 | 91 |
| 歧义匹配（同名多实体，不合并） | 7 |
| 未匹配（保持 PVDCDB-only） | 4,733 |
| 病害图片 URL | 1,812 |

结论：这批症状类的证据力是“病名推断”，不是观察记录。API 与页面都原样保留
`assignment_method` 与 `unspecified_share`，并在每条症状块里写明
“name-rule, not field observation”。

**未采用**基于病毒名的 581 条候选映射：PVDCDB 的病毒字符串带株系/分离物后缀
（如 `watermelon mosaic virus 2 (isolate australia)`），一个病毒对应多个病害，
用病毒名 join 会把无关病害连进来。

## 4. 产出

| 文件 | 内容 |
|---|---|
| `data/site/pvdcdb_symptom_index.json` | 4,831 病害 + 15 症状类 + 4,870 映射 + 质量口径 |
| `data/site/disease_index_curated_v5.json` | v4 + 91 个实体的 `pvdcdb` 块 |
| `src/knowledge/disease_entities/data/pvdcdb_diseases.tsv` | 一病害一行 |
| `src/knowledge/disease_entities/data/pvdcdb_disease_symptom.tsv` | 一映射一行 |
| `src/knowledge/disease_entities/data/pvdcdb_symptoms.tsv` | 15 类词表 |
| `src/knowledge/disease_entities/data/pvdcdb_merge.tsv` | 91 条并入去向 |
| `src/knowledge/disease_entities/data/pvdcdb_audit.json` | 匹配/歧义审计 |

`pvdcdb` 块结构：

```json
{
  "public_id": "AVD-D04387",
  "name": "tomato mosaic disease",
  "url": "https://dpai.ccnu.edu.cn/PVDCDB/detail.html?type=disease&id=AVD-D04387",
  "symptoms": [
    {"public_id": "AVD-S00007", "key": "symptom_mosaic",
     "label_en": "Mosaic", "label_zh": "花叶",
     "std_terms": ["花叶 mosaic"], "assignment_method": "disease_name_rule_mapping"}
  ],
  "symptom_assignment": "disease_name_rule_mapping",
  "images": ["..."],
  "virus_count": 1,
  "host_count": 1,
  "evidence_note": "PVDCDB assigns these symptom classes from the disease name by rule; they are not field observations."
}
```

## 5. API

| 端点 | 说明 |
|---|---|
| `GET /api/v1/pvdcdb/stats` | 层统计 + 质量口径（方法分布、unspecified 比例） |
| `GET /api/v1/pvdcdb/symptoms` | 15 个症状类、双语标签、映射到标准词 |
| `GET /api/v1/pvdcdb/diseases` | 4,831 病害；`q` / `symptom` / 分页 |
| `GET /api/v1/pvdcdb/diseases/{id}` | 单条 AVD-D 记录 |
| `GET /api/v1/diseases/{PVDB-D id}` | 91 个匹配实体返回 `pvdcdb` 块 |

页面 `/diseases/` 抽屉新增 “PVDCDB standardized symptoms” 区块（症状 chips +
来源链接 + 规则推断声明）。

## 6. 复现

```bash
python src/knowledge/disease_entities/fetch_pvdcdb.py
python src/knowledge/disease_entities/build_pvdcdb_symptoms.py
```

## 7. 局限

1. PVDCDB 无症状正文，本层只有标准类与规则映射，不能替代 PlantPAD/文献里的症状描述；
2. 36% 的映射是 `unspecified`，信息量为零；
3. 4,733 条病害未能与现有 PVDB-D 实体对齐（现有病害层只有 379 个实体）；
4. 病害图片只存 URL，未镜像；
5. PVDCDB 另有 `controls` / `eppo_methods` / `sequences` / `structures` 等关系，
   本次未吸收（防控层已有 src/tools/control_detection 的独立口径）。
