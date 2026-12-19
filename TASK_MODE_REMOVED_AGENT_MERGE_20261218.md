# 删除 Task 模式 · 能力并入 Agent（2026-12-18）

## 1. 前端变更（`docs/lib/ai-assistant.js`）
- 删除顶栏 **Task** 按钮、`taskMode` 状态、`setTaskMode`、`sendTask`、计划卡/运行按钮（`addPlanCard` / `runPlan` / `formatPlanResult` / `planResultLinks` / `showPlanResult` / research trace 渲染）等整套 Task UI 代码。
- 保留 **Auto / Site / Deep** 与 **Agent** 开关；Agent 成为唯一任务工作模式：
  - 只读工具自动执行；
  - 副作用工具（提交/设计/鉴定/取消/回复）先显示 `confirmation_required` 确认卡，再 `confirm_mutating:true` 重发；
  - Auto 模式下识别到原 Task 类意图（导出/鉴定/分类/任务状态等）自动切换并路由到 Agent。
- Agent placeholder / 提示文案改为覆盖原 Task 场景（查病毒、查数据集、设计引物、鉴定 FASTA、提交/导出任务）。
- 旧 `/api/agent/plan|run` 后端未删除，仅作为无 LLM 的兼容/benchmark HTTP API 保留（`22.agent_benchmark --mode agent` 仍依赖）。

## 2. Agent 工具补充（31 → 36）
将原 Task 专属能力做成 Agent 工具（托管 MCP 与站内 Agent 共用）：

| Tool | Read-only | 对应原 Task 能力 / 说明 |
|---|---|---|
| `knowledge_query` | yes | 原 knowledge_query / research：调用知识库 RAG（`/query`），返回 answer + citation sources + route；可 `deep=true` |
| `docking_catalog` | yes | 原 docking_catalog：浏览对接受体/配体目录（kind=receptors/ligands, query, limit） |
| `sra_query` | yes | 原 sra_query：查询 SRA 病毒/植物/昆虫监测汇总（query, rank, side, limit） |
| `design_primers` | **no** | 原 primer_design：上传 FASTA 到引物设计服务，返回 `job_id` + status/results/fasta 链接；站内 Agent 走确认卡 |
| `classify_contigs` | **no** | 原 classify_contigs：上传 FASTA 到 Metabuli 分类服务，返回 `job_id` + 状态页链接；站内 Agent 走确认卡 |

已有工具覆盖原 Task 其余类型：`virus_profile` / `submit_analysis` / `submit_task`（taxablast/evolution/fold）/ `get_analysis_status|result` / `search_primers` / `search_diseases` / `get_control_measures` / `dataset_query` / `aggregate_dataset` 等，因此无需再保留独立 Task 模式。

配套配置：
- `build_registry` 新增 `knowledge_url / primer_url / metabuli_url / docking_url / sra_url`（默认 `127.0.0.1:5002/5000/5004/8700/5007`，支持对应 `PVDB_*_URL` 环境变量）。
- `server.py` 增加 CLI 参数；`4.virus_primer/agent_chat.py` 传入相同内部地址；`pvdb-agent.service` 增加环境变量。
- `agent_loop.py` 系统提示新增第 12 条：Task 工作流已转为工具，需调用 `design_primers/classify_contigs/submit_analysis/submit_task/knowledge_query/docking_catalog/sra_query`。
- 线上 `pvdb-agent.service` 重启后 `/health` 返回 `tools:36`。

## 3. 文档 / 测试同步
- `19.api_gateway/agent_runtime/README.md`、`docs/help/{mcp,api,index,implementation}.html`、`skills/{README.md,plant-virus-db/SKILL.md}`：工具数 36、新增工具表；`mcp.html` / `implementation.html` 明确 Task UI 已删除，原能力并入 Agent；修复 mcp.html 双语可见文本与「22 工具」残留。
- 更新测试：`tests/test_agent_runtime.py`、`tests/test_reliability_hardening.py`（MUTATING 新增 design_primers/classify_contigs）、`tests/test_mcp_new_tools.py`（36 工具 + 新工具测试）。
- 新增 `tests/test_assistant_modes.py`：断言 Task 按钮/函数/接口调用已移除，Auto 任务意图路由到 Agent。
- `scripts/verify_deploy_live.py` 期望更新为 36 工具。

## 4. 验证结果
```text
python -m pytest tests/test_assistant_modes.py tests/test_mcp_new_tools.py \
  tests/test_agent_runtime.py tests/test_agent_runtime_phase23.py \
  tests/test_reliability_hardening.py tests/test_agent_interfaces.py \
  tests/test_help_implementation.py tests/test_analysis_tools_schema.py \
  tests/test_task_ux.py -q
→ 83 passed

python -m pytest tests/test_export.py tests/test_task_center_retention.py \
  tests/test_job_lookup_queue.py tests/test_job_access.py \
  tests/test_pvdb_retention.py tests/test_analyze_engine.py -q
→ 44 passed

cd 19.api_gateway && python -m agent_runtime.check_docs
→ OK: 36 tools match README.md + docs/help/mcp.html
node --check docs/lib/ai-assistant.js → OK
```

### 线上验证（生产 39.106.101.94）
- `pvdb-agent.service`、`primer-web.service` 重启后 `active`，`/health`：`tools:36`。
- 线上静态资源：`/lib/ai-assistant.js`（br/gzip 解码后均验证）不再包含 `data-pvai="task"` / `sendTask`，包含 `data-pvai="agent"` / `sendAgent`；`/help/mcp.html` 显示 36 tools。
- MCP 线上 `tools/list` 返回 36 个工具；新工具 annotations：`knowledge_query/docking_catalog/sra_query` readOnlyHint=true，`design_primers/classify_contigs` readOnlyHint=false。
- 线上工具实测：
  - `knowledge_query` 返回 answer/sources/route/citation_valid；
  - `docking_catalog` 返回 kind/query/total/items/links；
  - `sra_query` 返回 query/rank/side/total/rows/links；
  - 临时 token 已吊销并清理。
- 站内 `/api/agent/chat` 实测返回 200（`stopped=final`, `answer=OK`）。
- 部署前备份：`/opt/plant_virus_db/backup_20261218_taskmerge/before.tgz`。
- 注意：更新 `docs/lib/ai-assistant.js` 后已重新生成 `.gz`/`.br`，避免旧预压缩变体导致浏览器仍看到带 Task 按钮的旧 JS（部署时实际发现并修复）。
