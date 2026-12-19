# 全面复核报告（2026-11-02）

范围：`analysis/acvirus_plant/`（23 个脚本 + 10 份文档）、`src/tools/acvirus_plant/`（ACVirus 改造版）、
`src/tools/acvirus_plant/pipeline/`（新增编排），以及全部中间产物。

## 一、发现并修复的问题

| # | 严重度 | 问题 | 证据 | 处理 |
|---|---|---|---|---|
| 1 | **高** | 属级准确率 83.8% 是评估分母错误：751 条基因组没有属真值，其中 696 条被判了属却被算成“错” | 旧 `evaluate.py` 把空真值当错；修正后 6,411 条有真值子集为 **92.5%（called）** | 已修 `evaluate.py`（跳过空真值 + 报告分母用 n_eval）；`P0_RESULTS.md` 加更正说明 |
| 2 | **高** | 公平对比最初 50 条在 ACVirus 库内，49/50 是自匹配 | 最佳命中覆盖度 ≥99.45% | 剔除所属种重建库（50 条：-373；200 条：-925），验证 0 自匹配 |
| 3 | **高** | pyhmmer `HMM.write()` 在 Windows 死锁（管道+GIL） | py-spy 栈卡在 `fwrite→fclose` | 改为纯 Python 写 HMMER3/f 文本，分数逐字节一致；P2 全量 9.6s 完成 |
| 4 | 中 | `identify.py` 用第一版种界，未用两轮补株后的 `expansion2` | novelty 计数与新种界不一致 | 已改默认路径（expansion2 → expansion → 原表）；重跑后：known 83 / 新种 163 / 新属 80 / sparse 5 / out-of-scope 325 |
| 5 | 中 | 多聚蛋白切分把 `reference_cds.length`（核苷酸长度）当蛋白长度 | CP 段显示 6,432 aa；成熟 HMM 任务发现 | 已改为从 `pv_all_cds.faa` 读真实长度；片段长度恢复，流行率不变 |
| 6 | 中 | 任务指定的置信度分数在属级无判别力 | AUC 0.5607，档位 90.87/92.05/100 不单调 | 改用 identity isotonic（AUC 0.8100，Brier 0.0601，ECE 0.0038） |
| 7 | 中 | ACVirus custom 模式 4 处不兼容植物库 | 4 列 taxa 被写死 12 列逻辑跳过、min coverage 全空、accession 版本不匹配 | 已打补丁（merge/process_data/min_coverage/accession 归一化） |
| 8 | 低 | `P0_RESULTS.md` 仍写“属级 high<medium” | 复核后确认是分母问题 | 文档已加更正段，指向 `BENCHMARK.md` |
| 9 | 低 | 新旧实现并存、无统一入口 | 24 个脚本各自为战 | 新增 `src/tools/acvirus_plant/pipeline/orchestrate.py` 与 `check_consistency.py` |
| 10 | 低 | 冲突解决器有 3 个不可解决病例 | 真值不在两个候选里；1 个共享标签错误；1 个平票 | 文档明确上限（11/14），不继续堆特征 |

## 二、数值口径统一（复核后）

| 指标 | 旧口径 | 新口径（生产） |
|---|---|---|
| 属级 5 折准确率 | 83.8%（含空真值） | **92.5%（called）/ 91.1%（all）** |
| 属级置信度档位 | high 90.2 < medium 92.0（假象） | **98.83 / 98.15 / 86.21（单调）** |
| 公平对比（200 条） | — | ACVirus 科 97.4% called、属 84.4% called；自建 97.5% / 77.4% |
| 互补后（200 条） | — | 属级整体 **86.8% → 91.4%**（投票仲裁），科级 98.0% |
| 种界 | 196 属，96 兜底 | 两轮补株后 **insufficient 96→57** |
| 属 HMM | 33 个 | **90 个**（AUC 中位 0.999） |
| 成熟蛋白 HMM | 无 | **60 个**；仅 CP 达“≥90% 且高于 Pfam” |

## 三、优化动作

1. **统一入口**：`src/tools/acvirus_plant/pipeline/orchestrate.py`（阶段、profile、force、dry-run、状态 JSON、日志）。
2. **一致性检查**：`src/tools/acvirus_plant/pipeline/check_consistency.py` 覆盖 21 项（文件存在、行数、HMM 行数=文件数、
   评估真值数、代码默认路径）；当前 **ALL PASS**。
3. **生产默认值收敛**：种界 expansion2、HMM 保守档、identity 校准、投票仲裁。
4. **弃用清单**：`db/species_cutoffs.tsv`、`db/expansion/…`、`calibration_map.json`、
   `hmm_genome_scores.tsv`、`v1_33/` 保留但不再是默认。
5. **文档对齐**：`MORNING_REPORT.md` §11–12、`BENCHMARK.md`、`RUNBOOK.md`、`PIPELINE.md`、`REVIEW.md`。
6. **identify 重跑**：用最终种界与 HMM 产出新的 novelty 结果（656 基因组）。

## 四、仍然存在的风险（按严重度）

1. **标签质量**：真值与建库同源，存在共享标签错误（BK010826 是典型）；冲突解决器被它卡住。
2. **开集属级 false-call 46–54%**：未知属仍会被硬判到已知属；需要“未知属检测器”。
3. **57 个属种界仍是兜底**：NCBI 只有参考自身 1 条记录，算法无法补救。
4. **公平对比样本**：200 条、两个小科被整科删除；结论方向可信，具体数值有 ±1–2pp 波动。
5. **HMM 评估泄漏**：冲突解决器用的 HMM 训练集包含这 200 条测试基因组，属乐观估计。
6. **短 contig 属级 79.5%（1 kb）**：低于科级，需 contig 专用证据。

## 五、下一步（优先级）

1. **修标签**：同种不同名、同序列不同属的共享错误（用 100% identity 聚类 + ICTV 名核对）。
2. **未知属检测器**：HMM 缺失 + 3Di 距离 + 网络无锚点，目标把 false-call 46% 压到 25% 以下。
3. **继续补株**：剩余 57 个兜底属，能拉多少算多少。
4. **短 contig 专用模型**：1 kb 档单独校准，属级目标 85%。
5. **把投票仲裁接进生产**：目前 `resolve_conflicts.py` 是离线评估，需并入 `postprocess` 的最终输出。
