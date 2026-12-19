# PVDP｜建库方法与发表证据审阅

**判断：可以把独立建库框架写成同一篇文章的方法贡献，但目前证据不足以支持“新算法优于既有方法”或“分类覆盖全球第一”。** 最有辨识度的问题是：同一病毒的不同名称、不同层级记录及文献陈述如何在一个档案中被正确解释？建库规则决定对象如何被表示；网页决定读者能否看清记录与证据的区别。两者应在同一个用户案例中说明。

## 已有证据的强弱

| 项目贡献 | 现有证据及具体位置 | 可以写什么 | 仍未证实什么 |
|---|---|---|---|
| 脱离网页独立维护的分层目录 | 1.Prepare_plant_virus_pipeline/README.md:99–109、135–171、231–239；docs/PVDP_Methods_20261210.md:20–42；publication/webserver-study/Release_gate.md:9–33 | 团队设计了各资源层的记录单位、范围和关联，公开清单分列统计。原始档案、分类标准和既有软件另行归属。 | 文档证明设计，四组标题与行数核对只能支持其中两组配套，不能推断全库无错或算法首创。 |
| 统一档案及缺失值含义 | docs/PVDP_Methods_20261210.md:76–80、208–214；publication/webserver-study/Contribution_matrix.md:5–9 | 共享分类键和档案视图将不同来源的信息并列。无记录是未收录或未知，不是不存在。 | 没有独立金标准证明所有别名都正确合并，亦未验证此设计让研究者判断更准确。 |
| 部分对象的标识符生命周期 | README.md:178–185；docs/PVDP_Methods_20261210.md:222 | 维护策略含保留与退役；项目记载同快照重建不新增标识。 | 同一份数据重复运行不等于跨发布长期稳定；不宜把局部注册表外推为全库永久标识服务。 |
| 持续更新与版本解释 | docs/PVDP_Methods_20261210.md:24–26、264–281；本目录 inventory.json；../public-edition-20261218/status-live.json | 来源日期、索引日期、网站刷新和论文快照各自有含义。实测同份清单在网页和 API 可追溯。 | 每月、每周是计划周期；六小时是公开清单检查周期，不是数据更新周期。跨渠道同源一致不是外部验证。 |
| 文献问答 | 本目录 paired.json；../webserver-review/recheck.py:18–55 | 归档自动评分的满分率从 72.73% 升到 79.80%。 | 引用锚点命中率没有同步提高。自动满分不代表引用蕴含、专家正确率或用户获益。 |

## 与已有工作的关系

[DPVweb](https://doi.org/10.1093/nar/gkj023) 是植物病毒资料组织的历史参照；[PV Dive](https://doi.org/10.1093/nar/gkag1085) 和 [PlantVirDisConDB](https://doi.org/10.1093/nar/gkag1094) 分别提供机器访问和关联资料组织方面的参照。仅凭功能列表，无法证明对方没有同类方法。[PhageScope 2.0](https://doi.org/10.1093/nar/gkag1226) 可参考其计量单位和跨记录解释，[PhaBOX2](https://doi.org/10.1093/nar/gkag382) 可参考其交互结果及局限呈现；它们不是植物病毒覆盖率比较的对照。本文不以 AI、MCP、API、Skills 四种入口作为四项算法创新。

## 清单审核结论

于 2026-12-18 复核：本地 RC2 冻结清单 15/15 源摘要一致，公网清单与本地 SHA-256 一致。严格审核 4 项 HOLD，程序错误 0。旧审计把帮助页是否出现一个索引总数当作条件，现改查数字台账对应字段唯一且值匹配；未改数据和冻结清单。

| 项目 | 同版核对结果 | 结论 |
|---|---|---|
| 父层 | 两侧均 8,798；忽略顺序仍各有 308 次未匹配 | 非单纯顺序差异 |
| 全量层 | 213,195 和 213,194；分别 1,982、1,981 次未匹配 | 数量只差 1 不表示只差一条记录 |
| 旧映射 | 8,787 对 8,798 | 对应版本未被证明 |
| 旧审计 | 输入 8,787、输出 8,575；清单 8,798、8,567 | 不能引用为同版依据 |

三个下载的本地字节数及摘要与本地下载目录相符，均不在 15 项冻结源中，公网均为 404。这是**额外的线上交付缺口**，不应将其误计作论文 RC2 多出三个文件错误。ZIP 内 18 个条目的 CRC 通过，不等于内容权利、版本与归属均通过。完整核查见 inventory.json。未将本地候选文件直接公开，未覆盖旧档案。正式域名待提供。公开 GitHub 的 main 与开发工作区不是同一交付物，报告工具草稿不应引用为整站发行版。

## 建议投稿表述

We developed a record-management framework that distinguishes archival entries, reference collections and representative records. Virus profiles bring together annotations and literature links while retaining their source-specific meanings. We report versioned inventories separately from the evolving service and distinguish agreement across interfaces from independent evidence of correctness.

后续如果要主张“更好”，最有价值的独立证据是让非开发者在同一组公开档案中找出来源、解释口径差异并识别不充分证据，报告判断正确率和耗时。现有虚构元数据试点、问答复评和人机读表分别是三种局部验证，不能拼接成整站对照结论。
