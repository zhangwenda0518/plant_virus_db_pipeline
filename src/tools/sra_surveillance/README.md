# SRA 植物病毒监测模块（第 13 模块）

线上地址：**http://39.106.101.94/sra/**

## 六个板块

| # | 板块 | 路由 | 内容 | 数据量 |
|---|---|---|---|---|
| 1 | 病毒 → 宿主域 | `/sra/virus` | 病毒科/属/种 × 植物样本 / 昆虫样本 检出对照 | 5,586 行 |
| 2 | 植物 → 病毒 | `/sra/plant` | 植物科/属 → 发现的植物病毒 | 28,751 明细 + 511 科 + 3,693 属 |
| 3 | 昆虫 → 病毒 | `/sra/insect` | 昆虫科/属 → 发现的植物病毒 | 7,204 明细 + 466 科 + 2,309 属 |
| 4 | 三方共现 | `/sra/triple` | 植物-昆虫-病毒 同 Run 共现（15_coincidence v3） | 植物 236,438 / 昆虫 43,707 |
| 5 | 潜在样本 | `/sra/candidates` | 有病毒信号但未达标准档的样本，A–E 分级 | 植物 187,907 / 昆虫 34,267 |
| 6 | 方法与口径 | `/sra/methods` | 处理流程、阈值、API 说明 | — |

JSON API：`/sra/api/{summary,virus,plant,insect,triple,candidates}`

## 下钻详情页

列表页的**名称和数字都可以点**，逐层下钻到具体 SRA Run：

| 起点 | 点击后 | 路由 |
|---|---|---|
| 病毒 → 宿主域 的病毒名 / Run 数 | 该病毒在全部 Run 中的检出明细（可按植物/昆虫过滤） | `/sra/virus/<tax_id>` |
| 植物 → 病毒 的科名 / 属名 | 该植物分类单元的 Run × 病毒明细（可按病毒科过滤） | `/sra/taxon/plant/<family\|genus>/<name>` |
| 昆虫 → 病毒 的科名 / 属名 | 该昆虫分类单元的 Run × 病毒明细 | `/sra/taxon/insect/<family\|genus>/<name>` |
| 任意 Run 号 | 该样本检出的全部植物病毒 + 证据档 | `/sra/run/<acc>` |

每一层都显示聚合统计（检出 Run 数、病毒种数、严格档数、spots 合计）和分页明细，
并提供 ENA / NCBI 外链。

## LOGAN 序列下载

明细表的 Run 号旁有 ⬇ 图标，Run 详情页底部「外部资源与 LOGAN 下载」有两个按钮，
直连 LOGAN（logan-pub S3）取预组装产物，由浏览器下载到本机：

| 路由 | 行为 |
|---|---|
| `/sra/logan/<acc>` | 302 → `{acc}.contigs.fa.zst`；无 contigs 时回退 `{acc}.fa.zst` |
| `/sra/logan/<acc>?kind=contigs` | 只取 contigs，404 则报不可用 |
| `/sra/logan/<acc>?kind=reads` | 只取原始 reads |

口径对齐 MMPV-RNA `public_metadata_pipeline/logan_download.py`（同一 S3 前缀）。
文件为 zstd 压缩 FASTA，下载后 `zstd -d` 解压；服务端只做 6 秒 HEAD 探测后 302，
不代理文件流量。

## Run 页元数据与 NCBI 内容

Run 详情页（`/sra/run/<acc>`）在病毒表下方新增两块：

1. **样本与 NCBI 元数据**：本地落库字段（样本类型、宿主科/属/目、国家、年份、序列类型）
   + NCBI SRA RunInfo（物种/TaxID、Experiment、Study、BioProject、BioSample、文库策略、
   平台/机型、提交中心、spots/bases/平均读长/数据量、发布日期、原始 `.sra` 直链）。
   RunInfo 落盘缓存 30 天（`_cache/ncbi_runinfo/`）；NCBI 不通时用旧缓存或仅本地字段，
   页面不报错。
2. **NCBI 内容**：Traces Run Browser 的 `analysis` / `reads` 与 SRA Run 页面，点击直接跳转
   （新窗口）；本站不内嵌、不镜像 NCBI 页面。

## 架构

```
246 机器 (256 核 / 629 GB)           ECS 39.106.101.94 (2 核 / 3.5 GB)
─────────────────────────            ────────────────────────────────
~/plant_virus_mining/                /opt/plant_virus_db/plant_virus_db_pipeline/
  scripts/06_surveillance/             src/tools/sra_surveillance/
    build_surveillance.py    ──scp──>    sra_surveillance.db  (103 MB)   聚合层
    sra_detail.db        (436 MB)   下钻明细层
  06_surveillance/                       sra_app.py
    sra_surveillance.db               systemd: sra-surveillance.service
                                      nginx:   location /sra/ → 127.0.0.1:5007
```

重计算留在 246，ECS 只跑只读 SQLite 查询（实测 50 MB 内存、响应 13–150 ms）。

## 数据口径

| 项 | 定义 |
|---|---|
| 植物 Run | SRA 元数据 organism 落在植物界（taxid 33090 子树），3,110,873 个 |
| 昆虫 Run | organism 落在昆虫纲（taxid 50557 子树），839,628 个 |
| 植物病毒 | 50 个植物病毒科为种子，沿 NCBI 分类树取全部后代 |
| 标准档 | 种级 spots ≥ 10 |
| 严格档 | 种级 spots ≥ 100 |
| 材料侧 | 植物/昆虫序列 spots ≥ 1,000（三方共现用） |
| spots | SRA STAT 的 k-mer 命中数，反映丰度，不等于感染确认 |

### 两个必须知道的技术坑

**1. ICTV 新命名迁移导致旧名漏检**

NCBI 把旧病毒名保留成 `rank='no rank'` 的同义节点：

```
Potato virus S      taxid 12169    rank=no rank   ← STAT 表按这个报
Carlavirus sigmasolani taxid 3427796 rank=species  ← 当前有效名
```

只收 `rank='species'` 会漏掉约 3.7 万个 taxid、2,697 个物种。解决：按 `parent_id`
递归把每个 taxid 映射到最近的 species 级祖先（`species_tax_id`），统计一律按它聚合。

**2. taxonomy_dim 的 ileft/iright 不可靠**

17,550 个 50-科物种只对应 4,865 个唯一区间，用区间做祖先判定会把不同物种折叠成一个
（例如科/属节点被当成物种）。**祖先关系必须走 `parent_id` 递归**，不要用 ileft/iright。

## 明细库索引（性能关键）

`sra_detail.db` 的下钻查询依赖以下索引，缺任何一个都会让页面从 1 秒退化到 50 秒：

```sql
CREATE INDEX ix_run_meta_acc      ON run_meta(acc);            -- Run 详情
CREATE INDEX ix_rm_side_fam       ON run_meta(side, host_family);  -- 植物科
CREATE INDEX ix_rm_side_gen       ON run_meta(side, host_genus);   -- 植物/昆虫属
CREATE INDEX ix_run_virus_tax_id  ON run_virus(tax_id);        -- 病毒详情
CREATE INDEX ix_rv_tax_spots      ON run_virus(tax_id, spots DESC);
CREATE INDEX ix_virus_tax_family  ON virus_tax(family);
```

还有一个 SQLite 查询计划陷阱：`WHERE ... IN (SELECT ...)` 会比等价的显式 JOIN
慢 40 倍（实测 54s vs 1.2s）。带病毒科筛选时还需要用 `CROSS JOIN` 强制从
`virus_tax` 侧驱动，否则会对 4 万+ 行做临时排序（52s vs 1s）。

## 重建流程

```bash
# 1) 在 246 重算并导出 SQLite
ssh success
cd ~/plant_virus_mining
python3 scripts/06_surveillance/build_surveillance.py
#   输出 06_surveillance/sra_surveillance.db，约 100 MB，耗时约 2 分钟
#   中间表缓存在 99_notes/_surv_build.duckdb，删掉即全量重算

# 2) 上传到 ECS
scp ~/plant_virus_mining/06_surveillance/sra_surveillance.db \
    root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/sra_surveillance/

# 3) 重启服务
ssh root@39.106.101.94 "systemctl restart sra-surveillance && sleep 3 && \
  curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/sra/"
```

## 运维

```bash
systemctl status sra-surveillance
systemctl restart sra-surveillance
tail -f /var/log/sra-surveillance.log
tail -f /var/log/sra-surveillance-access.log
```

## 文件清单

| 路径 | 说明 |
|---|---|
| `build_surveillance.py` | 聚合库导出脚本（跑在 246） |
| `build_detail.py` | 下钻明细库导出脚本（跑在 246） |
| `sra_app.py` | Flask 服务（跑在 ECS，Python 3.8 兼容） |
| `/etc/systemd/system/sra-surveillance.service` | gunicorn `-w 1 --threads 4` :5007 |
| `/etc/nginx/conf.d/plant-virus.conf` | `location /sra/` → 5007（已备份原文件） |
| `src/web/site/index.html` | 门户卡片（📡 SRA Surveillance） |
| `src/web/site/lib/site-nav.js` | 站点导航加 `SRA` 项 |

## 已知限制

- 候选样本 A 级是「科/属级信号强但无种级命中」，可能是参考库覆盖不足，也可能是环境背景，
  需实验验证。页面上已标注。
- Retroviridae / Flaviviridae / Orthototiviridae 虽在 50 科名单内，但成员大量为
  昆虫或脊椎动物病毒；在植物样本中的信号可能来自内源序列。选择这些科时页面会给出警示。
- `triple_examples` 每侧只保留证据最强的 5,000 条明细，聚合统计是全量的。
- 数据快照时间见 `/sra/methods` 页的 `build_time`。
