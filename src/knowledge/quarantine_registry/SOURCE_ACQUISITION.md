# 从 231 个国家/地区获取法规原文：可执行流程

QPD 首页写的是 **231 个国家/地区**，但这不是“231 份可下载的检疫法规原文”。  
以 2026-11-17 的 QPD 国家列表逐页统计：

| QPD 国家列表状态 | 数量 | 含义 |
|---|---:|---|
| 有 Regulation File(s) | **84** | 1 个文件 79 国；2 个文件 4 国；3 个文件 1 国 |
| `N/A` | **147** | QPD 国家页没有挂法规文件；可能只有 NPPO、通知、分布或检疫状态 |
| 合计 | **231** | 国家/地区覆盖数，不等于法规文本数 |

而且“有文件”也不等于“有完整检疫性有害生物名录”：

- 阿富汗：只有 `G/SPS/N/AFG/1–3` 等 WTO SPS 通知，没有 consolidated list。
- 阿尔巴尼亚：5 个 WTO SPS 通知 + 1 个 `HARMFUL_ORGANISMS...pdf` 名单。
- 澳大利亚：5 个 WTO SPS 通知 + `National_Priority_Plant_Pests.docx`。

所以正确做法不是“从 QPD 批量下载 231 份法规”，而是：

> **把 QPD 当线索索引，把原文追到 WTO SPS、IPPC 联系点、FAOLEX、国家公报/NPPO。**

不复制 QPD 的 status 字段，也不把 QPD 的二次整理当法律原文。

---

## 1. 先建“国家—机构—来源”注册表

每个国家至少一行：

```
iso3
country
region
authority                 # NPPO / 农业部 / 海关 / 植物检疫局
ippc_contact_url          # IPPC Official Contact Point
nppo_url                  # 官方机构
legal_portal_url          # 官方法规门户 / 公报
epping_country_url        # ePing 国家筛选
faolex_url                # FAOLEX 检索
source_status             # no_source / source_linked / file_found / entry_parsed
last_checked
notes
```

### 国家机构从哪里来

1. **IPPC Official Contact Points**（官方）
   - 页面：<https://www.ippc.int/en/countries/all/contactpoints/>
   - CSV：<https://www.ippc.int/en/countriescontacts/extractor/>
   - 字段：Country、Region、Organization、Contact Type、Email。
   - 用途：拿到 NPPO 名称与联系点；再用机构名找官网。

2. **IPPC 国家页 / NPPO 官网**
   - 用 IPPC 联系点里的 Organization 名称搜索官网。
   - 记录 `nppo_url`，不要只记录邮箱。

3. **区域组织**
   - EU：EUR-Lex
   - 北美：NAPPO / CFIA / APHIS
   - 亚太：APPPC 成员国 NPPO
   - 非洲：AU-IAPSC / 各国农业部
   - 南美：COSAVE 成员国

---

## 2. 找法律原文的四个入口

### A. WTO SPS 通知（最可规模化）

QPD 国家页里的 `G/SPS/N/XXX/NNN` 就是 WTO SPS 通知号。原文在 WTO 官方文档库：

```
https://docs.wto.org/imrd/directdoc.asp?DDFDocuments/t/G/SPS/NXXXNNN.docx
https://docs.wto.org/imrd/directdoc.asp?DDFDocuments/t/G/SPS/NXXXNNN.pdf
```

操作：

1. 在 QPD 国家页只抄 **通知号、标题、日期**，不抄 QPD 的状态。
2. 到 WTO docs 或 ePing 用通知号打开原文。
3. 记录：
   - `doc_number` = `G/SPS/N/ALB/215`
   - `instrument_type` = `sps_notification`
   - `date`
   - `language`
   - `candidate_url` = WTO 文档 URL
4. 判断文本类型：
   - 只有措施说明/摘要 → `source_linked`，不产生条目。
   - 含 Annex / pest list / quarantine list → 可进入条目解析。

ePing 检索：
<https://epingalert.org/en/Search>

### B. NPPO 官网 / 国家公报

适合有 consolidated quarantine list 的国家。检索式：

```
"quarantine pest list" site:<nppo-domain>
"lista de plagas cuarentenarias" site:<gov-domain>
"liste des organismes de quarantaine" site:<gov-domain>
"植物检疫性有害生物名录" site:<gov-domain>
```

重点看：

- Plant Protection Act / Plant Quarantine Act
- Quarantine Pest List / Regulated Pest List
- Annex / Schedule / 別表 / 名录
- 最新 amendment / 修订公告

记录法律层级：

```
instrument_type = law | regulation | ministerial_order | announcement | program_list
```

### C. FAOLEX

<https://www.fao.org/faolex/>

适合找：

- 植物保护法 / 植物检疫法
- 检疫性有害生物名录
- 进口禁令 / 紧急措施

FAOLEX 记录通常给：

- 国家
- 法规标题
- 通过日期
- 官方公报链接
- 全文 PDF

### D. 区域/国际数据库（只做线索）

- EPPO Global Database：病虫害分布/寄主/报道，不是国家法律原文。
- CABI Compendium：背景资料，不是法规原文。
- QPD：国家页可做“哪个国家可能有文件”的线索，不作为法律权威。

---

## 3. 下载与存证

用 `probe_sources.py` 批量探测候选 URL，记录 HTTP 状态、最终 URL、Content-Type、大小、SHA-256，可选保存本地副本。

```bash
python src/knowledge/quarantine_registry/probe_sources.py \
  src/knowledge/quarantine_registry/data/source_candidates.tsv \
  --download
```

输出：

```
src/knowledge/quarantine_registry/out/source_probe.tsv
src/knowledge/quarantine_registry/out/source_probe.json
src/knowledge/quarantine_registry/out/downloads/<ISO3>/<sha256>_<filename>
```

每条记录包含：

```
iso3, country, authority, instrument_title, instrument_type, doc_number,
date, language, candidate_url, source_tier,
status, http_status, final_url, content_type, bytes, sha256,
official_domain, duplicate_of, retrieved_at, local_path, error
```

### 文本提取

```bash
pdftotext -layout source.pdf source.txt
python - <<'PY'
from docx import Document
doc = Document("source.docx")
print("\n".join(p.text for p in doc.paragraphs))
PY
```

HTML 用 `trafilatura` 或 BeautifulSoup 清洗；不要直接把网页导航/页脚当正文。

---

## 4. 解析成法规条目

只有同时满足以下条件才写入 `data/statuses.tsv`：

1. 文本明确列出病毒/类病毒名称（拉丁名或官方英文名）。
2. 文本明确给出状态（quarantine / prohibited / regulated / RNQP / official control / eradicated）。
3. 能定位到条款：Annex / Schedule / 別表 / 公告号 / 页码 / 条目号。
4. 有官方 URL 或官方 PDF 的 SHA-256。

字段沿用现有模型：

```
jurisdiction_id
virus_name_raw
virus_ictv_name
eppo_code
status_raw
status_group
section
year_added
effective_date
source_url
source_tier
notes
```

名称匹配：

```python
from normalize import match_pest
raw, ictv = match_pest(raw_name)
```

未匹配的 raw name 保留，`match_status=unmatched`，不静默删除。

### 不要写入的情况

- 只有“采取措施”的 SPS 通知，没有 pest list → 只建 `source_registry` 行。
- 只有分布/报道，没有法规文本 → `source_linked`。
- 只有 QPD 的 status，没有官方原文 → 不写。
- 只有二手新闻/数据库摘要 → 不写。

---

## 5. 建议的分层推进

### Tier A：有 consolidated list 的国家（先做 20–30 个）

优先：

- 已有 entry-level：EU、CHN、JPN、KOR、USA、CAN + 27 个 NPPO（QPests 索引 + COL/ZAF/SAU/PAK/KEN 官方补录，2026-11-18）
- 有明确 PDF/HTML 名单：Albania、Australia、New Zealand、Brazil、India、UK、Argentina、Chile、Mexico、South Africa 等

目标：**每个国家 1 份主法规 + 若干 amendment**，逐条解析。

### Tier B：有 SPS 通知/文件但没有 consolidated list（约 84 国）

目标：建 `source_registry`，标记：

```
file_found / notification_only
```

能解析 Annex 的才进入条目层；否则只做 link-out。

### Tier C：QPD `N/A` 的 147 国

目标：只登记 NPPO/联系点，标记 `no_source`；不伪造条目。

---

## 6. 质量门槛

- 每条法规必须有：`source_url` + `section` + `date`。
- 同一国家多版本法规：保留历史行，用 `effective_date` 区分，不覆盖。
- 下载文件必须存 SHA-256；重复文件用 `duplicate_of` 标记。
- 语言：保留原文语言；英文/中文翻译只做辅助字段，不替代原文。
- 人工复核：每个国家至少抽 10% 条目回读原文。
- 运行 `python src/knowledge/quarantine_registry/audit_registry.py`，`AUDIT_OK` 才发布。

---

## 7. 现实预期

按这个流程：

- **231 个国家/地区**可以建“来源注册表”；
- 但真正能拿到**完整病毒/类病毒名录**的，首轮现实目标是 **30–50 个国家**；
- 84 个 QPD 有文件的国家里，很多只是 SPS 通知，不等于完整名单；
- 147 个 QPD `N/A` 国家，短期内只能做到 NPPO/link-out，不能凭空补条目。

一句话：**QPD 的 231 是“国家覆盖”，不是“231 份法规原文”；原文要靠 WTO SPS + NPPO + FAOLEX + 国家公报逐国追，QPD 只做线索。**
