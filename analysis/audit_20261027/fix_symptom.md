# 症状维度修复：证据分级进表 + 516 条全量三态复核

日期：2026-10-27　执行：symptom-fix（task-7）　工作目录：`D:\桌面\C-host_classify\plant_virus_db_pipeline`
审计依据：`analysis/audit_20261027/symptom.md` §3.2 / §3.2 第 103 行 / §4 / §8 建议 4·5，`SUMMARY.md` P1-10 / P1-11

## 0. 一页结论

审计指出的两件事都成立，但**严重程度要用全量数据改口径**：审计"抽样 3 条可抓只有 1 条逐字"（n=3）在全量 749 句上变成**严格口径 469/749（62.6%）逐字、按标点归一化 515/749（68.8%）逐字**；C 级（同页上下文归属）396 条里 **254 条（64.1%）整句逐字**存在页面上。抽样里的 1/3 主要是两个技术假阴（UA 403、标点归一化），不是内容造假。

| 指标 | before | after | 说明 |
| --- | --- | --- | --- |
| `symptom_table.json` 行数 | 4,324 | **4,324** | 未动 |
| 表内列数（每行字段） | 10–15 | **+2** | 新增 `evidence_grade` / `verify_status` |
| `source=verified_evidence` 行 | 506 | 506 | 全部匹配到复核结果（506/506） |
| 其中带 `evidence_grade` | 0 | **506**（A 89 / B 29 / C 388） | 其余 3,818 行 = `legacy` |
| 其中带 `verify_status` | 0 | **506**（verbatim 348 / partial 32 / unreachable 126） | 其余 3,818 行 = `""` |
| `verified.jsonl` 字段 | 9 | **14** | 新增 5 个，原有 9 个一字未改 |
| 516 病毒三态 | 无 | **verbatim 355 / partial 33 / unreachable 128** | 68.8% / 6.4% / 24.8% |
| 749 句三态 | 无 | **verbatim 469 / partial 50 / unreachable 230** | 62.6% / 6.7% / 30.7% |
| C 级 396 条中 verbatim | 声称"已验证" | **254（64.1%）** | 见 §3 的限定条件 |

一句话：**"症状不可信"这个质疑，现在能用字段回答而不是用形容词**——每条症状自带 `evidence_grade`（证据来源层级）和 `verify_status`（本次逐字复核三态），C 级软证据在表里可直接筛出（388 行），不需要用户自己猜。

## 1. 复核口径（可复现）

脚本：`_probe/b1_recheck.py`（抓取+判定）、`_probe/b1_robots_diff.py`（robots 口径对比）、`_probe/b1_merge.py`（合表）

**抓取**：366 个独立页面（749 句去掉 `#fragment` 后的去重 URL），12 并发（末轮限速降到 3）、浏览器 UA、单条 20s 超时、HTTP 200 才读正文、HTML 上限 4 MB / PDF 上限 80 MB（PDF 截断会解不出字 → 假阴）。403 / 404 / timeout / 5xx 分别记账，**403 一律记 unreachable，不做任何绕过**。HTTP 429 按 §RFC 6585 语义退避重试（10s→30s，末轮 30s→90s + 同 host 8s 间隔）——退避是遵守对方限速，不是反爬绕过；403 从不重试。

**判定**（`match_ratio` 定义）：正文去 `<script>/<style>` → 去标签 → `html.unescape` → PDF 额外去连字符换行/软连字符 → 压缩空白 → 小写归一；把原句切成词序列，在上述正文词序列里求**最长连续逐字词串**，`match_ratio = 最长词串词数 / 原句词数`。

- `match_ratio ≥ 1.0`（整句连续命中）→ **verbatim**
- `0.6 ≤ ratio < 1.0` → **partial**
- 其余 / 打不开 → **unreachable**

`partial` 的 50 句分布：min 0.62、p25 0.77、中位 0.88、p75 0.94、max 0.97——不是"一半对一半"，多数只差一两个词。

本地 PDF（114 句）不联网，用 `fitz` 取指定页文本，`fitz` 失败回退 `pypdf`；page 是 1-based。

**robots 口径修正（重要）**：初版用标准库 `urllib.robotparser`，它是"首条匹配即返回"，把 agris 的 `Disallow: /` + `Allow: /search/*/records/` 判成禁止（与 RFC 9309 相反），误伤 63 条。改为自实现 `RobotsRFC`（最长匹配优先、等长时 Allow 优先、支持 `*`/`$`、按最具体 user-agent 组选规则）后，366 页里 **204 个 robots 决策改变、全部是"原本误禁 → 放行"**，无一例反向变禁（`_probe/b1_robots_diff.py` 实测）。

复现命令：

```
python _probe/b1_recheck.py                 # 首轮全量抓取（缓存 _probe/b1_cache.jsonl.gz）
python _probe/b1_recheck.py --retry-failed  # 只重试 conn_error/timeout/no_content/429/pdf_parse_error
python _probe/b1_recheck.py --retry-failed --slow   # 429 站点：3 并发 + 8s host 间隔 + 30/90s 退避
python _probe/b1_merge.py --dry             # 合表自检（不写盘）
python _probe/b1_merge.py                   # 写盘（先备份）
```

## 2. 三态结果

**病毒级**（516 条，取该病毒最好的一句）：

| 状态 | n | 占比 |
| --- | --- | --- |
| verbatim | **355** | 68.8% |
| partial | **33** | 6.4% |
| unreachable | **128** | 24.8% |

**句子级**（749 句）：

| 状态 | n | 占比 |
| --- | --- | --- |
| verbatim | **469** | 62.6% |
| partial | **50** | 6.7% |
| unreachable | **230** | 30.7% |

**按证据层级**（句子级，`tier` 取自 `evidence[].grade`）：

| tier | n | verbatim | partial | unreachable |
| --- | --- | --- | --- | --- |
| A_pdf（本地 PDF） | 114 | **104（91.2%）** | 9 | 1 |
| A_epmc | 5 | 0（0%） | 0 | 5 |
| B_web_high | 40 | 21（52.5%） | 4 | 15 |
| C_web_page | 168 | **110（65.5%）** | 8 | 50 |
| C_web_ctx | 422 | **234（55.5%）** | 29 | 159 |

（`A_epmc` 5 句全为 europepmc.org 的 **403**，不是文本问题；另注：`www.apsnet.org` 27 句本次带浏览器 UA 全部 200，26 句逐字、1 句 partial——审计当时的 apsnet 403 是 UA 问题。）

**不可核 230 句的构成**（全部落盘 `verify_status_detail`）：

| 原因 | n | 说明 |
| --- | --- | --- |
| `http_403` | 154 | www.sciencedirect.com 128、mendeley 7、pubmed 6、europepmc 5、encyclopedia.pub 5 等 |
| `low_match` | 51 | 页面可打但正文不含该句（多为期刊落地页：link.springer.com 37 条 ratio 0.03–0.08、ictv.global 5） |
| `robots_disallowed` | 18 | academia 10、kci.go.kr 5、dev.europepmc / openurl.ebsco / xueshu.baidu 各 1，**按规则放弃，未绕过** |
| `http_404` | 3 | archive.saulibrary.edu.bd:8080 |
| `no_content` | 2 | visualize.jove.com 返回 202 空壳 |
| `http_500` | 1 | dspacetest.ilri.org |
| `timeout` | 1 | search.isc.ac |

HTTP 状态总账：200 → 456、403 → 154、本地 PDF → 114、网络错 → 19、404 → 3、500 → 1、202 → 2。

## 3. C 级到底有多可信（对外口径）

**C 级 396 条：verbatim 254（64.1%）、partial 27、unreachable 115。**

按证据句算更细：C_web_ctx 55.5% 逐字、C_web_page 65.5% 逐字；A 级 91.1%、B 级 63.3%。层级顺序 A > C_web_page > C_web_ctx ≈ B，说明 `tier` 的排序基本有效，但 **B_web_high 并不比 C_web_page 更硬**（B 有 15/40 不可核），这一点与审计"按 tier 排可信度"的隐含假设不同，已在字段里如实体现。

**审计 §4 那 5 条的重判**（同口径、同法）：

| 病毒 | 站点 | 审计当时 | 本次复核 |
| --- | --- | --- | --- |
| Cotton leaf curl Rajasthan virus | agris.fao.org | 200 全句逐字 | **verbatim 1.00**（复现） |
| Bhendi yellow vein India betasatellite virus | ndrs.org.uk | 13/24 词，判 partial | 严格 0.54 / **去标点 1.00**（属归一化噪声） |
| Mulberry vein banding virus | journals.plos.org | 17/28 词，判 partial | 该句严格 0.57 / **去标点 1.00**；同病毒另一句 0.89 partial |
| East African cassava mosaic Cameroon virus | sciencedirect.com | 403 未核 | 403 未核（**复现**） |
| Wheat mosaic virus | apsnet.org | 403 未核 | **200，verbatim 1.00**（审计的 403 是 UA 问题，本次带浏览器 UA 可读） |

所以"1/3 逐字"里，**1 条是真实 403、2 条是标点归一化假阴**。全量敏感性分析：把"去标点后再算词串"作为次口径（`match_ratio_loose`，已随句落盘），**有 46 句从 unreachable/partial 升到 100% 命中**；次口径下 749 句为 verbatim 515 / partial 13 / unreachable 221，516 病毒为 verbatim 391 / partial 5 / unreachable 120，C 级 verbatim 比例升到 **72.2%**。主口径仍取严格值（469/355），因为它保守、可被别人用同样代码复现。

> **必须同时说清的一句话**：`verbatim` 只证明**这句话确实出现在这个 URL 的页面上**，不证明"这句话在讲这个病毒"。C 级 76.7% 的原罪是**归属靠同页上下文推断**（页面没把病毒名和症状写在同一句），逐字复核无法消除它。字段因此拆成两个维度——`evidence_grade=C` 表达"归属是推断"，`verify_status=verbatim` 表达"文本可核"，**两者不能互相顶替**。要真正消掉 C 级，得做"句内是否出现病毒名/异名/缩写"的实体判定，属于下一步（数据侧需要 virus 别名表），不在本任务范围。

## 4. 进表：字段与校验

**`docs/data/symptom_table.json`**（4,324 行不变，CRLF + indent=1 原格式保持）：

- 新增 `evidence_grade`：`A` / `B` / `C`（506 条 verified_evidence，取自该行 `grade` 首字母；`C_web_ctx`/`C_web_page` → `C`），非 verified 行统一 `legacy`（3,818 行）。
- 新增 `verify_status`：`verbatim` / `partial` / `unreachable`（506 条）；其余 3,818 行 `""`（空串 = 本表未复核，不臆造）。
- 校验（`_probe/b1_merge.py` 内置硬门禁，不过就 `sys.exit(2)` 不写盘）：
  - 行数 4,324 → 4,324 ✅
  - 剥掉两个新字段后重新序列化，与备份**逐字节相同** ✅（`table_existing_fields_unchanged: true`）
  - 506 条 verified_evidence **全部**匹配到复核记录（0 条未匹配）✅
- 备份：`docs/data/symptom_table.json.bak_before_evidence`（2,105,040 B，与改前逐字节相同；同名备份已存在时保留不覆盖）。

**`21.symptom_harvest/out/verified/verified.jsonl`**（516 行不变，新增 5 字段，原有 9 字段值一字未改）：

`verify_status` / `verify_status_detail` / `match_ratio` / `n_evidence_checked` / `checked_at`——病毒级取该病毒最好的一句（`verbatim > partial > unreachable`，同状态取 `match_ratio` 最大）。

**`21.symptom_harvest/out/verified/recheck_516.jsonl`**（新建，516 行）：病毒级汇总 + `checks[]` 逐句明细（`sentence`/`source_kind`/`url`/`site`/`tier`/`http_status`/`content_type`/`verify_status`/`verify_status_detail`/`match_ratio`/`match_ratio_loose`/`n_words`/`longest_verbatim`/`checked_at`，本地 PDF 另带 `pdf`/`pdf_page`）。

未动：`21.symptom_harvest/out/verified/stats.json`、`report.md`、`patch.json`（Lead 台账）、`docs/data/unified_gallery.json`。未执行 git。

## 5. 残余风险（都要写在对外说明里）

1. **30.7% 的句子仍不可核**，其中 154 句是 **403**（scienceDirect 一家 128 句，占全部证据句 17%）。这不是我们能修的：不绕过反爬就不可能核。对外只能说"可核 519/749，其中 469 逐字"，不能说"全部已核"。
2. **51 句 `low_match` 是"页面能打开但正文没有这句话"**，比 403 更值得警惕：它可能是落地页/摘要页（springer 37 条 ratio 0.03–0.08），也可能是**抓取时页面已改版**。这类在表里是 `unreachable`，与"403"同值不同因，需要看 `verify_status_detail` 区分。
3. **逐字 ≠ 归属正确**（见 §3 引用块）。C 级 388 行里即使 248 行逐字，仍属"同页上下文推断"。对外必须两个字段一起读。
4. **上游重跑会覆盖字段**：`verified.jsonl` 是 `21.symptom_harvest` 的产物，若整条流水线重跑而没把 `b1_merge.py` 接进去，新字段会丢。同理 `symptom_table.json` 若由上游重新生成，两列也丢。**建议把 `_probe/b1_recheck.py --use-cache` + `b1_merge.py` 固化成流水线的一个 stage**（缓存已落盘，重跑只需 ~1 分钟，不重复打扰站点）。
5. **10 个病毒有复核结果但不在表内**（Begomovirus solanumaustraliaense、Bhendi yellow vein mosaic virus-associated alphasatellite、Luteovirus pashordei、Peanut stunt virus satellite RNA、Reed chlorotic stripe virus、Soil-borne virus 2、Tobacco bushy top virus-like umbravirus、Tobamovirus clitoriae、Watercress white vein virus、Wheat mosaic virus）——表侧 506 行与 verified.jsonl 的 516 条不是一对一，审计若按 516 算表内比例会差 2%。
6. `verify_status` 的语义是**本次抓取时点**（`checked_at=2026-10-27T15:42:22+0800`）的快照；网页会变，`unreachable` 里的 403/落地页类**不会**因为时间推移自动变成可核。

## 6. 产出清单

| 文件 | 内容 |
| --- | --- |
| `21.symptom_harvest/out/verified/recheck_516.jsonl` | 516 病毒级 + 749 句逐句三态、`match_ratio`、`checked_at` |
| `21.symptom_harvest/out/verified/verified.jsonl` | 原 516 行 + 5 个复核字段 |
| `docs/data/symptom_table.json` | 4,324 行 + `evidence_grade` / `verify_status` 两列 |
| `docs/data/symptom_table.json.bak_before_evidence` | 改前备份（逐字节相同） |
| `_probe/b1_recheck.py` | 抓取 + RFC 9309 robots + 逐字判定（可重跑，带缓存） |
| `_probe/b1_merge.py` | 合表（带"既有字段未改"硬门禁，`--dry` 可试跑） |
| `_probe/b1_robots_diff.py` | 新旧 robots 口径差异核查（只读） |
| `_probe/b1_report.json` | 本轮抓取总账（状态码/robots/detail/耗时） |
| `_probe/b1_merge_report.json` | 合表校验报告（行数/匹配数/字节一致性） |
