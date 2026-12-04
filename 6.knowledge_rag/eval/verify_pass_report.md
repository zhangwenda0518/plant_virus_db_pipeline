实验结论：拒绝采纳；实验代码已回滚，patch 存档于 eval/verify_pass_experiment.patch。

# 生成后校验（verify pass）A/B 报告

日期：2026-11-23　环境：yun280 影子实例 :5003（生产 :5002 全程未动）
问题集：`6.knowledge_rag/eval/probe160.jsonl`（160 题，同一 judge、同一判分脚本）

## 结论（TL;DR）

**不建议采纳（reject，当前提示词形态下）。**

- 端到端 A/B：correct 73.75% → 73.75%（118/160，完全持平），McNemar 修复 17 / 破坏 17，p=1.0。
- 同 draft 配对实验（排除重新生成噪声）：correct 73.12% → 73.12%（117/160），McNemar 1/1，p=1.0。
  且这两个唯一的判定翻转都发生在**verifier 没有改动文字**的样本上，属于 judge 自身的重测噪声。
- 160 题里 89 题（55.6%）被改写，但没有任何一题因此判对；引用总数 25.5 → 25.6，文本长度比 0.993，无一条摘要式删减。
- 代价：verify 调用本身均值 3.96 s（p50 3.87 s / p90 4.79 s），端到端 p50 +1.8 s；约 $0.002/次。
- grounded 95.63% → 93.75%（-1.9 pp），hallucination 3.75% → 5.0%（+1.25 pp），集中在 2 个措辞敏感样本上，方向为轻微负收益。

一句话：它做的编辑几乎都是同义/措辞级微调，既没修好错答案，也没弄坏对答案（唯一 1 例 1→0 也是措辞触发 judge），但稳定增加约 4 s 延迟和一笔 API 成本。

## 1. 设计

- 位置：仅 `/query` 的 KB 路径，生成成功之后、写会话/引用校验之前（`/query/stream` 未接入，本次 A/B 也不经过它）。
- 开关：`KNOWLEDGE_VERIFY`，默认 `"0"`；关闭时该代码块整体跳过，行为与改动前逐字节一致（已用 `KNOWLEDGE_VERIFY=0` 导入验证）。
- 调用：一次 DeepSeek chat，`temperature=0`、`max_tokens=2500`（`KNOWLEDGE_VERIFY_MAX_TOKENS`）、超时 60 s（`KNOWLEDGE_VERIFY_TIMEOUT`）。
- 输入：题目 + 生成器看到的**同一份**编号片段列表（`api_server.py:1319` 构建、`:1340` 合并工具片段后 `ctx` 同一编号），不是 sources、不是去重后的引用列表。实测每次调用 11.94 个片段、平均 12,606 字符。
- 输出保护（任何一条都不改变"失败即保持原稿"的契约）：
  - 异常/超时/HTTP 错误 → 返回 draft，`status=failed`；
  - 重写结果 <40 字符或 <原稿 35% → 丢弃，`status=fallback_short`（防止摘要式退化）；
  - 越界引用 `[n]`（n 不在 1..len(fragments)）→ 只删除该标记并计数，不臆造替代引用；
  - 代码围栏自动剥离。
- trace：新增 `verify` 步骤，记录 `status · n_frags/ctx_chars · in→out chars · 移除无效引用数 · rewritten/unchanged · ms`。
- 调试：`KNOWLEDGE_VERIFY_DEBUG=1` 时把 verify 用户消息前 500 字符写入 `/tmp/verify_debug.txt`（默认关闭，仅影子实例开过）。

## 2. 使用的提示词（原文）

```text
You are the verification pass of a plant-virus knowledge-base assistant. You receive the numbered fragments that were retrieved, the user's question, and a draft answer written from those fragments.

Check the draft fact by fact against the fragments and return a corrected final answer.

Rules:
1. Every factual claim must be supported by at least one numbered fragment. Delete any claim, number, name, date, host, vector, treatment or recommendation that the fragments do not state or clearly imply.
2. Every retained factual sentence must carry the [n] of the fragment(s) that support it. Keep correct citations, fix a wrong number, and add a [n] when a supported fact has lost its citation.
3. Never introduce facts, examples or details that are absent from the fragments. Do not add outside knowledge.
4. Do not delete a supported claim merely because its citation is missing; check all fragments before deciding.
5. Preserve the draft's language (Chinese question -> Chinese answer), its markdown section structure and headings, and its length wherever the content is supported.
6. If the draft answers only part of the question, keep the supported part and state in one short sentence what the fragments do not cover. Do not replace a partially supported answer with a blanket refusal.
7. Do not add meta-commentary about this review, no preamble, no "verified answer:" prefix.

Return ONLY the final answer text, in markdown.
```

用户消息格式：`Fragments:\n\n{ctx}\n\nQuestion: {q}\n\nDraft answer:\n{draft}\n\nReturn the corrected final answer only.`

## 3. 代码变更（`6.knowledge_rag/api_server.py`，未 commit）

| 位置 | 内容 |
|---|---|
| `api_server.py:1083-1090` | `VERIFY_ENABLED` / `VERIFY_TIMEOUT` / `VERIFY_MAX_TOKENS` / `VERIFY_DEBUG`，全部 env 读取，默认关 |
| `api_server.py:1092-1106` | `VERIFY_PROMPT`（上文） |
| `api_server.py:1108-1185` | `_verify_answer(question, fragments, draft, key, api_url=None, model=None)`：单次调用、失败回退、越界引用清理、过短重写回退、返回 `(answer, info)` |
| `api_server.py:1434-1454` | `/query` 内的挂载点：仅在 KB 路径、生成成功时执行；写入 `verify` trace；之后才写会话与做引用校验 |

未改 `start_service.sh`，未改生产进程内存中的任何代码；生产 :5002 自 21:57 起持续运行（RSS 3.84 GB，`/stats` 正常，公网 200）。

## 4. 影子实例与一次部署事故

- 影子目录：`~/pv_rag_shadow_root/6.knowledge_rag`（api_server.py 为副本），`7.literature_tracker`、`docs`、`databases` 用符号链接指回生产目录（只读），`KNOWLEDGE_CHAT_DB=/media/desk16/iyun3126/pv_rag_chats_shadow.db`，`PORT=5003`。
- 环境变量逐项对齐 `start_service.sh`：TOP_K=12、PER_DOC=2、STRUCT_CAP_BONUS=1、STRUCT_EXPAND=1、STRUCT_LOOKUP=1、FRAG_CHARS=1600、EVIDENCE_MODE=hard、HYBRID_TIMEOUT=10、RERANK=0；差异只有 PORT / CHAT_DB / KNOWLEDGE_VERIFY / KNOWLEDGE_VERIFY_DEBUG（已用 `/proc/<pid>/environ` 核对）。
- **事故**：第一次把影子放在 `~/pv_rag_shadow`（不在 pipeline 父目录下），KB 的 Papers/Antivirals 路径是相对脚本父目录解析的，导致影子只加载了 10,604 篇（无 36,813 篇 Papers、无 Antivirals），片段里根本没有论文事实——那次得到的 63.75% 是**影子语料缺失**导致的无效结果，不是 verifier 行为。文件已改名为 `eval/e2e_rag_v1_shadow_INVALID_nopapers.jsonl` / `eval/e2e_rag_summary_INVALID_nopapers.json` 保留备查。
- 修正后 `/stats` 与生产完全一致：`total_docs=49087`、`passages=131975`、`Papers=36813`、`Antivirals=1670`、`DPV=363`、`ICTV=192`、`ViroidDB=9691`、`CountryRegs=358`。
- 修正后对协调者指出的两例做了单点复测（verify=1）：OsRAV15 题 12 个片段、13,295 字符进入 verifier，trace 为 `ok · 12 frags/13295 chars · 5171→5160 chars · rewritten`，答案保留 `OsRAV15 … OsMYC2–OsJAZ`；TRV/rose 题 `ok · 4541→4541 chars · unchanged`，答案保留 `Tobacco rattle virus (TRV) … [3]`。`/tmp/verify_debug.txt` 首行 `n_frags=12 ctx_chars=13317 draft_chars=5171`，随后即 `[1] [Papers] Evolutionary-Distinct Viral Proteins …`，证明 verifier 确实收到了生成器所用的同一份片段。

## 5. 端到端 A/B（probe160，workers=3）

verify-off 用影子同机同配置跑（比复用生产旧文件更严格；生产旧文件仅作噪声对照）。

| 指标 | verify-off | verify-on | Δ |
|---|---:|---:|---:|
| correct(2) | 73.75% (118) | 73.75% (118) | 0 |
| partial(1) | 6.25% (10) | 6.25% (10) | 0 |
| wrong(0) | 20.00% (32) | 20.00% (32) | 0 |
| grounded | 95.63% | 95.00% | -0.63 pp |
| hallucination | 5.00% | 5.63% | +0.63 pp |
| 显式拒答 | 0 | 0 | 0 |
| citation_valid | 100% | 100% | 0 |
| anchor_in_citations | 91.87% | 96.25% | +4.4 pp |
| anchor_section_hit | 60.62% | 60.00% | -0.62 pp |
| 延迟 avg | 13,791 ms | 14,356 ms | +565 ms |
| 延迟 p50 | 12,118 ms | 13,939 ms | +1,821 ms |
| 延迟 p90 | 21,089 ms | 17,720 ms | -3,369 ms |

- 配对 McNemar（correct==2）：修复 17、破坏 17，双侧 p=1.0；分数符号检验 up 21 / down 17，p=0.63。
- 转移矩阵：`(2,2)=101 (2,1)=2 (2,0)=15 (1,2)=6 (1,1)=4 (1,0)=0 (0,2)=11 (0,1)=4 (0,0)=17`。
- **噪声基线**：两次独立 verify-off（生产 22:09 与影子 22:46）之间也是修复 17 / 破坏 16（p=1.0），correct 73.12% vs 73.75%。即同配置重跑的题目翻转率约 20%，与本次 A/B 的翻转量级相同——**端到端 A/B 在 n=160 上分辨不出 verifier 的效应**（生成 temperature=0.2，且检索里的多视角分解本身是一次 LLM 调用，两者都逐请求采样）。

## 6. 同 draft 配对实验（隔离 verifier 效应）

做法：先用 verify-off 的影子抓取 160 题的 **draft + 编号片段**（`dp_drafts.jsonl`），再把**同一 draft、同一片段**送进部署代码的 `_verify_answer`，最后用同一 judge 同时判 draft 与 verified（另对 48 题重复判了一次 draft 以估计 judge 噪声）。

| 指标 | draft | verified | Δ |
|---|---:|---:|---:|
| correct(2) | 73.12% (117) | 73.12% (117) | 0 |
| partial(1) | 6.88% (11) | 6.25% (10) | -0.63 pp |
| wrong(0) | 20.00% (32) | 20.62% (33) | +0.62 pp |
| 分数均值(0/1/2) | 1.5312 | 1.5250 | -0.0062 |
| grounded | 95.63% (153) | 93.75% (150) | -1.88 pp |
| hallucination | 3.75% (6) | 5.00% (8) | +1.25 pp |
| 显式拒答 | 0 | 0 | 0 |

- McNemar（correct==2）：修复 1、破坏 1，p=1.0；分数符号检验 up 1 / down 2，p=1.0。
- 转移矩阵：`(2,2)=116 (2,1)=1 (1,2)=1 (1,1)=9 (1,0)=1 (0,0)=32`。
- **关键**：这 2 个 correct 翻转对应的样本 `changed=False`（verifier 输出与 draft 逐字相同），是 judge 重测噪声；也就是说 89 个真正被改写的答案，**没有一个**改变 judge 的 correct 判定。
- 改写规模：89/160（55.6%）有改动；总长度比 0.9931，缩短 >20% 的 0 条；平均引用数 25.5 → 25.6；越界引用删除 0 条。
- verifier 自身：`status=ok` 160/160，无 failed / fallback_short；耗时 mean 3,959 ms、p50 3,873 ms、p90 4,791 ms、max 11,070 ms。
- judge 可靠性：48 题重复判分，correctness 一致率 97.9%——judge 噪声约 2%，远小于端到端 20% 的翻转率，后者主要来自生成/检索采样。
- grounded 的 -1.9 pp 与 hallucination 的 +1.25 pp 集中在 2 个样本（如把 "(Japan-style Annexed" 改为 "(Annexed"、把 "viruses" 改为 "pest"），属措辞触发判分差异，并非 verifier 引入新事实。

## 7. 成本与延迟

- 延迟：verify 调用本身 mean 3.96 s（p50 3.87 / p90 4.79）；端到端配对 p50 +1.82 s、均值 +0.57 s（生成侧抖动抵消了一部分）。以生产 12.3 s 基线估算，上线后 p50 约 14 s、平均约 16 s。
- Token：输入 = 片段 12.6k 字符 + draft 4.0k 字符 + 提示词约 1.9k 字符 ≈ 18.5k 字符 ≈ 5–6k tokens；输出约 4k 字符 ≈ 1k tokens。
- 价格（按 DeepSeek 2025-09 价目 $0.28/M 输入、$0.42/M 输出计算，实际以当期价目为准）：
  `5.5k×0.28/1e6 + 1k×0.42/1e6 ≈ $0.0020/次`，即每 1,000 次查询约 $2；probe160 一次全量约 $0.32。

## 8. 建议

**reject（不采纳当前形态）。** 依据：

1. 两种测法（端到端、同 draft 配对）correct 都是 0 净收益；配对实验里 verifier 的 89 次改写没有造成任何 correct 变化，唯一的 2 次翻转来自 judge 重测噪声。
2. 它没有能力修复"事实已在片段里但答案仍错"的那 ~18%——这正是立项动机，实测修复数为 0。
3. 代价确定（+4 s、约 $0.002/次、55.6% 答案被改动），收益不可测，且 grounded/hallucination 有轻微负向波动。
4. 端到端 17/17 的"有升有降"不是 verifier 的功劳/过失，而是生成与检索逐请求采样造成的；同配置重跑本身就有 17/16 的翻转。任何后续方案都应以同 draft 配对或更大样本（n≥400）来评估。

如仍要继续该方向，建议改成**句子级审计 + 机械删除**：让模型只返回"不支持句子的编号列表"（JSON），由代码删除这些句子，其余原文与引用保持逐字不变；并且只在 weak-evidence / 拒答类 draft 上触发。这样不会出现"整段改写成拒答"或措辞漂移，也能把成本压到只对高风险样本付费。本次未实现该变体。

## 9. 产物

| 文件 | 说明 |
|---|---|
| `eval/e2e_rag_v1_shadow_off.jsonl` / `eval/e2e_rag_summary_shadow_off.json` | verify-off 原始 160 条 + 汇总（同机基线，correct 73.75%） |
| `eval/e2e_rag_v1_shadow_on.jsonl` / `eval/e2e_rag_summary_shadow_on.json` | verify-on 原始 160 条 + 汇总（correct 73.75%） |
| `eval/verify_pass_ab_summary.json` | 端到端配对统计（McNemar、转移矩阵、延迟、off-vs-off 噪声基线） |
| `eval/verify_pass_paired_judged.jsonl` | 同 draft 配对原始数据（draft/verified/片段/两次判分） |
| `eval/verify_pass_paired_summary.json` | 同 draft 配对统计（含 verify 状态、耗时、长度比、judge 重测一致率） |
| `eval/e2e_rag_v1_shadow_INVALID_nopapers.jsonl` / `..._INVALID_nopapers.json` | 首次影子语料缺失时的无效结果，仅备查 |
| 远端 `~/pv_rag_eval/{dp_drafts,dp_verified,dp_judged}.jsonl` | 配对实验的中间产物（yun280） |

影子实例 :5003 已停止；生产 :5002 未重启、未改文件，`/stats` 与公网均正常。
