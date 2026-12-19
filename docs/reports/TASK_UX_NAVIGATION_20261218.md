# 任务跳转 · 任务驻留 · 运行/完成提示 · 任务 ID（2026-12-18）

> 目标：打通「提交 → 跳转结果页 → 跨页面/刷新驻留 → 运行中提示 → 完成提示 → 任务 ID 展示/复制 → 结果页跳转」全链路。
> 关联：`TASK_CENTER_RETENTION_AUDIT_20261218.md`、`E2E_EXPORT_VISUALIZATION_20261218.md`。

---

## 1. 实现内容

### 1.1 全站任务驻留与完成提示（新增 `docs/lib/tasks.js`）
由 `site-nav.js` 在所有非 iframe 页面自动加载（带幂等守卫）：

- **任务驻留**：任务记录保存在 `localStorage`（`pvdb_tasks_v1`，按 Job ID 去重，最多 20 条、3 天），刷新/页面跳转/回退后恢复。
- **自动发现所有工具任务**：轮询新增 `GET /task-center/api/jobs`（当前访客/账号全部任务，含进度/stage/状态）；页面首次加载、切回前台、窗口聚焦时立即同步；有运行中任务 3.5s 一次，空闲 8s 一次。
- **共享链接兜底**：URL 带 `jobID/job_id/jobId/job` 或任务不在自己的账号列表时，回退轮询 `/task-center/api/lookup?jobID=`（公开任务分享链接同样可见）。
- **运行任务停靠栏（左下角）**：有任务时显示悬浮胶囊：
  - 运行中显示转圈 + `Tasks · N running`；点击展开任务面板；
  - 每条任务显示标题、状态徽章、**完整 Job ID + Copy ID**、进度条/阶段/耗时、打开结果/任务中心查看/移除；
  - 完成/失败/取消后保留在最近任务列表（3 天内），状态实时更新。
- **完成提示 Toast**：活动任务进入终态时（`complete/error/cancelled`）在任意页面弹出堆叠提示：
  - 标题 `Task completed / Task failed / Task cancelled`；
  - 内容包含任务标题、**Task ID: <job_id>**（失败附错误信息）；
  - 操作按钮 `Open result` 直接跳转结果页；
  - 同一终态只提示一次（刷新/换页不重复）；打开已完成的旧链接不会误触发完成提示。
- **状态跨标签页同步**：监听 `storage` 事件，多标签页任务列表/状态同步。

### 1.2 后端任务 API 增强（`tools/vgv_jobs/task_center.py`）
- 新增 `GET /task-center/api/jobs`：返回当前访客/登录账号自己的任务（`_job_payload` 安全字段，不含 owner/user_uid），支持 `limit=1..300`；任务排序/归属与任务中心首页一致（含登录后认领的 `user_uid` 任务）。
- `/api/jobs`、`/api/lookup`、`/api/queue` 在首次访客访问时统一下发 `pvdb_guest` cookie，避免全局轮询因无 cookie 每次生成新访客 ID 而看不到任务。
- `_job_payload` 新增 `progress`、`stage`（读取注册表 `meta.progress/meta.stage`）。
- Analyze 每次状态保存写入注册表 `meta.progress` 与 `meta.stage`（10% starting / 20% analyzing / 90% finalizing / 100% done 或 error），供停靠栏/任务中心显示真实进度。
- 任务中心首页：
  - 表格行增加 `class="tc-row"`、`data-job-id`、`data-status`；
  - 标题可点击直接跳转结果页（`tc-title-link`）；
  - Job ID 旁新增 `Copy ID` 按钮；
  - 统计数字加 `data-stat` 与 `#tc-stats-live`（未筛选时实时更新）；
  - 监听 `pvdb:tasks-updated`，原地更新行状态徽章/错误信息/统计数字，当前 lookup 任务状态变化时刷新详情；不整页刷新、不打断完成 Toast。

### 1.3 Analyze 工作台结果页与任务续接（`docs/analyze/{index.html,app.js,analyze.css}`）
- 结果面板新增 **Job ID 芯片**：`Job ID` 标签 + 等宽完整 ID + `Copy ID` 按钮（复制成功/失败反馈）。
- 提交成功后：
  - 立即 `PVDB_tasks.track(...)` 写入全局任务（停靠栏即刻显示运行中）；
  - 状态提示包含 **Job ID**：`Job accepted (ID: anl_...). Opening result page…`；
  - 直接跳转结果页：`result_page` 指向 `/analyze/?jobID=`；TaxaBLAST/Evolution 分别直接跳到 `/taxablast/?job=`、`/tools/evolution/?jobID=`（见 1.4）。
- **任务驻留 / 刷新恢复**：
  - 保存最近任务（`pvdb_analyze_active_job_v1`，24h）；
  - 刷新或返回 `/analyze/` 时：最近任务仍为 `queued/running` 自动恢复结果面板并把 URL 替换为 `?jobID=`；已完成/失败则显示顶部「最近任务」条（含标题、状态、Job ID、`Open last task` 链接、关闭清除）；
  - 轮询状态与结果时同步更新本地任务状态；完成后调用全局任务刷新以触发完成提示；
  - `Run another job` 清除最近任务记录、关闭结果面板并清理 URL 参数。
- 结果页轮询/错误/下载/导出链接保持原有行为；`?jobID=` 直达结果页不变。

### 1.4 结果页直达链接（配置与生成文档同步）
- `docs/data/analysis_tools.json`：
  - TaxaBLAST `result_page`: `/taxablast/?job={job_id}`（原 `/task-center/?jobID=`）
  - Evolution `result_page`: `/tools/evolution/?jobID={job_id}`（原 `/task-center/?jobID=`）
  - Evolution `runtime_note` 同步说明直达结果页，同时保留任务中心统一查看入口说明。
- 更新 `scripts/build_analysis_docs.py` 的示例与说明并重新生成 `docs/help/{parameter-wiki,output-formats,api-tools}.html`。
- 对应更新 `tests/test_analysis_tools_schema.py` 断言；`docs/help/index.html`、`implementation.html` 补充任务停靠栏/完成提示/API 说明。

---

## 2. 验证结果

```text
python -m pytest tests/test_task_ux.py tests/test_task_center_retention.py \
  tests/test_job_lookup_queue.py tests/test_job_access.py \
  tests/test_pvdb_retention.py tests/test_analysis_tools_schema.py \
  tests/test_help_implementation.py -q
→ 64 passed

python -m pytest tests/test_analyze_engine.py -q
→ 8 passed

python -m pytest tests/test_export.py tests/test_agent_runtime.py -q
→ 21 passed

python -m pytest tests/test_task_ux.py
→ 4 passed（含新增 Node VM 真实运行 docs/lib/tasks.js：
   queued→running 进度同步、running→complete 完成 Toast（含 Job ID/Open result）、
   running→error 失败 Toast、重复同步不重复弹窗、localStorage 持久化、untrack）

python scripts/verify_agent_chain.py
→ 28/28 checks passed

node --check docs/lib/tasks.js docs/lib/site-nav.js docs/analyze/app.js → OK
python -m py_compile tools/vgv_jobs/task_center.py tools/analyze_jobs/app.py → OK
```

新增 `tests/test_task_ux.py`（4 tests）覆盖：
- `/task-center/api/jobs` 归属隔离、首次访客 Set-Cookie、progress/stage 透出、lookup 同源校验；
- 任务中心首页行级 data 属性、标题链接、Copy ID、实时统计容器、lookup `Copy Job ID`；
- 前端资产契约（tasks.js / site-nav 加载 / analyze 页面与脚本 / 语法检查）；
- tasks.js 运行时冒烟（Node VM + fake DOM/fetch/toast/localStorage）。

---

## 3. 改动文件

- 新增：`docs/lib/tasks.js`、`tests/test_task_ux.py`、本报告
- 修改：`docs/lib/site-nav.js`、`tools/vgv_jobs/task_center.py`、`tools/analyze_jobs/app.py`、`docs/analyze/{index.html,app.js,analyze.css}`、`docs/data/analysis_tools.json`、`scripts/build_analysis_docs.py`、`docs/help/{parameter-wiki,output-formats,api-tools,index,implementation}.html`、`tests/{test_analysis_tools_schema.py,test_task_center_retention.py}`
- 变更脚本备份：`.backups/20261218_task_ux/`

---

## 4. 部署与残余提示

1. 同步到生产时需发布：`tools/vgv_jobs/task_center.py`、`tools/analyze_jobs/app.py`、`docs/lib/{tasks.js,site-nav.js}`、`docs/analyze/*`、`docs/data/analysis_tools.json` 与重新生成的 `docs/help/*`，并重启 Task Center / Analyze 服务；静态 docs 建议刷新缓存（`site-nav.js` 保持现有 `?v=` 参数，可按需在 nginx 清缓存或 bump 版本）。
2. 全局任务停靠栏依赖同源 `GET /task-center/api/jobs`；若部署环境中该路由尚未上线，自动回退到 `?jobID=` 的 `/api/lookup` 轮询。
3. 浏览器通知权限未请求；完成提示为页内 Toast（任意页面可见），不依赖系统通知。
4. 未在真实浏览器做截图点击验收；已完成 JS 语法检查、页面 HTML 契约、Flask API 测试及 Node VM 运行时冒烟，部署后建议在首页提交一条分析并切换页面验证停靠栏与完成 Toast。
