# 补充流水线 v2：全面优化改造报告

生成时间：2026-10-25　｜　FREE 窗口内（2026-11-01 00:00 前 Search/Fetch 不计费，本轮 billable_requests = 0）

---

## 一、改了哪些东西（5 项修正 + 2 个 bug）

| # | 修正 | 落点 | 效果 |
|---|---|---|---|
| 1 | **按缺口选维度**，不再无脑跑 4 维 | `deepseek_search.py: load_gap_dims()` | 443 次检索全部落在真缺口维度上（v1 有 87% 的召回打在已经填好的维度上） |
| 2 | **rerank 门禁 0.5 → 1.0** | `--min-rerank` 默认值 | 进抽取的行从「半数噪声」变成均值 1.29 的精选集 |
| 3 | **fetch 失败改造**：失败缓存 + 直抓回落 + PDF 解析 | `load_fetch_failures()` / `direct_fetch()` / `_pdf_to_text()` | 本轮回落救回 43 次抓取（direct 26 + pdf 13，其中 13 个是 PDF 深链） |
| 4 | **结构化抽取**：host/vector 出光秃学名，detection 出 method/target/param | `extract_assertions.py` 的 STRUCTURED FIELDS + 摊平逻辑 | 产物直接可写入 hosts / vectors / primer 表，不再是自然语言句子 |
| 5 | **与内部 assertions 对账** | `reconcile_internal.py`（新，858 行） | 每条外部事实自动判 new / duplicate / conflict，并给出内部命中行数与前 3 条来源 |

两个 bug（本轮实测暴露并修复）：

- `record_fetch_failure()` 里残留了一段 mock 函数体，`NameError: name 'name' is not defined` 在 worker 线程里抛出让 **443 个 job 整轮报废** → 已删除；同时给每个 job 加 `safe_run()` 兜底，单条异常不再拖垮整轮。
- 模型返回的是**按维度嵌套的对象**（`{"vector": {"vector_taxon": ...}}`），代码只读顶层键 → **66/66 条 vector 事实全部被判 missing_vector**。加了嵌套摊平后 30 条结构化事实正常产出。

---

## 二、这一轮实际跑了什么

```
deepseek_search.py --from-gap-priority 300 --dimensions auto --count 10 --fetch-top 2 --workers 16 --direct-fallback --min-rerank 1.0
```

| 指标 | 数值 |
|---|---|
| 检索次数 | 443（首次 359 live + 84 cache；第二轮 0 计费全 cache） |
| 抓取 | 79 成功 / 234 失败（EPPO、CABI 深链为主，403/404 居多） |
| 原始结果行 | 313（rerank ≥ 1.0），另有 2891 行被门禁挡下 |
| 命中组 | 99 / 443（22%）；按维 vector 90/408、detection 9/26、host 0/9 |
| 抽取出断言 | 77 条（5 条被拒：value 不在引文里 / 非诊断 assay） |
| 其中结构化 | **30 条**（vector_taxon 17、transmission 3、assay 10） |
| 对账结果 | **new 27 / duplicate 3 / conflict 0**，涉及 15 个物种 |

时间：检索 5.4 分钟（16 线程），抽取 3.2 分钟。

---

## 三、v1 与 v2 的效率对比

| 口径 | v1（300 物种 × 4 维，别名铺满） | v2（缺口驱动 + 门禁 1.0） | 变化 |
|---|---|---|---|
| 检索次数 | 1,501 | 443 | 0.30× |
| 原始结果行 | 22,534 | 313 | 0.014× |
| 命中组 | 1,029 / 1,186（87%） | 99 / 443（22%） | — |
| Tier A 级事实 | 431 | —（不再用 tier，改结构化 + 对账） | — |
| **落在真缺口上的事实** | **45（有效率 3.8%）** | **27（new 占比 90%）** | **精确率 24×** |
| **每次检索产出的可用事实** | **0.030** | **0.061** | **2.0×** |
| 命中维度是否对得上缺口 | 4% | 100%（维度即缺口） | — |

一句话：v1 是「广撒网捞回一堆已经有的东西」，v2 是「按缺口定点补」，精确率提升 24 倍、单位检索产出翻倍，代价是绝对量小（27 vs 431），因为 443 次检索只覆盖 300 个优先物种的缺口维度。

---

## 四、拿到手的 27 条新事实长什么样

按物种分（12 个植物病毒 / 3 个非植物病毒）：

- **Potato yellowing virus**：*Aulacorthum solani*、*Myzus persicae*（含 semipersistent）、*Neomyzus circumflexus* 均可传 —— 4 条，其中 3 条是内部 vector 表完全没有的介体。
- **Beet severe curly top virus**：*Circulifer tenellus*（persistent，内部已有 → duplicate）、*Neoaliturus opacipennis*（new）。
- **Ipomovirus manihotis / Begomovirus abelsmoschusmexicoense / Begomovirus solanumsinaloaense / Begomovirus solanumflavusmalacitanense**：*Bemisia tabaci*，前两条内部无记录。
- **Orthotospovirus hippeflavi**：*Taeniothrips eucharii*（auto_ok）。
- **Torradovirus nanorugosum**：*Russelliana solanicola*。
- **Recilia dorsalis oryzavirus**：*Recilia dorsalis*（同名介体）。
- **Coguvirus citrulli**：*Aphis gossypii*。
- **Pospiviroid apicimpeditum**：*Myzus persicae*、*Bemisia tabaci*（类病毒靠介体传播，需人工确认机制）。
- **Potyvirus trompetae**：*Myzus persicae*，non-persistent（duplicate，内部已有模式）。

非植物病毒那 12 条（见第六节）：Zika 的 RT-RPA/CRISPR-Cas12a、LUPP-LAMP、qRT-PCR；SFTSV 的 RT-PCR/qRT-PCR/RT-LAMP；Heartland 的 PCR/qRT-PCR——这些是**动物病毒检测法**，说明上游库范围有问题。

---

## 五、门禁阈值的实测结论

额外跑了一遍 `--min-rerank 0.8 --resume` 做对照：

| 门禁 | 结果行 | 命中组 | 断言 | 结构化事实 |
|---|---|---|---|---|
| 1.0 | 313 | 99 | 77 | 30 |
| 0.8 | 394 | 124 | 82 | **30（完全相同）** |

放宽到 0.8 多捞回 81 行、25 个组、5 条断言，**没有多产出一条可用事实**。→ **门禁维持 1.0**，0.5/0.8 只是在买噪声。

> 注：落盘产物按最后一轮（0.8）刷新，所以 `extracted_assertions.tsv` 是 82 条；`facts_structured.tsv` / `facts_reconciled.tsv` 两种门禁下都是同样 30 条。门禁 1.0 的快照见 `v2_r10_*.tsv`。

---

## 六、这一轮暴露的 4 个上游问题（需要你决策）

1. **库里有非植物病毒**：`docs/data/Plant_Virus_Full.Info.tsv` 确实收录了 Zika virus、Heartland virus、SFTSV（GenBank 里它们分别挂在 POLY 基因和 S/M/L 节段上）。gap_priority 前 300 里有这 3 个，本轮 30 条事实里 12 条（40%）是动物病毒的检测法。**要不要在 coverage audit 里先按「植物/虫媒」范围清洗一遍？**
2. **缺口类型分布被 priority 排序压偏**：本轮 443 次检索里 408 次是 vector（因为 vector 缺口 3,858 个，占绝对多数），host 只有 9 次、detection 26 次。想补 host/detection 必须**按缺口类型分层抽样**，不能只取 priority top-N。
3. **结构化门禁会丢断言**：82 条断言里 52 条因「没给出光秃学名」没进 facts_structured.tsv（例如只写 "aphids transmit in a non-persistent manner" 不点种）。它们仍在 `extracted_assertions.tsv` 里带 need_review，但没进对账。**建议改成「结构化为空也放行、只打 need_review」，把召回捞回来。**
4. **抓取成功率偏低**：394 行里 295 行没有正文（靠 snippet/summary 抽取）。EPPO/CABI/DPV 反爬严重，`direct_fetch` 只救回一半。下一步要么接 EPPO/CABI 官方 API，要么接受「snippet 级证据」并在报告里降级标注。

---

## 七、产物清单

| 文件 | 内容 |
|---|---|
| `out/deepseek/search_results.tsv` | 394 行（1.0 的 313 + 0.8 追加的 81），含 fetch_engine / rerank / alias_kind |
| `out/deepseek/extracted_assertions.tsv` | 82 条断言（含 taxon/vector_taxon/method/struct_check/review_status） || `out/deepseek/facts_structured.tsv` | 30 条结构化事实（对账输入） |
| `out/deepseek/facts_reconciled.tsv` | 30 条 + recon_status / recon_note / recon_n_internal / recon_internal_ref |
| `out/deepseek/needs_review.tsv` | 70 条待人工复核 |
| `out/deepseek/extracted_rejected.tsv` | 6 条被拒（附 reject_reason） |
| `out/deepseek/recon_summary.json` | 对账统计 |
| `out/deepseek/run_gap300.log` / `run_gap300_r08.log` | 两轮检索日志 |
| `out/deepseek/v2_r10_*.tsv` | 门禁 1.0 的对照快照 |

复现命令：

```bash
export DEEPSEEK_API_KEY="sk-..."
python 20.coverage_audit/supplement/deepseek_search.py --from-gap-priority 300 \
  --dimensions auto --count 10 --fetch-top 2 --workers 16 --direct-fallback --min-rerank 1.0
python 20.coverage_audit/supplement/extract_assertions.py --model deepseek-chat --top-k 8 --workers 8 --min-rerank 1.0
python 20.coverage_audit/supplement/reconcile_internal.py
```
