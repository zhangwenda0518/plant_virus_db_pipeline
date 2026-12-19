# PVDB｜将独立建库方法纳入同一篇 Web Server 论文

**投稿定位补充，不改变原始试点方案。** 本文仅审阅项目文档、目录职责和现有版本凭据，未重跑建库，也不认定全球首创或独立验证已经完成。

## 一项用户问题，两项贡献

用户在解释自己的分析结果时，能否判断哪些信息来自用户输入、哪些来自特定版本的数据库、哪些有文献依据？这是一项待验证的整合主张。建库方法解释“数据库中的记录从何而来、表示什么”；交互服务解释“这些区别对用户判断有什么用”。

| 独立陈述的贡献 | 可核查的项目依据 | 证据边界 |
|---|---|---|
| 团队开发的数据整理与分层建库方法 | README.md:11–12；1.Prepare_plant_virus_pipeline/README.md:99–109,135–171,231–239；docs/PVDP_Methods_20261210.md:20–40 | 单独的方法设计与实现；外部数据、分类标准、基础算法分别引用。独立于网页实现不等于已有外部验证。 |
| 记录身份及历史状态的管理 | README.md:172–183 | 项目记录了 PVDB-I 标识保留与退役策略。不能据此推断所有实体或跨版本链接均已验证。 |
| 面向用户的分析与证据审阅 | publication/webserver-review/Assessment.md:5–22 | 已有界面、回链和内部评测证据。尚未证明整条工作流带来用户收益。 |
| 发布一致性检查 | publication/webserver-study/Release_gate.md；docs/release/2026-12-17-rc1/manifest.json:102–125 | 审计说明某一批文件是否配套，不是建库方法本身，更不代表方法效果。 |

## Proposal 可采用的英文段落

We developed a database construction framework for PVDB alongside its web interface. The framework organizes public records into distinct data layers and documents what each layer represents. The web server lets researchers analyse their own data and inspect database records and literature evidence. We distinguish the contribution of our curation and record-management framework from the published algorithms and external resources on which it relies.

## How to describe the contribution in the manuscript

**Methods — Database construction and record provenance.** Describe the project-specific decisions that define the record units, the meaning of each data layer, and the scope of persistent identifiers. Attribute public sources and reused software separately.

**Results — What the database contributes to interpretation.** Present a verifiable user-facing example distinguishing the user's output from a database annotation and a literature statement. Identify any missing links explicitly. Do not report the planned user study as a result.

## 投稿前需要落实的证据

1. **主张与来源对照表。** 每项主张列团队决策、已有工作、具体记录证据、未覆盖情形。PV Dive 与 PlantVirDisConDB 用于资源定位；仅根据网页功能列表不能推断其他团队没有相似建库方法。
2. **同版数字。** 1.Prepare_plant_virus_pipeline/README.md:192 引用旧父集 8,787；docs/PVDP_Methods_20261210.md:3–4,40 使用旧版基线、代表层 7,091 条。RC1 分别为 8,798 与 7,083 条。不能拼接为一个批次，也不能把两批净差当作方法收益。
3. **区分三种验证。** 建库主张看记录来源与版本证据；网页主张看真实任务；问答主张看回答与引用。现有界面试点和历史问答评测都不能替代对建库方法的评价。
4. **先界定投稿范围。** 如果存在只在作者端运行的建库软件，称为支撑服务的方法，而非用户可在线执行的建库功能。对外声称可用的功能以生产站实际可访问状态为准。

政策依据：[Seelow, NAR 2026, “The future will bring changes”](https://pmc.ncbi.nlm.nih.gov/articles/PMC13355074/)。允许未另行发表的底层方法，不意味着省略验证。
