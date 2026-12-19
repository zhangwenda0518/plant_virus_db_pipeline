# vgv_jobs — VGV 动态多序列 job 服务

Flask 服务（`app.py`），给 `/tools/vgv/select_sequences/` 提供动态比对任务。

## 接口

- `POST /submit`
  - `{"accessions":["NC_038448.1", ...], "title":"..."}` 或
  - `{"fasta":">a
ACGT...", "title":"..."}`
  - `"treetime": true`：额外跑 TreeTime 分子钟（仅 accession 模式，且 ≥3 条有
    日期；优先 `Collection_Date`，缺失时用 `Release_Date` 回退并计入
    `release_date_tips`；日期读 `data/site/Plant_Virus_Full.Info.tsv`，缺月按 7 月、
    缺日按 15 日，与主平台 `phylodyn_kit.date_to_decimal` 同口径）
  - `"trait": "region"`（默认）/ `"species"` / `"host"` / `"genus"`：TreeTime mugration
    使用的离散状态列，写 `<id>.phylogeo.json`
  - 返回 `202 {"job_id","status_url"}`
- `GET /jobs/<job_id>` → `queued|running|done|error` + `url` + `treetime` / `phylogeo` 摘要
- `GET /jobs` → 最近 20 个任务
- `GET /health`

### Submit Data 审核队列（2026-12-08）

- `POST /submit/api/submissions` — `/submit.html` 的 JSON 入口：
  `{"type":"sequence|photo|structure|primer","contributor":"…","email":"…","fields":{…}}`；
  写入 `submissions` 表，状态固定为 `pending`，返回 `201 {"ok":true,"id":"sub_…","status":"pending"}`。
  只接受同源 JSON（≤64 KB），带 IP / 访客 / 账号三级频率限制与 honeypot。
- `GET /submit/api/submissions/<id>` — 提交人自查：`pending|approved|rejected` + 审核备注。
- `/admin/submissions` — 管理员审核页；approve/reject/reopen。审核动作会把 JSON 副本写到
  `<VGV_EVO_ROOT>/submissions/approved|rejected/<id>.json` 供入库流程读取，**不会自动改库**。
- 文件附件（FASTA / PDB / 照片）仍走 `src/web/site/submit.html` 的 GitHub fallback 或邮件，
  JSON 入口不接收 multipart。

### 比对资产与下游接口

每个完成的 job 在 job 目录持久化：

- `aligned.fa`：MAFFT/用户提供的比对
- `metadata.tsv`：每条序列一行（species/family/segment/date/year/date_source/country/geo_location/host/molecule/complete/length/edited/source）
- `reference.json`：Ref-virus genome + CDS/ORF 坐标
- `job.json`：bundle manifest

公开结果目录 `public/mul/<job_id>.mutation.json` / `.windows.json` 由同一 job 派生。

- `GET /jobs/<id>/alignment` → aligned FASTA
- `GET /jobs/<id>/metadata` → metadata TSV
- `GET /jobs/<id>/reference` → reference genome/CDS JSON
- `GET /jobs/<id>/mutation[?format=csv|vcf]` → reference-based variant table（含同义/错义/stop/indel/重叠 CDS；VCF 仅 SNV）
- `GET /jobs/<id>/windows[?format=csv]` → 20 nt 保守窗口（引物候选）
- `GET /jobs/<id>/bundle` → ZIP（alignment + metadata + reference + variation + mutation + windows + tree）
- `GET /jobs/<id>/cds?index=N` → 将第 N 个 CDS 投影成 codon-aligned FASTA，供 WALRUS 直接载入

独立输入模式：`POST /submit` 也接受 `{"aligned_fasta":"...", "metadata_tsv":"...", "tree_nwk":"...", "ref":"..."}`；
不重跑 MAFFT，仍生成同一套 bundle、变异表、保守窗口和下游接口。

自有原始序列（02 步「Upload my sequences」/ 03 步 API）：`POST /submit` 接受
`{"upload":true, "fasta":"...", "metadata_tsv":"name<TAB>date<TAB>region<TAB>host", "trait":"region"}`；
未比对序列先跑 MAFFT，再按 metadata 的日期/地区跑 TreeTime 定年与 mugration。
`metadata_tsv` ≥3 条日期才定年，≥2 种地区才迁移；TreeTime 数值失败只标记
`date=error`，不会丢弃变异/比对结果。FASTA 上限 2 MB / 200 条 / 60 kb 每条。

### 共识引物设计（VHIRPrimerLab，外部 GPL-3.0）

`POST /jobs/<id>/primers` 在 job 的 aligned FASTA 上运行
[VHIRPrimerLab](https://github.com/ValldHebron-Bioinformatics/VHIRPrimerLab)：

```json
{"amplicons": 8, "amplicon_len": 400, "min_coverage": 95,
 "allow_degenerate": true, "tile_region": "CP:1001-1800"}
```

它会对每条序列逐一检查引物（3′ mismatch 规则），支持 IUPAC 简并引物、两池 amplicon tiling、
覆盖率排序；返回 `primers.tsv` / `amplicons.tsv` / `scheme.bed` / report，并保存
`public/mul/<id>.primers.json`。`GET /jobs/<id>/primers?format=tsv|amplicons|bed` 下载。

运行时是独立 venv（默认 `/opt/plant_virus_db/vhirprimerlab-venv/bin/python`，可用
`VGV_VHIR_PYTHON` 覆盖），源码安装在 `/opt/plant_virus_db/vhirprimerlab-src`，**未修改**；
GPL-3.0-or-later，作为独立子进程调用，不并入本仓库代码。缺失时 `/health` 的 `vhir=false`，
端点返回 503/500。

## 流程

accessions → `src/web/site/tools/vgv/track/<acc>/seq.json`；或粘贴 FASTA
→ MAFFT `--auto` → **FastTree `-nt -gtr -nosupport -quiet`**（默认；找不到 FastTree 时回退 Biopython NJ）
→（可选 `treetime:true`）`tools/treetime_runner.py` 定年：
   `divergence_tree.nwk`（替换/位点）+ `timetree.nwk`（年），写 `<id>.treetime.json`
→（同一次 TreeTime job）`tools/phylogeo_runner.py` 在 divergence tree 上跑 TreeTime mugration，
   把节点状态映射到 timetree，输出 `<id>.phylogeo.json`（走廊 / 逐年迁移事件 / GTR）
→ `<id>.treetime_plot.json`（年代树 segments/tips、RTT points/fit、LTT curve）
→ `tools/vgv_msa_export.py` 写 `src/web/site/tools/vgv/json/mul/jobID=<id>`、
`<id>.nwk`（时间树）、`jobs.json`。

## 限制

≥3 条、≤200 条、单条 ≤60 kb、FASTA ≤2 MB；2 个并发 worker；MAFFT 300 s、FastTree 300 s；
TreeTime 600 s、mugration 300 s、≥3 条带日期。nginx 侧 `limit_req zone=pvdb_submit burst=6` + 3 MB body。

## 部署

```bash
# FastTree（默认建树器；服务器已编译安装 2.1.11）
gcc -O3 -finline-functions -funroll-loops -o /usr/local/bin/FastTree FastTree.c -lm

# TreeTime（只有用 treetime:true 才需要）
/opt/miniconda3/bin/pip install phylo-treetime

# 服务（socket activation：监听 socket 由 systemd 持有，重启零 502）
install -m 644 vgv-jobs.service /etc/systemd/system/vgv-jobs.service
install -m 644 vgv-jobs.socket  /etc/systemd/system/vgv-jobs.socket
systemctl daemon-reload
systemctl enable --now vgv-jobs.socket
systemctl restart vgv-jobs
curl http://127.0.0.1:8072/health

# nginx
nginx -t && systemctl reload nginx
```

- **启动**：`app.py` 导入时只做轻量初始化，`Plant_Virus_Full.Info.tsv` /
  `Plant_Virus_Ref.fasta` / 序列索引在后台 warm-up 线程加载；请求通过
  `_DATA_READY` 等待（`/health` 最多等 10 s），worker 也不会在数据就绪前领任务。
  监听 socket 由 `vgv-jobs.socket` 持有，`systemctl restart vgv-jobs` 期间
  nginx 连接排队而不是 502（实测重启瞬间请求 200，等待约 7–8 s）。
- 环境变量：`VGV_MAFFT`（默认 `mafft`）、`VGV_PORT`（默认 8072）。
- 日志：`/var/log/vgv-jobs.log`；工作目录：`<VGV_EVO_ROOT>/jobs/<owner>/<job_id>`（默认 3 天清理）。

## 账号与管理员（2026-12-05 统一）

一套账号，两种角色，不再维护独立的“用户模式 / 管理员模式”密码：

| 入口 | 身份 | 说明 |
| --- | --- | --- |
| `/account/login`、`/account/register` | 游客 → user | 可选注册；登录后任务跨设备可见 |
| `/account/login`（用户名 `admin`） | admin | 用 `VGV_ADMIN_PASSWORD` 登录；首次登录创建**独立**管理员账号 `admin`（与邮箱账号分开） |
| `/account/` | user / admin | My jobs（统计卡 + 搜索 + 状态筛选）、Security |
| `/admin/`、`/admin/users` | admin | 任务管理、用户管理、角色/密码/禁用 |
| `/admin/submissions` | admin | Submit Data 审核队列：approve / reject / reopen，通过后导出 JSON |
| `/dev/` | admin | 服务健康、任务中心、审计入口（兼容旧 URL，现为管理控制台） |

- 管理员授权：`VGV_ADMIN_EMAILS=a@x.com,b@x.com`（**仅当平台还没有管理员时**，
  登录才会自动提权；环境变量优先）；或在 `/admin/users` 里把账号设为 `admin`
  （同样仅在没有管理员时允许）。**单管理员策略**：系统只允许一个 active admin，
  `/admin/users` 的 Make admin 按钮只在 0 个管理员时出现，API 也会拒绝第二个；
  最后一个管理员不能被降级/禁用/删除。
- **线上部署（2026-12-06）**：`VGV_ADMIN_EMAILS` 已清空；唯一管理员是独立用户名
  `admin`，`1771182368@qq.com` 是普通用户（保留其历史任务，无 Admin 徽标/后台入口）。
- 账号头像显示角色字母：**A** = 管理员，**U** = 普通用户；不使用邮箱首字符
  （数字邮箱会显示成 `1`，容易被误认为通知数/消息数）。
- 检索框防浏览器自动填充：site-nav 内置守卫 + 无导航页引入
  `/lib/autofill-guard.js`；只锁定 search/text 检索框（readonly→聚焦解锁），
  包含省略 `type` 属性的输入（`input:not([type])`，如 SRA 的 `#ttree-q`），
  中文「筛选/过滤」与 `-q` 后缀也识别；清除 `:-webkit-autofill` **和裸邮箱值**
  （Chrome 表单恢复不一定会带伪类）；`MutationObserver` 覆盖 DataTables 等
  后创建的检索框；登录/注册的 email/password 输入不锁定。`src/web/site/table.js`
  另做 URL 侧防护：自动填充的裸邮箱不会写进 `refState`/`?q=`，历史 URL 里的
  `?q=邮箱` 会被清除并 `replaceState`，否则刷新一次又会填回来；
  `/lib/autofill-guard.js` 单独 `no-cache`，避免 `/lib/` 的 7 天缓存让旧脚本继续跑。
  SRA 的 `_tree_shell` 与 4 个 `name="q"` 搜索框还在服务端直接输出
  `readonly` + 内联聚焦解锁，`_clean_q()` 丢弃 URL 里的裸邮箱——旧 JS 被缓存、
  或 Chrome 在 JS 之后才填充时也不会显示账号邮箱。
- `/account/login` 的标识符接受邮箱或用户名 `admin`；`admin` + `VGV_ADMIN_PASSWORD`
  是**独立管理员账号**：首次登录在 `users` 表创建 `email=admin, role=admin`，密码 hash
  与 bootstrap 密码同步；它有自己的任务历史，与任何邮箱账号（包括
  `1771182368@qq.com`）互不合并。`/admin/` 的共享密码入口保留为应急通道。
- 登录后的回跳：首页/站点导航/工具页的 “Sign in” 都带 `next=<当前页>`，登录成功回到
  原页面（通常是平台首页导航）；直接打开 `/account/` 未登录时，登录后仍回到 `/account/`。
- `/account/`、`/admin/` 与登录/注册页均注入 `/lib/site-nav.js` 全站导航；
  console 顶栏品牌与侧栏 “Platform home” 都指向 `/`（平台首页）。
- `PVDB_ADMIN_TOKEN` 是跨服务管理 token（metabuli 任务中心等）。管理员登录后，
  前端通过 `GET /account/admin-token` 自动领取；未配置时保留手动令牌输入框。
- 普通账号与游客看不到管理入口；`src/web/site/lib/mode.js` 先查
  `/account/whoami`，确认 `is_admin` 后显示 `.admin-only` 区块，
  不再有可点击的身份切换，也不读取 URL 或本地视图标记。
- 安全默认：登录先轮换 session；`/account|/admin` 的 POST 做同源 `Origin` 校验；
  `next` 只接受本地路径（拒绝 `//`、`/\`、`%5C`、绝对 URL、控制字符）；
  邮箱 ≤254、密码 8–256；未知账号同样跑一次 dummy PBKDF2（无枚举时间差）；
  账号管理员（role=admin）可审计任意未发布 job。
- **登出按设备**：`/account/logout` 只清当前浏览器的 Flask session 与 SSO cookie；
  修改密码、禁用账号、管理员重置密码仍会撤销该账号的所有设备会话。
- nginx 限流：登录/注册/改密走 `pvdb_auth`（30 r/min, burst 15）；
  `/account/whoami` 与 `/account/admin-token` 是每页调用的会话探测，走
  `pvdb_session`（120 r/min, burst 30），避免正常浏览把账号指示器打成 503。

## 统一任务中心 / `pvdb_jobs`（2026-12-06）

所有工具共用一张**任务注册表**（参考 ICTV-Drupal 的中心 `job` 表）：

- 模块：`tools/pvdb_jobs.py`，部署到 `/opt/plant_virus_db/pvdb_jobs.py`；
  各服务 `sys.path.insert(0, "/opt/plant_virus_db")` 后 `import pvdb_jobs`。
- 注册表：`/opt/plant_virus_db/job_registry/jobs.sqlite`（目录 0777、文件 0666，
  DELETE journal，root / pvdb-evo 跨用户可写；注册表行 3 天清理）。
- 一行任务：`service / job_id / owner / user_uid / title / status / message /
  url / public / created / updated / meta`。结果文件仍在各工具自己的目录。
- 页面：`/task-center/`（公开）。访客凭 `pvdb_guest` 看本浏览器任务，登录账号按
  `user_uid` 跨设备汇总；服务/状态/关键词筛选；所有任务可 Copy link，按 Job ID
  查询对所有人开放。
- **全局任务号只读开放（capability link）**：任何拿到有效 `job_id` 的人都能查看
  结果页面与下载（详情页/API/原始文件）；`owner`/`user_id` 仍记录用于 Task Center
  列表、跨设备认领和写操作（重试/删除等）权限，不限制读取。`pvdb_sso.can_access_job`
  统一返回可用；`pvdb_sso.can_manage_job` 保留原浏览器/账号校验。Fold、Docking、
  Virus Structure 和 Task Center 的链接都带 Job ID 深链。
- **统一保留 3 天**：`tools/pvdb_retention.py` 每小时由 systemd timer 运行，
  删除过期结果目录、各工具 SQLite/JSON 中的过期行，并跳过 `queued/running`。
  Timer：`pvdb-retention.timer`（`deploy/pvdb-retention.*`）。
- **任务隔离历史**：各工具仍把 `owner`/`user_id` 写入 Fold DB / Primer job.json /
  Docking result.json / NCBI package.json 与任务注册表；2026-12-18 起读取校验统一
  改为全局 capability link（有 Job ID 即可打开），写操作继续按 owner/账号校验。
  旧任务随 3 天保留期消失。TaxaBLAST 仍以 UID 作为公开分享凭证。
- **物理按用户分目录**：所有工具统一 `<tool_root>/<owner>/<job_id>`（owner 名由
  `pvdb_sso.owner_dir_name()` 生成）；旧平铺任务保留回退解析，随 3 天保留期退出。
  NCBI 的 `packages/`、`pipelines/`、`batches/` 同样按 owner 分层。

### Virus-Evolution 永久示例（2026-12-13）

`/tools/evolution/` 是独立首页（`src/web/site/tools/evolution/index.html`），工作台在
`/tools/evolution/app/index.html`；旧的 `index.html?jobID=…` 深链由首页脚本保留
query 转发到 `/app/`。首页「Example results｜示例结果」区块的 4 个任务不是硬编码截图，而是真实跑完的
公开任务（MAFFT + FastTree + TreeTime + 注释），归档在
`src/web/site/tools/evolution/examples/<job_id>/{job,results}`：

- `job/`：`aligned.fa`、`metadata.tsv`、`reference.json`、`job.json`、`status.json` 等；
- `results/`：`<job_id>.{variation,mutation,windows,treetime,treetime_plot,phylogeo}.json`、
  `<job_id>.nwk` 与 `jobID=<job_id>`。

服务器上通过两个符号链接接回 API：`evolution/jobs/_unknown/<job_id>` →
`examples/<job_id>/job`，以及 `evolution/public/mul/<file>` →
`examples/<job_id>/results/<file>`。保留脚本会跳过符号链接，因此这些示例不会随
3 天 TTL 被清理；同时数据库里没有对应行，`_can_access_job()` 按公开任务放行。

新增示例：先正常提交并等待 `done`，再在服务器上运行

```bash
python3 tools/evolution_example_archive.py vgv_YYYYMMDD_HHMMSS_xxxxxxxx
```

脚本会移动 job 目录与结果文件、建立符号链接、删除数据库行；最后把
`src/web/site/tools/evolution/examples/` 同步回本地 docs，并把新的 job_id / 物种 id /
统计数字补进首页的 `EXAMPLES` 与工作台的 `HERO_EXAMPLES`。

PVY 全基因组卡是**文献对照示例**：原生 TreeTime 得到 R² 0.09、rate 1.23e-3，
与 Gao et al. 2020（Virus Evolution, doi:10.1093/ve/veaa056）用 BEAST + 非重组
P3/CI/NIb 报道的 8.5e-5–1.34e-4 并列展示；页面会因 R² < 0.2 只显示拓扑树并隐藏迁移地图。
把队列从 66 条扩到 110 条后 R² 反而从 0.091 降到 0.006——瓶颈是重组/多谱系，
不是样本量；论文的 448 条原始数据也先降采样到 265 条，再做 RDP 非重组筛选得到 253 条。

替换示例时，把旧 job_id 加进首页 `ALIAS` 与工作台 `EXAMPLE_ALIASES`，旧分享链接会保留
`step` / `vtab` 并转到新示例。定年示例优先只选 `date_source=collection` 的序列；Release_Date 回退会在结果页显示警告，
而且通常会拉低 R²。示例队列也不要把 RefSeq 参考序列一起放进 `accessions`——参考株通常较古老
或高度分化，会把 TreeTime 的 R² 拉低到 `dating_reliable=false`，导致迁移地图被隐藏。

接入一个新工具只需两处：

```python
import pvdb_jobs

pvdb_jobs.register_job(
    "mytool", job_id, owner=owner, user_uid=uid,
    title="My tool · %s" % job_id, status="queued",
    url="/mytool/?job=" + job_id, public=False,
    meta={"kind": "..."})

pvdb_jobs.update_job("mytool", job_id, status="complete", message="")
```

已接入：TaxaBLAST、Virus-Evolution（`store.insert_job/set_state`）、
Virus-Identify/Metabuli（`_hist_record`）、Primer Design（`submit/_save_job`）、
Fold Web（`create_job/update_job`）、Docking（`api/dock|prep|batch|homology` +
`_worker`）、ORF Annotation（`run_job`）、NCBI Submission（`pipeline.write_state`
+ `build_batch`）。

`/etc/plant_virus-db/admin.env` 示例：

```bash
PVDB_ADMIN_TOKEN=...
VGV_ADMIN_PASSWORD=...
VGV_ADMIN_EMAILS=admin@example.com
```

