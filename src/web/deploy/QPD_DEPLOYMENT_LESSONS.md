# QPD 部署与更新架构：我们该借什么、不借什么

对照对象：QPD（Quarantine Pest Database, NAR 2026）论文中的部署与更新描述。  
结论：**借“可复现部署 + 版本化数据 + 人工审核更新”，不照搬 Django/PostgreSQL/Tailwind 全套。**

## 1. QPD 的做法

| 层 | QPD |
|---|---|
| 部署 | Docker v28.1.1 |
| 后端 | Python 3.12.13 + Django 4.2.7 |
| 数据库 | PostgreSQL 18.3 |
| WSGI | Gunicorn 21.2.0 |
| Web | Nginx 1.21.5 |
| 前端 | Tailwind CSS 3.4.0 |
| 地图 | Leaflet 1.9.4 |
| 序列搜索 | 本地 NCBI BLAST+ 2.12.0 |
| 持久化 | 主机卷挂载：空间数据、媒体、其他持久数据 |
| 更新 | 半年一次；分子/分布自动检索；新法规/分类变更人工审核；疫情快速审核 |

## 2. 我们现在的状态

| 能力 | 我们 | 差距 |
|---|---|---|
| 反向代理 | Nginx | 已有 |
| WSGI | Gunicorn（API 2 workers × 4 threads；Explorer 1 worker × 4 threads，`--preload`） | 已有 |
| 进程管理 | systemd | 已有；但缺容器化 |
| 静态站 | Nginx + `src/web/site/` | 已有 |
| 数据层 | JSON/TSV + SQLite（引物）+ Qdrant（RAG） | 缺统一的关系型策展库 |
| 部署 | 各模块手工 deploy.sh + systemd | 缺 Compose/镜像/健康检查 |
| 更新 | 月度流水线 + 手工法规 registry + `DATA_VERSION` | 缺正式 review queue / release tag |
| 地图 | Plotly map（Explorer） | 缺独立 Leaflet 轻量地图 |
| BLAST | 无站内 BLAST；有 Metabuli/序列检索 | 可选缺口 |
| 数据卷 | 数据在仓库/主机目录 | 没有容器卷边界 |

## 3. 真正值得借的 6 件事

### 3.1 可复现部署：Docker Compose + 固定版本

不是把整个平台塞进一个镜像，而是把**运行时服务**容器化：

```
nginx        -> 静态 docs + 反代
api-gateway  -> gunicorn wsgi:app
explorer     -> gunicorn app:server --preload
postgres     -> curation / source_registry / review_queue
blast        -> 可选，本地 BLAST+ 服务
```

数据不放进镜像，挂主机卷：

```
./data/site                 -> /app/data/site:ro
./src/tools/coverage_audit/out     -> /app/coverage:ro
./src/knowledge/quarantine_registry/out-> /app/regulatory:ro
./blast_db                  -> /blast/db:ro
postgres_data               -> /var/lib/postgresql/data
```

固定版本（Python、Gunicorn、PostgreSQL、Nginx、BLAST+）写进镜像/Compose；镜像打 git SHA 或日期 tag。这样回滚是换 tag，不是“在服务器上改文件”。

### 3.2 PostgreSQL：只用于“策展与版本”，不替代静态发布

我们现在用 JSON/TSV 做发布层是对的：静态、可缓存、易审计。  
但法规/source registry 需要：

- 多版本法规（同一国家多个 amendment）
- 来源文档 hash、下载时间、HTTP 状态
- 人工审核状态（pending / accepted / rejected）
- 审核人、审核时间、备注
- release 版本与变更集

建议增加一个**小的 Postgres 策展库**，发布时导出 JSON/TSV 给静态站：

```
source_document     id, iso3, url, final_url, sha256, content_type, retrieved_at, status
regulation_entry    id, source_document_id, virus_raw, virus_ictv, status_raw, status_group,
                    section, effective_date, review_status, reviewer, reviewed_at
release             id, version, created_at, notes, git_sha
review_queue        id, kind, target_id, reason, assigned_to, status
```

原则：**Postgres 是工作台，JSON 是发布物。** 不让公网静态页直接依赖数据库。

### 3.3 半年更新 + 事件驱动快速通道

QPD 的节奏可以拆成我们自己的 SLA：

| 数据类型 | 频率 | 方式 |
|---|---|---|
| 分子/序列/结构 | 月度 | 自动流水线 |
| 分布/发生 | 月度或季度 | 自动抓取 + 质量检查 |
| 法规名录 | 季度/半年 | 人工审核后发布 |
| ICTV/MSL 分类 | 跟随 MSL 版本 | 批量重映射 + 审计 |
| 新发疫情/紧急法规 | 24–72h | 快速人工审核，单独标记 |
| 全站 release | 季度 | tag + changelog + 回滚点 |

关键不是“半年”这个数字，而是**自动层与人工层分开**：自动更新可以频繁，法规/分类变更必须过 review。

### 3.4 来源文档与 review queue

QPD 明确“新法规、监管文件、分类变更需人工审核”。我们应把它落成字段，而不是口头规则：

- `source_document.sha256`：同一 URL 内容变了要新建版本，不覆盖。
- `review_status`：`machine_ok` / `needs_review` / `accepted` / `rejected`。
- `review_reason`：名称未匹配、分类冲突、条款缺失、语言不确定、QPD/官方文本冲突。
- `release`：只有 `accepted` 的条目进入发布 JSON。
- 每次发布生成 `DATA_VERSION` + changelog + 条目数变化。

### 3.5 本地 BLAST+：可选，但值得预留

QPD 用本地 BLAST+ 做在线序列相似性搜索。我们有 8,787 参考基因组、213k 序列，技术上可以支持：

- 用户上传 FASTA → 本地 BLASTN/BLASTX → 命中参考库 → 链接实体页
- 限流、最大序列长度、超时、结果只返回 top N
- BLAST DB 独立卷，不放进 Web 镜像

但这是**独立服务**，不要塞进 API gateway 进程。优先级低于法规/来源层。

### 3.6 Leaflet 轻量地图

QPD 用 Leaflet 做交互地图。我们目前主要是 Plotly。可以借：

- `/country/` 的世界分布/覆盖地图
- `/qpd/` 的 84 个有文件国家 / 147 个 N/A 国家地图
- `/viruses/` 的 Top countries 点图

Leaflet + GeoJSON 比 Plotly 更轻，适合静态页；数据仍用我们自己的 `world.json` / country counts。

## 4. 不建议照搬

| QPD 做法 | 为什么不建议 |
|---|---|
| Django 全量替换 Flask/Dash | 迁移成本高，现有 API/Explorer 已稳定；收益主要是后台管理，可用小 Postgres + 管理脚本替代 |
| PostgreSQL 作为公网读层 | 静态 JSON/TSV + Nginx 缓存更简单、更快、更抗故障 |
| Tailwind 重构全部页面 | 现有 CSS 已统一，重写收益低 |
| 所有模块都 Docker 化 | 静态站、定时脚本不必容器化；只容器化长期运行服务 |
| 半年才更新疫情 | 疫情/紧急法规应走 24–72h 快速通道，不能等半年 |
| 复制 QPD 的 9,849 全类群 schema | 我们只做植物病毒；跨类群字段会稀释模型 |

## 5. 建议落地顺序

### Phase 1（低风险，1–2 天）
- 写 `deploy/docker-compose.yml`：nginx + api-gateway + explorer + postgres
- 数据卷只读挂载 `data/site`、`src/tools/coverage_audit/out`、`src/knowledge/quarantine_registry/out`
- 健康检查：`/api/v1/health`、`/explorer/`、`/qpd/`
- 保留现有 systemd 作为 fallback

### Phase 2（中风险，3–5 天）
- 建 Postgres `source_document` / `regulation_entry` / `review_queue` / `release`
- 把 `probe_sources.py` 的结果写入 `source_document`
- 发布脚本从 Postgres 导出 `data/site/virus_regulatory_status.json`
- 增加 `review_status` 门槛：未 accepted 不发布

### Phase 3（可选）
- BLAST+ 独立容器 + 队列/限流
- Leaflet 地图页
- 季度 release tag + changelog + 自动回滚脚本

## 6. 一句话

QPD 最值得借的是：**容器化固定运行时、数据与镜像分离、Postgres 做策展与版本、人工审核门槛、自动层/人工层分开更新、紧急事件快速通道。**  
最不值得借的是：为了“像 QPD”而把 Django/PostgreSQL/Tailwind 全套替换掉我们已稳定的 Flask/Dash/静态发布链。
