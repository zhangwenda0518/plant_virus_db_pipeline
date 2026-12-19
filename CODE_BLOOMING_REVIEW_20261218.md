# Code:Blooming 参考价值审阅（2026-12-18）

> 仓库：`https://github.com/B5-Software/code-blooming`（本地只读副本 `.cache/ref_repos/code-blooming`，MIT，2 stars / 2 commits，约 11.7k 行前端 JS + 28 个工具 manifest + Rust DSL 解释器）
> 定位：纯浏览器 PWA 生物信息学工作站（“千花锦序”），OPFS 文件系统 + WASM 工具链 + BloomingLang DSL/IDE + 桌面式窗口系统 + 浏览器端 AI Agent。

---

## 1. 仓库实际结构与能力

| 模块 | 文件 | 说明 |
|---|---|---|
| 引导/核心 | `js/main.js`、`js/core.js` | 启动序列、EventBus、Registry（localStorage 设置）、ThemeEngine、UIScale、Process/ProcessManager、Dialog |
| 虚拟文件系统 | `js/fs.js` | OPFS VFS：`/Documents /Desktop /Downloads /Libs /Programs`、`Path` 工具、读写/复制/移动/walk/usage、`fs:change` 事件 |
| 系统安装器 | `js/system-installer.js`、`generate-manifest.mjs`、`manifest-sys.json` | 服务端 manifest 记录每个文件的 `path/size/sha256` + `version/buildTime`；首次全量安装、更新时按 hash/size 做增量下载与过期文件删除（含空目录回收）、完整性检查、vendor 大包 `.gz` 按需解包 |
| Service Worker/PWA | `sw.js`、`manifest.webmanifest`、`doc/deployment.md` | 系统资产存 OPFS `/Libs/`，SW 从 OPFS 提供；WASM 资产 Cache API；自动注入/配置 COOP+COEP（SharedArrayBuffer/pthread 工具）；离线支持 |
| WASM 工具链 | `js/wasm-runner.js`、`libs/lib-index.json`、`libs/<tool>/manifest.json`、`generate-lib-index.mjs` | 统一程序目录（samtools/bcftools/bwa/STAR/salmon/seqkit/… 28+ WASM/JS/Go-WASM），按 `backend` 分流 `_runWasm/_runJS/_runGoWasm/_runBrowserNative`；输入参数启发式从 OPFS 复制到 Emscripten MEMFS `/work`，执行后把新文件写回 OPFS；处理 pthread 内存/SharedArrayBuffer、WASM 参数校验（salmon）、失败降级浏览器原生实现 |
| 桌面/窗口 | `js/desktop.js`、`doc/desktop.md` | `BloomWindow` + `WindowManager`（拖拽、8 向缩放、最大化/最小化、八向贴边、任务栏、桌面图标、右键菜单、文件剪贴板、聚焦调光器） |
| Shell | `js/shell.js`、`doc/shell.md` | 浏览器内 Shell：60+ 内置命令、管道、重定向、变量、调用 WASM 工具 |
| BloomingLang | `js/blooming/*`、`bloominglang-rs/`、`doc/dsl/*.md` | 自研 DSL（`seed/bloom/when/otherwise/loop/each/stop/skip/give/note/agent`）、IDE（Monaco：语法高亮、诊断、格式化、引用、重命名、Code Action、断点调试、参数传递）、标准库（opfs/stats/linalg/seq/shell/bio）、`agent { prompt ... tools:[...] }` 显式 Agent 语句块；Rust 独立解释器 |
| 浏览器端 Agent | `js/agent-engine.js`、`js/agent-tools.js`、`js/apps/agent.js`、`doc/dsl/agent.md` | 浏览器直接调用 OpenAI/Anthropic 兼容 API（双 provider 流式）；27 个工具：shell_exec、窗口管理/DOM 点击输入、OPFS 读写删、BloomingLang 参考/检查/格式化/运行/脚手架、WASM 生信工具运行、系统信息、`eval_javascript`；会话与技能存 OPFS（`/Agents/conversations`、`/Agents/skills`）；超上下文窗口自动 LLM 摘要压缩；侧栏会话/技能导入、工具卡片、停止按钮 |
| 发布/测试 | `scripts/export-dist.mjs`、`tests/*.mjs`、`playwright.config.mjs` | `dist/` 导出含显式排除/保留策略；Node 原生测试（network-paths、vendor-bundle、bloominglang-runtime、gzip-util、salmon-wasm-smoke）+ Playwright E2E（desktop/mobile-wm/blooming IDE/wasm tools）；SPDX 头与 `THIRD_PARTY_APPS.md` |

---

## 2. 对 PVDB 最有参考价值的点（按优先级）

### P0：静态资源清单 + 完整性校验 + 缓存版本控制（可直接落地，解决已踩坑）
Code:Blooming 做法：
- `generate-manifest.mjs` 扫描静态文件生成 `manifest-sys.json`：每个文件 `path/size/hash(sha256)`，整体 `version`（`YYYYMMDDxxxx` 递增）+ `buildTime`；
- `system-installer.js` 用 manifest 做 diff（hash 优先、size 回退），只下载变化文件、删除清单中已移除文件与空目录；
- 所有下载 URL 带 `?t=versionToken`（cache-bust）；
- `checkIntegrity()` 核对已安装文件存在与大小。

**PVDB 借鉴**：
- 我们刚刚在部署 `docs/lib/ai-assistant.js` 时遇到 **旧 `.br/.gz` 预压缩文件导致浏览器继续拿到旧 JS（Task 按钮仍在）** 的问题。可新增 `docs/manifest-static.json`（path/size/sha256/buildTime/version），由构建脚本生成，部署脚本强制同步 `.gz/.br` 并做 hash 回读；
- 页面引用 `site-nav.js`/`ai-assistant.js` 等改用 `?v=<buildTime/hash>` 自动 cache-bust（目前 `?v=14` 需手改，容易漏）；
- 增加上线后自检脚本（遍历页面引用资源 + 解压 gzip/br 后比对 hash），纳入发布验收。

### P0：浏览器本地工作区（OPFS）与统一文件桥接（贴合 PVDB 的本地 WASM 工具）
- Code:Blooming 的 `fs.js` 提供完整 OPFS VFS + `fs:change` 事件；`wasm-runner.js` 做 OPFS↔MEMFS 自动复制与输出回写，对用户透明；
- `lib-index.json` 统一描述工具版本/后端/入口/大小/命令别名，前端按 manifest 懒加载。
- **PVDB 借鉴**：我们已有浏览器本地工具（SDT、Phylo/Synteny、Consensus、WALRUS、docking WASM），但入口和文件流转分散。可先做：
  1. 统一的 `docs/data/browser_tools.json`（工具元数据、后端类型、入口、依赖、版本）；
  2. 共享 `local-workbench`：OPFS 目录（输入/输出/任务/导出）+ 统一运行器封装 WASM/JS 后端与错误/进度事件；
  3. 与任务中心/工作台衔接：本地工具产物自动登记本浏览器任务（与服务器 3 天任务分离，本地保留由用户控制/清理）；
  4. 复用我们的 COOP/COEP 配置（PVDB 目前只在 `/docking/wasm/` 启用；若扩展共享内存工具需按路径配置并测试）。

### P1：Agent 体系可借鉴项
可参考的具体机制：
1. **显式技能文件与自动注入**：`/Agents/skills/*.md` 由用户导入，`loadSkills()` 载入系统提示；`_inferMessageSkills()` 按关键词自动注入领域 skill。PVDB 已有一套服务器侧 skills（`skills/plant-virus-db` 等），可将其接入站内 `/api/agent/chat`：按问题上下文选择并注入对应 SKILL 摘要，同时允许账号保存自定义 skill。
2. **显式工具白名单**：`doc/dsl/agent.md` 强调 `agent { tools: [...] }` 缩小行为面、便于复现。我们已有 36 工具统一注册表 + `read_only` 标注，可进一步支持「每次请求/每个 skill 的 allowed_tools」限制（服务端校验，不让模型超范围调用），对公开站点尤其重要。
3. **上下文压缩**：`agent-engine.js` 估算 token 超阈值时调用 LLM 摘要较早轮次（保留任务目标/操作/结果/文件路径），失败降级滑动窗口。我们 `/api/agent/chat` 目前只是截取最近 12 条/8 条消息，可借鉴摘要压缩并保留关键任务 ID/evidence。
4. **流式事件 + 可停止**：`runAgent` yield `text-delta/tool-start/tool-end/compress-start/compress-end/done`，UI 有 Stop 按钮与工具卡片。我们站内 Agent 目前是同步 JSON 响应，可升级 SSE/NDJSON 流式输出与取消，复用 trace 展示；对长任务体验提升大。
5. **显式 Agent 语法块 vs 确定性 DSL**：BloomingLang 用 `agent { prompt, tools }` 明确区分确定性流程与模型步骤。对 PVDB，可把「分析工作流脚本 + agent 步骤」做成受限 recipe 模板（JSON/Python/Skill），每步显式声明工具与输入输出，便于审计复现（与我们 `plan_local_analysis`/MCP envelope/confirmation 架构一致）。
6. **不要照搬的部分**：
   - `eval_javascript` 在主线程执行任意 JS、`shell_exec` 无审批、`executeTool` 没有确认拦截（只在 system prompt 提醒“先确认”）——公共站点绝不能直接照搬；
   - `agent-engine.js` 的 `while(true)` 没有显式最大轮次保护（注释的 max iterations 实际不可达），且浏览器直连 LLM 并把 key 存 localStorage——PVDB 应继续走服务端 `/api/agent/chat` + SSO/token + `.env` key + 有界 max_steps + 确认机制；
   - 它的 `markdownToHtml` 为正则拼接 innerHTML（虽有 escape），我们有 DOM 安全渲染（textContent/safeHref）更稳。

### P1：发布/测试/许可工程化
- `scripts/export-dist.mjs` 显式 `EXCLUDE` 规则生成可发布快照（保留文档、测试、脚本、WASM/manifest；排除 node_modules/target/原件），与运维发布解耦；
- `tests/network-paths.test.mjs` 用本地静态服务器模拟子路径前缀，检查 HTML 引用资源全部 200（我们目前有 `test_help_implementation` 等静态检查，但可补“按页面抓引用资源 + gzip/br 解码”测试）；
- `tests/vendor-bundle.test.mjs` 验证压缩包路径/字节完整性；
- `THIRD_PARTY_APPS.md` + SPDX 文件头明确一方/三方许可边界。PVDB 可补一份自动生成的 `docs/help/license-third-party` 清单及 SPDX 头。

### P2：桌面式工作区与过程管理（按需，不建议整站重写）
- `core.js` 的 ProcessManager（spawn/exit/history 上限 200）和 `desktop.js` 的窗口生命周期、懒加载 APP_MODULES、右键菜单、任务栏，适合 PVDB 若要构建「分析工作台」统一外壳；
- 我们当前站点是传统多页面 + 浮动助手/任务停靠栏，直接全站改桌面 OS 成本高；可局部借鉴：统一 Process/Task 面板、可停靠工具窗口、懒加载模块与事件总线（但 PVDB 已用 `PVDB_tasks` 事件 + 页面级模块，优先完善现有体系）。

### P2：PWA/离线/COOP-COEP
- Code:Blooming 的 Service Worker 将核心壳放 OPFS、WASM 放 Cache API、自动注入 COOP/COEP，支持安装 PWA 离线使用；
- PVDB 可参考做「本地工具离线包」而不是整站离线：对 `/tools/sdt/`、`/tools/phylo/`、`/tools/wasm-consensus/`、`/tools/walrus/`、`/docking/wasm/` 做按需缓存与离线提示；站点保持多页结构，避免 SW 接管所有导航导致缓存旧版。

---

## 3. 结论

Code:Blooming 的**强项**是「纯浏览器本地工作站」形态：OPFS 文件系统、WASM 统一运行/桥接、manifest 驱动的增量安装与完整性校验、显式 Agent 语句块/技能/上下文压缩/流式工具界面。对 PVDB 最值得马上吸收的是：
1. **静态资源 manifest + hash/cache-bust + 预压缩一致性校验**（直接修复我们部署中遇到的旧 JS 缓存问题）；
2. **本地工具统一 manifest/运行器 + OPFS 用户工作区**（整合现有浏览器 WASM 工具，与任务中心衔接）；
3. **Agent 的 skill 注入/工具白名单/上下文摘要/流式事件与取消**（增强现有 36 工具站内 Agent，但保留我们的服务端鉴权、确认和审计机制）。

不建议照搬：浏览器直连 LLM 存 key、无审批 `eval_javascript`/`shell_exec`、无最大轮次保护的 Agent 循环、SW 接管全站导航的 SPA 架构（与 PVDB 多页静态站/服务端任务模型冲突）。
