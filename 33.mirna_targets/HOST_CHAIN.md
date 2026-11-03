# Host → miRNA → Virus chain layer

`docs/data/mirna_host_chain.json` — 宿主 miRNA 靶向哪些病毒，并与宿主关联层
（`docs/association/associations.json`）交叉，得到 **self-targeting loop**：
某宿主自身的 miRNA 靶向的病毒，正好也是已知感染该宿主的病毒。

生成脚本：`33.mirna_targets/build_host_chain.py`（纯本地、仅标准库、原子写）。
页面副本：`33.mirna_targets/data/mirna_host_chain.json`（与 docs 输出逐字节一致）。

## 输入

| 输入 | 用途 |
|---|---|
| `12.pamirdb/data/predictions_v7_annotated.json` | 11,006 条 miRNA×病毒预测边（`results`） |
| `12.pamirdb/data/mirna/plant_mirnas_full.json` | 80,783 条 miRNA，键=mirna_id，含 `species_name` |
| `docs/association/associations.json` | 15,197 条 (virus, host, count)；5,134 病毒 / 3,702 宿主 |
| `docs/network/network.json` | `alias1`/`alias2` 俗名→ICTV 名桥接（仅用于交叉匹配） |
| `docs/data/mirna_target_index.json` | 可选上游索引；若存在且含 `host_species` 则优先采用（本次运行时不存在） |

## 方法

1. **宿主解析**（mirna_id → species）
   - 上游 `mirna_target_index.json` 的 `host_species`（若存在）；
   - 否则按 mirna_id 精确查 `plant_mirnas_full.json` 的 `species_name`；
   - 否则按 `Genus_species-` 前缀解析（仅接受两个纯字母词、首字母大写）；
   - 均失败记为 unresolved（全部是 NCBI accession 形式的 ID，如 `NR_127189.1`）。
   - 名称统一：下划线→空格，`lower()` 后与 associations 的宿主名匹配。
2. **病毒名归一**：预测表 `target_virus_name` → associations 病毒名（lower 精确匹配）；
   失败则经 network 的 `alias1/alias2` 桥接（仅当目标存在于 associations）。
3. **host×virus 聚合**：按 `(host_species, target_virus_name)` 分组；
   `virus_acc` 取该组边数最多的 accession；`n_mirna` 为去重 miRNA 数；
   `top_mirnas` 按 consensus 层级 + `best_energy` 排序取 5；
   `genes_targeted` 为去重 `target_gene`（空值不计），按频次降序。
   `strong_edges` 定义：`consensus_level ∈ {MEDIUM, HIGH}` **或** `seed_perfect == true`。
4. **self-loop**：对该宿主解析出的病毒（canonical 名）检查 associations 中
   `host → viruses` 集合是否包含它；命中即一条 loop，按 `(host, virus)` 聚合。

## 结果（本次运行）

```json
{
  "host_species": 218,
  "hosts_with_self_loop": 136,
  "host_virus_pairs": 2690,
  "edges": 11006,
  "strong_edges": 11006,
  "loops": 1985
}
```

- **宿主解析覆盖率**：3,690 / 3,833 个 miRNA ID = **96.27%**；218 个物种。
  按边计：10,319 / 11,006 = 93.76%（687 条边宿主未知）。
- **关联层宿主匹配**：218 个 miRNA 宿主中 152 个（69.7%）出现在 associations；
  按边计 9,626 / 10,319 命中，693 条边的宿主不在关联层。
- **病毒名匹配**（宿主已解析的 10,319 条边）：直接 10,025、alias 137、未解析 157。
- **交叉结果**：self-loop 边 8,458（占已解析边 82.0%），覆盖 136 个宿主、1,985 个 host×virus loop。
  其余 1,704 条为宿主/病毒不构成感染关系（其中 1,012 条为“宿主在关联层但该病毒不感染它”）。

### Top 10 self-targeting loops

| host | virus | n_edges | n_mirna |
|---|---|---:|---:|
| Malus domestica | Begomovirus coheni | 122 | 25 |
| Glycine max | Begomovirus coheni | 67 | 14 |
| Gossypium hirsutum | Begomovirus solanumdelhiense | 65 | 17 |
| Malus domestica | Cucumovirus CMV | 64 | 36 |
| Zea mays | Fijivirus boryzae | 63 | 19 |
| Oryza sativa | Phytoreovirus betaoryzae | 62 | 55 |
| Oryza sativa | Mastrevirus storeyi | 61 | 34 |
| Zea mays | Cucumovirus CMV | 61 | 33 |
| Malus domestica | Hostuviroid impedihumuli | 59 | 27 |
| Oryza sativa | Fijivirus boryzae | 57 | 20 |

Loop 数量最多的宿主：Solanum lycopersicum 212、Vitis vinifera 170、Capsicum annuum 114、
Nicotiana tabacum 107、Glycine max 98。

### 基因分布 Top 10（`target_gene` 非空，共 765 个取值）

| gene | n |
|---|---:|
| AC1 | 455 |
| misc_feature | 185 |
| AC3 | 150 |
| AC2 | 143 |
| C1 | 127 |
| V1 | 112 |
| BV1 | 104 |
| AV1 | 98 |
| BC1 | 98 |
| V2 | 97 |

（CP 66、Rep 系命名分散在各病毒科；另有 6,300 条边无基因注释，未计入。）

### Pairs 样本

```json
{"host_species":"Malus domestica","virus_name":"Begomovirus coheni","virus_acc":"GU076443","n_mirna":25,"n_edges":122,"strong_edges":122,"top_mirnas":["mdo-miR-12321-5p","mdo-miR-12380-3p","mdo-miR-7283-5p","mdo-miR-31-5p","mdo-miR-7315-3p"],"genes_targeted":["C2","C1","V1","c1","c2","CP","V1 (CP)","V2","cp"]}
{"host_species":"Glycine max","virus_name":"Begomovirus coheni","virus_acc":"GU076441","n_mirna":14,"n_edges":67,"strong_edges":67,"top_mirnas":["gma-miR4375","gma-miR4403","gma-miR9753","gma-miR171b-5p","Glycine_max-miR159a-5p"],"genes_targeted":["V1","V2","C1","cp","v1"]}
{"host_species":"Gossypium hirsutum","virus_name":"Begomovirus solanumdelhiense","virus_acc":"AJ620188","n_mirna":17,"n_edges":65,"strong_edges":65,"top_mirnas":["ghr-miR7491","Gossypium_hirsutum-miR156c-5p","Gossypium_hirsutum-miR156c-5p_v1","Gossypium_hirsutum-miR482a-5p","Gossypium_hirsutum-miRN8a-3p"],"genes_targeted":["AC3","BC1","AC2","AC1","BV1","ac3","c3"]}
```

## 输出 schema

```
{
  generated, sources, provenance,
  stats: {host_species, hosts_with_self_loop, host_virus_pairs, edges,
          strong_edges, loops, top_hosts[10], gene_distribution_top30[30]},
  pairs: [{host_species, virus_name, virus_acc, n_mirna, n_edges,
           strong_edges, top_mirnas[5], genes_targeted}],
  loops: [{host, virus, n_mirna, n_edges, mirnas}]
}
```

`pairs` 按 `n_edges` 降序全量保留（2,690 条），`loops` 按 `n_edges` 降序全量保留（1,985 条）。

## 注意事项

- **`seed_perfect` 在全部 11,006 条边上都为 true**，因此按定义
  `strong_edges == edges`；页面若需区分强度，应改用 `consensus_level`
  （MEDIUM 6,710 / LOW+ 4,296）。
- 143 个 miRNA ID 是 NCBI accession（`NR_*`），无物种前缀、目录中也无记录，
  其 687 条边不进入 pairs/loops，如实计入 provenance。
- 宿主匹配为**严格名称匹配**（lower + 空格归一），不做属级回退；未匹配宿主
  多为关联库未收录的物种（如 Selaginella moellendorffii、Arabidopsis lyrata）。
- `virus_acc` 是 host×virus 组内边数最多的 accession（组内可能有多个分离物）；
  逐 accession 的精确数字未单列。
- alias 桥接只影响 loop 判定；pairs 中保留预测表原始 `target_virus_name`。

## 复跑

```bash
C:/Python312/python.exe -I 33.mirna_targets/build_host_chain.py
```
