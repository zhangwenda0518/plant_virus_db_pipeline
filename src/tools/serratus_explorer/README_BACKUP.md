# Serratus 模块 —— 本地备份（源自线上运行目录）

备份时间：2026-11-30 22:1x（UTC+8）
备份来源：`root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer/`
备份方式：`ssh … "tar -czf - --exclude=__pycache__ ." | tar -xzf -`（流式，未改线上任何文件）
结果：**11 个文件 md5 与线上逐一相同，字节级一致**（见第七节）

## 一、先回答“源码和数据到底在哪”

**线上是运行态，文章目录是开发态，两边都有，但不是同一份。**

| 位置 | 是什么 | 关键内容 |
|---|---|---|
| 线上 `/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer/` | **正在跑的部署**（systemd + gunicorn，端口 5011） | `serratus_app_v2.py`(113 KB) · `serratus_v2.db`(260 MB) · `contig_index.db`(717 MB) · `v4_contigs.fa`(12.7 MB) |
| `D:\桌面\文章写作2\serratus_42fam\webapp\` | **开发工作区**（1.2 GB） | 同上的数据副本 + **更新的构建脚本** `build_serratus_v2.py`(42 KB，线上版只有 13.8 KB) + `README_SERRATUS_V2.md`(26 KB) + `_new_routes.py` + `build_contig_index.py` + `deploy_serratus_v2.sh` |
| `D:\桌面\文章写作2\serratus_42fam\`（9.2 GB） | 分析/写作工作区 | `logan_assemblies/`(7.1 GB) · `OTU_MASTER_TABLE_v4.tsv` · `AUDIT_*.md` · `figures_20261108/` · 早期 `serratus.db`(63 MB, 11-05) |
| `D:\桌面\文章写作2\_serratus_ov_compare_20261031\`（41 MB） | OpenVirome 对比素材 | `compare_serratus_ov.py` + 各科 CSV |

要点：**线上 `build_serratus_v2.py` 是旧版（13.8 KB），本地 webapp 里那份是 42 KB 的新版**。
所以本备份分两层，避免用旧版覆盖新版：根目录 = 线上快照，`_dev_from_article_workspace/` = 本地开发版。

## 二、线上部署事实（用于还原服务）

```
systemd:  /etc/systemd/system/serratus-explorer.service
          Description=Plant Virus Serratus Explorer (port 5011)
          WorkingDirectory=/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer
          ExecStart=/usr/local/bin/gunicorn -w 1 --threads 4 -b 127.0.0.1:5011 serratus_app:app \
                    --timeout 120 --graceful-timeout 60 --max-requests 3000
nginx:    location /serratus/ { proxy_pass http://127.0.0.1:5011; proxy_read_timeout 120s; }
```

**注意**：`ExecStart` 起的是 `serratus_app:app`，而目录里的 `serratus_app.py` 与
`serratus_app_v2.py` **md5 完全相同**（`e4a5fe41…`，都是 113 KB）—— 即 v1 文件已被 v2 覆盖，
线上跑的就是 v2。`_bak_20261129_223713/serratus_app.py`(7.5 KB) 才是真正的 v1 单页版。

应用内数据库路径（`serratus_app_v2.py` 第 25 / 108 行）：

```python
DB     = os.path.join(HERE, "serratus_v2.db")      # 主库
IDX_DB = os.path.join(HERE, "contig_index.db")     # contig 层索引
```

## 三、本目录内容

### 根目录（线上快照，字节级一致）

| 文件 | 大小 | 说明 | 入 git |
|---|---|---|---|
| `serratus_app_v2.py` | 113 KB | 线上实际运行的 Flask 应用（family/otu/contig/compare/methods） | ✅ |
| `serratus_app.py` | 113 KB | 与上一行**同一份**（md5 相同），systemd 入口名 | ✅ |
| `build_serratus_v2.py` | 13.8 KB | 线上版构建脚本（**旧于** dev 目录那份 42 KB） | ✅ |
| `index.html` | 14.2 KB | `/serratus/` 首页模板，应用直接读它（HTTP 返回正好 14,194 B） | ✅ |
| `setup_serratus.sh` | 2 KB | 初始部署脚本 | ✅ |
| `index.html.bak_20261130` | 15 KB | 线上 11-30 改动前的首页备份 | ✅ |
| `serratus_v2.db` | 260 MB | 主库：25 张表（candidates / sv_family / sv_otu / sv_contig / agg_* …） | ❌ 太大 |
| `contig_index.db` | 717 MB | contig 层索引（单表 `contig`） | ❌ 太大 |
| `serratus.db` | 63 MB | v1 旧库（11-05），旧 API 兼容用（4 张表） | ❌ 太大 |
| `v4_contigs.fa` / `.gz` | 12.7 MB / 3.3 MB | v4 contig 序列 | ❌ |
| `sv_otu_reps.fasta.gz` | 3.3 MB | OTU 代表序列 | ❌ |
| `_bak_20261129_223713/`、`_bak_20261129_224315/`、`_bak_novel_20261130/` | 小 | 线上三次改动前的回滚副本（含真正的 v1 `serratus_app.py` 7.5 KB） | ❌ |

`.gitignore` 只放行源码与说明：`*.db / *.fa / *.fasta* / _bak_*/ / __pycache__/` 都不入 git ——
**磁盘上有完整 1.2 GB 可直接跑，git 里只有几十 KB 代码**。

### `_dev_from_article_workspace/`（本地开发版，比线上新）

| 文件 | 大小 | 说明 |
|---|---|---|
| `build_serratus_v2.py` | 42 KB | **新版构建脚本**（线上那份 13.8 KB 是旧的） |
| `README_SERRATUS_V2.md` | 26 KB | v2 完整构建说明：数据层 7 张表、页面信息架构、8 条冒烟、回滚方式 |
| `_new_routes.py` | 14.8 KB | 新增路由草稿 |
| `build_contig_index.py` | 2 KB | contig 索引构建 |
| `deploy_serratus_v2.sh` | 1.8 KB | 部署脚本 |
| `index.html.bak_20261129` | 13.9 KB | 首页模板改动前备份 |
| `preview/*.html` | 112 KB | 6 个页面静态预览（index/family/otu/contig/compare/methods） |

## 四、线上健康状态（备份时点实测）

```
/serratus/                     200  14,194 B     /serratus/contig               200  25,621 B
/serratus/family               200  21,553 B     /serratus/compare              200  16,210 B
/serratus/otu                  200  33,992 B     /serratus/methods              200   8,747 B
```

## 五、怎么从这份备份跑起来

```bash
cd src/tools/serratus_explorer
python -c "import flask, gunicorn"        # 依赖：flask + gunicorn
gunicorn -w 1 --threads 4 -b 127.0.0.1:5011 serratus_app:app --timeout 120
# 或显式：serratus_app_v2:app（两者内容相同）
```

数据文件就在同目录，应用按 `HERE` 相对路径读取，无需改配置；缺文件时页面会 500 而不是静默空表。

## 六、库内清单（备份自检，可复现）

```
serratus_v2.db   25 张表
  candidates   513,397 行（跨窗口；meta 记录唯一候选 325,249）
  sv_otu         9,048 行   ← 对应卡片 "9,048 OTUs"
  sv_contig     10,452 行   （source: old_26759 9,129 / recovered 1,323）
  sv_family         50 行
  meta              5 行   version=2026-11-05 · source=Serratus v230110 RdRP
                           candidates=325249 · families=28 · windows=60
contig_index.db   1 张表（contig）
serratus.db       4 张表（candidates / host_stats / meta / plant_host）
```

卡片上的 `325,249 candidates · 9,048 OTUs` 与库内直接对上；`1,134 novel candidates` 与
`2,598 Logan contigs` 是 v4 构建期派生的分级口径，不单独建表（见 `README_SERRATUS_V2.md`）。

## 七、校验（本地 vs 线上，逐一 md5）

| 文件 | md5 | 一致 |
|---|---|---|
| `contig_index.db` | `8a29b1a3394be82c48309c2bb3b9dba9` | ✅ |
| `serratus.db` | `7b3c144fd1d2a61353bd4f4844ef236b` | ✅ |
| `serratus_v2.db` | `cefad236eaca947b797910d05b08d6c1` | ✅ |
| `v4_contigs.fa` | `799cf63e7f2b98e2cac7accd5c90d58b` | ✅ |
| `v4_contigs.fa.gz` | `58c9e06b8fcc4ea71a3823867648a9e5` | ✅ |
| `sv_otu_reps.fasta.gz` | `a792cef9a63172bbfa7a40b46b7a4c62` | ✅ |
| `serratus_app.py` | `e4a5fe41e14b8f11c04ea14517f86349` | ✅ |
| `serratus_app_v2.py` | `e4a5fe41e14b8f11c04ea14517f86349` | ✅ |
| `build_serratus_v2.py` | `47db48591e35ccb5740d207dc1249fb2` | ✅ |
| `index.html` | `7951b972c6f5caeae2891dceebcd6573` | ✅ |
| `setup_serratus.sh` | `3beceda9a314aa5fa81a18e065b1ff7e` | ✅ |

复核命令：

```bash
ssh root@39.106.101.94 "cd /opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer && md5sum *"
```

## 八、卡片口径（首页 Serratus Discovery 卡用的数字）

`325,249 candidates · 9,048 OTUs · 1,134 novel candidates · 2,598 Logan contigs`；
摘要写的是 7.67M 文库、42 科四道闸（样本源 / 科 / 属 / 90% 聚类）、A–D 新病毒分级、Logan contig 台账、OpenVirome 对比。
卡片完整 HTML 另存于 `D:\桌面\文章写作2\serratus_discovery_card.{html,md}`。
