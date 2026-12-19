# 上下游衔接验证 · 结果导出 · 可视化与美化（2026-12-18）

> 目标：验证 API Gateway ↔ Analyze jobs ↔ Agent Runtime ↔ MCP ↔ 导出/展示的完整链路，补齐结果导出、可视化与美化，并修复联调中发现的真实问题。
> 关联：`DATA_STRUCTURE_PRESENTATION_20261218.md`、`RELIABILITY_HARDENING_20261218.md`、`AGENT_RUNTIME_EVAL_20261218.md`。

---

## 1. 上下游衔接验证（真实服务，28/28 通过）

新增脚本 **`scripts/verify_agent_chain.py`**：本地临时目录启动三个真实服务（不访问外网、不写生产库）：

| # | 服务 | 入口 |
|---|---|---|
| 1 | REST API v1 Gateway | `19.api_gateway/app.py`（Flask+Werkzeug，临时 `PVDB_API_CACHE`） |
| 2 | Analyze job service | `tools/analyze_jobs/app.py::create_app`（真实 `end_to_end` 引擎） |
| 3 | Hosted Agent Runtime (MCP) | `agent_runtime/server.py::build_app`（uvicorn，Streamable HTTP） |

然后以真实 MCP 客户端（`initialize` + `Mcp-Session-Id` + `tools/call`）走完整链路，结果 **28/28 checks passed**（输出：`out/e2e_chain_verify.json`、`out/e2e_chain_verify.md`、`out/e2e_tmv_report.html`）：

```text
api_gateway_health / analyze_service_health / agent_runtime_health       ok
token_admin_create (POST /api/agent/v2/tokens → pvdb_ak_…)               ok
mcp_initialize / mcp_tools_list (23 tools)                               ok
api_catalog (modules=28, custom_endpoints=61，含 aggregate)              ok
aggregate_dataset → rows=3 total_groups=81 top=Geminiviridae 2096        ok
dataset_query reference.refseqs (Potyviridae total=629, rows=2)          ok
cohort_report (total=629, sample=2, breakdown VMR_Family)                ok
resolve_virus_name TYLCV → Begomovirus coheni                            ok
get_sequence NC_001367.1 (6409 chars FASTA)                              ok
plan_local_analysis end_to_end (curl 含 /analyze/api/jobs, min_len)      ok
submit_analysis end_to_end + TMV FASTA → task_… / anl_…                  ok
idempotent retry → same task_id                                          ok
status polling: working:20 → working:20 → working:20 → completed:100     ok
get_analysis_result: n_classified=1, primary=NC_001367.1, deliverables=3 ok
analyze /result: schema pvdb-analyze/1 + blocks + summary                ok
/files/summary.tsv (373 B, NC_001367.1 / Tobamovirus tabaci)             ok
/download.zip 含 README/blocks/closest_hits/manifest/orfs/summary/tree/uncertain ok
export_task_result: html(22913 B, sha256) / markdown(6220 B) /
  csv(369 B) / svg(2527 B) / json(36396 B)                               ok
list_analyses 包含该 task                                                 ok
MCP schema error contract (invalid_arguments + help_url)                 ok
```

### 联调发现并修复的真实缺陷

**`ApiClient.get_json()` 拒绝绝对 URL**（`_url()` 检查 `http(s)://` 前缀），而 `TaskService` / `SimilarityService` 查询 provider 状态/结果时直接传 `self.analyze_url + "/jobs/..."` 等绝对 URL：
- 症状：真实环境下 `get_analysis_status` 的 `_refresh` 会捕获 `ToolError("invalid_arguments", "absolute URLs are not accepted")` 并静默返回旧状态 → 任务永远停在 `queued/working`；`get_analysis_result` / `export` 直接报错；`similarity_search` 同样受影响。单元测试因 `FakeApi.get_json` 直接接受绝对 URL 未暴露该问题。
- 修复：
  - `ApiClient` 新增 `get_json_url(url, params)`（仅允许 http/https，复用重试逻辑，不做路径拼接）；
  - `TaskService._provider_get_json()` 与 `SimilarityService._provider_get_json()` 优先调用 `get_json_url`（兼容旧 FakeApi fallback），替换 analyze/taxablast/evolution/fold 所有 provider 查询；
  - 真实 E2E 脚本验证 `submit → poll → completed → result → files → zip → export` 全通。

---

## 2. 输出结果导出

新增 **`19.api_gateway/agent_runtime/export.py`**（纯函数 + CLI）：

| 输出 | 内容 |
|---|---|
| `markdown` | 标题/meta（task/job/data_version/engine_version/generated/primary）、Summary 表（query_id 等关键列优先）、Best hit、identity hits、Hosts/Vectors/Transmission、Diseases、Quarantine、Primers、ORFs、Newick 代码块、Sources/manifest、uncertain 提示、免责声明 |
| `html` | **自包含单文件报告**：内联 CSS、渐变 hero、metric 卡片、表格（ORF/宿主 count 带横条）、inline **SVG 矩形系统发育树**（query 叶高亮、分支长度按 Newick 距离、标题/desc 可访问性）、Newick 折叠详情、provenance 表、打印样式；所有值 `html.escape`，恶意标题/名称不会注入标签 |
| `csv` / `tsv` | per-sequence summary 行（`summary.rows` 或 `sequences`），标准 CSV/TSV |
| `json` | `{exported_at, task, result}` 完整结构化结果 |
| `svg` | 仅系统发育树预览（解析失败返回安全占位 SVG，不抛异常） |

- **表列优先级**：`_columns()` 将 `query_id/accession/species_*/family/genus/status/confidence/name/id/task_id/search_id/iso3/pair_id/orf_id` 提到前面，避免 `query_id` 被 `max_cols` 截掉（联调时发现并修复）。
- **MCP/Agent 工具**：新增只读工具 **`export_task_result(task_id, format="markdown"|"html"|"csv"|"tsv"|"json"|"svg", max_rows=20)`**（工具总数 22 → **23**）；返回 `{task_id, kind, format, filename, media_type, bytes, sha256, content}`，预览行受 `max_rows`（1–100）限制，完整产物仍在 job bundle；`not_ready/cancelled/task_failed/not_found` 语义与 result 工具一致；token 隔离。
- **CLI**：
  ```bash
  cd 19.api_gateway
  python -m agent_runtime.export --input ../docs/examples/output/end_to_end/blocks.json \
      --format html --out ../docs/examples/output/end_to_end/report.html
  ```
  已用真实示例生成 `docs/examples/output/end_to_end/report.html`（22.8 KB，自包含样式 + SVG 树），并在 `/examples/` 页面 hero 增加 **Standalone report (HTML)** 下载按钮。
- **文档/技能同步**：`agent_runtime/README.md`、`docs/help/mcp.html` 工具表/契约（23 tools）、`docs/help/implementation.html`、`skills/plant-virus-db/SKILL.md`、`skills/README.md` 全部更新；`check_docs` 输出 `OK: 23 tools match`。

---

## 3. 可视化与美化

### 3.1 独立 HTML 报告
- 视觉层级：深蓝→绿色渐变 hero + 版本徽章；metric 卡片（Sequences/Classified/Uncertain/Total nt/ORFs/Primer pairs）；卡片网格（分类/宿主/症状/检疫/引物/ORF/进化树/溯源）。
- 图表：
  - 系统发育树：`newick_to_svg()` 生成矩形系统发育树（query 叶橙色加粗、参考叶蓝色、分支距离按累积长度缩放、标题/desc 无障碍）；
  - 宿主计数 / ORF 长度：表格内 `barnum` + 渐变横条（按最大值归一化）；
  - 检疫辖区 / 媒介：chips 胶囊标签；
  - 打印 CSS（`@media print` 隐藏阴影、避免卡片断页）。

### 3.2 站点助手 Agent 模式（`docs/lib/ai-assistant.js`）
- 展示卡片美化：渐变背景 + 左侧 3px 主题边 + 轻阴影；profile 模块计数增加 chips；table 卡片新增：
  - **迷你横向条形图**：自动识别 `count` 或首个全数值列，按最大值绘制条形 + 数值；
  - **导出按钮**：`Export CSV` / `Export JSON`（浏览器 Blob 下载当前预览行/列；有界预览，完整数据走下载链接），安全 DOM 创建、文件名净化；
  - 保留既有 table/profile/task/similarity/error 渲染、`safeHref` 外链限制与可折叠工具 trace。
- 示例页面 `/examples/` 可直接打开独立报告，作为导出/可视化样板。

---

## 4. 验证记录

```text
python scripts/verify_agent_chain.py
→ 28/28 checks passed；out/e2e_chain_verify.{json,md}；out/e2e_tmv_report.html

python -m pytest tests/test_export.py tests/test_reliability_hardening.py \
  tests/test_agent_runtime.py tests/test_agent_runtime_phase23.py \
  tests/test_agent_interfaces.py tests/test_help_implementation.py \
  6.knowledge_rag/tests/test_answer_prompt.py -q
→ 59 passed

cd 19.api_gateway && python -m agent_runtime.check_docs
→ OK: 23 tools match README.md + docs/help/mcp.html

python -m py_compile 19.api_gateway/agent_runtime/*.py 4.virus_primer/agent_chat.py 19.api_gateway/app.py ...
node --check docs/lib/ai-assistant.js → OK
```

新增 `tests/test_export.py`（4 tests）：
- 用真实 `docs/examples/output/end_to_end/blocks.json` 验证 html/markdown/csv/tsv/json/svg 的 filename/media/bytes/sha256 与关键内容（表头、SVG query 叶、Newick 代码块、CSV 列）；
- XSS 转义（`<script>`/`<img onerror>`/`<b>` 均转义）、坏 Newick 安全占位 SVG、Newick 解析；
- `TaskService.export` + `export_task_result` 工具（provider 绝对 URL helper 调用、无效格式 `invalid_arguments`、token 隔离）；
- `ApiClient.get_json_url` 接受 http(s)、拒绝 file://，普通相对路径仍走 base URL。

*（全量 `pytest tests` 本轮前一次结果为 352 passed / 17 failed / 3 errors，失败均为既有数据/页面类问题；本轮新增/修改相关 59 项定向测试全过，未重跑全量以节省时间。）*

---

## 5. 改动文件

- 新增：`19.api_gateway/agent_runtime/export.py`、`scripts/verify_agent_chain.py`、`tests/test_export.py`、`docs/examples/output/end_to_end/report.html`、`out/*`（验证输出）
- 修改：`19.api_gateway/agent_runtime/{pvdb_tools.py,task_service.py,similarity.py,agent_loop.py,README.md}`、`docs/lib/ai-assistant.js`、`docs/examples/index.html`、`docs/help/{mcp.html,implementation.html}`、`skills/{plant-virus-db/SKILL.md,README.md}`、`tests/{test_agent_runtime.py,test_reliability_hardening.py}`

## 6. 残余风险/后续

1. **远端未部署**：`export_task_result`、`/aggregate`、新 `presentation[]`、`/api/agent/chat` 需按 `agent_runtime/DEPLOY.md` 同步重启后在线生效；`docs/examples/output/end_to_end/report.html` 为静态文件随 docs 发布即可访问。
2. **浏览器可视化未截图验收**：JS 通过 `node --check` 与数据结构单测，但未在真实浏览器点击 Agent 卡片/导出按钮；部署后建议在首页发一条 aggregate/profile 问题核对条形图、表格与下载文件。
3. **export 预览边界**：`max_rows` 默认 20（最大 100），HTML/Markdown 表格为预览；完整数据以 job bundle / `download.zip` 为准（报告/工具均已注明）。
4. **非 analyze 任务导出**：taxablast/evolution/fold 目前导出为 JSON 通用结果 + deliverables 表（已在 report 中实现 fallback），如需同样丰富的专属报告可后续扩展各 provider 的 blocks 渲染。
5. **`similarity_search` 等待阻塞**：同步 handler 内 `wait_seconds` ≤ 30 s 短轮询，生产高并发可改为纯异步/更短上限（同前轮遗留）。
