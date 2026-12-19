# ViralZone 植物病毒资料镜像

`/viralzone/` 页面与 `docs/data/viralzone/` 数据来自
[ViralZone “Plant viruses”](https://viralzone.expasy.org/231)（SIB Swiss Institute
of Bioinformatics）。本地只做**结构化提取 + 图片镜像**，正文与图片未改写。

## 来源与许可

- 文本与图片：ViralZone, SIB Swiss Institute of Bioinformatics
- 许可：[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- 许可原文：<https://viralzone.expasy.org/872#License__amp__Disclaimer>
- 要求：使用图片与文本时注明 ViralZone 为来源；本页每张图下方与页脚均保留署名。

## 覆盖范围

抓取 `/231` 分类树里的 170 个链接，其中 160 份可解析为独立 factsheet
（界级/分组索引页没有正文，已跳过），按层级分布：

- 科级（34）：形态、基因组、基因表达、复制、宿主、生态与病害，以及该科病毒种名单
- 属级（126）：属特异性基因组/复制描述，形态通常沿用科级图
- Baltimore 分组页（`Group I: dsDNA viruses`、`ssDNA Unassigned` 等）
  没有分类学价值，已过滤

上游两处已单独处理：Tospoviridae 在 `/231` 里的旧 id（7103）返回 HTTP 400，
脚本改用现行 id 9764；该页上游物种清单为空（`div#species` 为空），因此种名单
缺失，属级 Orthotospovirus 页仍可查。

ViralZone 自 2020 年起基本停更，物种名单与 ICTV MSL41 命名可能不一致；
`crossref.json` 给出与本地快照的匹配情况，未匹配名单见 `unmatched_species.json`。

## 产物

| 文件 | 说明 |
|---|---|
| `docs/data/viralzone/plant_factsheets.json` | 全部 factsheet（正文、分类、宿主、生态、UniProt 蛋白分组、物种名单、外链） |
| `docs/data/viralzone/name_index.json` | 规范化 taxon 名 → factsheet id，供实体卡片/面包屑深链 |
| `docs/data/viralzone/crossref.json` | 与本地分类/物种库的交叉比对（科/属覆盖、物种名匹配数） |
| `docs/data/viralzone/unmatched_species.json` | ViralZone 物种名在本地库中找不到的清单（按 factsheet 分组） |
| `docs/data/viralzone/images/` | virion / genome SVG、PNG（CC BY 4.0） |

抓取缓存保存在 `data/viralzone/cache/`（已 gitignore，可随时重建）。

## 重建

```bash
# 全量（增量：已缓存的 HTML 不再请求）
python scripts/fetch_viralzone.py --all

# 强制重抓
python scripts/fetch_viralzone.py --all --refresh

# 抽查单页
python scripts/fetch_viralzone.py --ids 109,111

# 校验
python -m pytest tests/test_viralzone.py -q
```

脚本对每个请求默认间隔 0.35 s，失败重试 4 次；图片按文件名去重，已存在则跳过。

## 页面

- 浏览页：`/viralzone/`（`docs/viralzone/index.html`）
- 支持 `?id=111` / `#111` 深链；左侧按 realm / family / genus 分组搜索
- 实体卡片（`docs/lib/entity-card.js`）在物种所属科有 factsheet 时，会显示
  “ViralZone（科名）”按钮，跳到对应条目
- 导航入口：Analysis Tools → ViralZone（`docs/lib/site-nav.js` v4.17）
