# PVDB publication evaluation • 2026-12-17

先读 [Evaluation.md](Evaluation.md)。这是内部核验快照，不是投稿附件。压缩包包含评分程序；参与者和外部智能体只能接收 Reader_tasks.md 与 Reader_blank.tsv。没有真实答卷、密钥、任务输出正文或原始序列。原有用户交叉试点与专家盲评依然按 webserver-study/Study_protocol.md 独立实施。

## 复核

在原项目根目录、Python 3.12 环境运行。脚本依赖原工作区文件、原有研究工具、PyYAML、requests、bs4、MCP SDK；浏览器测试另需 Playwright 与对应浏览器。以下命令会更新各自的报告，先保留带日期的压缩包。它们不会发布网站或更改 RC1。

~~~powershell
python scripts/test_publication.py
python publication/webserver-study/test_study.py
python publication/webserver-study/check_release.py
python publication/webserver-study/check_ui.py
python -X utf8 publication/webserver-evaluation/access_check.py
python -X utf8 publication/webserver-evaluation/evidence_check.py
python -X utf8 publication/webserver-evaluation/test_evaluation.py
~~~

check_release.py 在有阻断或错误时返回 1。access_check.py 只读六个公开入口，另通过本地 stdio MCP 读取一次平台统计资源；超时可重试一次，无需登录或上传。evidence_check.py 不连接模型；它读取最近一次严格检查的 Release_gate.md 及两批回收状态，复查自动评分和源文件摘要。脚本运行完成不等于通过发布标准。Evaluation.md 是本次审阅的文字结论，不会随 JSON 自动更新，下一次观察应另标时间。

## 独立 A1 评分

只在独立回收完成后，在 publication/webserver-evaluation/private-reader-returns 文件夹放最终 TSV，每人或每个独立模型会话一份。勿将空白模板、无效、重复或撤回的表单混入。字段均为文本，四位编号勿丢失前导零。
~~~powershell
python publication/webserver-evaluation/reader_score.py publication/webserver-evaluation/private-reader-returns
~~~
输出到终端，不修改答卷。空目录不生成估计值。每份卷严格检查 8 项顺序、批次、角色和选项；同一配对编号同一角色重复则报错。程序不能验证身份、独立性或知情同意，需由协调人分开记录。

## 证据文件

- access.json、channels.tsv：网络请求状态与摘要、目录操作比较、本地 MCP 与公开 API 统计、跨入口逐项核对。
- evidence.json：本地版本、归档指标、试点回收计数与技能文档结构。历史题目、答案、个人级评分均不导出。
- 归档中 receipts/ 为既有工具生成的本轮浏览器记录、发布结果和历史评价摘要。SHA256SUMS.txt 对压缩包内其余文件逐一校验。
