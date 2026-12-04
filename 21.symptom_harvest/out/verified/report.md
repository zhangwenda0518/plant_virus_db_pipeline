# 症状描述：可核对版报告

这一版只保留**能逐字回到原文**的句子。上一版有 4,012 条症状来自搜索侧返回的
`snippet` / `summary`（其中约 27% 是搜索服务生成的摘要，属改写甚至杜撰），
既不能逐字核对、也无法证明说的是那种病毒，已整批撤出库并隔离到
`out/verified/quarantine_deepseek.jsonl`。

## 总量

| 指标 | 数值 |
| --- | --- |
| 待补病毒数（crosswalk 缺失） | 4688 |
| patch 卡片数（有可核对证据的病毒） | **516**（11.0%）|
| 实际写进 `docs/data/symptom_table.json` 的病毒 | **506**（98.1%）|
| 因去重/无标签未落库 | 10（4 条同名碰撞 + 6 条无中文症状标签，逐条见 `patch_skipped.json`）|
| 症状句总数 | 749 |
| 中位句数/病毒 | 1 |
| 能抽出中文症状标签 | 510 |
| 表行数变化 | 3,818 → **4,324**（+506）|

> 早期版本这一行只写「有可核对症状的病毒 516」，而表里只有 506 行，报表与表恒差 10。
> 现在把两个数分开：516 是**有证据**的病毒数，506 是**落库**的行数，差值有逐条台账。

## 证据分级（数字=病毒数，一个病毒只计最高级）

| 级别 | 含义 | 怎么核对 | 病毒数 |
| --- | --- | --- | --- |
| A_pdf | 本地论文 PDF 第 N 页的原文句子，病毒名在同页 ±450 字内 | 翻到该 PDF 那一页 | 87 |
| A_epmc | EuropePMC 开放全文 XML 正文，句子逐字含病毒名 | 点开 PMC 全文 | 3 |
| B_web_high | 网页正文，句子本身点名该病毒 | 点开链接，Ctrl-F 那句话 | 30 |
| C_web_ctx | 网页正文，病毒名在句子前后 500 字内 | 点开链接，附近段落能看到病毒名 | 306 |
| C_web_page | 网页正文，病毒名出现在该页标题/首段 | 点开链接，标题即点名 | 90 |

> B 级最硬：句子自己就把病毒名说出来了。C 级是「同一页面/同一段落在讲这个病毒」，
> 归属靠上下文，比 B 弱一档，但句子本身仍是原文、可逐字搜索。

## 来源

| 站点 | 句数 |
| --- | --- |
| www.sciencedirect.com | 128 |
| local_pdf | 114 |
| agris.fao.org | 63 |
| link.springer.com | 37 |
| www.frontiersin.org | 30 |
| www.ndrs.org.uk | 28 |
| www.apsnet.org | 27 |
| www.proquest.com | 22 |
| journals.plos.org | 19 |
| zenodo.org | 18 |
| www.scielo.br | 17 |
| assets-eu.researchsquare.com | 16 |

## 怎么核对（给编辑/审稿人的操作）

1. 打开 `out/verified/review.html`（60 条随机抽样，每条带链接或 PDF 页码）；
2. 点链接 → 页面里 Ctrl-F 搜这句英文 → 看是否逐字一致、前后是否在讲该病毒；
3. 全量：`out/verified/verified.jsonl`（`symptom_sentences` + `evidence`）；
4. 被撤掉的 4,012 条：`out/verified/quarantine_deepseek.jsonl`。

## 为什么「文字好拿、图片难拿」

- 症状是文本：HTML/PDF 能打开，句子就在里面，可以逐字切出来核对。
- 图片是二进制端点，按站点分化，不是一律封锁：
  - 通：PLOS（`figure/image?id=<fid>&size=inline`）、Frontiers（`/files/Articles/<内部id>/xml-images/*.webp`）、
    ScienceDirect 插图 CDN（`ars.els-cdn.com/content/image/1-s2.0-XXXX-gr1.jpg` 200/76KB）、RHS 资源图（200/143KB）。
  - 不通：PMC `/bin/*.jpg` 404、EuropePMC 图片 403、APS / Wiley 插图 403、
    代理站（wsrv、images.weserv、corsproxy、allorigins）全部 403/超时。
- 所以图片走两条路：本地 3,799 篇论文 PDF 的内嵌图（84 张 / 66 病毒）
  + PLOS/Frontiers 的 CC BY 在线图（45 张 / 41 病毒）。

## 图片这一轮的实际增量

| 文件 | 行数 | 不同病毒数 |
| --- | --- | --- |
| `unified_gallery` 基线 | 2,975 | 694 |
| + 本地 PDF 抽图 `pdf_sym` | 3,059 | 760 |
| + OA 期刊图 `oa_photo` | **3,104** | **800** |

> OA 抓下来过 1,117 条候选、1,117 行里通过了图像质量闸的有 652 条，但**归属**能站住的只剩 45 张：
> 一篇文章常被多个查询命中，同一张 Alfalfa 图曾被挂到 17 个病毒头上。现在的规则是
> 「该文章只有这一个待补病毒」或「标题/图注点名了它」，同时挡掉真菌/细菌论文的地图、
> 进化树、电泳图。宁可少，不能再错。

## 还缺什么

- 文字：越往后越冷门。检索能返回页面，但页面是付费墙 / JS 渲染 / 纯列表页，抓不到正文，
  约占三到四成；剩下的病毒文献里可能确实不存在症状描述。
- 图片：覆盖率天花板明显低于文字；付费墙期刊的插图就算拿到了版权也不便直接再分发。
