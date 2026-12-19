# 线上安全修复部署报告 — 2026-10-08

> 承接 `AI_MODULE_DB_AUDIT_20261008.md`（只读审查）。本次为**部署**：把仓库里已存在、
> 但从未上线到生产的 3 处安全修复落到线上，并按老师决策处理 key 与限流。
>
> **本次未修改任何「判定语义」**（阈值、默认值、门控方向）；仅部署既有修复 + 加固。

---

## 一、老师的三项决策与落实

| # | 决策项 | 老师选择 | 落实方式 |
|---|---|---|---|
| 1 | `/api/chat` key 处理 | **按 P0-5 完整部署** | 服务端固定 `api_url`（忽略客户端传入，防 SSRF）+ **取消服务器 key 回退**（key 必须由浏览器用户自备） |
| 2 | literature 鉴权 | **部署加固代码 + nginx 限流，不启用 token** | 部署 `require_api_token` 代码但**不设** `LITERATURE_API_TOKEN`（→ 装饰器为 no-op）；改由 nginx `limit_req` 限流 |
| 3 | 泄露 key | **现在移出明文，随后轮换** | 从 service 文件移到 600 权限的 `EnvironmentFile`；**轮换需老师在 DeepSeek 控制台执行** |

---

## 二、部署清单（5 改 + 1 新增）

| 文件 | 部署前 md5 | 部署后 md5 | 大小 | 行尾 |
|---|---|---|---|---|
| `/opt/plant_virus_db/primer_design_server/step5_web_server.py` | `5fc278f2…` | `00d6c3b3f93557a084b8f9ad5b80d394` | 124,648 → 124,754 | LF（保持） |
| `…/6.knowledge_rag/api_server.py` | `5b1ce149…` | `b73c32729c204e11147400bdfdc8e3f6` | 25,685 → 28,122 | LF（保持） |
| `…/7.literature_tracker/api_server.py` | `a9852ffb…` | `c3c14791506df051f8cac0bcf149ffca` | 12,975 → 18,104 | CRLF（保持） |
| `/etc/nginx/conf.d/plant-virus.conf` | `29274d24…` | `2bfb5183a93b8c4bfc9bd95d03e73934` | 15,448 → 16,274 | LF |
| `/etc/systemd/system/literature-tracker.service` | `6f7ddbde…` | `8fb511cb9f4b6863676701deec94492c` | 661 → 659 | LF |
| 🆕 `/opt/plant_virus_db/literature-tracker.env` | — | — | 48 | LF，权限 **600** |

**部署前已逐个 `scp` 备份**（后缀 `.bak_20261008_security`），备份 md5 与原件逐一核对一致。
上传后再次 `md5sum` 对拍，5 个文件**与本地补丁版逐字节相同**。

运行时：生产为 **Python 3.8**（`/usr/local/bin/gunicorn` shebang = `#!/usr/bin/python3.8`），
三个补丁文件均已用 `ast.parse(feature_version=(3,8))` 校验 **3.8 语法兼容**。

---

## 三、安全修复（已实测）

| 测试 | 请求 | 结果 |
|---|---|---|
| T1 SSRF（knowledge） | `POST /knowledge/query` + `base_url=https://evil.example.com/v1` | **400** `{"error":"base_url not allowed (only https://api.deepseek.com)"}` |
| T2 SSRF（literature） | `POST /literature/api/summarize/paper` + `base_url=…evil…` | **400** `{"error":"base_url not allowed"}` |
| T3 无 key（/api/chat） | `POST /api/chat {"message":"hi","api_url":"…evil…"}` | **401** `API Key not configured. Click ⚙ to set your own DeepSeek API key.` |
| T4 超长消息 | `/api/chat` 40,000 字符 | **413** `Message too long (max 32 KB).` |
| T5 限流（knowledge） | `/knowledge/query` 连发 25 次 | `400×11` 后 `429×14`（burst=10+1 首包，符合预期） |
| T6 限流（literature） | `/literature/api/summarize/paper` 连发 | 出现 429；回填后单发 → 400（限流器放行） |
| T7 限流对照 | `/knowledge/search`（未限流）连发 25 次 | **25×200**（证明限流是定向的，不是全局误伤） |

`nginx -T` 生效配置确认新增 zone 与两个 `limit_req` 块；`nginx error.log` 仅出现本次测试触发的
`limiting requests, excess: 10.x by zone "pvdb_llm"`（限流生效的直接证据），无其他报错。

**限流参数**：`limit_req_zone $binary_remote_addr zone=pvdb_llm:10m rate=30r/m;`
（`/knowledge/query` 与 `/literature/api/summarize/*` 共用，`burst=10 nodelay`，`limit_req_status 429`）。
选 `30r/m` 的理由：这两处匿名即可消耗服务器 DeepSeek key，而正常交互式提问远低于该速率。

---

## 四、零回归验证

| 检查 | 结果 |
|---|---|
| `/lib/bootstrap.min.css` | **200**，232,914 B（自建静态库仍可达） |
| `/primers/` 页面 | **200**；`cdn.jsdelivr.net` 出现 **0** 次，`/lib/` 出现 **3** 次（**未引入 CDN 回归**） |
| knowledge 搜索 | `GET /knowledge/search?q=cucumber mosaic virus` → 返回**真实** DPV 记录（Family Bromoviridae / Genus Cucumovirus / Acronym CMV） |
| literature API | `GET /literature/api/papers?limit=3` → 返回**真实**论文数据（last_updated 2026-10-05） |
| 全站 23 个入口 | `/`、`/reference/`、`/primers/`、`/knowledge/`、`/literature/`、`/explorer/`、`/association/`、`/network/`、`/phylo/`、`/phylo/molecular/`、`/eve/`、`/metabuli/`、`/genes/`、`/help/`、`/structures3d/`、`/uniprot3d/webapp/`、`/vector/`、`/pamirdb/`、`/onekp/`、`/photos/`、`/download.html`、`/resources.html`、`/i18n.js` → **全部 200** |
| 三个 systemd 服务 | `primer-web` / `knowledge-rag` / `literature-tracker` 均 **active (running)** |

> 注（同日稍后）：`/uniprot3d/webapp/` 已并入统一入口 `/structures3d/` 并 301；`/help/fold.html` 一度也 301 过去，同日后续调整**已撤销**（该帮助页独立保留）。再稍后又有两次调整：① 从统一入口摘除「预测管线」标签；② 外壳「Atlas 单页化」——「统计面板」标签并入「结构总览」一页，外壳由三标签收为两标签，`/structures3d/atlas/stats.html` 301 回 `atlas/`。见 `CHANGELOG.md` 2026-10-08 各条。上表为本次安全部署当时的实测快照，未回改。
| 环境变量 | literature 进程 `environ` 确认 `LLM_API_KEY` 由 env 文件加载（`LLM_BASE_URL`/`LLM_MODEL` 仍在 service 内，非机密） |

---

## 五、关键工程注意（两个踩过的坑）

### 5.1 ⚠ 行尾：补丁生成器差点写出 CRLF 回归

首次生成的 `patched_step5_web_server.py` 是 **CRLF**，而线上原件是 **LF**（2,473 行）。
根因：Python 的 `Path.read_text()` / `write_text()` 默认做**通用换行翻译**，在 Windows 上
`\n` 会被写成 `\r\n`。**判据 = CRLF/bareLF 增量**：改前 `crlf=0, bareLF=2473`，改后必须仍是
`crlf=0, bareLF=2473`。

**已修**：改用**字节级 I/O**（`read_bytes().decode()` / `write_bytes(encode())`），
并在生成器里加 `assert _d.count(b"\r\n") == 0`。修正后复核：step5 = LF（2473 行），
knowledge = LF，literature = CRLF（372 行）—— **三者行尾均与线上原件一致**。

### 5.2 `model` 回退是否保留 —— 有意保留

本地"安全版"里 `api_chat` 仍保留了 `if not model or model == "deepseek-chat": model = SERVER_AI_CONFIG.get("AI_MODEL", model)`。
`model` **既不是 key 也不是 URL**，不属 P0-5 范畴，且它是服务端对模型名的偏好（非机密）。
为**最小化 diff**、忠实于仓库既有修复，补丁版**保留了该回退**（已核对与本地安全版逐字节一致）。

### 5.3 补丁"只含预期改动"的证明

- **step5**：`线上原件 → 补丁版` 差异 = **恰好 6 处**（新增安全常量 / 前端去 `ai-api-url` ×3 /
  注释 / 请求体去 `api_url` / 后端固定 url+去 key 回退+长度守卫+401）。
  `补丁版 vs 本地安全版` 差异 = **仅 8 行 bootstrap/navbar UI**（本地安全版把 bootstrap 换成了
  jsdelivr CDN，是**国内不可用的回归**，故刻意**保留线上的 `/lib/`**）。
- **knowledge / literature**：`线上原件 → 本地安全版` 差异**全部**是安全项
  （SSRF 护栏 / token / 长度上限 / XSS 转义 / `httponly` / papers.json 缓存 / 不回显异常）。

---

## 六、回退方法（如需）

```bash
# 代码 + 配置一键回退
D=20261008_security
P=/opt/plant_virus_db
cp -p $P/primer_design_server/step5_web_server.py.bak_$D        $P/primer_design_server/step5_web_server.py
cp -p $P/plant_virus_db_pipeline/6.knowledge_rag/api_server.py.bak_$D   $P/plant_virus_db_pipeline/6.knowledge_rag/api_server.py
cp -p $P/plant_virus_db_pipeline/7.literature_tracker/api_server.py.bak_$D $P/plant_virus_db_pipeline/7.literature_tracker/api_server.py
cp -p /etc/nginx/conf.d/plant-virus.conf.bak_$D                  /etc/nginx/conf.d/plant-virus.conf
cp -p /etc/systemd/system/literature-tracker.service.bak_$D      /etc/systemd/system/literature-tracker.service
systemctl daemon-reload && nginx -t && systemctl reload nginx
systemctl restart primer-web knowledge-rag literature-tracker
# 注意: 回退 service 文件会同时把明文 key 带回 service（不推荐）；如需保留加固，只回退代码即可。
```

---

## 七、待老师处理（本次未做）

1. **⚠ 轮换泄露的 DeepSeek key**（`sk-a81b04…`，见 `SECURITY_REMEDIATION.md §二.3`）。
   现在它只存在于服务器 `/opt/plant_virus_db/literature-tracker.env`（600）与
   `/etc/systemd/system/literature-tracker.service.bak_20261008_security`（**备份里仍是明文**）。
   **轮换后**建议删除该备份中的明文行，或直接删除该备份。
2. 另有一个 key `AI_API_KEY=sk-fe1b95…` 位于 `/opt/plant_virus_db/.env`，本次**未动**，
   是否同批轮换请老师定。
3. `LITERATURE_API_TOKEN` 目前**未启用**（按决策）。若后续要启用，只需在
   `/opt/plant_virus_db/literature-tracker.env` 增加一行 `LITERATURE_API_TOKEN=<随机串>`
   并重启服务；前端需相应带上 `X-API-Token` 头（属功能变更，需老师确认）。

---

## 八、附：本地部署工件

目录 `.deploy_20261008/`（**已脱敏，不含任何明文密钥**）：

- `make_patch_step5.py` / `patched_step5_web_server.py`
- `make_patch_nginx_service.py` / `patched_nginx_plant-virus.conf` / `patched_literature-tracker.service`
- `orig_*`：线上原件快照（用于差分复现；`orig_literature-tracker.service` 中的 key 已脱敏为 `***REDACTED***`）
- 权威备份（含真实内容）在服务器 `*.bak_20261008_security`
