# PVDB 数据结构与数据呈现优化（2026-12-18）

> 目标：围绕 MCP / AI / API / skills 统一并优化**结果数据结构**与**呈现方式**，让模型、API 客户端、CLI 与浏览器看到同一份可靠、可读、可追溯的数据。
> 前置：[RELIABILITY_HARDENING_20261218.md](RELIABILITY_HARDENING_20261218.md)、[AGENT_RUNTIME_EVAL_20261218.md](AGENT_RUNTIME_EVAL_20261218.md)。

---

## 1. 数据结构优化

### 1.1 Agent 工具结果新增 `presentation[]` 展示描述符（向后兼容）

在现有 envelope（`tool/data/provenance/limits/notes`）与 `steps[].evidence` 之外，`AgentLoop` 为每个工具结果生成**紧凑展示描述符**并随 `/api/agent/chat` 返回；不改变 MCP/REST 原有字段，外部客户端可忽略。

新增字段：
- `steps[i].display`：该次工具调用的展示描述符；
- 顶层 `presentation[]`：`{"step","tool", ...display}` 列表；
- 每项带 `type` 与（有信封时）`snapshot`（来自 `provenance.snapshot.checked_on`）。

| `type` | 触发数据形态 | 字段 |
|---|---|---|
| `table` | `data` 是 `{"meta", "data":[...]}`（`dataset_query` / `aggregate_dataset` / `cohort_report` / REST 行结果） | `dataset`, `total`（`meta.total` 或 `meta.total_groups`）, `returned`, `columns`（首行前 10 列）, `rows`（最多 5 行，单元格截断到 120 字符）, `notes`（`meta.notes` / envelope `notes` 前 3 条）, `snapshot` |
| `profile` | `virus_profile` / `virus360` 响应（含 `canonical` 或 `sections`） | `name`, `sections{module: count}`（从 `records/count/total/n/samples/items` 推导）, `coverage`（前 10 项）, `snapshot` |
| `task` | 含 `task_id`（`submit_analysis`/`submit_task`/`get_analysis_status`/`get_analysis_result`/`reply_analysis`/`cancel_analysis`） | `task_id`, `status`, `job_id`, `progress`, `message`, `result_url`, `download_url`, `result_page`, `snapshot` |
| `similarity` | 含 `search_id`（`similarity_search`/`get_similarity_result`） | `search_id`, `status`, `outcome`, `count`（未 done 为 `null`）, `hits`（最多 5 条：query/subject/pident/evalue/segment_name + lineage 展平为 `A › B › C`）, `snapshot` |
| `error` | envelope `error` | `code`, `message`（≤240 字符） |
| `object` / `list` / `text` / `raw` | 其他结果 | `keys`/`preview`/`chars`/`count` 等受限预览 |

约束：预览不复制完整 payload（最多 5 行 / 300 字符），完整结果仍在 envelope 文本中供模型推理；`_build_display` 永不抛异常，解析失败回退 `raw`。`agent_chat.py` 响应新增 `presentation`，与 `tool_calls`/`tool_errors`/`evidence` 一起返回。

**示例**：
```json
{
  "ok": true, "answer": "...", "stopped": "final",
  "tool_calls": 1, "tool_errors": 0,
  "evidence": [{"step": 1, "tool": "aggregate_dataset", "snapshot": "2026-12-07", "truncated": false}],
  "presentation": [{
    "step": 1, "tool": "aggregate_dataset", "type": "table",
    "dataset": "reference.refseqs", "total": 81, "returned": 5,
    "columns": ["VMR_Family", "count"],
    "rows": [{"VMR_Family": "Geminiviridae", "count": 2096}],
    "notes": [], "snapshot": "2026-12-07"
  }]
}
```

### 1.2 REST aggregate 响应补充 `meta.columns`

`GET /api/v1/<module>/<name>/aggregate` 的 `meta` 新增：
```json
{"module":"reference","dataset":"reference.refseqs","group_by":["VMR_Family"],
 "columns":["VMR_Family","count"],"total_groups":81,"returned":3}
```
便于表格渲染器/LLM 直接拿到列顺序（`group_by` 各维 + `count`），无需猜测。

### 1.3 Skills 文档明确“响应形态 → 呈现方式”

- `skills/plant-virus-db/SKILL.md` 新增 **Response shapes and how to present them** 表：分页行 / aggregate / virus_profile / envelope / task / similarity / error 各自的识别特征与建议呈现（表格列、计数+快照日期、截断/忽略过滤/错误作为 caveat、任务只认 `completed`、相似命中是相似性证据非分类）。
- `skills/plant-virus-workflow/SKILL.md` 新增 **Presenting results (all workflows)**：多行结果用 Markdown 表（≤6 列）、先 `aggregate_dataset`/`cohort_report` 再翻页、不粘贴原始 JSON 信封、任务/相似性展示状态与链接。
- `docs/help/mcp.html` 的 `/api/agent/chat` 示例更新为含 `presentation[]` 与 `display` 说明。

---

## 2. 数据呈现优化（浏览器助手）

`docs/lib/ai-assistant.js` 的 Agent 模式新增 `renderAgentPresentation()`，使用安全 DOM API（`textContent`，不使用不可信 HTML），仅允许站内/`http(s)` 链接经 `safeHref`：

- **table**：卡片头 `Table · <dataset> · total N · shown M · snapshot YYYY-MM-DD` + 实际 HTML 表格（列取 `columns`，最多 5 行，单元格 `title` 悬浮显示全文，过长自动省略号）+ `notes` 提示行（如 ignored filter/truncated）。
- **profile**：卡片头 `Virus profile · <canonical> · snapshot` + `taxonomy: 1 · hosts: 126 · papers: 96 …` 模块计数摘要。
- **task**：`Task · status · snapshot`，显示 `task_id`/`job_id`/`progress`/`message`，并把 `result_url`/`download_url`/`result_page` 渲染为可点击链接。
- **similarity**：`Similarity search · status/outcome · hits N · snapshot`，命中表格（query / subject / pident / evalue / lineage 展平）。
- **error**：`Tool error · code` + message（也不影响原有的可折叠工具步骤 trace）。
- 原有回答 Markdown、确认卡片（`confirmation_required` + Run pending calls）、`evidence[]`/`steps[]` 展示保持；`presentation` 为空时不渲染额外卡片。

CSS 新增 `.pvai-pres-card/.pvai-pres-head/.pvai-pres-meta/.pvai-pres-table/.pvai-pres-note/.pvai-pres-link`（在既有注入样式表内，保持窄面板下横向滚动、单元格 nowrap+ellipsis）。

---

## 3. 验证记录

```text
python -m pytest tests/test_reliability_hardening.py tests/test_agent_runtime.py \
  tests/test_agent_runtime_phase23.py tests/test_agent_interfaces.py \
  tests/test_help_implementation.py 6.knowledge_rag/tests/test_answer_prompt.py -q
→ 55 passed
```

新增/更新测试：
- `tests/test_reliability_hardening.py::test_agent_loop_presentation_descriptors`：构造 table/profile/task/similarity 四类工具，断言 `presentation[]` 类型、`total/returned/columns/rows`、120 字符截断省略号、`notes`、`snapshot`、`profile.sections`、`task` 字段与页面链接、`similarity.hits` 字段；每个 step 含 `display`。
- 既有 13 项可靠性测试继续通过（含 registry 22 工具合约、DeepSeek/API 重试、幂等冲突、similarity failed、skills/CLI、prompt 注入防护、docs 同步）。

其他检查：
```text
python -m py_compile 19.api_gateway/agent_runtime/*.py 4.virus_primer/agent_chat.py 19.api_gateway/app.py ... → OK
node --check docs/lib/ai-assistant.js → OK
cd 19.api_gateway && python -m agent_runtime.check_docs
→ OK: 22 tools match README.md + docs/help/mcp.html
```

---

## 4. 改动文件

- 数据/展示描述符：`19.api_gateway/agent_runtime/agent_loop.py`（`_short_value`、`_build_display`、step `display`、顶层 `presentation`、lineage 展平）
- 接口：`4.virus_primer/agent_chat.py`（响应 `presentation`）、`19.api_gateway/app.py`（aggregate `meta.columns`）
- 前端：`docs/lib/ai-assistant.js`（Agent 展示卡片/表格 CSS + `renderAgentPresentation` + `sendAgent` 接入）
- 文档/技能：`skills/plant-virus-db/SKILL.md`、`skills/plant-virus-workflow/SKILL.md`、`docs/help/mcp.html`
- 测试：`tests/test_reliability_hardening.py`
- 报告：本文件

---

## 5. 残余风险 / 后续

1. 新展示卡片仅通过 `node --check` 与数据结构单测验证，**未做真实浏览器点击回归**（Playwright 环境未运行）；部署到 `/api/agent/chat` 后应在 `/`, `/taxa/`, `/virus/...` 的浮动助手各发一条会触发 `dataset_query`/`virus_profile` 的问题做截图验收。
2. 远端服务器仍未部署：新字段 `presentation[]`/`meta.columns` 需随 `agent_runtime`、`4.virus_primer`、`19.api_gateway` 同步并重启服务后生效；旧客户端会忽略新增字段，无破坏性。
3. 展示描述符故意只保留前 5 行/截断文本；需要完整表格时用户应通过 `dataset_query`/REST 拿完整数据或下载链接；前端卡片不替代完整结果页。
4. 本地 `mcp_server.py` 仍返回原始 API payload（未套 envelope/`presentation`）；如需统一展示层，可后续将本地工具委托 `agent_runtime.registry`（需同步 examples/测试）。
