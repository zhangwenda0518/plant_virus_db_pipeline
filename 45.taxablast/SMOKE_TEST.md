# TaxaBLAST 实测记录 — 2026-12-06

目标服务器：`root@39.106.101.94`（阿里云 ECS，Alibaba Cloud Linux 8，4 vCPU / 14 GiB）

## 1. 本地镜像模式（已删除镜像，保留记录）

```bash
podman pull docker.1panel.live/curtish/ictv_taxablast:VMR_MSL41.v1.20260320.exemplar_only2.c8f06da
```

| 项目 | 值 |
|---|---|
| 镜像 ID | `3b4875e26ddc5e0baefb3765c60e1f43361ddae851e1f3173cbeba682b324dd0` |
| 与 Docker Hub manifest config digest | 一致 |
| 解压后大小 | 1,284,442,620 B ≈ 1.28 GB |
| 参考库 | VMR_MSL41，20,978 sequences / 629,623,110 bases |

单条 6,412 bp 序列 `HM119428.fa`：

- 退出码 0，耗时 **5.5 s**
- `tax_results.json` 18 KB、CSV 4.2 KB、HTML 128 KB
- `HM119428.1` → HITS，7 条命中
- top hit `Phlebovirus_candiruense-L-HM119407.1`，identity 81.787%，E=0
- species **Phlebovirus candiruense**（与 ICTV 仓库 MSL40 预期结果物种一致）

> 该镜像在外接模式验证后曾删除，2026-12-06 按最终方案重新拉回并切回本地后端。

## 2. 外接 ICTV 公共服务（当前生产模式）

### 2.1 接口发现

- 页面 `https://ictv.global/search/taxablast` 的 `drupalSettings`：
  - `appServerURL = https://app.ictv.global`
  - `authToken`（JWT，公开嵌在页面中）
  - 匿名用户 pseudo-UID：页面用当前 Unix 时间戳
- `GET https://app.ictv.global/session/token`（Bearer）→ CSRF token
- `POST /upload-sequences`（Bearer + `X-CSRF-TOKEN`，JSON）
- `POST /get-taxablast-job` → 状态 + 完整结果
- `POST /get-taxablast-output-file` → base64 + gzip 的 CSV/HTML

### 2.2 直连测试

用 ICTV 自带测试序列 `HM119428.fa`（公开数据）：

| 项目 | 结果 |
|---|---|
| job UID | `689b5023f0db11f1a0331273ccd16f87` |
| status | `complete` |
| duration | 5 s |
| project_name | `TaxaBLAST` |
| 命中 | `HM119428.1` HITS / 7 hits / *Phlebovirus candiruense* |
| CSV | base64+gzip，解码后 4,247 B，表头 16 列 |
| HTML | base64+gzip，解码后约 128 KB |

关键坑：

- `userUID = "0"` 会被 `createJob` 拒绝（`Invalid user UID`）；
  必须用页面同款的正整数 pseudo-UID。
- `job.user_uid` 是有符号 32 位 INT，UID 必须 < 2,147,483,647；
  第一版用 64 位哈希导致 `Out of range value for column 'user_uid'`，已改为 10 位。

## 3. 服务端到端（`TAXABLAST_BACKEND=ictv`）

| 步骤 | 结果 |
|---|---|
| `GET /api/health` | `backend=ictv`，`ready=true`，`remote_url=https://app.ictv.global` |
| `POST /api/jobs`（HM119428.fa，blastn） | 202，job `85cb2b05…` |
| 轮询 | running → **complete**，`1 sequence(s), 1 with hits, 4.0s (ICTV remote)` |
| 摘要 | top species *Phlebovirus candiruense* |
| `GET result.json` | 200，7,672 B |
| `GET files/HM119428.fa.csv` | 200，4,247 B（服务端从 ICTV 拉取并解压） |
| `GET download.zip` | 200，2,238 B，含 `tax_results.json` + `HM119428.fa.csv` |

### 删除镜像后复测

```bash
podman rmi docker.1panel.live/curtish/ictv_taxablast:VMR_MSL41.v1.20260320.exemplar_only2.c8f06da
```

- 再次提交同一序列：**complete，4.0 s**，top species 不变；
- `/api/health` 仍 `ready=true`（外接模式不检查本地镜像）；
- 磁盘：4.83 GB → **6.05 GB** 可用。

## 4. 边界测试

| 场景 | 结果 |
|---|---|
| 无 cookie 访问他人任务 | 404（按访客 cookie / 登录账号隔离） |
| FASTA 含非法字符 `ACGT!!` | 400 `invalid character in sequence line` |
| 非 FASTA 扩展名 `.bin` | 400，返回允许的扩展名列表 |
| 随机 1 kb 序列（无命中） | complete，`NO_HITS`，0 hits |
| ICTV 返回 503 / token 失效 | 提交返回 503；已完成的本地 JSON 不受影响 |

## 5. 切回本地服务器模式（最终状态）

按“服务器本地部署”的方案重新拉回镜像并把 `TAXABLAST_BACKEND` 改回 `local`：

| 项目 | 结果 |
|---|---|
| 镜像 | 1.28 GB，ID `3b4875e2…`，重新 pull 成功 |
| `/api/health` | `backend=local`，`ready=true`，`image_present=true` |
| 任务 | job `7d9b1aa0…`，`complete`，**5.6 s** |
| 摘要 | `HM119428.1` HITS / 7 hits / *Phlebovirus candiruense* |
| `result.json` | 200，18,103 B |
| `HM119428.fa.csv` | 200，4,205 B |
| 磁盘 | 本地镜像在位，剩余 **4.82 GB（94%）** |

外接后端代码仍保留，改 `TAXABLAST_BACKEND=ictv` 即可切回，无需改代码。

### 5.1 公网入口

`plant-virus.conf` 增加 `limit_req_zone` + `/taxablast/` 两个 location，
经 `scripts/sync_nginx_conf.sh push` 上线（`nginx -t` 通过，仅有一条既有的
duplicate MIME type 警告）。

| 请求 | 结果 |
|---|---|
| `GET /taxablast/` | 200，4,114 B，标题 `TaxaBLAST — 植物病毒数据库` |
| `GET /taxablast/static/style.css` | 200，7,795 B |
| `GET /taxablast/static/app.js` | 200，18,598 B |
| `GET /taxablast` | 301 → `/taxablast/` |
| `GET /taxablast/api/health` | `backend=local`，`ready=true`，`image_present=true` |
| `POST /taxablast/api/jobs` | 202，job `78e34315…` |
| 轮询 | **complete，5.3 s**，`HM119428.1` HITS / 7 hits / *Phlebovirus candiruense* |
| `result.json` | 200，18,103 B |
| `HM119428.fa.csv` | 200，4,205 B |

限流：提交入口 `= /taxablast/api/jobs` 6 r/min（burst 4）；页面/轮询/下载
120 r/min（burst 60）。

### 5.2 `/metabuli/` TaxaBLAST tab（Playwright 实测）

`9.metabuli/metabuli_page.html` 增加 `TaxaBLAST` tab + 懒加载 iframe
（`/taxablast/?embed=1`）；线上旧文件备份为
`metabuli_page.html.bak_taxablast_20261206_030325`。

浏览器（Chromium headless）实测：

| 步骤 | 结果 |
|---|---|
| 打开 `/metabuli/` | 标题正常，7 个 tab |
| 点击 `TaxaBLAST` | `#taxablastCard` 显示，iframe `src=/taxablast/?embed=1` |
| iframe 表单 | `#job-form` 可见，页头/说明已隐藏 |
| 选择 `HM119428.fa` | 文件列表显示 6.4 KB，提交按钮由 disabled → enabled |
| 点击提交 | job `9d76f663…`，**5.6 s complete** |
| 结果渲染 | HITS / 7 hits / *Phlebovirus candiruense*，JSON 链接 `api/jobs/…/result.json` |
| 控制台 | 无 pageerror / console error |

`X-Frame-Options: SAMEORIGIN` 由 nginx 继承，同源 iframe 可正常加载。

## 6. 结论与风险

- 最终采用**服务器本地镜像模式**：稳定、不依赖 ICTV 接口，序列不出服务器；
  单条序列 5.6 s，代价是 1.28 GB 镜像和 BLAST 时的 3 核/6 GB。
- 外接模式也已实测可用（4–5 s），但这是 ICTV 官网前端用的内部接口，
  不是正式 API；token/路径/返回结构可能变，`robots.txt` 对 `/search/` 是 Disallow。
- 外接模式会把序列发送到 ICTV，且无 SLA；大规模使用前应向 ICTV 申请许可。
- 两种后端可随时通过 `TAXABLAST_BACKEND=local|ictv` 切换，代码无需改动。
