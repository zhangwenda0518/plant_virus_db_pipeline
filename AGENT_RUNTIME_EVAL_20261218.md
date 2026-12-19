# PVDB Agent Runtime — Phase 1–4 Implementation & Evaluation Report

> 日期：2026-12-18
> 上游设计：`AGENT_RUNTIME_DESIGN_20261218.md`、`PHAGESCOPE2_PHABOX2_MCP_REVIEW_20261218.md`
> 状态：**Phase 1–4 代码/配置/文档/测试/local 验证已落地**；远端服务器部署（SSH + systemd + nginx reload）未执行，步骤见 `19.api_gateway/agent_runtime/DEPLOY.md`。

---

## 1. 交付总览（逐 Phase）

### Phase 1 — 托管 MCP + 令牌 + 计费 + 文档 + 分发

| 项 | 落点 | 说明 |
|---|---|---|
| Token 归属/迁移 | `19.api_gateway/agent_runtime/tokens.py` | `agent_tokens.owner` 列 + 旧库自动 `ALTER TABLE` 迁移；`create/list/revoke` 支持 owner 范围；保留 sha256+prefix、90 天默认过期、UTC 日字节配额（2 GiB/token/day） |
| SSO 管理令牌 | `19.api_gateway/agent_runtime/server.py` | `POST/GET/DELETE /api/agent/v2/tokens` 支持 `pvdb_sso` HMAC cookie（`tools/pvdb_sso.py`，仅能管理自己的 token）或可选 `X-Admin-Key`；新增 `GET /api/agent/v2/whoami`；`/health` 增加 sso 标志 |
| 部署文件 | `agent_runtime/pvdb-agent.service`、`agent_runtime/nginx-agent.conf`、`agent_runtime/DEPLOY.md` | systemd 单元（`pvdb-evo`，StateDirectory=pvdb-agent，SQLite 于 `/var/lib/pvdb-agent/`）；nginx `location = /mcp`、`/mcp/`、`/api/agent/v2/`，`proxy_buffering off`、4m body、`pvdb_agent` zone；现有 `/api/agent/`（plan/run/chat → :5000）不受影响 |
| 文档页 | `docs/help/mcp.html`（新）、`docs/help/index.html`（新增 guide card）、`docs/help/api.html`（MCP 节新增 hosted 链接） | 中文/英文 bilingual；含「Create token」SSO 面板（调用 `/api/agent/v2/{whoami,tokens}`，明文只显示一次）、客户端 `mcpServers`/curl 示例、22 工具表（`tools:begin/end` 块，`check_docs.py` 校验）、信封/错误码/任务状态/相似搜索状态表、站内 `/api/agent/chat` 确认流程说明 |
| 分发清单 | `agent_runtime/distribution/` | MCP Registry `registry/server.json`；Claude Code marketplace + plugin（token 为 `sensitive` userConfig）；Codex plugin + `.mcp.json`（`PVDB_MCP_TOKEN`）；Hermes manifest |
| 既有文档 CI 修复 | `skills/plant-virus-db/SKILL.md`、`19.api_gateway/mcp_tool_examples.py` | 补全 7 个 phylo MCP 工具文档与示例（`test_agent_interfaces.py` 原先 2 个失败已清零） |

### Phase 2 — 站内 LLM tool-calling Agent

| 项 | 落点 | 说明 |
|---|---|---|
| Agent loop | `19.api_gateway/agent_runtime/agent_loop.py`（前轮已有，含 DeepSeek host 白名单 `api.deepseek.com`、只读自动执行、写工具 `confirmation_required`、steps 轨迹） | 22 工具注册表；`prompt_sha256` 可审计 |
| 站内路由 | `4.virus_primer/agent_chat.py`（新）+ `4.virus_primer/step5_web_server.py` 注册 | `POST /api/agent/chat`：校验 message ≤8000、`confirm_mutating` 必须 bool、`max_steps 1..10`、conversation 清理；复用平台 `.env`（`AI_API_KEY/AI_MODEL`），支持浏览器自带 `api_key`；owner 用 SSO uid 或 `pvdb_guest` cookie（新 guest 自动回写 cookie）；LLM 错误 503/500 不泄漏内部；输出 `{ok, answer, steps, stopped, pending_calls?, elapsed_seconds, prompt_sha256, planner}` |
| 审计 | `agent_runtime/audit.py` | JSONL 每轮一行：request_id、context、client、`prompt_sha256`、message sha256/chars、tool 名、args key、error 标志、`confirm_mutating`、duration、owner 哈希；**不写 message 文本、FASTA、key、token** |
| 站点助手 UI | `docs/lib/ai-assistant.js` | 头部新增 **Agent / 智能体** 按钮（与 Task/Deep/Site 互斥）；发送走 `/api/agent/chat`；`confirmation_required` 显示待确认工具 + “Run pending calls” 按钮，点击以 `confirm_mutating:true` 重发；回答 + 可折叠工具步骤；`node --check` 通过 |

### Phase 3 — 工具面补齐

| 工具/能力 | 落点 | 说明 |
|---|---|---|
| `GET /api/v1/<module>/<name>/aggregate` | `19.api_gateway/store.py` `DatasetStore.aggregate` + `app.py` 路由 + `registry.py` CUSTOM_ROUTES（OpenAPI 自动生成） | `group_by=col1[,col2[,col3]]`（1–3 列）+ 数据集 filters/`q`/`limit 1..200`；返回 `data:[{<group cols>, count}]`（count desc），`meta.group_by/total_groups/returned/notes`；未知列 400 |
| `aggregate_dataset` / `cohort_report` | `agent_runtime/pvdb_tools.py` | 前者直调 aggregate API；后者组合 total + sample + 多维度 breakdown |
| `get_structures` | 同上 | 取 `virus360` 的 structures 节（records/samples）+ RVPSD/UniProt/reps/coverage 数据集指针 |
| `similarity_search` / `get_similarity_result` | `agent_runtime/similarity.py` | TaxaBLAST 异步检索：1–50 条 nt/蛋白序列；`search_id=sim_<32hex>`；`status queued|running|done|failed`、`outcome pending|hits|no_hits|failed`、`count` 在 done 前为 null；hits 分页（query/subject/pident/evalue/bitscore/length/qstart/qend/lineage/segment/isolate）；7 天保留；`wait_seconds≤30`；`taxablast_full/result.json` 解析 + summary 回退；token 隔离 |
| 多 Provider 任务 | `agent_runtime/task_service.py` | `TaskService` 取代 `AnalysisService` 进入 registry：`analyze`（:8073）、`taxablast`（:5031，multipart）、`evolution`（:8072，JSON submit）、`fold`（:8800，`/api/job/new` 或 `/api/job/upload_fasta`）；状态归一化 `queued|working|completed|failed|cancelled`；结果缓存 summary/manifest/deliverables；`cancel_analysis`（fold 尝试 DELETE，其余如实注明无 cancel 端点）；`list_analyses` 覆盖全部 kind |
| `submit_task` | `pvdb_tools.py` | `kind=taxablast|evolution|fold`，统一 task 生命周期与状态/结果工具 |
| `reply_analysis` | `task_service.py` | 终态任务用存储的输入（FASTA 落盘 `agent_task_inputs/<task>.fasta` 0600 或 accessions）以 message 为新 title 重跑，返回新 `task_id` + `parent_task_id`，说明 PVDB 任务无会话记忆；`idempotency_key` 复用 |
| 工具表 | 22 个工具：原 15 + `aggregate_dataset`、`cohort_report`、`get_structures`、`similarity_search`、`get_similarity_result`、`submit_task`、`reply_analysis` | README 与 `/help/mcp.html` 同步，`check_docs` OK |

### Phase 4 — 评测、文档与论文口径

| 项 | 落点 | 说明 |
|---|---|---|
| Benchmark `agent_loop` 模式 | `22.agent_benchmark/run_eval.py` | `--mode agent_loop` 调 `POST /api/agent/chat`（read-only，`confirm_mutating:false`）；复用 judge/citation/fidelity/efficiency；`agent_loop` 的 citation faithfulness 标记 not measured（接口不返回结构化 citation rows）；CLI/docstring 更新 |
| 工具面评测脚本 | `22.agent_benchmark/run_agent_runtime_eval.py`（新） | 无 LLM：对每题取 formalization.subject → `global_search` → `resolve_virus_name` → `virus_profile`，统计 required_entities 覆盖率/延迟/工具错误；明确声明是 tool-surface smoke，不是 LLM QA accuracy |
| 实测结果 | `out/agent_runtime_eval.json` / `.md` | 12 题：entity coverage **0.8276**，all-entities-found **0.75**，tool errors **0**，p50 **2006 ms**，p95 **44461 ms**（个别 `virus_profile` 大档案 37–53 s） |
| 架构文档 | `docs/help/implementation.html` | 新增 `#agent-runtime` 节（22 工具注册表、hosted MCP、信封、任务生命周期、相似搜索、aggregate、站内 LLM agent、审计、分发）+ 模块表新增 Agent runtime 行；`test_help_implementation.py` 全过 |
| 本报告 | `AGENT_RUNTIME_EVAL_20261218.md` | 论文 Methods/Results 可直接改写的段落见 §4 |

---

## 2. 验证记录（2026-12-18 本地）

```text
python -m pytest tests/test_help_implementation.py tests/test_agent_interfaces.py \
  tests/test_agent_runtime.py tests/test_agent_runtime_phase23.py -q
→ 38 passed

cd 19.api_gateway && python -m agent_runtime.check_docs
→ OK: 22 tools match README.md, docs/help/mcp.html

python -m py_compile 4.virus_primer/step5_web_server.py 4.virus_primer/agent_chat.py \
  19.api_gateway/agent_runtime/*.py 22.agent_benchmark/run_agent_runtime_eval.py
→ OK

node --check docs/lib/ai-assistant.js
→ OK
```

**Flask test client（真实 repo 数据）**：

```text
GET /api/v1/reference/refseqs/aggregate?group_by=VMR_Family&limit=3
→ 200 {"meta":{"group_by":["VMR_Family"],"total_groups":81,"returned":3},
        "data":[{"VMR_Family":"Geminiviridae","count":2096},
                {"VMR_Family":"Potyviridae","count":629},
                {"VMR_Family":"Secoviridae","count":510}]}
GET /api/v1/reference/refseqs/aggregate?group_by=Nope → 400 unknown group_by column
OpenAPI contains /api/v1/{module}/{name}/aggregate → True
```

**覆盖的关键测试断言**（`tests/test_agent_runtime_phase23.py`）：
- Token：SSO cookie 创建/列表/吊销、owner 隔离（bob 看不到/吊销不了 alice 的 token）、`whoami`、吊销后 MCP 401；
- 任务：taxablast/evolution/fold 提交→状态→结果、FASTA 上传 fold、`reply_analysis` 重放与幂等、idempotency、取消、token 隔离；
- 相似搜索：`sim_<32hex>`、分页、timeline、失败/非法输入、7 天/所有权；
- 站内 `/api/agent/chat`：输入校验（400/413）、只读工具自动执行、`submit_analysis` 返回 `confirmation_required` 且不发起 HTTP、`confirm_mutating:true` 执行、审计行不含明文问题/FASTA/owner 原文；
- 聚合：store.aggregate 计数/过滤/q/错误；`aggregate_dataset`/`cohort_report`/`get_structures` 工具；
- 文档/助手：`check_docs`（README + mcp.html）、help 页面测试、skill/examples 测试。

**托管 MCP 冒烟（本地 uvicorn 进程 + 线上 `https://39.106.101.94/api/v1`）**：`/health` 200；`tools/list` 返回 **22** 个工具；`tools/call get_structures {"name":"TYLCV"}` → `isError=false`、`structures.records=6`。

**尚未执行**：远端服务器 `systemctl`/`nginx reload` 部署、真实 DeepSeek key 下的 `/api/agent/chat` 端到端（本地用 fake LLM 测试）、远端 TaxaBLAST/Evolution/fold 实际任务调用（provider 契约用 FakeApi 测试）、全量 155 题 `run_eval.py --mode agent_loop`（需要已部署 `/api/agent/chat` + DeepSeek key）。

---

## 3. 部署清单（远端，仍需人工/SSH 执行）

完整步骤见 `19.api_gateway/agent_runtime/DEPLOY.md`，摘要：

1. 同步仓库到 `/opt/plant_virus_db/plant_virus_db_pipeline/`；确认蛇 env 有 `mcp`、`starlette`、`uvicorn`、`requests`。
2. `sudo cp 19.api_gateway/agent_runtime/pvdb-agent.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now pvdb-agent`；`curl 127.0.0.1:5020/health`。
3. 把 `nginx-agent.conf` 合并进 `plant-virus.conf` server 块（`/mcp`、`/mcp/`、`/api/agent/v2/`），`nginx -t && systemctl reload nginx`。
4. 可选：`/etc/pvdb-agent.env` 写 `PVDB_AGENT_ADMIN_KEY`（仅脚本/CI；浏览器用户用 SSO cookie，不需要它）。
5. 重启 `4.virus_primer` 的 primer-web 服务以加载 `/api/agent/chat`（`step5_web_server.py` 已注册）；确认 `/api/` 反代覆盖该路径（现有 `location /api/agent/` 已到 :5000）。
6. 部署 `api-gateway`（含新 `/aggregate` 路由）并重启 `api-gateway.service`；`/api/v1/openapi.json` 应出现 `.../aggregate`。
7. 在 `/help/mcp.html#token` 用账号登录创建 token，连接 `/mcp`；建议加 CI：`python -m agent_runtime.check_docs`。

---

## 4. 论文 Methods / Results 可改写段落（英文草稿）

**Methods (Agent and MCP access).**
> PVDB exposes a single, schema-validated tool registry through two interfaces: a hosted Model Context Protocol (MCP) endpoint over Streamable HTTP at `/mcp`, and an in-product LLM agent endpoint (`POST /api/agent/chat`) backed by the same registry. Authentication uses personal access tokens (`pvdb_ak_…`) issued to signed-in platform accounts through the platform SSO cookie; only a SHA-256 hash and short prefix are stored, tokens expire after 90 days by default, can be revoked, and are metered by a per-token daily response-byte quota (2 GiB/day, HTTP 429 with `Retry-After`). Every tool result is returned in a uniform envelope (`tool`, `data`, `provenance{source,snapshot,retrieved_at}`, `limits{returned_rows,truncated}`, `notes`), with `null` denoting unknown rather than zero; failures use structured error codes (e.g. `invalid_arguments`, `upstream_unavailable`) and MCP `isError: true`. The registry contains 22 tools: read-only catalog/query tools over the REST API, grouped-count and cohort summaries (`aggregate_dataset`, `cohort_report`), structure and cross-module profile lookups, asynchronous similarity search against the VMR MSL41 reference via TaxaBLAST (`search_id` with `queued|running|done|failed` and `pending|hits|no_hits|failed` states, 7-day retention), local-analysis planning, and task tools for the Analyze workbench, TaxaBLAST, Virus-Evolution and protein-folding services. Task tools return a `task_id` immediately with optional idempotency keys and a normalized lifecycle (`queued|working|completed|failed|cancelled`); follow-up runs replay stored input and link `parent_task_id`. In the in-product agent, read-only tools execute automatically while side-effecting tools return `confirmation_required` until the user confirms; every turn is written to a JSONL audit trail containing the prompt-contract SHA-256, tool names, argument key names and durations, but never message text, sequences, API keys or tokens. The deterministic `plan → confirm → run` planner remains available as a non-LLM execution path.

**Results (Agent runtime evaluation).**
> Tool-surface verification on the first 12 benchmark questions (fixed read-only sequence `global_search → resolve_virus_name → virus_profile`, no LLM) recovered 82.8% of required entities (75.0% of questions with all required entities, 0 tool errors; median 2.0 s, 95th percentile 44.5 s, the tail dominated by large cross-module `virus_profile` payloads). This checks tool coverage only and is reported separately from LLM QA accuracy; the harness also supports an `agent_loop` mode (`run_eval.py --mode agent_loop`) that scores the in-product tool-calling endpoint with the same judge, citation-faithfulness (reported as not measured because the chat endpoint does not return structured citation rows) and efficiency metrics as the deterministic agent mode.

---

## 5. 关键文件索引

- 核心运行时：`19.api_gateway/agent_runtime/{registry.py,pvdb_tools.py,task_service.py,similarity.py,tasks.py,tokens.py,envelope.py,mcp_http.py,server.py,agent_loop.py,audit.py,check_docs.py}`
- 部署/分发：`agent_runtime/{pvdb-agent.service,nginx-agent.conf,DEPLOY.md,distribution/…}`
- 站内路由：`4.virus_primer/agent_chat.py`（注册于 `4.virus_primer/step5_web_server.py`）
- 前端：`docs/lib/ai-assistant.js`（Agent 按钮 + 确认卡 + 工具步骤）
- API 聚合：`19.api_gateway/store.py`（`aggregate`）、`app.py`（路由）、`registry.py`（CUSTOM_ROUTES）
- 文档：`docs/help/mcp.html`、`docs/help/implementation.html#agent-runtime`、`docs/help/index.html`、`docs/help/api.html`
- 测试：`tests/test_agent_runtime.py`（14）、`tests/test_agent_runtime_phase23.py`（7）、`tests/test_agent_interfaces.py`（7，含修复 phylo 文档）、`tests/test_help_implementation.py`（10）
- 评测：`22.agent_benchmark/run_eval.py`（+`--mode agent_loop`）、`22.agent_benchmark/run_agent_runtime_eval.py`、`out/agent_runtime_eval.{json,md}`
- 备份：`.backups/20261218_agent_runtime/`（所有改写文件的改前副本）
