# 结构模型服务器瘦身记录（2026-11-18）

## 规则

- 每个 **病毒种 × 蛋白家族**（CP / RdRp / TGB1-3 / MP / Rep / pN / polyprotein…）只保留 **1 个最优模型**；
- 最优 = 全长优先，其次 `mean pLDDT + 来源可靠度`（PDB > AF3 > VAD/RVPSD/AFDB > ESMFold2 > Modeller）；
- **不考虑株系变异**：不同毒株/隔离物的同一种蛋白合并为同一组，只留最优；
- 被删除的模型全部有本地归档；服务器只保留最优文件。

## 结果

| 项目 | 数量 |
|---|---:|
| 页面蛋白数（每蛋白 1 个最优） | 23,118 |
| 唯一最优模型文件 | 21,867（部分蛋白共用同一文件） |
| 服务器删除：变体模型 | 37,802 文件 / 5.01 GB |
| 服务器删除：孤儿/压缩重复 | 20,674 文件 / 1.70 GB |
| **合计删除** | **58,476 文件 / 6.71 GB** |
| 删除前磁盘 | 787 MB 可用（99%） |
| 删除后磁盘 | **6.6 GB 可用（86%）** |

删除后各目录文件数（= 最优集合）：

| 目录 | 文件数 |
|---|---:|
| `14.../structures_fullatom` | 6,937 |
| `14.../structures_fullatom_candidates` | 89 |
| `14.../structures_fullatom_domains` | 443 |
| `14.../structures_fullatom_vp` | 2,565 |
| `14.../structures_fullatom_afdb` | 175 |
| `14.../structures_vad` | 1,926 |
| `15.../structures_esmfold2` | 3,181（本次新部署，496 MB） |
| `15.../structures_selffold` | 2,834（`.cif.gz`，gzip_static 透明服务） |
| `15.../structures_homology` | 6,874（3,437 `.pdb` + 3,437 `.dope`） |
| `15.../structures_alphafold` | 203 |
| `15.../structures_pdb` | 77 |

## 部署

- 服务器：`root@39.106.101.94`，根目录 `/opt/plant_virus_db/plant_virus_db_pipeline`；
- 已部署 `webapp/data/structures_best.json`（7.3 MB，**不含 variants**，避免指向已删除文件）；
- 已部署新 `webapp/rvpsd.html`（读 `structures_best.json`，支持 cif/pdb，变体下拉自动禁用）；
- nginx 新增 `/structures3d/structures_esmfold2/` alias + `gzip_static on`，并 reload；
- 备份：服务器 `rvpsd.html.bak_20261118`、`/etc/nginx/conf.d/plant-virus.conf.bak_20261118`。

## 验证

11 类来源的最优模型 URL 全部返回 200：

```
structures_fullatom / structures_vad / structures_fullatom_domains /
structures_alphafold / structures_homology / structures_pdb /
structures_selffold / structures_fullatom_afdb / structures_esmfold2 /
structures_fullatom_candidates / structures_fullatom_vp
```

线上页面：`http://39.106.101.94/structures3d/rvpsd.html`，读数
`3,831 个植物病毒种 · 23,118 个蛋白（23,118 个结构模型，已按蛋白选最优）`；
Foveavirus mali = 8 个蛋白，变体下拉已禁用。

## 本地归档

- `_archive/structures_variants_20261118/`：删除的变体模型硬链接 + `manifest.tsv` + 服务器 keep/delete 清单（5.3 GB 逻辑大小，硬链接不额外占盘）；
- `_archive/structures_homology_orphans_20261118/`：2,012 个未入索引的 Modeller 孤儿模型（`.pdb` + `.dope`），另存 `structures_homology_orphans_20261118.tar.gz`（192 MB）；
- 所有删除文件的原件仍在本地仓库对应目录中，服务器可按需从本地回传。

## 未动

- `15.../structures_af3/`（10,151 个 `.cif.gz`，944 MB）：其中可能有当前最优索引未覆盖的物种（旧索引 3,057 条 AF3 记录本地缺失），先保留，待把 AF3 纳入选优后再清；
- `14.../structures_vad_dimers/`（2,009 个二聚体，790 MB）：属独立二聚体展示，不在单体最优索引内。
