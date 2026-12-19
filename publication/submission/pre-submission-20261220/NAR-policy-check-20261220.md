# NAR Web Server Issue｜投稿时间与规则核对

**核对时间：2026-12-20 03:30（北京时间，UTC+8）。**

## 已从公开原文核对

来源：D. Seelow, *The 24th annual Nucleic Acids Research Web Server Issue (2026)—and a novel concept for the future*, Nucleic Acids Research 54(W1):W1–W3, 2026. DOI: [10.1093/nar/gkag669](https://doi.org/10.1093/nar/gkag669), PMID 42406547, PMCID [PMC13355074](https://pmc.ncbi.nlm.nih.gov/articles/PMC13355074/). 原文通过 NCBI E-utilities 全文 XML 读取并留存于本地审阅目录。

1. **从 2026 年 11 月起，Web Server Issue 提案可全年提交。** 社论明确写明：“From November you can submit proposals throughout the year.”
2. **约在次年 5 月 1 日前被接收的稿件汇编入该年度专刊。** 社论写明：“All manuscripts accepted by approximately 1st May of a given year will be compiled into that year’s special issue.”
3. **被接收后会立即在线并可被 PubMed 索引。** 不必等到纸质/专刊汇编日期。
4. **2026 年政策允许非商业使用限制。** 社论明确写道 “we will allow restriction to non-commercial use”，这是相对于此前免费商业使用要求的重要变化。若 PVDP 采用或整合非商业许可组件，必须在提案和正式稿中如实说明许可边界，不能宣传为无条件商业免费。
5. **网页不应以普通登录作为使用门槛。** 2025 年社论也指出，除敏感人类医学/遗传数据等例外，要求登录不符合 Web Server Issue 的开放访问目标。PVDP 必须保证论文声称的核心公开任务无需账户、邮箱或付费。
5a. **取消“底层方法必须已在别处经过同行评审发表”的前置要求。** 2026 年社论改为 web applications may be based on unpublished methods；相关前作仍被允许，只要不是对同一 web server 的重复发表。PVDP 因此可以按“软件与数据平台的一体化贡献”定位，但仍需把复用算法、独立建库工作和验证边界写清。
5b. **重新接受独立软件，并在可能时要求容器化。** 社论恢复了 stand-alone software 类别，并指出容器化版本可简化评审测试和部署；PVDP 的主要投稿类别仍是 Web Server Issue，容器交付作为可复现性补充。
6. **LLM/Agent 会受到实质测试。** 2026 年社论明确说编辑会与 chatbot 对话；答案必须准确并反映查询时的可用知识。连接外部实时数据或通过 MCP 查询资源被视为潜在方向，但不能代替准确性、时效性与来源说明。
7. **没有年度提交截止日，不等于保证毕业前接收。** 约 5 月 1 日是年度汇编时间节点，不是接收概率承诺。若学校要求 2027 年 6 月前有正式接收函，应尽快提交 Proposal 并并行准备正式稿；仍存在审稿和返修时间不确定。

## 未能在本机直接核对的部分

2026-12-20 对以下官方页面直接请求返回 HTTP 403 和 Cloudflare “Just a moment…”，因此未把其当前 HTML 内容当作已核对：

- https://academic.oup.com/nar/pages/Submission_Webserver
- https://academic.oup.com/nar/pages/author-guidelines

正式发送 Proposal 前，需要在普通浏览器中人工确认：2026-11 之后更新版提案表单/收件地址、附件限制、是否要求此前提案历史、推荐审稿人规则、正式稿时限与数据/软件存档要求。不要根据旧邮件模板直接发送。

## 对 2027 年 6 月毕业目标的操作含义

- **现在**：作者信息确认后立即完成 Proposal；不需要等待所有软件归档工作结束才写正式稿。
- **投稿前**：确保编辑可访问的公开核心路径、示例与说明稳定；不要在 Proposal 中写未经最终快照审核的数字。
- **邀请后**：收到编辑部邀请时记录正式稿截止日；并行完成正文、四张主图、补充材料、Data Availability、软件/数据归档和独立评价。
- **时间风险**：期刊没有给出固定接收时长；即使全年可投，也不能承诺在 6 月前接收。以学校认可的接收证明类型倒排时间，并预留返修。
