# Wikipedia 补充层（科 / 属 / 种）

本目录是 `/taxa` 页面 Wikipedia 页签的静态数据层。内容抓取自英文维基百科，
按 **CC BY-SA 4.0** 使用；页面上必须保留署名、原始修订链接和抓取日期。

## 产物

```text
docs/data/taxa/wiki/
  index.json              分类单元 → 页面映射；页面级摘要/节数/表数/图数/引用数
  pages/<pageid>.json     单页清洗后的正文、infobox、图片、引用
  media/<pageid>/*        本地化图片（缩略图）
  missing.json            没有对应 Wikipedia 页面的科/属
  missing_species.json    没有对应 Wikipedia 页面的种
```

`index.json` 的关键字段：

- `taxa["family/<slug>"]` / `taxa["genus/<slug>"]` / `taxa["species/<slug>"]`：
  `pageid`、`name`、`rank`、`title`、`url`、`match`、`page_kind`。
- `pages["<pageid>"]`：`title`、`url`、`file`、`summary`、`sections`、`images`、
  `references`、`tables`、`page_kind`、`revid`、`thumbnail`。

## 当前批次

科 / 属：

- 范围：81 科 + 215 属；其中 **46 科 + 112 属 = 158 个分类单元**有 Wikipedia 页面。
- 唯一词条：146 个（部分属重定向到科/代表种，例如 `Amalgavirus → Amalgaviridae`）。
- 无页面：118 个分类单元（`missing.json`），主要是新科、未分类/暂定组和冷门属。

种：

- 范围：全部 **5,512 个实际种**（5,517 条种级记录中另有 5 条是纲/科级误录：
  Alsuviricetes、Bunyaviricetes、Partitiviridae、Phenuiviridae、Astroviridae）。
- 有 Wikipedia 页面：**383 个种**（审计后）；其中 DPV/EPPO 种 375 个、
  既无 DPV 也无 EPPO 的 gap 种 8 个；唯一词条 459 个（含科属共享页）。
- 无页面：**5,129 个种**（`missing_species.json`）。
- 覆盖率：DPV 215/318（67.6%）；EPPO 373/1,711（21.8%）；
  无 DPV/EPPO 的 gap 种 8/3,801（0.2%）。
- 匹配方式：NCBI 名 285、ICTV 名 33、异名/俗名 32、NCBI 变体 25、
  去株系后缀 6、ICTV 变体 2；**不使用纯缩写匹配**（缩写会撞机场、道路、无关病毒）。
- 词条层级：种级 328、属级 33、病害/其他 22；属级/病害页会在页面顶部提示。
- 种级页面中 61 个只有 ≤1 个正文小节、39 个没有参考文献；前端显示“短条目”徽章和提示。
- 数据体积：约 61 MB（459 个页面 + 308 个本地图片引用）。

浏览器 QA：

- 科/属：157/158 页签加载通过；1 个瞬时超时（`Vitivirus`，重试正常）。
- 种级全量：**383/383 页签加载通过**；0 个媒体 404、0 个坏图、0 个 JS 错误；
  2,921 条引用、227 个图片实例、64 张正文表格。
- 无页面种（如 `Abutilon Brazil virus`）不会显示 Wikipedia 页签。
- 原有 ViralZone 404（Benyviridae / Benyvirus / Partitiviridae）已修复：
  SVG 内嵌的裸文件名位图未镜像，内联后相对路径落到 `/taxa/`；现在只移除这类
  相对 `<image>` 引用，SVG 主体仍正常渲染。

## 重建

```bash
# 全量科 + 属（默认读取 Windows IE 代理；没有代理时用 --proxy none）
python scripts/fetch_wikipedia_taxa.py --ranks family,genus

# 只跑指定分类单元（调试用）
python scripts/fetch_wikipedia_taxa.py --ranks family,genus \
  --only Alphaflexiviridae,Geminiviridae,Begomovirus,Potyvirus,Tobamovirus \
  --max-images 3 --refresh

# 只补缺失页面（默认缓存命中就跳过）
python scripts/fetch_wikipedia_taxa.py --ranks family,genus --sleep 0.3

# 种级：有 DPV 或 EPPO 的种（ICTV/NCBI/异名/去株系后缀；不用纯缩写）
python scripts/fetch_wikipedia_species.py --scope both

# 只跑 DPV 种 / 只跑 EPPO 种
python scripts/fetch_wikipedia_species.py --scope dpv
python scripts/fetch_wikipedia_species.py --scope eppo

# 既无 DPV 也无 EPPO 的 gap 种 / 全部种
python scripts/fetch_wikipedia_species.py --scope gap
python scripts/fetch_wikipedia_species.py --scope all

# 审计种级错配（先 dry-run，确认后 --apply）
python scripts/audit_wikipedia_species.py
python scripts/audit_wikipedia_species.py --apply
```

说明：

- 维基媒体 API 要求可识别的 User-Agent；脚本已内置。
- 本机通过深信服代理 `127.0.0.1:17891` 访问；脚本默认从 Windows 注册表读取
  `ProxyServer`，也支持 `--proxy http://host:port` / `--proxy none`。
- 生产服务器没有该代理，**不要在线上运行时抓取**；只部署静态 JSON。
- 抓取按 `action=parse` 取完整 HTML，保留正文、表格、图注、参考文献和 infobox。
- 清洗采用白名单：去掉 navbox、编辑链接、脚本、行内样式；保留
  `table` / `figure` / `sup.reference` / `ol.references`；图片下载到本地并改写路径。
- 图片过滤：小于 40×40 或小于 1.5 KB 的图标不保留；每页最多 6 张（默认 4）。
- 多对一：一个词条可能覆盖多个分类单元（如 `Amalgaviridae` 同时服务科和属），
  页面会显示“该 Wikipedia 词条同时覆盖：…”。
- `page_kind` 用来识别词条层级：属页被种引用、种页被属引用、病害页/俗名页都会在
  页面顶部提示；匹配依据（ICTV 名 / NCBI 名 / 异名 / 去株系后缀）也会显示。
- 种级审计会删掉“宿主植物、机场、列表页、只有科页”等明显错配；只保留有病毒/病害
  证据的页面。审计前的索引备份为 `index.json.bak_before_species_audit`。

## 许可与引用

- 文本：Wikipedia contributors，CC BY-SA 4.0，
  <https://creativecommons.org/licenses/by-sa/4.0/>。
- 页面署名格式见前端 `wiki-attrib`：作者、词条名、抓取日期、原始修订链接，
  并注明本站进行了删减、排版和图片本地化。
- 图片：来自 Wikimedia Commons / Wikipedia，逐图保留原始 URL 于页面 JSON 的
  `images[].source`；如需对外分发图片，应逐图核对许可。
- 维基内容是社区编辑，分类以 ICTV 为准；与 ICTV / DPV / EPPO 冲突时以后者为准。
