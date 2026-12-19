# src/knowledge/outbreak_context — 疫情上下文采集层

官方害虫报告、官方警报、监管通报和快速信号的分层采集。**不是证据层，也不是风险评分**：
它回答“谁在什么时候报告了什么”，不回答“这个说法是否成立”。

## 快速运行

```bash
# 全量（EPPO 最近 60 期 + IPPC 国家页 + NAPPO + EFSA）
python src/knowledge/outbreak_context/run_all.py

# 只跑某几个源
python src/knowledge/outbreak_context/run_all.py --only eppo_reporting,nappo

# WTO ePing SPS 通报(需要免费 API key, https://apiportal.wto.org 注册):
#   set WTO_API_KEY=xxx   (或 --wto-key xxx)
#   python src/knowledge/outbreak_context/run_all.py --only eping

# 首次干净重建
python src/knowledge/outbreak_context/run_all.py --fresh --max-eppo-issues 120

# 只重新导出（不抓取）
python src/knowledge/outbreak_context/run_all.py --export-only
```

输出：

| 文件 | 内容 |
|---|---|
| `out/context.db` | SQLite：sources / events / event_revisions / runs |
| `out/context_events.tsv` | 当前事件审计表 |
| `out/source_status.json` | 各源最近运行状态/错误 |
| `out/summary.json` | 聚合计数 |
| `data/site/outbreak_context.json` | `/alerts/` 与 `/api/v1/context/events` 的数据 |
| `data/site/outbreak_sources.json` | `/alerts/` 来源状态表与 `/api/v1/context/sources` |
| `data/site/outbreak_summary.json` | KPI 聚合 |

## 分层（tier）

| tier | 含义 | 当前源 |
|---|---|---|
| `official_report` | NPPO 官方害虫报告（ISPM-17 风格） | IPPC、NAPPO Official Pest Reports |
| `official_alert` |  curated 警报/月报/ horizon scanning | EPPO Reporting Service、EPPO Alert List、EFSA |
| `regulatory` | 贸易/监管通报，不是疫情本身 | WTO ePing（链接层） |
| `signal` | 快速、常未证实 | ProMED（链接层） |
| `reference` | 参考/验证 datasheet，不是事件流 | CABI ISC/CPC、PlantwisePlus（链接层） |

## 当前接入状态

### live（适配器直接解析公开页面/订阅源）

- **EPPO Reporting Service**：`https://gd.eppo.int/reporting/`，月报；解析 `Rse-YYYY-MM` 归档与每月条目表。
- **EPPO Alert List**：`https://www.eppo.int/ACTIVITIES/plant_quarantine/alert_list`，按病毒/真菌/昆虫/植物等分组解析。
- **IPPC Official Pest Reports**：按国家页 `/en/countries/<country>/pestreports/` 解析，日期取自 URL；覆盖 30+ 国家，每国保留最近 40 条。
- **NAPPO**：`https://www.pestalerts.org/` 首页的 Official Pest Reports 与 Emerging Pest Alerts 两张表。
- **EFSA**：`https://www.efsa.europa.eu/en/all/rss`，按植物健康/害虫关键词过滤。

### link-only / manual（已登记，未自动抓取）

| 源 | 原因 |
|---|---|
| ProMED | 搜索/历史跳转登录；只保留首页/搜索/订阅链接 |
| WTO ePing | JavaScript 搜索应用，未发现公开 SPS 通知 API |
| EUROPHYT / TRACES | 底层记录部分仅 NPPO 可见 |
| USDA APHIS | 公开害虫页/新闻，但无稳定植物害虫警报 RSS |
| CFIA | 公开植物健康页，无稳定警报 feed |
| UK Plant Health Portal | 自动访问 403 |
| Australia DAFF | 自动访问受限 |
| NZ MPI | 公开站，无稳定警报 feed |
| China GACC / MARA | GACC 对自动访问返回 412；需人工/邮件 |
| CABI ISC / CPC | 订阅产品，只保留元数据 + 链接 |
| PlantwisePlus | 开放 fact sheet，非事件流 |

这些源仍会出现在 `/alerts/` 的 Source status 表里，用户可以直接跳到官方页面核对。

## 事件 schema（核心字段）

```
event_id            稳定 ID = hash(source_id + source_record_id)
source_id           来源
source_record_id    源内 ID（URL / issue#num / slug）
source_url          原始链接
title / summary     标题与短摘要
pest_name_raw       源里的病原/害虫名
pest_norm           归一化名
virus_ictv_name     命中的植物病毒 ICTV 名（可空）
host_name_raw       宿主（可空）
country_raw / country_iso3
category            源内分类（如 eppo_alert_viruses）
event_type          first_report / outbreak / new_host / interception / quarantine /
                    eradication / alert / official_report / emerging_alert / horizon_scan / report
status              confirmed / suspected / unknown
official            1/0
date_observed / date_reported / date_published
lang
content_hash        stable hash（不含 fetched_at）
revision            内容变更时 +1
first_seen_at / last_seen_at
cluster_key         pest + country + month + event-group，用于跨源“同一事件”提示
```

## 设计规则

1. **不合并成单一真相**：同一事件多源报道时保留各源记录；`cluster_key` 只用于 UI 提示“另有来源报道”，不覆盖字段。
2. **日期分开**：观察/报告/发布不互相替代。
3. **状态不升级**：疑似不会因为第二家报道自动变确认。
4. **计数不跨源相加**：面积、病例、受影响场所各自保留来源和时点。
5. **不可变修订**：内容变化时旧版本进入 `event_revisions`，`events` 保留当前版本与 `revision`。
6. **absence ≠ absence**：没有报告不等于没有疫情。
7. **不做风险评分**：只展示层级、状态、来源和日期。

## 许可与礼貌抓取

- 只抓公开页面；带标识 User-Agent；请求间有延迟；不绕过 403/412。
- ProMED/ISID：不镜像全文，只存标题/短摘录/链接。
- EPPO：版权内容，只存标题/日期/短摘录/链接。
- CABI：订阅内容，只存元数据 + 链接。
- 官方报告页：保留原始 URL 和抓取时间，便于复核。

## 与其他模块的关系

- `/alerts/`：前端浏览页。
- explorer 实体页：`Outbreak Context` 面板，按 `virus_ictv_name` 匹配。
- `src/web/api_gateway`：`/api/v1/context/events`、`/api/v1/context/sources`。
- `src/tools/coverage_audit`：缺口物种可反查是否有疫情报告；但**报告存在 ≠ 数据完整**。
- `src/knowledge/literature_tracker`：官方报告可作为文献追踪的补充线索。
