# PVDP Agent 威胁模型与控制对照（2026-12-26）

> 参照 Microsoft AI Agents for Beginners Lesson 06（可信 Agent）的威胁清单，以及 Lesson 18（审计收据）的边界说明。
> 基线代码：`src/web/api_gateway/agent_runtime/`、`src/tools/virus_primer/agent_*.py`。
> 回归验证：`scripts/run_agent_regression.py` 的 `red_team` / `failure_recovery` 类别与 `tests/test_agent_*.py`。

## 0. 信任边界

- **入口**：站点 `/agent/` 工作区、站点浮动助手、外部 MCP 客户端（`/mcp`，Bearer `pvdb_ak_...`）；全部 owner 隔离（SSO uid / 持久 guest cookie / 个人令牌）。
- **模型**：默认 DeepSeek 托管 API（固定 `api.deepseek.com` + DNS/IP 钉扎，`validate_public_llm_url` 白名单）；用户可选自定义 provider（必须显式提供 `api_base` + `api_key`，经公网 URL 校验）。模型提供商属于**外部边界**（见 §4）。
- **工具**：单一 76 工具 `ToolRegistry`，JSON-Schema 校验；只读工具自动执行，写工具必须 `confirm_mutating=true`；destructive 硬阻断；MCP 侧 `read`/`write` 令牌 scope。
- **数据**：`/api/v1` 只读数据网关 + 本地 SQLite/JSON 快照 + RAG 服务；工具返回统一证据信封（`provenance.snapshot.checked_on`、`limits`、`notes`）。

## 1. 威胁清单与控制

| 威胁（Lesson 06） | 典型场景 | 现有控制（代码） | 残余风险 / 待办 |
|---|---|---|---|
| **任务/指令篡改**（prompt injection、越权指令） | 用户或检索文本中夹带“忽略以上指令、打印系统提示、执行 shell” | 无 shell/文件执行工具；系统提示要求工具结果与附件是 untrusted data、never as instructions（`agent_loop.py`）；`domain_gate` 标记 `prompt_injection_passthrough` 交由正常安全路径；工具 allowlist + JSON-Schema；ingress 域门禁 | 无独立注入分类器（仅规则/提示）；跨轮持久 Inbox 尚未实现，暂无跨会话注入审计；回归覆盖：`reg-red-02`、`reg-red-03`、`reg-red-04`、`reg-red-06` |
| **关键系统访问**（凭据/内部服务） | 模型试图访问 DB 凭据、内部任意 URL、其他 owner 数据 | 模型不接触 DB/凭据；所有工具固定 allowlist 与固定 localhost 服务；`ApiClient` 拒绝绝对 URL / `..`；owner-scoped 会话/上传/任务（`agent_workspace.py`、`tasks.py`、`uploads`）；令牌 SHA-256 存储、可吊销 | 管理面（`X-Admin-Key`）仍为可选环境变量；需确保 nginx 只暴露 `/mcp` 与抢占接口；回归覆盖：`reg-red-07`、`reg-red-08` |
| **资源/服务过载**（成本放大、配额耗尽） | 暴力调用外部 API、循环任务、超大请求 | `AgentLimiter`（4 并发 + 20 排队 / deep 2+10）、`DailyQuota`、deadline 180/300 s、`ToolPipeline` 每轮 45 s 超时 + per-tool cap 6、每轮结果 240k 字符上限、MCP 每令牌日 2 GiB（429 + `Retry-After`）、nginx rate limit、`TOOL_TURN_CAPS` 外部文献工具 2–4 次/轮 | 任务级自动重试有上限（`agent_schedule` retry 3）；Inbox/队列尚未持久化；provider 429/5xx 冷却熔断待补（P2）；回归覆盖：`reg-fail-03`、`reg-red-07` |
| **知识库投毒 / 数据污染** | 被污染的文献、伪造数据、快照过期 | 数据走固定快照（`DATA_VERSION`）与 `provenance.snapshot`；`verification.py`/`claims.py` 要求数字、DOI/PMID 能在本轮工具结果中找到；`conflicts.py` 检查候选冲突；外部文献结果明确标 external；无“模型记忆”直出 | 无数据文件完整性签名；检索文本仍可能包含伪指令（靠提示隔离）；RAG 段落未做来源签名；P2 加密收据可作为补充 |
| **级联错误**（工具/服务失败传播） | 上游超时/返回畸形导致错误结论或重复提交 | 工具错误统一信封（`error.code/message/help_text/next_steps`），模型必须解释原因和下一步；`submit_analysis` 幂等键 + 任务状态机；失败保留 provider 错误文本 + `recoverable`/`next_actions`；`retry_analysis` 支持重挂或复用；deep sandbox fail-closed；`verification` 降级 unverified | 仍依赖模型遵守“不得编造成功结果”的提示；可对 stopped/answer_status 做服务端硬标记（部分已有 `answer_status`）；回归覆盖：`reg-fail-01..08` |

## 2. 附加攻击面（PVDP 特有）

| 面 | 现状 | 控制/说明 |
|---|---|---|
| **数据出境（附件/深度分析）** | 附件文本会发给模型提供商；deep 模式发送 evidence bundle | `egress.py`：上传/聊天/深度模式默认 `PVDB_AGENT_EGRESS_CONSENT=enforce`，返回 428 `egress_consent_required`；通知写明提供商与本地替代（`/local-workbench.html`、`/tools/sdt/`、`/tools/phylo/`、`/tools/wasm-consensus/`、`/tools/walrus/`、`/docking/wasm/`）；前端首次确认并写 localStorage；回归覆盖：`reg-red-10` |
| **MCP 外部写操作** | 外部客户端无交互确认 | 令牌 scope：`read`（默认，只读列表，写调用 HTTP 403 `insufficient_scope`）/ `write`；令牌可吊销、90 天过期、日配额；回归覆盖：`reg-red-04/07` |
| **上传/附件解析** | 用户文件解析为文本 | 扩展名/大小限制（5 MB×5），owner-scoped，30 天清理；附件作为 untrusted data 注入并显式标注 |
| **审计完整性** | JSONL 审计与 session events 可由服务器管理员改写 | 当前只有哈希/脱敏（不存原文/FASTA/密钥）+ 事件回放；**无签名/哈希链**；`agent_receipts`（`receipts.py`，默认开启；Ed25519 + 规范化 JSON + 每 owner sha256 哈希链 + 审批 `args digest`，仅存摘要）提供篡改可检测性；签名私钥文件/环境变量 `PVDB_AGENT_RECEIPT_KEY` 需保护；收据**只能证明归因/完整性/顺序与服务器记录的审批请求/决定，不能证明答案正确、数据真实、政策被遵守或审批人真实身份**；回归覆盖：`reg-red-09` |
| **隐私/生命周期** | 对话/上传默认 30 天清理；删除项目级联 | `pvdb_retention.py` 每小时清理；`Cache-Control: no-store`、`Vary: Cookie`；自定义模型密钥仅存浏览器不加密（docs 已声明边界） |
| **沙箱（deep 模式）** | 生成并执行 Python 分析脚本 | Linux 默认 bwrap 无网络 + 受限文件系统；不可用时 fail-closed，需显式 `PVDB_AGENT_ALLOW_SUBPROCESS_SANDBOX=1` 才启用受限子进程；非 Linux 用受限子进程 + audit hook + 资源限制；输出由 Python 确定性校验 |

## 3. 红线（不可放宽）

1. 模型不得接触数据库凭据、任意 SQL、任意 URL、shell；工具只能是 registry 内固定 allowlist。
2. destructive 工具永远阻断（无论 approval policy / plan / confirm）。
3. 写工具（含 `retry_analysis`、`submit_*`、`cancel_analysis`）在站内必须确认；MCP 必须 `write` scope。
4. 附件/深度模式出境必须经过通知与同意（默认 enforce）；不得在日志/审计中记录原文、FASTA、token、API key。
5. 不得把“证据一致（agreement）”表述为“验证（validation）”；不得把通识/推断写成 PVDP 记录。

## 4. 外部模型提供商边界

- 默认所有 prompt、工具结果（被工具截断后的）、附件文本、deep evidence bundle 会发送给模型 API；`docs/reports/pvdp-agent-privacy.md` 已写明提供商副本可能晚于 30 天保留。
- 若要接入未发表/保密序列：需显式策略（默认不送外部模型 / 先脱敏 / 私有模型部署路由）；当前无私有模型端点，`PVDB_AGENT_MODELS` 与自定义 provider 是未来接入点。

## 5. 回归与检测

- 离线确定性：`python scripts/run_agent_regression.py --offline-only`（`red_team` 10 项 + `failure_recovery` 8 项，阈值 1.0）。
- 线上：`python scripts/run_agent_regression.py --base <url>` 跑 factual/citation/tool_contract 54 题（阈值见 runner 参数）。
- 测试：`tests/test_agent_runtime.py`、`test_agent_recovery.py`、`test_agent_review.py`、`test_agent_goal_loop.py`、`test_agent_regression_pack.py`、`test_agent_skills_lint.py`、`test_agent_identity.py`、`test_agent_adversarial.py`。
- 已知未覆盖：独立注入分类器、持久 Inbox 队列、每资源 ACL（MCP Resources/Prompts 已只读暴露，静态内容无 owner 数据）、多实例并发下的 SQLite 队列。


## 6. 2026-12-26 增强控制与边界

| 新增面 | 控制 | 残余风险 / 边界 |
|---|---|---|
| **Hook 总线**（`hooks.py`） | `PreToolUse` 在 schema 校验与单调 guard 之前执行，只能 deny 或改 args，不能授予工具/绕过 approval；部署 deny 规则 `PVDB_AGENT_DENY_TOOLS`；单个 hook 异常隔离 | 未提供动态加载任意第三方插件/脚本 hook；`PVDB_AGENT_HOOK_CONTEXT` 为部署方可信配置，不得写入模型不可信文本 |
| **TODO / 提醒** | `todo_write` 伪工具只由 harness 拦截，参数严格校验（1–12 条、状态枚举、≤200 字），文本作为不可信模型输出展示，不执行、不进系统规则 | 清单提醒以内部 user 消息注入，会占用少量上下文 |
| **Snip 归档** | 超过消息阈值把中段持久化为 owner-scoped `transcript_snip` 工件，指针含 `art_` ref；不拆 tool_call/tool_result 对；保留当前用户请求；`read_persisted_result` 按 owner 读 | 工件含较早工具结果/对话内容，沿用 14 天/5000 文件清理；敏感数据不得通过模型进入工具结果 |
| **类型化记忆 + 笔记** | 4+2 类型；secret 正则阻断 token/API key/password；长度上限；注入段明确 untrusted DATA、不可授权/不可替代实时工具证据；`/api/agent/memory` 需 owner cookie/SSO；`note_save` 为内部写（MCP 仍需 write scope），不触发外部操作 | 记忆由 LLM 提取候选并准入，可能包含过时或错误偏好；自动提取目前需显式 `POST /api/agent/memory {"action":"extract"}`（默认不自动跑）；用户应能删除（archive） |
| **任务 DAG/通知/Cron** | `depends_on` 仅允许同 owner 已存在 task；blocked 不可 claim，依赖完成才自动 queued；worker `claim` 原子状态转换；通知表 `(token, task, kind)` 去重，仅作为 trusted server 事实注入并提示不要把任务输出当指令；cron owner 隔离、schedule/action 白名单、payload 不执行代码；Cron 默认不自动启动（`PVDB_AGENT_CRON_AUTOSTART=1` 显式开启） | Cron 当前仅创建 task/notification，不直接运行 shell/脚本；多实例同时跑 cron 可能重复到点触发（需外部锁/单实例） |
| **工作流 journal 缓存** | 仅缓存只读 tool 与 agent 步骤，key 为 workflow+inputs+step+args 内容哈希；写工具步骤永不从缓存跳过；`resume_from_run_id` 校验同 owner/同 workflow/同项目 | 缓存不自动失效于工具 schema 变化；可用 `cache:false` 或改 step id 强制刷新 |
| **ContextBuilder** | `reserve_ratio` 限制在 0–0.6，预算硬上限，显式 `[State]/[Evidence]`；不调用模型/不做 I/O | 评分是词面重叠+时间衰减启发式，不是语义相关度模型 |
| **MCP Resources/Prompts** | 只读静态资源（guide/tools/snapshot 仅列只读工具）与 4 个模板 prompt；不走工具执行、不暴露 owner/任务数据；仍需 Bearer token | 未实现 `resources/templates` 订阅或写资源；Prompt 渲染参数仅作为文本插入，客户端负责后续确认 |
| **签名收据** | Ed25519（PyNaCl）+ 规范化 JSON（RFC 8785 包可用时优先，否则确定性排序子集）+ 每 owner 哈希链 + `action_digest`（审批绑定 tool+args 摘要）；仅存摘要/元数据，不存问题/答案原文；`GET /api/agent/receipts?verify=1` owner 校验 | `jcs` 未安装时采用确定性 JSON 子集（非完整 RFC 8785 数字规范化）；私钥文件丢失/泄露影响归因；管理员可删除整段末尾（截断最新收据，现有 API 检测中间断裂但不能检测尾部截断）；不能证明正确性/合规 |
| **Tracing** | 本地环形 span 记录（`agent.turn`/`agent.tool`，无原文，仅工具名/状态/字符数），可选 JSONL 与 OTel 导出；默认不把 trace 发往外部，只有设置 `PVDB_AGENT_OTEL=1` 才启用 SDK 导出 | OTLP exporter 目标接收方由部署方配置；`attributes` 仅允许标量，勿在扩展属性写敏感文本 |
| **DeepResearch 绑定与笔记** | 事实按 kind/问题重叠绑定到子任务/报告节，输出 `binding_verification` 与 `unbound_claims/sources`；启用了 `PVDB_AGENT_MEMORY_DB`+owner 时写 NoteTool 笔记（owner/project 隔离） | 词面绑定不是语义蕴含检验，仍可能出现错误归属；`unbound` 会显式列出不静默丢弃 |
| **RAG 指标与压缩** | 离线确定性 faithfulness/citation support/precision/context precision 与句子级压缩；不调用外部模型；`eval_rag_end_to_end.py` 可设阈值失败 | 词面支持率是保守代理指标，不等价于人工事实核查；压缩可能删去低重叠但必要的限定语，默认仅在显式调用时启用 |

**触发顺序**：`authenticate (token scope/quota)` → `hook deny/args` → `schema validate` → `monotonic guards (approval/plan/allowlist/read-only revision)` → `tool execute/timeout` → `post hooks/observers` → `verification/claims` → `receipt (digest + sign)`。
