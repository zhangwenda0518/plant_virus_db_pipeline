# AI 全页导读（viruspage）

本目录是 `/viruspage/` Overview 里 **AI 全页导读** 的静态数据层。它不是新的 LLM 调用，
而是把已有的 `virus_pages` 结构化数据和已缓存的 AI Summary 重新组织成
“五个模块的导读 + 深链”。

## 产物

```text
docs/data/virus_ai_guides/
  index.json                 4,969 个 slug 的 zh/en 状态（审计/统计；前端直接按 slug 取 guide）
  <slug>.zh.json             中文导读（cached 或 template）
  <slug>.en.json             英文导读（当前全部 template）
```

单个 guide 的结构：

- `status`：`cached`（来自预生成 AI Summary）或 `template`（数据驱动模板）
- `data_version`：数据版本
- `ai`：原 AI Summary 的 model / generated / prompt_ver / quality / sources
- `key_facts`：科、属、基因组、寄主、国家、介体、DPV/EPPO
- `modules`：Overview / Sequence / Dossier / Regulation / Control 的可用性与计数、深链
- `sections`：9 个小节（概览、分类、基因组、寄主/症状、传播/介体、流行/分布、
  检测、防控、研究），每个带 Markdown、模块深链、`has_ai`
- `gaps`：缺 DPV/EPPO/介体/症状/引物或 AI Summary 未生成的提示

## 当前覆盖

- **4,969 个 virus entity** 都有中文 guide 和英文 guide。
- 中文：**329 个 cached**（来自已有 AI Summary）+ **4,640 个 template**。
- 英文：**4,969 个 template**（英文 AI Summary 目前为 0，因此没有 cached）。
- 数据体积约 85 MB。

cached 和 template 的区别：

- `cached`：正文来自预生成 AI Summary，有引用编号和 Sources；质量审计结果会显示在标题旁。
- `template`：只写库内事实（分类、基因组、寄主、国家、介体、检测、防控、文献计数），
  没有 AI 生成的因果解释；用于覆盖 AI Summary 尚未生成的病毒。

## 重建

```bash
# 指定 slug
python scripts/build_virus_ai_guide.py \
  --slugs begomovirus-coheni,tobamovirus-tabaci,potyvirus-yituberosi

# 全库 4,969 个实体：中文模板（已有 AI Summary 的自动变 cached）
python scripts/build_virus_ai_guide.py --all --lang zh

# 全库英文模板
python scripts/build_virus_ai_guide.py --all --lang en
```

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
- 该改动只影响**未来重生成**；现有 329 个 cached 摘要大部分仍是旧 prompt 生成的。
- 本机 Explorer（8050）与 RAG（5002）已可启动；RAG 为 BM25-only，缺少本地 LLM key，
  Explorer 通过 `PVDB_KB_QUERY_URL` 委托生产 RAG 生成。
- 生产 `/explorer/api/virus-summary` 被 nginx 的 `location ~ ^/explorer/(?!...)`
  规则返回 404；生成必须通过本地 `127.0.0.1:8050`。
- 生产 RAG 有 4 次/分钟限流；批量重生成建议 `--workers 1`，并保留 429 重试。

## 边界

- `cached` guide 的正文来自已有 AI Summary，引用审计结果会原样显示在标题旁
  （如 `5 dangling / relevance poor`），不隐藏问题。
- `template` guide 只写库内事实，没有 AI 生成的因果解释；适合 AI Summary 未覆盖的病毒。
- guide 不替代 Sequence / Dossier / Regulation / Control 的结构化表格、序列、图片和法规原文。
- 全库已经有 `template` guide；若要全部升级为 `cached`，需要先批量生成 AI Summary。
  当前已启动 297 个引文审计失败摘要的后台重生成（PID/日志见运行记录），完成后重建 guide。
- 英文 `cached` guide 需要英文 AI Summary；当前为 0，英文 guide 全部是数据模板。
  英文摘要批处理受 4 次/分钟限流，需要单独排期。
