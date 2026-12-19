# 任务中心 · 用户任务保留 · 用户独立空间/文件保留 — 审计与修复（2026-12-18）

> 目标：核对并修复「任务中心展示/查询、用户任务归属与保留、用户独立目录/输入文件保留、过期清理」全链路问题，强化隔离与可靠性。
> 关联：`E2E_EXPORT_VISUALIZATION_20261218.md`、`RELIABILITY_HARDENING_20261218.md`。

---

## 1. 审计发现与修复清单

| # | 问题 | 影响 | 修复 | 涉及文件 |
|---|---|---|---|---|
| 1 | Analyze 提交未接入 `pvdb_sso` 身份，`owner` 只来自 form/header | 匿名/登录用户的 analyze 任务 `owner=""`，任务中心按用户查询看不到自己的 analyze 任务 | `create_app` 安装 `install_identity`；`_extract_submission` 缺省从 `g.pvdb_owner` 取 owner；state 增 `user_uid`（SSO uid）；`_register_job` 写 `owner/user_uid` | `tools/analyze_jobs/app.py` |
| 2 | Analyze 服务重启后 queued/running 状态无人回收 | 任务永远卡在 queued/running，且保留清理器永远不会删除 | `create_app` 启动时 `_recover_interrupted()` 将遗留 queued/running 标记为 `error` + `finished` 并同步注册表 | `tools/analyze_jobs/app.py` |
| 3 | `register_job(public=...)` 更新时默认值会覆盖已有 public 标记 | 公开任务刷新状态后被意外改为私有（分享链接失效） | `register_job(public=None)` 默认保留原值，显式 True/False 才修改；新任务默认公开=否 | `tools/pvdb_jobs.py` |
| 4 | 任务中心状态筛选/搜索按规范化值精确匹配；旧行含 `finished/done/failed/pending/collecting/ingesting/working` 等原始值 | 老数据筛选不到；搜索只过滤前 300 条；`%`/`_` 被当通配符 | `list_jobs` 状态按别名集合 `LOWER(status) IN (...)`；`q` 改为 SQL `LIKE ... ESCAPE '\'` 并转义 `% _ \`；移除 Python 侧过滤 | `tools/pvdb_jobs.py`、`tools/vgv_jobs/task_center.py` |
| 5 | 清理条件 `created < cutoff` 且只保护 `queued/running` | 长时间运行、刚结束的任务因创建时间旧被立刻删；`working/collecting/ingesting/pending/submitted` 等活动状态可能被误删 | 统一按 `COALESCE(updated, created)`（或 finished）判断；保护全部活动别名 `queued/pending/running/working/collecting/ingesting/submitted`（`cleanup` 与 `sweep_registry`） | `tools/pvdb_jobs.py`、`tools/pvdb_retention.py` |
| 6 | 用户以访客身份提交后再登录，旧任务只在 evolution 里挂到账号 | 换设备/清 cookie 后任务中心看不到其它服务的历史任务 | 新增 `pvdb_jobs.claim_jobs(owner, user_uid)`，登录 claim 时更新该访客在所有服务的注册表行；evolution 的公开标记同步置私 | `tools/pvdb_jobs.py`、`tools/vgv_jobs/store.py` |
| 7 | 队列快照/计数只匹配 `queued/running` | 旧行 active 别名任务不出现在公开队列 | `queue_snapshot`/`queue_counts` 匹配活动别名并归一化输出 | `tools/pvdb_jobs.py` |
| 8 | Evolution `published` 未同步到注册表 `public` | 公开的 evolution 任务在任务中心没有分享链接，取消发布也不同步 | `insert_job` 写 `public=bool(published)`；`set_state(..., published=...)` 同步 `public` | `tools/vgv_jobs/store.py` |
| 9 | 任务中心 URL 直接输出注册表字段 | 若被写入 `javascript:`/`data:`/协议相对 URL 会形成注入/开放跳转 | 新增 `_safe_url`：仅允许 `http(s)://` 或同站 `/...`（排除 `//`、反斜杠、控制字符），索引与 JSON API 均过滤 | `tools/vgv_jobs/task_center.py` |
| 10 | 保留清理器缺少 analyze / structure / agent runtime 覆盖 | analyze/structure 任务目录、agent task/events/input FASTA、similarity 行永不清理 | 新增 `sweep_analyze`、`sweep_structure`、`sweep_agent` 并接入 `run()`：跳过活动任务；按完成/更新时间清理；删除对应注册表行、空 owner 目录；agent task 3 天、similarity 7 天、输入 FASTA 随过期任务或孤儿清理；孤儿 events 一并清理 | `tools/pvdb_retention.py` |
| 11 | TaxaBLAST/Evolution/Fold 保留判断只用 `created`（旧 DB 无 updated） | 长任务完成后立即被误删 | 动态检测列：TaxaBLAST 有 `updated` 用 `COALESCE(updated,created)`；Evolution/Fold 有 `finished` 用 `COALESCE(finished,created)`；缺列时兼容旧 schema | `tools/pvdb_retention.py` |
| 12 | Metabuli 按目录 mtime 直接删，无活动保护 | 排队/运行中任务若旧于阈值可能被删 | 读取 `task_history.jsonl` 每个 job 最新事件：`submit/start` 且状态 active 则跳过；支持目录 owner 子布局 | `tools/pvdb_retention.py` |
| 13 | Docking `result.json` 的 ISO 时间字符串直接 `float()` 失败 | 退回目录 mtime，可能提前/延后清理 | `_docking_status` 支持数值/ISO 时间（含 `Z` UTC）解析；`_pipeline_status`、`_trim_jsonl` 同样走统一 `_parse_time` | `tools/pvdb_retention.py` |
| 14 | Structure TTL 清理删目录但不注销注册表 | 任务中心残留 404 任务行 | `_cleanup_expired` 删除后调用 `pvdb_jobs.remove_job('structure', jid)` | `30.docking/structure_api/app.py` |
| 15 | Similarity 结果 7 天保留已写入文档，但只对未完成任务校验且无实际清理 | `done/failed` 行永久保留；过期仍可读 | `_init` 启动清理过期行；`_get_row`/`get` 对所有状态做过期校验（过期即删并返回 `not_found: expired`） | `19.api_gateway/agent_runtime/similarity.py` |
| 16 | 文档保留说明未覆盖新清理范围 | 文档与实现不一致 | 更新 `docs/help/implementation.html` Retention 段落 | `docs/help/implementation.html` |

---

## 2. 用户隔离 / 独立空间与文件保留核对

- **身份来源统一**：各工具通过 `pvdb_sso.install_identity` 获得 `pvdb_guest` 访客 cookie 或 `pvdb_sso` 账号 UID；Analysis/Metabuli/ORF/Primer/Fold/Docking/Structure/NCBI/TaxaBLAST/Evolution 均把 `owner`（访客或账号）写入注册表，登录账号同时写 `user_uid`。
- **独立目录布局**：`<tool_root>/<owner_dir_name(owner)>/<job_id>`（`owner_dir_name` 对特殊字符做安全化并加哈希避免碰撞）；保留清理器按 owner 子目录递归发现任务，删除过期任务后回收空 owner 目录，不触碰其他用户目录。Analyze 保持扁平 `/jobs/<id>` 能力链接布局与 `public=True` 分享语义（见残余风险）。
- **任务中心可见性**：首页只列出当前访客 cookie / SSO 账号（含 `user_uid` 认领）的任务；私有任务凭 `owner`/`user_uid` 校验；公开任务允许凭 Job ID 查询/分享；JSON lookup 永远不返回 `owner`/`user_uid`。
- **登录认领**：`claim_jobs` 把登录前访客提交的所有服务任务挂到账号 `user_uid`，实现跨设备任务中心汇总；公开/私有标记按各服务语义保留（Evolution 认领后转私密）。
- **文件保留边界**：
  - 活动任务（所有别名）与其输入文件/目录不会被清理；
  - 通用 3 天过期后清理终端任务目录/行与注册表行；
  - Agent 运行时：任务行与事件保留 3 天、输入 FASTA 随过期任务/孤儿清理（保留活动任务输入）、Similarity 行保留 7 天；
  - 清理前保留 dry-run 支持，所有测试验证 dry-run 不改动文件/DB。

---

## 3. 验证结果

```text
python -m pytest tests/test_job_lookup_queue.py tests/test_job_access.py \
  tests/test_pvdb_retention.py tests/test_task_center_retention.py \
  tests/test_fold_job_owner.py -q
→ 33 passed

python -m pytest tests/test_agent_runtime.py tests/test_agent_runtime_phase23.py \
  tests/test_reliability_hardening.py tests/test_export.py -q
→ 39 passed

python -m pytest tests/test_analyze_engine.py -q
→ 8 passed

python -m pytest tests/test_account_auth.py tests/test_analysis_tools_schema.py -q
→ 42 passed

python -m pytest tests/test_help_implementation.py tests/test_task_center_retention.py -q
→ 20 passed

python scripts/verify_agent_chain.py
→ 28/28 checks passed（真实 API Gateway + Analyze + Hosted MCP Agent，含提交/轮询/结果/导出）

python -m py_compile tools/pvdb_jobs.py tools/pvdb_retention.py \
  tools/vgv_jobs/task_center.py tools/vgv_jobs/store.py tools/analyze_jobs/app.py \
  30.docking/structure_api/app.py 19.api_gateway/agent_runtime/similarity.py
→ OK

cd 19.api_gateway && python -m agent_runtime.check_docs
→ OK: 23 tools match README.md + docs/help/mcp.html
```

新增 **`tests/test_task_center_retention.py`（10 tests）** 覆盖：
- `register_job` public 保留/显式翻转、状态别名筛选、`q` 大小写与 `%/_` 转义、访客→账号 `claim_jobs` 幂等；
- `cleanup` 按 `updated` 判断、保护 7 种活动状态；`queue_snapshot/queue_counts` 活动别名归一化与掩码；
- 任务中心私有隔离、公开分享、`javascript:` URL 过滤、跨设备账号认领可见；
- analyze/structure/agent（tasks/events/inputs/similarity）保留清理、owner 目录清理、dry-run 不修改；
- TaxaBLAST/Evolution/Fold `updated/finished` 保护、Metabuli 历史活动保护、Docking ISO 时间；
- Analyze 访客/账号身份写入 state 与注册表、重启恢复；
- SimilarityService 启动清理、惰性过期删除、token 隔离。

---

## 4. 改动文件

- 修改：`tools/pvdb_jobs.py`、`tools/vgv_jobs/task_center.py`、`tools/vgv_jobs/store.py`、`tools/analyze_jobs/app.py`、`tools/pvdb_retention.py`、`30.docking/structure_api/app.py`、`19.api_gateway/agent_runtime/similarity.py`、`docs/help/implementation.html`
- 新增：`tests/test_task_center_retention.py`、本报告
- 变更脚本备份：`.backups/20261218_task_center/`（含 3 个补丁脚本；相关文件均为本会话此前新建的未跟踪文件，原样快照见 `.backups/20261218_agent_runtime/`）

---

## 5. 残余风险 / 部署提示

1. **生产部署同步**：需将更新后的 `tools/pvdb_jobs.py`、`tools/pvdb_retention.py`、`tools/analyze_jobs/app.py`、`tools/vgv_jobs/`、`30.docking/structure_api/app.py`、`19.api_gateway/agent_runtime/similarity.py` 同步到 `/opt/plant_virus_db` 对应服务目录并重启；`pvdb-retention.timer` 下一次运行生效。部署前建议先 `python tools/pvdb_retention.py --dry-run` 核对清理清单。
2. **Analyze 仍为扁平任务目录 + 公开展示**：`/analyze/?jobID=` 结果页为能力链接公开分享设计，任务目录未改为 `<owner>/<job_id>` 以避免破坏既有 URL/下载契约；owner/user_uid 已写入 state/注册表并参与任务中心归属。若后续要求 analyze 私有化，可单独迁移目录并加 `pvdb_sso.can_access_job` 校验。
3. **Metabuli 活动保护依赖 `task_history.jsonl`**：最新事件为 `submit/start` 且状态活动时跳过清理；服务崩溃遗留的旧活动记录在历史行按时间被裁剪后会自动进入清理。极端情况（进程卡死 >3 天）需人工核查。
4. **Stale active 行**：按设计 `pvdb_jobs.cleanup` 与清理器永不删除 `queued/running/...` 行；服务重启恢复覆盖 analyze/taxablast/structure/fold/evolution 等，但若某服务异常退出未做恢复，其旧 active 行会留在任务中心，需要人工/管理端处理。
5. **用户空间目录**：各服务 owner 目录布局保持不变；新增清理只删除过期终端任务与空 owner 目录，不会删除仍包含未过期任务的目录。
