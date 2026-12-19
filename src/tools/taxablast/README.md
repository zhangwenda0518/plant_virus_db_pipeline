# src/tools/taxablast — ICTV TaxaBLAST 接入

> 2026-12-06 结论：
> **ICTV-Drupal 仓库里的 `ictv_taxablast_service` / `ictv_taxablast_ui` 不能直接装到本服务器**
> （它们是 Drupal 插件，不是独立应用）。
> TaxaBLAST 的**分类引擎可以**：当前按「服务器本地镜像」模式部署在
> `127.0.0.1:5031`，公网入口 **https://39.106.101.94/taxablast/**，同时作为
> **`/metabuli/` 的 TaxaBLAST tab** 内嵌（镜像 1.28 GB，序列不出服务器）；
> 外接 ICTV 公共服务作为可切换的备用后端。

## 1. 为什么 Drupal 模块不能直接部署

`ICTV-Virus-Knowledgebase/ICTV-Drupal` 是 ICTV 官网的自定义模块集合，仓库里没有：

| 缺什么 | 说明 |
|---|---|
| Drupal 核心 | 模块 `core_version_requirement: ^9 \|\| ^10 \|\| ^11`，需完整 Drupal 站点、composer 依赖、主题 |
| `ictv_apps` 数据库 | `job` / `job_file` / `v_job` / `term` 表 + 存储过程 `createJob`、`createJobFile`、`getTaxaBlastJob`、`searchTaxaBlastJobs`、`updateJobJSON`——都不在本仓库 |
| ICTV 站点环境 | 配置写死 `/var/www/dapp/web`、`/var/www/dapp/files/jobs`；REST 资源依赖 Drupal `rest`、`serialization`、`user` 与会话 |
| PHP 运行时 | 服务器当前没有 PHP |

走 Drupal 路线等于把整个 ICTV 官网（核心 + 数据库 + 主题 + 用户体系）搬过来，
成本高、耦合重，且没有官方数据库 dump。

## 2. 两种后端

| `TAXABLAST_BACKEND` | 行为 | 成本 | 数据去向 |
|---|---|---|---|
| `local`（当前） | 本机 Podman 跑 `curtish/ictv_taxablast` 镜像 | 镜像 1.28 GB + BLAST 3 核/6 GB | 不出本机 |
| `ictv`（备用） | 服务端转发到 `https://app.ictv.global`，轮询结果并落库 | 无本地镜像、几乎不吃 CPU | 序列会发送到 ICTV |

切换只改 systemd 的 `TAXABLAST_BACKEND` 后重启：

```bash
# 外接
sed -i 's/^Environment=TAXABLAST_BACKEND=.*/Environment=TAXABLAST_BACKEND=ictv/' \
  /etc/systemd/system/taxablast.service
systemctl daemon-reload && systemctl restart taxablast

# 本地（需先 podman pull）
sed -i 's/^Environment=TAXABLAST_BACKEND=.*/Environment=TAXABLAST_BACKEND=local/' \
  /etc/systemd/system/taxablast.service
systemctl daemon-reload && systemctl restart taxablast
```

## 3. 外接模式怎么工作

ICTV 官网页面 `https://ictv.global/search/taxablast` 的 `drupalSettings` 里带有：

- `appServerURL = https://app.ictv.global`
- 一个公开的 `authToken`（JWT）
- 匿名用户的 pseudo-UID 规则（页面用当前时间戳）

`ictv_remote.py` 按页面自身的调用链执行：

1. `GET /search/taxablast` → 解析 `appServerURL` / `authToken`（缓存 1 h）；
2. `GET {app}/session/token`（Bearer）→ CSRF token（缓存 5 min）；
3. `POST {app}/upload-sequences`，JSON：

   ```json
   {
     "files": [{"name": "x.fa", "contents": ">seq\nACGT..."}],
     "jobName": "x.fa",
     "maxHSPS": 5,
     "maxTargetSeqs": 5,
     "task": "blastn",
     "userEmail": "NO_EMAIL",
     "userUID": "1796496357"
   }
   ```

4. `POST {app}/get-taxablast-job` `{"jobUID": "..."}` 轮询；
5. 完成后响应里的 `data` 就是完整 `tax_results.json`；
6. CSV/HTML 通过 `POST {app}/get-taxablast-output-file` 按需取回
   （base64 + gzip，服务端解压后返回）。

`userUID` 由本站访客 cookie / 登录账号哈希成稳定的 10 位数字（< 2^31，
避免 ICTV `job.user_uid` 有符号 INT 溢出），用于回查任务和结果文件。

## 4. 风险与合规（重要）

- **不是正式 API**：这是 ICTV 官网前端使用的 Drupal REST 接口，token、路径、
  返回结构都可能随官网改版变化；对方也可能随时限流或封禁。
- **robots.txt 对 `/search/` 是 Disallow**。虽然本服务是用户主动提交、不是爬虫，
  但大规模自动化使用前应先向 ICTV 申请许可（官网有 “API Access” 页面，
  联系 `info@ictv.global`）。
- **无 SLA**：ICTV 服务不可用时，本服务返回 503；已完成的 JSON 结果仍保留在本地。
- **隐私**：外接模式下序列会离开本服务器。页面已明确提示“请勿提交敏感或未公开序列”。
- 我们做了三层限流：单 worker 串行、提交最小间隔 5 s、nginx POST 6 r/min
  （页面/轮询 GET 120 r/min）；登录用户另有每日配额。请勿把它当成批量计算集群。
- 如果 ICTV 明确反对或接口失效，切回 `TAXABLAST_BACKEND=local` 即可。

## 5. 服务器现状（2026-12-06 实测）

| 项目 | 值 |
|---|---|
| 主机 | 阿里云 ECS `39.106.101.94`，Alibaba Cloud Linux 8，内核 5.10 |
| CPU / 内存 | 4 vCPU / 14 GiB |
| 磁盘 | `/` 79 GB；本地镜像在位时剩余 **4.8 GB（94%）** |
| 容器 | Podman 4.9.4（本地模式用；当前外接模式不需要） |
| 数据库 | MariaDB 10.5 已安装但 inactive（本服务不需要） |
| PHP | 未安装（本方案不需要） |
| Python | 系统 3.6；`/usr/bin/python3.8` + 独立 venv |
| 服务 | `taxablast.service` active，监听 `127.0.0.1:5031`；公网 `https://39.106.101.94/taxablast/` |

> 磁盘仍是长期约束：结果默认保留 3 天 / 最多 200 个任务。外接模式单个任务
> 只落 JSON + 少量元数据（通常 < 100 KB），压力比本地模式小得多。

## 6. 部署

### 6.1 本地模式（当前）

镜像已拉取（1.28 GB），服务已指向 `local`。重新部署：

```bash
cd src/tools/taxablast
bash deploy.sh
```

脚本会：语法检查 → 备份线上旧文件 → 上传代码 → 建 venv + pip（清华源）
→ 安装 `taxablast.service` → 重启 → 健康检查。

### 6.2 外接模式（备用，无需镜像）

```bash
# 把 service 的 TAXABLAST_BACKEND 改成 ictv 后重启
sed -i 's/^Environment=TAXABLAST_BACKEND=.*/Environment=TAXABLAST_BACKEND=ictv/' \
  /etc/systemd/system/taxablast.service
systemctl daemon-reload && systemctl restart taxablast
```

外接模式的接口细节与风险见第 3、4 节；切回本地时重新 pull 镜像并改回
`TAXABLAST_BACKEND=local` 即可。

### 6.3 nginx（已配置）

2026-12-06 已把 `limit_req_zone` 和两个 `location` 合并进仓库根目录的
`plant-virus.conf`，并通过 `scripts/sync_nginx_conf.sh push` 上线
（自动备份 + `nginx -t` + 失败回滚）。

- 页面：`https://39.106.101.94/taxablast/`
- 提交：`POST /taxablast/api/jobs`（6 r/min）
- 页面/轮询/下载：120 r/min

新环境部署时，把 `src/tools/taxablast/nginx_taxablast.conf` 的两段合并进
`plant-virus.conf` 后同样走 `push`，不要直接改 `/etc/nginx`。

### 6.4 `/metabuli/` tab 集成

2026-12-06 在 `9.metabuli/metabuli_page.html` 增加：

- 导航按钮 `TaxaBLAST`（`data-tab="taxablast"`）；
- `#taxablastCard` + `#taxablastFrame`，首次点开时才设置
  `src="/taxablast/?embed=1"`（懒加载）；
- `switchTab()` 中隐藏共享输入/提交卡，只显示 iframe；
- `TAB_INFO.taxablast` 提供 hero 文案。

`/taxablast/?embed=1` 由本服务的模板 `body.embed` 隐藏重复的
topbar / hero / 说明卡。iframe 同源，`X-Frame-Options: SAMEORIGIN` 允许。

线上旧文件已备份为
`9.metabuli/metabuli_page.html.bak_taxablast_<timestamp>`；回滚直接覆盖回去
即可（该页每次请求读取，无需重启）。

### 6.5 任务中心与可分享链接（2026-12-06）

- **未注册用户可直接提交**；访客 cookie（`pvdb_guest`）只用于限流与本机记录，不再限制结果读取。
- 每个任务有 32 位十六进制 UID；`https://…/taxablast/?job=<uid>` 是分享链接——任何拿到链接的人
  都能在 3 天内查看结果（只读），无需登录。这与 ICTV TaxaBLAST 的 job UID 模型一致。
- 任务中心 = 本浏览器 localStorage 记录 + URL 中的任务；卡片显示名称、UID、提交时间、用时、
  引擎、参考库/程序、保留到期日，并提供「复制链接」、JSON、ZIP；每条序列保留
  View hits（展开命中表）、CSV、HTML。
- 任务名称可选（`name`，≤200 字符），默认取第一个上传文件名。
- API 的 `owner` / `user_uid` 不对外返回；公开读取以不可猜测的 UID 作为能力凭证。
- 结果保留 `TAXABLAST_RETENTION_DAYS`（默认 3 天）/ 最多 200 个任务，后台每 6 h 清理。

## 7. API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/taxablast/api/jobs` | multipart：`files`（可多个）、`task`、`max_target_seqs`、`max_hsps`、`name`（可选） |
| GET | `/taxablast/api/jobs/<id>` | **公开（凭 job UID）**：状态 + 精简结果 + `duration` / `expires_at` / `backend` / `engine` |
| GET | `/taxablast/api/jobs/<id>/result.json` | **公开（凭 job UID）**：完整 `tax_results.json` |
| GET | `/taxablast/api/jobs/<id>/files/<name>` | **公开（凭 job UID）**：单序列 CSV / HTML（外接模式按需向 ICTV 拉取） |
| GET | `/taxablast/api/jobs/<id>/download.zip` | **公开（凭 job UID）**：结果 JSON + CSV（外接模式最多打包 20 个 CSV） |
| GET | `/taxablast/api/health` | `backend` / `ready` / 磁盘余量 / 限额 / `retention_days` |

任务异步执行，前端 1.5 s 轮询；外接模式单 worker 串行提交，最小间隔 5 s。
任务读取凭不可猜测的 job UID（分享链接）；`owner` / `user_uid` 不出现在 API 响应中。

## 8. 限额与运维

| 变量 | 默认 | 含义 |
|---|---|---|
| `TAXABLAST_MAX_BYTES` | 500 MB | 单次上传总大小 |
| `TAXABLAST_MAX_RECORDS` | 100 | 单次提交序列条数（对齐 ICTV） |
| `TAXABLAST_TIMEOUT` | 1800 s | 单任务超时 |
| `TAXABLAST_ICTV_MIN_INTERVAL` | 5 s | 两次提交到 ICTV 的最小间隔 |
| `TAXABLAST_RETENTION_DAYS` | 30 | 结果保留天数，后台每 6 h 清理 |
| `TAXABLAST_MAX_JOBS` | 200 | 最多保留任务数 |
| `TAXABLAST_DAILY_LIMIT` | 50 | 登录用户每日任务数 |

日志：`journalctl -u taxablast -f`、`/var/log/taxablast.log`、单任务 `job.log`。
外接模式不会记录 token；只记录 jobUID 和状态。

## 9. 验证记录

2026-12-06 实测，详见 `SMOKE_TEST.md`：

- 本地镜像模式（当前）：单条 6,412 bp 序列 **5.6 s**，命中 *Phlebovirus candiruense*；
- 公网入口 `https://39.106.101.94/taxablast/`：页面/静态资源 200，提交任务 **5.3 s** 完成，
  JSON 18 KB、CSV 4.2 KB 正常下载；
- `/metabuli/` 的 TaxaBLAST tab：Playwright 实测点击、iframe 加载、选文件、
  提交 job `9d76f663…`，**5.6 s** 完成并渲染结果，无 JS 控制台报错；
- 外接模式（备用）：`app.ictv.global` 提交后 4–5 s `complete`，JSON / CSV / ZIP 正常；
- 无命中、非法字符、非法扩展名均按预期处理；
- **任务中心/分享链接（2026-12-06）**：未登录提交 600 bp 序列（`E2E guest job`），6.7 s 完成、
  5 条命中；在**无 cookie 的新浏览器**打开 `?job=<uid>` 可查看命中表 / CSV / JSON / ZIP；
  「复制链接」得到干净的 `https://…/taxablast/?job=<uid>`；响应中无 `owner`/`user_uid`；
  测试任务已清理；
- 两种后端切换后都做过端到端复测，任务与结果文件均可正常读取。

## 10. 许可与引用

- 引擎与参考数据：ICTV `ICTVtaxablast`（见其 `LICENSE.txt`），分类数据版权归 ICTV。
- 外接模式使用的是 ICTV 官网公共服务，请遵守其使用条款并控制调用量。
- 本目录只包含 Web 外壳代码，未复制镜像内的参考数据库。
