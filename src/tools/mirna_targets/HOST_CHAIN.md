# Host → miRNA → Virus chain layer

`data/site/mirna_host_chain.json` — 宿主 miRNA 靶向哪些病毒，并与宿主关联层
（`src/web/site/association/associations.json`）交叉，得到 **self-targeting loop**：
某宿主自身的 miRNA 靶向的病毒，正好也是已知感染该宿主的病毒。

生成脚本：`src/tools/mirna_targets/build_host_chain.py`（纯本地、仅标准库、原子写）。
页面副本：`src/tools/mirna_targets/data/mirna_host_chain.json`（与 docs 输出逐字节一致）。

## 输入

| 输入 | 用途 |
|---|---|
| `src/tools/pamirdb/data/predictions_v7_annotated.json` | 218,466 条 miRNA×病毒预测边（`results`，2026-11-17 方向修复后重跑） |
| `src/tools/pamirdb/data/mirna/plant_mirnas_full.json` | 80,783 条 miRNA，键=mirna_id，含 `species_name` |
| `src/web/site/association/associations.json` | 15,197 条 (virus, host, count)；5,134 病毒 / 3,702 宿主 |
| `src/web/site/network/network.json` | `alias1`/`alias2` 俗名→ICTV 名桥接（仅用于交叉匹配） |
| `data/site/mirna_target_index.json` | 上游索引；存在且含 `host_species` 时优先采用（本次构建已使用） |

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

## 结果（2026-11-17 方向修复后重跑）

```json
{
  "host_species": 391,
  "hosts_with_self_loop": 235,
  "host_virus_pairs": 6153,
  "edges": 218466,
  "strong_edges": 218466,
  "loops": 4017
}
```

- **宿主解析覆盖率**：26,464 / 26,464 个 miRNA ID = **100%**；391 个物种。
  按边计：218,466 / 218,466 = **100%**（unresolved 15 条 ID 已不再产生边）。
- **关联层宿主匹配**：6,153 个 host×virus pair 中 5,211 个（84.7%）宿主出现在 associations；
  按边计 201,376 / 218,466 = **92.2%**。
- **病毒名匹配**：6,153 个 pair 中 5,981 个（97.2%）病毒名出现在 associations；
  按边计 212,301 / 218,466 = **97.2%**。
- **交叉结果**：self-loop 边 **172,143**（占全部边 78.8%），覆盖 **235** 个宿主、
  **4,017** 个 host×virus loop；其余 46,323 条边不构成 self-loop。

### Top 10 self-targeting loops

| host | virus | n_edges | n_mirna |
|---|---|---:|---:|
| Malus domestica | Begomovirus coheni | 3133 | 348 |
| Glycine max | Begomovirus coheni | 1645 | 203 |
| Glycine max | Begomovirus solanumdelhiense | 1350 | 289 |
| Gossypium raimondii | Begomovirus abelmoschusflavi | 915 | 113 |
| Solanum tuberosum | Begomovirus coheni | 901 | 113 |
| Oryza sativa | Fijivirus boryzae | 839 | 263 |
| Glycine max | Begomovirus sidamicranthae | 837 | 311 |
| Nicotiana tabacum | Begomovirus solanumdelhiense | 809 | 146 |
| Nicotiana tabacum | Begomovirus coheni | 801 | 108 |
| Malus domestica | Cucumovirus CMV | 800 | 332 |

Loop 数量最多的宿主：Solanum lycopersicum 435、Vitis vinifera 231、Capsicum annuum 184、
Nicotiana tabacum 150、Phaseolus vulgaris 119。

### 基因分布 Top 10（`target_gene` 非空，共 2,110 个取值）

| gene | n |
|---|---:|
| AC1 | 8887 |
| C1 | 5030 |
| AC3 | 3613 |
| AV1 | 3254 |
| C3 | 2542 |
| Rep | 2476 |
| BC1 | 2395 |
| V2 | 2193 |
| AC2 | 2168 |
| V1 | 2083 |

（CP 1,116、RdRp 1,459 等命名分散在各病毒科；另有 114,436 条边无基因注释，未计入。）

### Pairs 样本

```json
{"host_species":"Malus domestica","virus_name":"Begomovirus coheni","virus_acc":"GU076448","n_mirna":348,"n_edges":3133,"strong_edges":3133,"top_mirnas":["mdo-miR-12392-3p","mdo-miR-12296-5p","mdo-miR-7279-5p","mdo-miR-12360-3p","mdo-miR-7356-5p"],"genes_targeted":["C1","V2","Rep","V1","C3","C2","c1","v1","Rep (C1)","rep","v2","c2","cp","CP","V1 (CP)","c3"]}
{"host_species":"Glycine max","virus_name":"Begomovirus coheni","virus_acc":"AB014347","n_mirna":203,"n_edges":1645,"strong_edges":1645,"top_mirnas":["Glycine_max-miR4997a-3p","gma-miR10407d","gma-miR5765","gma-miR862a","gma-miR4404"],"genes_targeted":["C1","Rep","C3","V1","C2","V2","c1","rep","Rep (C1)","c3","V1 (CP)","cp","CP","c2","v1","v2"]}
{"host_species":"Glycine max","virus_name":"Begomovirus solanumdelhiense","virus_acc":"GU112086","n_mirna":289,"n_edges":1350,"strong_edges":1350,"top_mirnas":["gma-miR1520p","gma-miR4386","gma-miR9738","Glycine_max-miR156n-3p","Glycine_max-miR2111a-3p"],"genes_targeted":["BC1","BV1","AC1","AV1","AV2","AC3","Rep","ac1","AC2","av1","V3","c3","av3","ac3","TrAp"]}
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

- **`seed_perfect` 在全部 218,466 条边上都为 true**，因此按定义
  `strong_edges == edges`；页面若需区分强度，应改用 `consensus_level`
  （MEDIUM 153,170 / LOW+ 65,296）。
- 26,464 个 miRNA ID 全部解析到宿主；上游索引另有 15 个未解析 ID，未产生边。
- 宿主匹配为**严格名称匹配**（lower + 空格归一），不做属级回退；未匹配宿主
  多为关联库未收录的物种（如 Selaginella moellendorffii、Arabidopsis lyrata）。
- `virus_acc` 是 host×virus 组内边数最多的 accession（组内可能有多个分离物）；
  逐 accession 的精确数字未单列。
- alias 桥接只影响 loop 判定；pairs 中保留预测表原始 `target_virus_name`。

## 核心高置信链（页面默认）

`build_host_chain.py --core` 读取 `mirna_target_index_core.json`，只聚合核心层
14,314 条边，输出 `data/site/mirna_host_chain_core.json`（3,377 host×virus pairs、
2,450 loops、289 宿主）。页面 Host chain 默认加载该文件；全量链仍在
`mirna_host_chain.json`。

## 复跑

```bash
C:/Python312/python.exe -I src/tools/mirna_targets/build_host_chain.py         # full
C:/Python312/python.exe -I src/tools/mirna_targets/build_host_chain.py --core  # core
```
