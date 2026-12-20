# PVDP Agent 用户隔离与保留期加固

部署时间：2026-12-20 03:36–03:39（CST）  
目标：[https://pvdp.cn/agent/](https://pvdp.cn/agent/)

## 已上线的行为

- **服务端身份**：登录用户只用服务端签名会话中的账号 UID；游客只用随机 `pvdb_guest` Cookie 对应的 owner，不按 IP 合并。SSO 读取异常、空白 owner 或账号/游客标识不一致时返回 `503 identity_unavailable`，不再回退到共享的 `web_anonymous`，且不新发游客 Cookie。
- **旧标签页保护**：浏览器请求携带 `X-PVDP-Workspace` 命名空间标记；它只用于发现旧页面，不是凭证。标签页收到 `409 identity_changed` 后停止后续读写并显示重新打开提示。服务端仍以签名会话/Cookie 决定 owner。
- **缓存边界**：Agent API 响应带 `Cache-Control: no-store` 和 `Vary: Cookie`。
- **浏览器配置**：自定义模型服务商/密钥和模型选择改存 `v2:<scope>`。升级后首次加载会清除无法归属旧身份的配置，因此旧版本录入的自定义模型需重新填写；这些配置仍不加密。
- **Agent 本地副本**：成果台 IndexedDB 改为 `scoped_files`，以 `[scope, project, id]` 隔离；旧的无 scope 副本不展示也不自动迁移。Agent 对话备份文件名带 scope，只恢复当前 scope 的备份。其他浏览器本地工具和已下载文件不受服务端清理，也不属于 Agent 成果台隔离范围。
- **保留期**：对话按最后 `updated_at` 满 30 天后进入清理，读取不续期，发消息/改名会续期；上传附件独立按 `created_at` 满 30 天清理。空项目满 30 天且没有对话才删除。清理任务每小时运行，是周期策略而不是精确到秒的删除期限。
- **清理竞态**：应用内清理和生产独立 `pvdb_retention.py` 均在 DELETE 时重新检查最新更新时间、项目是否新挂入对话；重新活跃的会话不会被旧候选列表误删。服务器端项目成果随项目容器删除。

## 部署与验证

生产服务 `primer-web`、`pvdb-agent`、`pvdp-project-worker` 和 `pvdb-retention.timer` 均为 active。后端以生产原文件为基线做精确补丁，未覆盖生产独有差异。上线备份位于：

`/opt/plant_virus_db/deploy_backups/privacy.V2WfEiGZ/pre/`

备份包含原后端文件、Agent 前端及压缩文件、隐私说明、清单、清理脚本和 SQLite 热备份；回滚不覆盖其他历史改动。

已部署文件 SHA-256（前 16 位）：

| 文件 | SHA-256 |
|---|---|
| `agent_identity.py` | `a55ebf7abda7281f` |
| `agent_chat.py` | `c23f74a1dd9102dd` |
| `agent_workspace.py` | `a40386ac008d6f44` |
| `agent_recipe.py` | `591f0e6d63c33242` |
| Agent `agent.js` | `4581b6474631139a` |
| Agent `agent.css` | `62e86f1cbd060b7f` |
| Agent `index.html` | `0e55650e14e96c31` |
| `help/agent-privacy.html` | `2eb0c67f6c4646b8` |
| `pvdb_retention.py` | `6eeeb6302c2fae1b` |

### 自动测试

- 本轮最终代码的定向测试：**74 passed**（身份、工作区、定时清理、浏览器工作台、保留期清理）。
- 生产候选文件通过 Python 3.8 `py_compile` 和独立进程清理冒烟；清理脚本在生产 Python 3.8 下成功。
- 生产清理器 dry-run：`errors=0`，当时无过期记录；手动触发 systemd 服务 `Result=success / ExecMainStatus=0`。SQLite `quick_check=ok`（本次只读统计：5 个会话、0 个过期会话、0 个上传、32 个项目）。

### 生产 HTTPS 端到端验收

通过 SSH 将生产 Nginx 443 转发到本地临时端口，Chromium 使用真实域名与 TLS 校验访问 `/agent/`：

1. 两个全新浏览器上下文得到不同且 HttpOnly 的游客 Cookie、不同 32 位 workspace scope。
2. 游客 A 创建项目后，A 的列表可见且刷新后 UI 正常渲染；游客 B 的列表不包含该项目，按项目 ID 直取返回 404。
3. 游客 B 使用旧 scope 写入返回 409 `identity_changed`，响应不新发 Cookie、没有写入数据。
4. 真实响应带 `Cache-Control: no-store` 和 `Vary: Cookie`；浏览器无 JavaScript 页面异常；验收项目已通过 API 删除（200）。
5. 另一全新游客预置旧版 `pvdb_agent_providers_v1`、`pvdb_agent_model_selection_v1`、`pvdb_agent_model` 后加载页面：三个旧键均清除、未生成新自定义服务商记录，页面显示 30 天保留说明。
6. 生产静态文件内容 SHA 与部署值一致，`index.html` 引用新版本哈希；gzip 响应解压后的 JS/CSS SHA 也与部署值一致。

## 明确的边界

- 这是**应用层授权隔离，不是端到端加密**。拥有服务器/数据库基础设施权限的管理员仍可读取保存的记录；浏览器本地配置和副本也未加密，同一操作系统/浏览器用户下的软件仍可能访问。
- 数据库备份、WAL、服务器日志、审计记录及模型提供方持有的副本可能晚于活动工作区的 30 天保留期清除；周期清理不保证某个精确时刻已物理擦除。
- 同一浏览器配置共享一个游客身份。清除 Cookie、换浏览器/设备会生成新游客，原游客历史无法仅凭原 ID 找回；登录不会自动迁移游客历史。
- 本轮生产真实浏览器验收覆盖游客路径；登录账号 UID 隔离、SSO 失败 503 和清理竞态由自动化测试覆盖，未用真实账号凭据做生产登录测试。
