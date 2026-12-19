# PVDB｜RC2 论文快照复核与在线版本说明

**复核时点：2026-12-17 22:20（北京时间）｜对象：2026-12-17-rc2｜仅限内部审阅。**

**结论：在线服务与论文快照分别评价。** 公开网页已能确认是本地 RC2；公开 API 与由它提供统计的本地 MCP 客户端无法确认是否同版。论文清单的数字可复核，但四项本地文件对应问题仍在。即使线上与本地完全同步，也不会自动解除这四项。

## 一、定期更新与线上统计

维护说明列明参考层计划每月首日增量更新、文献索引每周刷新。计划不等于运行回执。RC2 的 12 月 17 日为清点日期，网页列出的索引时间为 12 月 16 日；旧流水线版本标记是 12 月 7 日。增量状态文件最后登记的同步日为 11 月 12 日；这不证明其他模块此后没有更新。

| 渠道 | 本次可核实的事实 | 判断 |
|---|---|---|
| 本地页面、API、本地 MCP | 9 个带定义字段与版本一致 | 本地传递一致 |
| [公开数字页](https://39.106.101.94/numbers.html) | 9 项相同；[公开清单](https://39.106.101.94/release/2026-12-17-rc2/manifest.json) 与本地 SHA-256 相同 | 已确认同一份清单；不代表所有下载文件均已在线逐个核验 |
| [公开统计接口](https://39.106.101.94/api/v1/stats/platform) 与本地 MCP 读取该接口 | 25 项同源统计值相同，生成于 12 月 12 日；未返回匹配的 inventory.edition | 接口与 MCP 相互一致；与网页是否同版未知 |

网页与 API 的对照：父层记录相关数字 8,798 / 8,785，TaxID 相关数字 6,694 / 6,695。三项其他候选数字同值也不证明同版。文献主索引和跟踪量、全量元数据行和已索引条目是不同统计范围，排除直接比较。**不能将上述差值写成新增 13 条或减少 1 个 TaxID，也不能以此计算错误率。**

同一版号、同一清单摘要、同一字段定义是判断同版冲突的前提。索引指标另核对索引生成时间。跨版分列，缺失版本单记，同版号而摘要不同则另报清单冲突。目录部署差异单列，不参与 RC2 文件内部评级。

## 二、论文固定快照

| 核验项 | 结果 | 可以说明什么 |
|---|---:|---|
| RC2 源文件 SHA-256 | 15/15 | 当前本地文件与留存清单一致，不证明相互配套 |
| SHA256SUMS.txt 中的清单和计数表 | 2/2 | 清单和汇总表内容未偏离所列摘要 |
| counts.tsv 对 manifest.json | 29/29 | 统计字段、单位及版本相符，无重复或额外行 |
| DATA_VERSION 候选数字对清单 | 19/19 | 对应层级的计数一致，不将旧版日期用作候选日期 |
| 证据状态小计 | 404 + 314 + 63 + 9 + 3 = 793 | 五个状态合计自洽；不代表 793 项均经专家确认 |
| NR、代表层 | 8,567 / 7,083 条记录 | 各层文件标识逐行唯一且对应；不是物种数，也不证明来源正确性 |

**完整配套发布：HOLD。** 以下结果来自本地，不要求网站处于同一时点。

| 本地事项 | 得到的证据 | 不能得出的结论 |
|---|---|---|
| 父层 | 两侧均 8,798；忽略顺序，两侧仍各有 308 次未匹配 | 不能称只需调整顺序，亦不能推断 616 个错误记录 |
| 全量层 | 213,195 个标题、213,194 行元数据，分别有 1,982 / 1,981 次未配对 | 不能称只差一条，亦不证明是更新造成 |
| 映射表 | 8,787 行，与父层相差 11；文件修改时间为 12 月 6 日 | 修改时间并非生成批次，仍需同版来源凭据 |
| 旧审计 | 文件明载 12 月 7 日生成，输入 8,787、输出 8,575；RC2 对应为 8,798、8,567 | 已确认审计较早、计数不相符，不能用作 RC2 的审计证明 |

## 三、论文引用边界

现阶段可在方法稿或补充表中将已核查的数据写成 **RC2 本地清点观察值**，保留层名、单位、日期和候选属性。网页访问以访问日期记录，未确认版本的 API 统计不替代 RC2 分母。两组未配套资源只分列计数；旧映射和旧审计不作为 RC2 的证据。定稿前需确认同版文件产生记录或重新界定实际发布范围，并对该范围另行签认。这个包只保存汇总证据，不是正式数据库快照或原始文件存档。

**Suggested manuscript wording**

PVDB follows separate update schedules for its reference collection and literature index. For this audit, we used the dated editorial inventory 2026-12-17-rc2 rather than the live API as the source of record counts. The non-redundant and representative layers contained 8,567 and 7,083 records, respectively, with matching ordered identifiers in their corresponding metadata tables. We report the parent and full archive totals separately because their identifiers did not fully correspond. We did not infer changes in database size from differences between independently dated web and API observations.

复核命令（项目根目录）：先执行 python publication/webserver-study/check_release.py，再执行 python publication/submission/verify.py --public。HOLD 返回码为 1。测试为 python publication/submission/test_snapshot_review.py 和 python publication/submission/test_submission.py。复核将更新工作区 audit.json；归档包内保留本次观察。
