# AI 全页导读（viruspage）

本目录是 `/viruspage/` Overview 里 **AI 全页导读** 的静态数据层。它不是新的 LLM 调用，
而是把已有的 `virus_pages` 结构化数据和已缓存的 AI Summary 重新组织成
“五个模块的导读 + 深链”。

## 产物

```text
docs/data/virus_ai_guides/
  index.json                 5,512 个物种 slug 的 zh/en 状态（审计/统计；前端直接按 slug 取 guide）
  <slug>.zh.json             中文导读（cached 或 template）
  <slug>.en.json             英文导读（由中文 v7 摘要翻译，cached 或 template）
```

单个 guide 的结构：

- `status`：`cached`（来自预生成 AI Summary）或 `template`（数据驱动模板）
- `data_version`：数据版本
- `ai`：原 AI Summary 的 model / generated / prompt_ver / quality / sources；
  英文 guide 另有 `translated_from` / `translation_engine`
- `key_facts`：科、属、基因组、寄主、国家、介体、DPV/EPPO
- `modules`：Overview / Sequence / Dossier / Regulation / Control 的可用性与计数、深链
- `sections`：9 个小节（概览、分类、基因组、寄主/症状、传播/介体、流行/分布、
  检测、防控、研究），每个带 Markdown、模块深链、`has_ai`
- `gaps`：缺 DPV/EPPO/介体/症状/引物或 AI Summary 未生成的提示

## 当前覆盖

- **5,512 个实际物种**都有中文 guide 和英文 guide（页面索引已从 4,966 扩到 5,512）。
- 中文：**5,131 个 cached**（v7 AI Summary）+ **381 个 template**。
- 英文：**5,131 个 cached**（中文 v7 摘要经生产 DeepSeek 翻译）+ **381 个 template**。
- 552 个新增物种中：**175 个已生成 AI Summary 并翻译**；剩余 377 个新增物种保留
  结构化/分类模板——其中 177 个零记录物种本来就没有可综述证据，另有 200 个数据页
  尚未排队生成。另有 4 个旧库冷门实体也是 template。
- 6 个非物种旧页（3 个高等级误记录 + 3 个序列衍生重复 slug）保留页面文件兼容旧 URL，
  但已从物种索引、guide 索引和搜索别名中移除。
- 页面 bundle 在 `docs/data/virus_pages/`（gitignored 镜像；本机指向
  `/c/pvdb_mirror/virus_pages`），仓库提交的是 guide 与 `virus_directory.json`；
  部署时需同步该镜像目录。
- 数据体积约 262 MB（中英 guide 合计）；`virus_pages` 镜像另约 73 MB。

cached 和 template 的区别：

- `cached`：正文来自预生成 AI Summary（英文为中文摘要的逐篇翻译），有引用编号和
  Sources；质量审计结果会显示在标题旁。
- `template`：只写库内事实（分类、基因组、寄主、国家、介体、检测、防控、文献计数），
  没有 AI 生成的因果解释；用于覆盖 AI Summary 尚未生成的病毒。

## 重建

```bash
# 指定 slug
python scripts/build_virus_ai_guide.py \
  --slugs begomovirus-coheni,tobamovirus-tabaci,potyvirus-yituberosi

# 全库 5,512 个物种：中文（已有 AI Summary 的自动变 cached）
python scripts/build_virus_ai_guide.py --all --lang zh

# 全库英文：读取 <slug>.en.json（不存在时回退 template）
python scripts/build_virus_ai_guide.py --all --lang en
```

### 中文 → 英文翻译

英文 guide 不重复跑 RAG，而是把中文 v7 摘要逐篇翻译，保留标题、表格、`[n]` 与 `[E#]`：

```bash
# 在 RAG 服务器上运行（密钥只从 env 文件读取，不写仓库）
python 40.virus_profiles/translate_ai_summaries.py --all --workers 10 \
  --input /opt/plant_virus_db/ai_translate/zh \
  --output /opt/plant_virus_db/ai_translate/en \
  --env-file /opt/plant_virus_db/.env
```

- 输出 `<slug>.en.json`，`translation.source_sha256` 记录中文源哈希；重复运行只翻新增/变更。
- 原始英文摘要保存在生成机的 `docs/data/virus_ai_summaries/`（gitignored）；仓库提交的是
  guide 与来源。若要让页面下方 AI Summary 详情也显示英文，需要把该目录同步到部署机。
- `translation.qa` 记录源/译文的标题数、引文数、证据标记数，便于批量审计。
- `finish_reason=length` 时自动二分重译，避免长摘要被输出上限截断。
- 生产 RAG 的 `/query` 会把长文压缩成 4 节，**不能**当逐字翻译器；这里直连同一模型端点。

## 前端

- `/viruspage/` Overview → AI Summary 区块顶部 → `#ai-guide`
- 前端按 slug 直接取 `<slug>.<lang>.json`，不读 685 KB 的 `index.json`；
  `index.json` 只用于审计/统计
- 语言跟随 AI Summary 语言选择：`zh` / `en`；英文缺失时回退中文
- 模块卡和小节链接直接进入 `?v=` / `sequence.html` / `dossier.html` /
  `regulation.html` / `control.html` 的对应 anchor
- **详细 AI Summary 默认折叠**为 `#ai-detail`；点击导读里的 `[n]` 会自动展开
- 引用编号 `[n]` 对应下方 AI Summary 的 Sources；guide 本身不重复列来源

## 社区修订与历史版本（Git/PR）

- 修改不直接写 `docs/data/virus_ai_guides/`，而是写 `content/overlays/<slug>.<lang>.json`。
- 每个修改走 Git 分支 + PR；审核清单见
  `content/overlays/README.md` 和 `.github/pull_request_template.md`。
- 合并后重新运行 guide 构建；overlay 会覆盖对应小节，页面显示“社区修订（已审核/待审核）”。
- `python scripts/build_content_history.py` 从 `git log` 生成
  `docs/data/content_history/`；`/history/?page=<slug>` 查看版本、作者、commit、diff 和旧版快照。
- 页面上的“历史版本 / 建议修改 / 如何修订”链接分别指向本地历史页、GitHub issue 和
  `content/overlays/README.md`。

## 长文策略

- Explorer 的 prompt 已升级为 **证据驱动长度**：不设硬上限；证据充分的病毒通常
  2,000–4,000 中文字，证据少则 600–1,200 字；禁止凑字数，必须覆盖 8 节。
- 旧库 4,966 篇中文摘要已按 v7 prompt 重新生成；英文由这些中文摘要逐篇翻译，
  不再单独跑英文 RAG。新增 552 个物种中，175 个有序列/强数据证据的实体继续生成 v7
  摘要并翻译；其余零记录或未排队实体只做 taxonomy/结构化模板。
- 下一轮基线建议改为**英文先生成、再翻译中文**：源数据库与证据以英文为主，英文直出
  可减少一次转译；本轮旧库保留中文 v7 + 英文翻译，新增物种按同一管线补齐。
- 本机 Explorer（8050）与 RAG（5002）可启动；本地 RAG 为 BM25-only 且无 LLM key，
  Explorer 通过 `PVDB_KB_QUERY_URL` 委托生产 RAG 生成。
- 生产 `/explorer/api/virus-summary` 被 nginx 的 `location ~ ^/explorer/(?!...)`
  规则返回 404；生成必须通过本地 `127.0.0.1:8050`。
- 生产 `/knowledge/query` 的 nginx 限流为 **30 r/min，burst 5**；批量生成保留 429 重试，
  不要用高并发硬顶。

## 边界

- `cached` guide 的正文来自已有 AI Summary，引用审计结果会原样显示在标题旁
  （如 `5 dangling / relevance poor`），不隐藏问题。
- `template` guide 只写库内事实，没有 AI 生成的因果解释；适合 AI Summary 未覆盖的病毒。
- guide 不替代 Sequence / Dossier / Regulation / Control 的结构化表格、序列、图片和法规原文。
- 全库已有 5,131 个 `cached` guide；其余 381 个 `template` 主要是 177 个零记录物种
  （只有分类事实，生成不出可用综述）、200 个未排队数据页和 4 个旧库冷门实体。
- 英文 `cached` guide 来自中文 v7 摘要的逐篇翻译，不是独立英文 RAG；翻译来源和
  QA 计数写在 `translation` 字段，便于追溯和增量重译。
- 英文为机器翻译，保留源摘要的引文与数字；正式发表级英文仍建议人工抽检专名与术语。
