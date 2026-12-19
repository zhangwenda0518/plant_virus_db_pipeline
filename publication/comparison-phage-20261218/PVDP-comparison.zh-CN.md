# 两篇 NAR 论文，两个不同的审稿问题

**PVDP 组内决策稿 · 2026-12-18**　依据两篇原始 PDF、公开网页、三个指定仓库和 PVDP 本地及公开版本。非期刊预审意见。

> 建议保持一篇整合稿。以 PhaBOX2 的“用户得到什么结果”为文章主线，以 PhageScope 2.0 的“记录从哪里来、怎样解释”为证据基础。暂不把 AI、MCP、API 和 Skills 列为四项独立创新。

## 01　先选主张，再选专刊

| 维度 | [PhageScope 2.0](https://doi.org/10.1093/nar/gkag1226) | [PhaBOX2](https://doi.org/10.1093/nar/gkag382) |
|---|---|---|
| PDF 首页的实际栏目 | Database Issue，gkag1226，在线先行版 | Web Server Issue，54，W169–W176 |
| 核心贡献 | 跨记录、家族及结构的关联，使分散信息可共同解释 | 将多项分析组织成一个可交互、可检查的用户任务 |
| 关键证据 | 表 1 定义不同计数单位；图 1 展示来源与覆盖；案例说明冲突如何被发现 | 图 2 串联输入和结果；时间留出与补表 S1–S8 支撑性能主张；说明失败与局限 |
| 证据边界 | 与已有注释一致，不一定是独立证据 | 既有组件的研究和使用案例，不能直接当作新版整站的独立用户试验 |
| 收稿 → 接收 | 2026-09-15 → 10-27，42 天 | 2026-02-04 → 04-13，68 天 |

两篇都是已有资源的升级论文，不是首次投稿的同等先例。收稿日期不包含此前准备或预申请所需时间；不能由 42 或 68 天推算 PVDP 的接收日。

## 02　PVDP 应证明的差异

**首选 Web Server 叙事，条件是公开任务成立。** 用户能提交自己的数据并查看结果，还能从结果辨别哪些是本次计算、哪些是历史收录、哪些有原始文献支持，并能指出记录属于哪个版本。三个部分分别承担计算、组织和解释，不是并列介绍三个产品。

**如果实际演示主要是浏览既有条目，Database 叙事更有力。** 核心转为“同一档案连接了哪些过去不能一起核查的信息，以及这种关联对解释有何帮助”。即使可以上传，仍需看哪项科学贡献最能被数据证明。纯方法稿则需要独立的算法主张和比较证据。

**与竞品比较分两层。** 两篇噬菌体论文适合借鉴论文结构与验证方式；植物病毒领域的覆盖差异应与 DPVweb、PV Dive、PlantVirDisConDB 按同范围、同日期、同单位比较。不要拿跨领域数据总量证明“最全面”。

---

# 论文中真正值得移植的设计

## 03　PhageScope：把统计口径和科学解释写在一起

[论文表 1，第 4 页](https://doi.org/10.1093/nar/gkag1226) 将 **1,350,636 条有注释记录**与 **1,226,289 条映射到代表记录的条目**分列，合计 **2,576,925 条可搜索记录**。蛋白记录总数与去除重复标识后的家族成员 ID 也分列。作者没有把每个映射条目说成独立完成注释的记录。

第 6 页另列 1,222,788 条映射下载索引、1,218,597 条可取回记录。原文的 99.4% 以全部映射记录为分母，而非下载索引。这个细节比“收录百万条”更值得借鉴：**被收录、可检索、可下载是三个不同的事实。**

[公开站首页](https://phagescope.deepomics.org/) 本次显示 2,576,926 条，比论文多 1 条；更新区列出 2.1.2（2026-12-15）。这是不同观测值，不足以认定错误，也不足以证明具体新增了一条记录。论文 Data availability 明确旧版 URL 与标识符保持稳定。

**用于 PVDP：** 表 1 每一行写明记录单位、分母、来源、固定版本、下载状态；在线页面显示独立的更新历史。针对宿主、媒介、传播方式等，分别报告“有原文链接的关系数 / 该类全部关系数”，另列已人工复核数量。没有可靠分母时先不报百分比，不能用局部候选证据集代替全平台证据量。

## 04　PhaBOX2：让审稿人直接检查结果

[论文 W173–W175](https://doi.org/10.1093/nar/gkag382) 把任务状态、带解释的结果文件目录和按需加载的可视化分层。作者重新评估了更新后的模块，报告按时间留出的 4,062 个查询，并指向补表 S1–S8。本次读到的是正文对补表的说明，未独立复算补表。

正文约 80% 的处理耗时改善伴随硬件升级；不能把它当作纯算法加速。作者汇编的是 PhaBOX 或其组件的独立应用案例，并非新招募的 PhaBOX2 用户对照研究。W175 将 AI Agent 与 RAG 写作在研工作，而不是该文已经验证的结果。

**用于 PVDP：** 保留现有首页卡片。在已有的[示例中心](https://39.106.101.94/help/#examples)内提供一个无需等待的已保存结果。将结果摘要、来源与日期、原文链接、缺失说明和导出入口放在同一页；复杂视图按需打开。让读者不依赖 AI 也能核实结论。[PhaBOX 首页](https://phage.ee.cityu.edu.hk/)已有 EXAMPLE 入口，本次未运行其任务。

---

# 三个 GitHub 仓库究竟公开了什么

**核查范围：** 读取默认分支文件树及选定文件，核对 13 个文件的 Git blob 摘要。链接固定在本次观察的版本。未将文档仓库当作生产实现，未运行第三方生物分析或远程 MCP 任务。

## 05　PhageScope：教程仓库不等于 2.0 后端

[deepomicslab/PhageScope · 91e8049](https://github.com/deepomicslab/PhageScope/tree/91e80492ca0bfd724835eb964f8dbc8d170296e0) 的 53 个文件包括 44 张 PNG、8 个 Markdown 和 LICENSE。[README 第 7 行](https://github.com/deepomicslab/PhageScope/blob/91e80492ca0bfd724835eb964f8dbc8d170296e0/README.md#L7)仍写 873,718，恰好对应论文表 1 的 1.0 规模。它适合学习图文教程和历史版本说明；不能据此证明 2.0 后端可重建。这个结论仅限指定仓库。

## 06　PhaBOX：区分可安装软件与网站部署

[KennthShang/PhaBOX · bcf06fd](https://github.com/KennthShang/PhaBOX/tree/bcf06fdfd250ee53bf0bec42c279e0eb96346a27) 有 Python 包源码、打包配置、许可证及测试工作流。[项目配置](https://github.com/KennthShang/PhaBOX/blob/bcf06fdfd250ee53bf0bec42c279e0eb96346a27/pyproject.toml#L6-L25)声明版本 2.2 和命令入口，而[包内版本字段](https://github.com/KennthShang/PhaBOX/blob/bcf06fdfd250ee53bf0bec42c279e0eb96346a27/src/phabox2/__init__.py#L4)仍为 2.1.11。此处是版本声明差异，不证明算法不一致。仓库不能单独证明托管界面、队列和线上环境与本地包完全一致。

**借鉴：** 分别标注平台发行版、公开客户端、软件包、数据快照及其兼容关系。不要让网页、归档、README、CLI 分别维护同一个数字。

## 07　PhageAgent MCP：最值得复用的是文档检查机制

[yiyabo/phageagent-mcp · 80a92af](https://github.com/yiyabo/phageagent-mcp/tree/80a92afc8d9528a76acb38cbffc297a515036d6e) 是独立的远程服务接入仓库，含多客户端配置、注册表、[隐私政策](https://github.com/yiyabo/phageagent-mcp/blob/80a92afc8d9528a76acb38cbffc297a515036d6e/PRIVACY.md)和工具清单校验，未见远程服务主体。PhageScope 2.0 正文未提 MCP 或 PhageAgent，不能将其作为该篇 NAR 文章已验证的贡献。

[脚本第 31–57 行](https://github.com/yiyabo/phageagent-mcp/blob/80a92afc8d9528a76acb38cbffc297a515036d6e/scripts/check_tools_doc.py#L31-L57)比较文档与服务声明的工具名集合、重复项和计数。[工作流](https://github.com/yiyabo/phageagent-mcp/blob/80a92afc8d9528a76acb38cbffc297a515036d6e/.github/workflows/check-tools-doc.yml)在推送、合并请求和每日计划触发。[README](https://github.com/yiyabo/phageagent-mcp/blob/80a92afc8d9528a76acb38cbffc297a515036d6e/README.md#L120-L160)明确未知不等于零；表中 21 项，但下方“前 13、后 6”的描述未覆盖全部条目。可见工具名相同仍不能证明说明、权限或结果一致。

**PVDP 应多检查一层：** 对每个已发布入口注明访问角色、读写性质、输出单位、缺失值语义及版本。不同客户端允许有意提供不同子集，但需标清，不必追求全部公开。

---

# PVDP 投稿前最值得做的五件事

**按对审稿人实际体验的影响排序。** 下列为本次检查和既有试验记录，不代表修复已完成。没有修改网站、数据或登录策略。

| 优先级 | 本次发现 | 建议验收标准 |
|---|---|---|
| P0　公开示例 | [帮助页](https://39.106.101.94/help/#examples)的 3 个入口均指向 /examples/。公开 GET 两次均为 404；本地页面存在。 | 保留原入口、不要加首页快捷栏。新访客点击后可读同一份示例，核对页面标题与结果内容，不只看 HTTP 200。 |
| P0　开源声明 | [公开 GitHub 根目录](https://github.com/zhangwenda0518/plant_virus_db_pipeline/tree/ff516eee976f020281f4ba3f73ec9068a6e077bd)未见根 LICENSE、19.api_gateway 或 skills；[许可页](https://39.106.101.94/license.html)指向根 LICENSE。公开 README 仍写 12 个功能模块及 HTTP 入口。 | 标注实际开放组件、许可证和稳定版本；代码与第三方数据权利分开。核实前不用“完全开源”。 |
| P0　发布口径 | Skills 文档写 11；[在线帮助](https://39.106.101.94/help/api.html#mcp)和下载包声明 13；本地开发源文件有 20 个工具装饰器。 | 核实哪些属于公开版、开发版和刻意保留的内部能力。按实际发布包生成文档，不把所有数字都改成 20。 |
| P0　快照 | RC2 仍为 HOLD；四项配套问题未解除。在线与候选清单不同时，不直接判错。 | 在同一版内核对清单与文件，给出排除项和版本说明；独立审核后才使用正式发布措辞。 |
| P1　整合价值 | 594 题为内部自动评分，432→474 题满分；现有用户试验为虚构元数据阅读，两批次均无用户或专家回收。 | 不改原试验。另设一个真实资料判读任务，与分散查阅对照；由独立人员按预先定义的证据标准评分。 |

## 最小但可区分的证据设计

**同一问题、同一资料、三种展示方式：** A，分开查阅；B，统一档案且不使用 AI；C，统一档案加带引用的 AI。采用难度匹配、轮换次序的任务。主要终点是“答案正确、出处有效、证据类型判断正确”三者同时成立。B−A 检验整合价值；C−B 检验 AI 的增量。另报时间、放弃率与错误引用，保留负结果。这是建议的新研究，不是现有试点结果或期刊规定。

**论文图表：** 图 1，来源与版本如何汇入同一档案；图 2，用户从结果回到证据的真实界面；图 3，任务对照及失败案例。表 1，分层规模与各自分母；表 2，与植物病毒同类平台按相同任务比较。API/MCP/Skills 的声明与一致性放补表。

**建议工作标题**  
PVDP: a web server for interpreting plant virus analyses alongside database records and published evidence

原始检查见同目录 evidence.json。NAR 专刊入口：[Web Server Issue](https://academic.oup.com/nar/pages/Submission_Webserver)；[Database Issue](https://academic.oup.com/nar/pages/Submission_Database)。本次未取得最新官方页面正文，未据此推断下一年度时间表或投稿资格。
