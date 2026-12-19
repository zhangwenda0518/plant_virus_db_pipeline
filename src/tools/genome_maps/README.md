# src/tools/genome_maps — 每病毒基因组圈图 / 线图（gbdraw → SVG）

把 `data/data/genome_annotations/<Species>/<accession>.gb` 批量画成可交换的 **SVG** 基因组图，
供 Explorer / virus_profiles / 其他模块直接引用。

## 本次结果（2026-11-27）

| 项 | 数量 |
|---|---|
| 物种目录 / GenBank `.gb` | 4,726 / 8,465 |
| SVG 单图 | **6,293**（circular 1,510 / linear 4,783） |
| 多节段 `panel.svg` | 914 |
| 节段病毒物种 | 1,298（其中 383 个当前只拿到 1 个节段） |
| 拓扑覆盖绘制 | 10 张（同一病毒完整节段 LOCUS 互相冲突，按物种多数拓扑统一） |
| 记录级拓扑冲突物种 | 127（含大量 partial 片段；不影响单图模式） |
| 无 CDS 物种（类病毒等） | 243（只画骨架） |
| 视觉风格 | `gallery-2`（官方 gallery 布局 + 按基因功能着色：复制/衣壳/移动/调控等） |
| 校验 | 7,207 个 SVG，0 missing / 0 error / 0 orphan（`validate_genome_maps.py`） |

线上清单：<http://39.106.101.94/data/genome_maps/index.json>

## 视觉风格（gallery-2）

第一版只用了 gbdraw 的默认最小参数，字号 11/14、没有分链、GC 环按 1 kb 窗口画成多边形，
对比 <https://gbdraw.app/gallery/> 明显偏丑。`gallery-1` 按官方示例重做布局，
`gallery-2` 再加一层按基因功能着色：

| 项 | 圈图 | 线图 |
|---|---|---|
| 链 | `--separate_strands`，正负链分内外两道 | 同上，正链在上、负链在下 |
| 轨道 | `--track_type middle` | — |
| 标签 | 14 pt，`--label_line under --label_protection halo` | 18/22/24 pt（按基因组长度），同样带引线/描边 |
| 中心/定义 | 20 pt，物种 + 节段 + accession + 长度 + GC | `--record_label` 物种 + `--record_subtitle` 节段 |
| GC / skew | 2–10 kb 用 `--window 250 --step 25`；10–50 kb 用 500/50；<2 kb 关闭 | 不画 GC |
| 图例 / 刻度 | 默认右侧（功能类别自动生成） | `--legend left` + `--scale_style ruler` |
| 多节段 panel | `--multi_record_size_mode equal`，顶部标题 | 原生堆叠 + 顶部标题 |
| 基因功能色 | `-t plantvirus_color_table.tsv` + `-d plantvirus_default_colors.tsv` | 同上 |

功能着色表（`src/tools/genome_maps/plantvirus_color_table.tsv`，按 `/product` 正则匹配）：

| 类别 | 颜色 | 匹配示例 |
|---|---|---|
| Polyprotein | `#4FA3A5` | polyprotein |
| Replication | `#2F6DB3` | replicase、RdRp、helicase、Rep、AC1/AC3、C1/C3、NIb、NSP |
| Coat / capsid | `#E08A2E` | coat、capsid、CP、AV1、nucleocapsid、N protein |
| Movement | `#4C9A55` | movement、MP、BC1/BV1、AV2、NSm、P3、PIPO |
| Protease | `#C0504D` | protease、NIa、P1、HC-Pro |
| Silencing / regulatory | `#8E5AA8` | silencing、suppressor、AC2/AC4、2b、P19、NSs、HC-Pro |
| Other / unassigned | `#9CC3E0` | 其余 / 无匹配 |

`plantvirus_default_colors.tsv` 把没有 `/product` 的 CDS 兜底成同一浅蓝，避免默认亮蓝混入。
风格版本写在每个 SVG 的根节点 `data-pvdb-style="gallery-2"`；改表或改布局时改
`STYLE_VERSION` 即可让缓存整体失效。

## 为什么不是旧做法

旧 `src/tools/virus_explorer/app_server.py` 的 `_run_gbdraw_svg()` 是**打开页面时临时调用**、
并且**固定 `gbdraw circular`**：

- 线性病毒也被硬画成圈图（gbdraw 自己会警告拓扑不符）；
- 节段病毒只取一条记录，其他节段丢失；
- 同一张图每次访问都要重跑，服务端无法缓存分享。

本模块改成**离线批量生成**：拓扑按 GenBank 记录自身的 `LOCUS` 决定，节段按
`Segment_std` 分组，产物是独立 SVG 文件 + 清单，其他模块只读文件。

## 关键规则

| 问题 | 规则 |
|---|---|
| 圈图 / 线图 | 每个记录读自己的 `LOCUS ... circular|linear`。单节段、partial 记录不强制；同一多节段病毒的**完整节段**互相冲突时（如 begomovirus DNA-B 被标 linear），按物种多数拓扑统一绘制并标 `topology_override: true` |
| 节段病毒 | 按 `Plant_Virus_Ref.Info.tsv` 的 `Segment_std` 分组，每个节段一张 SVG，**不合并** |
| 节段标签缺失 | 回退 `Segment` → `DEFINITION`（`segment RNA1`、`DNA-A`、`RNA 3`、`S1`…） |
| 代表记录 | Category 完整度 > 有 CDS > 拓扑匹配 > RefSeq > CDS 数 > 长度。provisional RefSeq 若 0 CDS，会选用注释更全的完整分离物 |
| 分离物变体 | 有 RefSeq 的物种优先用 RefSeq 基因组集，避免把 DNA-R1..R4 当成额外节段 |
| 基因片段 / 别名 | `AC1`、`AV1` 这类 CDS 片段不作为节段；`L-RNA`/`S-RNA`/`DEFECTIVE-M` 在 `L`/`S`/`M` 已存在时归并；`5A`/`5B`/`RNA5` 这类真实额外节段保留 |
| 类卫星记录 | 辅助病毒目录里的 `DNA-BETA` / `ALPHA` / `SATELLITE` 不作为病毒自身节段；卫星物种只保留对应类型的卫星基因组 |
| 无 CDS（类病毒） | 仍画出环形骨架；< 2 kb 关闭 GC/skew 轨道，避免窗口大于基因组产生伪多边形 |
| 多节段面板 | 仅当所有节段绘制模式一致时生成 `panel.svg`；拓扑混用则跳过并在清单里给出原因 |

## 用法

```bash
# 全量（本机 data/data/genome_annotations/ 存在时）
python src/tools/genome_maps/build_genome_maps.py --jobs 8

# 先看计划，不调用 gbdraw
python src/tools/genome_maps/build_genome_maps.py --dry-run

# 只跑几个物种做冒烟测试
python src/tools/genome_maps/build_genome_maps.py \
  --only "Cucumovirus CMV,Tobamovirus,Closterovirus tristezae" \
  --limit 3 --out .tmp_genome_maps

# 只补新物种 / 新增节段（已有 SVG 自动跳过；代表 accession、拓扑或
# 节段集合变化时对应缓存会自动失效重画）
python src/tools/genome_maps/build_genome_maps.py --jobs 6

# 全部重画
python src/tools/genome_maps/build_genome_maps.py --force
```

生产机（数据与 gbdraw 都在服务器）：

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline
nohup python3 src/tools/genome_maps/build_genome_maps.py \
  --out data/site/genome_maps --jobs 4 \
  > /tmp/genome_maps.log 2>&1 &
```

## 产物

```
data/site/genome_maps/
  index.json                    # 按 species slug 索引的清单（其他模块读这个）
  catalog.tsv                   # 一行一个节段，Excel / grep 友好
  meta.json                     # 计数、gbdraw 版本、失败列表
  species/<virus-page-slug>.json  # 单物种清单（~300 B）：病毒档案·序列页按需加载，不再下载整个 index.json；无图的 slug 为空清单
  svg/<species-slug>/
    genome.svg                  # 非节段病毒
    rna1.svg rna2.svg rna3.svg  # 节段病毒：一节段一文件
    dna-a.svg dna-b.svg
    panel.svg                   # 多节段总览（拓扑一致时）
```

`index.json` 单个物种示例：

```json
{
  "name": "Cucumovirus CMV",
  "display": "Cucumovirus CMV",
  "slug": "cucumovirus-cmv",
  "virus_page": "cucumovirus-cmv",
  "family": "Bromoviridae",
  "genus": "Cucumovirus",
  "topology": "linear",
  "segmented": true,
  "segments": [
    {"segment": "RNA1", "accession": "NC_002034.1", "topology": "linear",
     "metadata_topology": "linear", "topology_match": true,
     "topology_override": false,
     "gb_file": "data/data/data/genome_annotations/Cucumovirus CMV/NC_002034.gb",
     "mode": "linear", "length": 3357, "n_cds": 1,
     "svg": "svg/cucumovirus-cmv/rna1.svg", "status": "ok"}
  ],
  "panel": "svg/cucumovirus-cmv/panel.svg"
}
```

其他模块按 `species_slug` 或 `virus_page` 取 `segments[].svg`；路径相对
`data/site/genome_maps/`，站点上即 `/data/genome_maps/...`。SVG 根节点内嵌了
`<title>` / `<desc>`（物种、节段、拓扑、长度、accession），单文件拖进
Illustrator / Inkscape 也能看出画的是什么。

`config.py` 已加入：

```python
GENOME_MAPS_DIR   = data/site/genome_maps
GENOME_MAPS_INDEX = data/site/genome_maps/index.json
```

按名称 / slug / accession 查图：

```bash
python src/tools/genome_maps/lookup.py "Cucumovirus CMV"
python src/tools/genome_maps/lookup.py NC_001440
python src/tools/genome_maps/lookup.py --list Begomovirus
```

Python 里：

```python
import sys; sys.path.insert(0, "src/tools/genome_maps")
from lookup import maps_for
for seg in maps_for("Cucumovirus CMV"):
    print(seg["segment"], seg["mode"], seg["svg_abs"])
```

构建后自检（缺文件、模式与拓扑不一致、catalog 行数、孤儿 SVG）：

```bash
python src/tools/genome_maps/validate_genome_maps.py
```

## 依赖

- `gbdraw` ≥ 0.14.4（服务器 `/opt/miniconda3/bin/gbdraw`，本机 PATH）。
  0.14.0b0 可跑但线图不支持 `--record_label`，会退回无物种标题的版本。
- `data/data/genome_annotations/`（服务器 4,726 个物种目录 / 8,465 个 `.gb`）
- `data/site/Plant_Virus_Ref.Info.tsv`（`Segment_std` / `Topology` / `Category`）
- `data/site/virus_pages/index.json`（可选：把物种映射到病毒全档 slug）

`data/site/genome_maps/` 是生成产物，已加入 `.gitignore`；用本脚本重建。
