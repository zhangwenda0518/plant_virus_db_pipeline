# PVDB｜NAR Web Server Issue 原创性与证据审阅

**决定：保留一篇整合稿，暂缓发送 Proposal。** 能够证明浏览器内交互、证据记录回链和内部问答评测分别存在。还没有证据证明三者对同一个用户任务共同产生可测量的收益。本文不把未来计划表述为已上线功能。

## 1. 一篇论文要回答的问题

**当用户审阅自己的分析结果时，PVDB 能否帮助他们正确区分计算输出、数据库注释与文献证据，并核实某项判断来自何处？**

这是应检验的主张，不是已经证明的结论。数据库提供可追溯的背景，软件提供交互式审阅界面，来源链接帮助读者回查与具体记录相关的原始文献。三部分的共同终点是用户作出正确且有出处的解释。不要将“运行了多个工具”本身作为终点。

**工作标题**：PVDB: a web server for interactive analysis of plant virus data in the context of published research

## 2. 原创性判定

| 工作 | 已有材料能证明的内容 | 不应宣称 |
|---|---|---|
| 浏览器交互 | 本地界面将树、轨道与关联信息放入同一视图；演示在 Chromium 显示 17 条轨道、129 条连接 | 发明底层树绘制方法、首次实现联动或所有浏览器均稳定 |
| 证据组织 | 可按状态、置信度和复核标记筛选，显示原文摘录、来源并回链档案 | “高置信”就是人工确认；所有分析输出已逐条连接原文 |
| 知识问答 | 旧、新两个配置在同一内部问题集上有可复核的配对差异 | 全站优于同行、独立人工验证或差异由某个单独改动造成 |
| 数据与软件共用 | 代码记录部分模块间的结果交接，数据库与计算确实并存 | 全站已经统一传递版本、记录标识及证据状态 |

**项目证据位置**：44.phylo_synteny/README.md:3–8、139–147；44.phylo_synteny/web/app.js:54–83；43.sdt_wasm/README.md:213–215；docs/evidence/app.js:167–174、227–240；scripts/build_insight_pages.py:281–295、318–322。相对项目有实现贡献，不等于全球首创。

## 3. 已复算的定量结果

2026-11-23 留存问答评测的两份逐题文件与问题集按 ID 对齐。594 个 ID 唯一，题目、参考答案逐条相同。满分定义为记录中的 correctness == 2。

| 旧配置 / 新配置 | 新满分 | 新未满分 | 合计 |
|---|---:|---:|---:|
| 旧满分 | 406 | 26 | 432 |
| 旧未满分 | 68 | 94 | 162 |
| 合计 | 474 | 120 | 594 |

满分率 72.7% → 79.8%，差异 +7.07 个百分点；双侧精确 McNemar p = 1.73 × 10⁻⁵。该值按题配对，未校正文档内问题聚类；显著性不消除模型偏差。题目、参考答案与评分涉及同一模型系列；单次机器评分，非独立人工盲评。两轮提供给裁判的摘录信息不相同，不能把 grounded 或 hallucination 的差异当作明确收益。只复算归档评分，未重跑在线模型。

另一个 596 题实验只评价检索：归档汇总显示 558/596 命中前十（93.62%），MRR 0.5273。历史基线语料不同，不算直接对照。155 例智能体测试中 115 例走结构化查询，不能将完美分数当作问答验证。

本地证据预览共 793 条，均有非空来源 URL 和摘录，对应 430 个不同的 URL 字符串。700 条 confidence=high，其中 302 条同时标记 review_flagged（43.1%），包含 needs_review 263 条和 pending 39 条。**这不是 43.1% 错误率**，而是置信字段与复核标记不可互换。来源可达性、摘录支持度和原始文献独立性未逐项审查。

**复算方式**：项目根目录运行 python publication/webserver-review/recheck.py。输出包含输入文件的 SHA-256；配套 metrics.json 为本次运行结果。原始说明：6.knowledge_rag/eval/README.md:45–51；6.knowledge_rag/eval/full594_report.md:12–23、117–124；docs/help/index.html:628–638；22.agent_benchmark/README.md:3–8。

## 4. 投稿前最有区分力的验证（尚未执行）

1. **证明整合存在。** 选一个平台已有、无需登录的公开示例。记录用户实际可见的页面、跳转、记录 ID 和版本。明确哪些内容来自当前输入，哪些仅为检索到的背景。若需手动查找，披露该步骤。证据页按名称打开档案不等于一条结果与一条证据一一对应。
2. **证明整合有用。** 邀请非开发者使用内容相同的两个条件：分散页面、整合页面。用虚构记录和公开示例做等难度交叉任务，随机平衡顺序。让参与者指出一项陈述来自用户结果还是数据库、找到出处并判断复核状态。事先由两名独立评阅者建立答案并裁定分歧。主要终点为出处和状态均判断正确的任务比例；次要终点为完成时间、误把候选当已确认的次数及失败数。保留超时与失败，按参与者做配对分析，报告置信区间，不以点击数代替正确率。此项验证软件可用性，不验证预测准确性。
3. **证明相对价值。** PV Dive、PlantVirDisConDB 只能回答数据资源的差异。将有重叠功能的交互工具另行列出，限定共同任务和版本。GeCoViz、SimpleSynteny 可作为可视化相关工作，但并非自动成立的等价基准。没有相同输入和任务时不排名。
4. **确认可送审。** 完成第二种浏览器的实际使用测试；确保英语帮助链接能直接打开交互示例、解释结果，独立模块清楚区分软件许可。确认同一线上版本，说明未核实的数据链接，勿用本地 RC1 代表线上。完整方法稿不以网站可达性取代科学验证。

## 5. 可用的英文表述

**Contribution.** PVDB combines interactive analysis of user data with a versioned catalogue and literature-linked records. In the Relations interface, researchers can inspect reported associations and consult the original sources where links are available.

**Internal evaluation.** In a paired retrospective analysis of 594 internally generated questions, the proportion of answers awarded the maximum score by the automated evaluator increased from 432/594 (72.7%) to 474/594 (79.8%). Of the paired questions, 68 gained and 26 lost full credit. This comparison concerns two configurations of the question-answering module, not the accuracy of the platform as a whole. The questions and reference answers were model-generated, and the evaluation was not an independent expert assessment.

**Interpretation.** A reference linked to a record does not establish that every field is supported. The scope of a citation should be checked against the original source. The separate beta extraction index is not a measure of catalogue-wide literature coverage.

## 6. 编辑决策依据

[NAR Web Server Issue 指南及 FAQ](https://academic.oup.com/nar/pages/Submission_Webserver)要求同类应用之间有明确新增价值，并强调软件可用性以及预测类应用的独立验证。预申请被拒后通常六个月内不得重投。投稿前应改用一页 Web Server 专用 Proposal，而非旧的 Database Issue 邮件。既往比较表 nar_compare/comparison/table1_capability_comparison.md:5–8 使用 PVDP 和旧版统计，不直接沿用。

相关文献：[PV Dive](https://doi.org/10.1093/nar/gkag1085) · [PlantVirDisConDB](https://doi.org/10.1093/nar/gkag1094) · [GeCoViz](https://doi.org/10.1093/nar/gkac367) · [SimpleSynteny](https://academic.oup.com/nar/article/44/W1/W41/2499332)。
