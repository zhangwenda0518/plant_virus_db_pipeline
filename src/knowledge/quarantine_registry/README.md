# src/knowledge/quarantine_registry — 植物病毒检疫法规注册表

从**官方法规/官方项目文本**整理的植物病毒检疫状态层。6 个核心辖区逐条来自官方法律/项目原文；其余 27 个 NPPO 通过 **QPests regulated-list 索引（Viruses/Viroids 分类）** 获取条目，并用哥伦比亚、南非、沙特、巴基斯坦、肯尼亚的官方页面补录。QPests 只作索引，不作为法律原文的替代。

## 运行

```bash
# 1) 抓取 QPests 27 国 Viruses/Viroids 条目（带分页、原始 TSV）
python src/knowledge/quarantine_registry/harvest_qpests.py

# 2) 生成 statuses_qpests.tsv，并更新 jurisdictions.tsv 的 coverage
python src/knowledge/quarantine_registry/import_qpests.py

# 3) 重建注册表并审计
python src/knowledge/quarantine_registry/build_registry.py
python src/knowledge/quarantine_registry/audit_registry.py
```

输出：

| 文件 | 内容 |
|---|---|
| `data/site/virus_regulatory_status.json` | 每条：辖区、病毒、状态、年份、条款、官方链接、匹配状态、family/genus、寄主计数、报告国家计数、freshness |
| `data/site/virus_regulatory_jurisdictions.json` | 33 个辖区的官方机构、来源 URL、覆盖级别、applies_to |
| `data/site/virus_regulatory_summary.json` | 聚合计数（含 freshness / host / report 覆盖） |
| `data/site/virus_country_reported.json` | 94 国“本库 GenBank 报告病毒 Top 40”（非 QPD） |
| `data/site/host_tree.json` | 3,290 个寄主 / 226 科 / 15,150 条 host–virus 关联；Cultivated/Wild + 作物类别 |
| `out/maxent_priority.tsv` | MaxEnt 试点优先病毒 30 个 |
| `out/maxent_status.txt` | MaxEnt 依赖/数据预检状态（当前 BLOCKED，不伪造模型） |
| `out/statuses.tsv` | 审计表（含 core + QPests 27 国） |
| `data/statuses_qpests.tsv` | 27 个 NPPO 的 entry-level 条目（可重新生成） |
| `data/qpests/` | QPests 各国 Viruses/Viroids 原始抓取 TSV |
| `out/qpests/downloads/` | 官方/机构法规文件副本（SHA-256 前缀命名） |
| `src/web/site/downloads/regulatory/` | 站点自留的每条监管记录来源文件副本（SHA-256 前缀命名，`/downloads/regulatory/` 可直接访问） |
| `data/site/virus_regulatory_docs.json` | `source_url` → 本地副本映射（status / bytes / sha256 / content_type / fetched_at） |
| `out/summary.json` | 构建摘要 |
| `out/audit.json` | 注册表硬性约束审计（重复 ID、缺失来源/条款、source-linked 越界、host tree 计数） |

页面：`/alerts/#regulatory`（Virus regulatory tab）、`/country/?iso3=CHN`（国家视图，三栏）、`/hosts/`（寄主植物树）、病毒实体页 Quarantine Status 区块。
API：`/api/v1/regulatory/status`、`/api/v1/regulatory/jurisdictions`、`/api/v1/regulatory/summary`、`/api/v1/regulatory/country-reported`、`/api/v1/hosts/tree`。

审计：`python src/knowledge/quarantine_registry/audit_registry.py`（`AUDIT_OK` 才算通过）。
法规原文镜像：`python src/knowledge/quarantine_registry/mirror_regulatory_docs.py`（缺文件时 `--only-missing`；复用 `data/site/country_files_mirror.json` 与 `out/qpests/downloads/`，APHIS 走 `?print=1`，EUR-Lex 需本机装有 Playwright 以通过 AWS WAF 挑战）。
寄主树构建：`python src/knowledge/quarantine_registry/build_host_tree.py`。
MaxEnt 预检：`python src/knowledge/quarantine_registry/maxent_pilot.py --select-only`（详见 [`MAXENT_PILOT.md`](MAXENT_PILOT.md)）。

QPD 对照与差距/路线图：见 [`QPD_COMPARISON.md`](QPD_COMPARISON.md)。QPD benchmark 数据层：`data/site/qpd_virus_taxa.json`（808 taxa）与 `data/site/qpd_countries.json`（231 国来源索引），页面 `/qpd/`，导入脚本 `scripts/import_qpd.py`。
231 国法规原文获取流程（WTO SPS / NPPO / FAOLEX / QPD 只做线索）：见 [`SOURCE_ACQUISITION.md`](SOURCE_ACQUISITION.md)；候选 URL 探针：`python src/knowledge/quarantine_registry/probe_sources.py data/source_candidates.tsv --download`。

## 当前条目级覆盖（2026-11-18）

| 辖区 | 官方文本 / 索引 | 条目 | 说明 |
|---|---|---:|---|
| EU-27 | Regulation (EU) 2019/2072, Annex II Part A/B F + Annex IV Parts A–L | 104 | Union quarantine pests + RNQPs；适用于 27 个成员国 |
| China | 农业部公告第 862 号（2007 名录）+ 2024 年第 845 号增补 | 46 | 2007 年 39 条（356–394）+ 2021 年 2 条（ToBRFV/MDMV）+ 2024 年 5 条（CLVd/HPWMoV/PCFVd/TCDVd/ToLCNDV） |
| Japan | 植物防疫法施行規則 別表一（検疫有害動植物） | 130 | ウイルス/ウイロイド；2026-06-17 最新改正 |
| Korea | APQA 금지병 list（Plant Protection Act） | 2 | 禁止病原体名单 13 条中的 2 个病毒/类病毒；管理/RNQP 名单未合并，partial |
| USA | APHIS 植物病虫害项目页 | 3 | CGMMV official control；plum pox eradicated；PVY nonquarantine regulated |
| Canada | CFIA List of pests regulated by Canada（Plant Protection Act） | 63 | 官方 regulated pest 表中的 Virus 条目；保留 CFIA Directive |
| 27 NPPO | QPests regulated-list（Viruses/Viroids）+ COL/ZAF/SAU/PAK/KEN 官方补录 | 1,606 | 22 国 QPests 条目级，4 国官方页面，1 国 legacy；每行带 source_url/section |
| **合计** | **33 个辖区** | **1,954** | **568 个病毒/类病毒名；1,824 匹配；130 条 raw/unmatched 保留** |

27 个 NPPO 的分国条目数：ARG 137、MEX 176、COL 184、PER 109、GBR 113、EGY 100、TUR 94、IND 86、ECU 82、THA 69、SAU 68、MAR 61、MYS 59、ISR 45、IDN 38、UKR 33、BRA 31、RUS 29、CHL 26、PHL 18、AUS 13、NZL 9、PAK 8、BGD 7、VNM 5、ZAF 4、KEN 2。

数据库模式：`QPests`（Quarantine Pest Database, <https://qpests.insect-genome.com>）的 country regulated-list 页面。`harvest_qpests.py` 只读取 `Category = Viruses/Viroids` 的条目，保留原始 `quarantine_status` 与 `year_added`；`import_qpests.py` 负责过滤非植物病毒类群、映射 `status_group`、去重并写入 `statuses_qpests.tsv`。

## 数据字段

```
status_id            稳定 ID
jurisdiction_id      EU / CHN / USA ...
jurisdiction_name
applies_to           EU 为 27 个 ISO3；国家为自身
iso3
virus_name_raw       官方文本中的名称
virus_ictv_name      匹配到的 ICTV/本库名（可为空）
match_status         exact / alias / unmatched
eppo_code            官方 EPPO code（若有）
status_raw           官方原文状态
status_group         quarantine / rnqp / official_control / eradicated / non_quarantine_regulated
year_added
effective_date
section              Annex/公告/页面条款
source_url
source_tier          official_law / official_program / qpests_curated / official_web
notes
```

## 来源与边界

- **EU**：EUR-Lex 官方文本；Annex II Part A/B F（Union quarantine）与 Annex IV Parts A–L（RNQP）解析。EU 规则适用于成员国；各国额外国家名单尚未合并。
- **China**：农业农村部公告第 862 号（2007）39 条病毒/类病毒 + 公告第 413 号（2021）2 条（ToBRFV、MDMV）+ 公告第 845 号（2024）5 条（CLVd、HPWMoV、PCFVd、TCDVd、ToLCNDV）；2009–2013 年增补为非病毒生物。官方页：<http://www.moa.gov.cn/govpublic/ZZYGLS/202104/t20210416_6366027.htm>、<https://www.moa.gov.cn/govpublic/ZZYGLS/202412/t20241226_6468535.htm>。
- **USA**：仅 3 条 APHIS 明确状态，作为种子；不是完整美国管制名单。
- **27 个 NPPO**：以 QPests regulated-list 为索引，逐国取 `Viruses/Viroids` 条目；每行保留 `source_url`（QPests 法规文件或 QPests 页面）、`quarantine_status` 原文、`year_added`。哥伦比亚（ICA 184 条）、南非（R.110 2025 合并本 4 条）、沙特（Decision 25006670 2025 病毒附件 68 条）、巴基斯坦（IPPC 2025 检疫名单 8 条）、肯尼亚（1961 Plant Protection Order First Schedule 2 条）使用官方页面/官方译本补录。QPests 状态是索引层，遇到法律文本差异以官方文件为准。
- **缺失不代表非管制**：没有条目只表示尚未整理。

## 规则

1. 法规状态 ≠ 疫情事件；`/alerts/` 的 Events 与 Virus regulatory 分开。
2. 官方原文状态保留；`status_group` 只是归一化。
3. 名称匹配显式标注；未匹配保留 raw name。
4. EU 的 `applies_to` 展开到 27 国；国家页对成员国显示 EU-level 规则，并注明国家补充名单未整理。
5. 不做风险评分，不做“全球是否管制”的推断。

## 维护

- 新增国家：在 `data/jurisdictions.tsv` 加一行；核心国家在 `data/statuses.tsv` 加条目，QPests 索引国家重跑 `harvest_qpests.py` + `import_qpests.py`。
- 刷新 QPests 层：重跑 `harvest_qpests.py`、`import_qpests.py`，再 `build_registry.py` + `audit_registry.py`；`import_qpests.py` 会覆盖 `statuses_qpests.tsv`，不重复追加。
- 新增法规版本：保留旧行并加 `effective_date`/`section`，不要覆盖历史。
- 每个条目必须有 `source_url` 与 `section`；没有出处的条目不进库。
