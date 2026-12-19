# `associations.json` 数据目录（原 Host–Virus Association Explorer）

## 状态（2026-11-17 / 2026-12-03）

桑基图页 `/association/`（原「关联流」）**已下线**：它与互作网络页共用同一份数据
（`associations.json`，14,559 对关联），仅画法不同，信息冗余。`/relations/` 外壳
不再提供该视图。

2026-12-03：`/network/` 互作网络页也已下线，nginx 301 到
`/relations/?tab=triplet&view=network`；网络/桑基/矩阵视图统一由 `/relations/`
提供（文献三元组 + GenBank 病毒–宿主双数据层）。

**数据本身保留**：`associations.json` 作为历史数据源保留；`/relations/` 的
GenBank 图层使用 `docs/data/virus_host_full.json`，不再依赖本目录。

## 数据口径

| 项 | 值 |
|:---|:---|
| 序列 | 213,112 条 GenBank accession（Plant_Virus_Full.Info.tsv；2,655 行无合法 Taxid 不计入关联） |
| 关联对 | 14,559 个（病毒种 × 宿主叶；2026-11-24 重建，含此前被丢弃的无 Taxid 行） |
| 病毒种 | 5,073（Taxid → NCBI Taxonomy 谱系；无 Taxid 的行回退到 Species_ICTV） |
| 宿主叶 | 3,285（Host 文本 → host_name_bridge/names.dmp → Taxid → 谱系；同义名已合并，1,288 行未带宿主文本不计入） |
| 计数 | accession（序列）条数，非文献证实的宿主范围 |

默认仅显示植物宿主（Viridiplantae + 藻类）；34,285 条未标注宿主的记录默认隐藏，可用开关显示。
界（Kingdom)作为筛选器而非层级，两侧列均从「目」开始。

## 重建数据

```bash
cd docs/association
python build_associations.py          # 依赖 data/external/taxdump（nodes.dmp + names.dmp）
```

## 部署（数据文件仍需同步）

```bash
scp associations.json root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/association/
```

服务器上对应目录应只剩 `associations.json`、`build_associations.py`、`README.md`；
`index.html`、`echarts.min.js` 已下线（nginx 的 `/association/` location 可整个移除，
或在 server 块加 `location /association/ { return 404; }` 收掉旧链接）。
