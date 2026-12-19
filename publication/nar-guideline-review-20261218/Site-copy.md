# PVDP｜现有网页建议补文（英文工作稿）

范围：现有首页页脚、帮助中心、工具结果说明和数据治理页。不新增首页按钮栏，不把管理员工作台放入公共导航。以下是内部审阅文案，不是已上线的事实声明。涉及权限、期限、许可证或维护承诺的句子须先由对应负责人核准。

## 1. Homepage：标题下或原有简介处

> PVDP brings together plant virus analyses, virus profiles and source-linked literature. Explore public records or interpret a result in the context of the data and publications behind it.

首屏保留已有分区与分析卡。原有 Help & Documentation 卡片的副标题可写 **Examples, results and data sources**。不要再重复放一排 8 个快捷按钮。

### 现有许可页脚｜须先确认服务确实免费，公共分析完整匿名可用

> The public analysis tools described here are free for non-commercial use. No account or email address is needed to obtain their results. Sign in only to manage your own tasks across devices. PVDP code: MIT. Original curated content: CC BY 4.0. Third-party terms apply.

这段是目标状态。若还有其他账户专属功能，第三句应改成 **Optional account features include cross-device task history.** 不要在强制邮箱或访客隐私未解决时直接套用。

### 与现有卡片配合的权限词表

这些标签用来说明**哪个动作**有条件，而非换掉 Tool / Data / Knowledge 的模块类型。条件只在确有需要的卡片、副标题或按钮旁显示，不在首页增加第二套导航。未确认的条目保持待核，不用公开标签替代权限验收。

| 使用范围 | 推荐短标签 | 仅在行为与文字一致时使用的说明 |
|---|---|---|
| 仅读公开数据 | **Public records** | Browse published records without signing in. |
| 获授权发布的固定例子 | **Public example** | This saved example is shared by its authors. It is separate from your submissions. |
| 已验收匿名使用的论文主任务 | **No sign-in required** | You can obtain your results without an account or email address. |
| 可选账户服务 | **Optional account** | Sign in to keep your task history across devices. |
| 独立的账户专属管理动作 | **Sign in to manage** | Sign in to manage your own saved items. |
| 内部维护 | **Staff only** | This workspace is for platform maintenance. |

访客页无需展示后台入口。公开帮助若要解释内部来源，仅保留与公开记录有关的数据来源、版本、解释范围和联系路径。不要因帮助文本可见就推断后台已开放。若主功能事实上要登录才能拿到结果，标注“需登录”并不满足专刊的开放要求。

## 2. Help → Getting started：按用户要解决的问题命名

> **Try sample data** — Inspect the example input and check its format before using the tool.
>
> **Explore a completed analysis** — Open an archived result in the interactive viewer. Read what each panel shows, which sources it uses and what it cannot establish.
>
> **Interpret the output** — Check how the result was generated, the version used and which fields are missing or uncertain.

只把这三句用于已核实的项目。作者样例需同时具备可读输入和可用输出；不要把普通用户任务当作公共教学样例。

### 原有两份报告应保留，但按用途改名

| 现有目的地 | 建议英文入口及副标题 |
|---|---|
| /help/qa-study.html | **Question-answering evaluation** — Compare full-credit scores and citation matches across two archived configurations. |
| /help/saved-result.html | **Download catalogue check** — Compare an archived file manifest with the current catalogue. |
| /help/#examples | **Examples and evaluation** — Choose a worked example or review how the platform was evaluated. |

原 **Sample results** 指向清单，容易误解；教程的 **Identification & analysis → Sample results** 经 /examples/ 也落到清单。先消除误标，不把两个报告删掉。若尚无可长期展示的作者分析例，先显示真实内容名称，避免使用即将上线的空入口。

### 修复已有的入口名与目的地

| 位置 | 建议英文标签 | 判定标准 |
|---|---|---|
| 预建资料页 | **Browse published records** | 不会被读成提交自己的数据。 |
| 交互计算页 | **Analyze your own data** | 仅指实际接收并处理用户输入的网页。 |
| 结果查看 | **View completed example** | 打开已完成、同等交互且经作者授权的示例，非截图、清单或普通用户历史任务。 |
| 字段解释 | **How to read this result** | 直达该结果的单位、解释范围、缺失值和来源，而非通用帮助首页。 |
| 下载与版本 | **File descriptions and version** | 明确每个文件及其口径、来源日期和适用版本。 |

目前在 Sequence Tools 一张卡片中列出三个路径，整卡只到一个页面。建议改为一个不可点击的组标题和三个独立的文字链接；保留原卡片区和中英文同等目的地。对采用兼容别名的 Virus-Genetics 保留原有跳转，不能把兼容路由误报为断链。

## 3. 分析结果页：固定英文标题与阅读顺序

1. **Question** — What question does this view address?
2. **Input and provenance** — What did the user supply? Which information came from the catalogue or a publication?
3. **Result** — What does the selected value, row or panel describe? State the unit and population.
4. **Evidence and limitations** — Which conclusion is supported? Which competing explanation or missing record limits it?
5. **Version and citation** — Which software version, data edition and original sources should be cited?
6. **Download and revisit** — What does each file contain? How long will the private result be available?

这六项是编辑框架，不应把问题占位词直接上线。每个实际结果需由科学负责人提供具体的解释。对不存在或不适用的字段如实说明。

**示范：已有 QA 报告的非生物分析解读**

> The later configuration received full credit on 42 more questions overall. This net difference includes 68 gains and 26 losses. The expected citation was found in three fewer answers. These results distinguish the automated answer score from citation matching; neither establishes expert agreement or real-world time savings.

## 4. Task Center：访客、登录、分享和到期要拆开

**现阶段可采用的限定性说明（前提是每个工具页面都写明实际时限）：**

> Access periods vary by tool. Check the expiry time on your result page. The period during which a link works may differ from the time files remain on the server. Saving a link does not extend either period.

**只有在完成隐私确认后才可使用：**

> Your submission is private by default. You can save this link to return to your result. A public example is a separate, author-approved record. Results are shared with other people only when you choose to share them.

对跨设备历史、分享链接和取消分享给出不同名称。实际访问如果仅凭持有链接，须明确说明 **Anyone with this link can view the shared result.** 不要把“掌握网址”直接称作“只有本人可见”。

若结果通知确实可选，标签：**Email for notification (optional)**，辅文：**You can view your results without providing an email address.** 归档文件必需的联系元数据不是通知邮箱；原格式确实要求时保留准确说明，交由编辑确认这项独立用途与申报范围的关系。

## 5. About 与 Developers：维护事实和访问边界

> Reference data and literature are refreshed on separate schedules. Each collection has its own reporting date. A file check verifies the download catalogue, not the date or scientific completeness of the records.

> The web interface is the primary access route. The REST API supports programmatic access. The downloadable MCP connector runs locally; agent skills describe client workflows. Available operations depend on the public service and the user's permissions.

机构确认长期承诺后再补充：**The institution will maintain public access to the web server for at least five years after publication.** 同时列责任机构、联系渠道、最近一次真实维护记录及停机公告入口。更新频率不能代替保障期限。

### AI、统计和更新的边界

现网 [AI and agent privacy](https://39.106.101.94/help/agent-privacy.html) 已区分状态请求、会话、外部提供方及本地客户端；这部分值得保留。首次实际使用前，在原输入区或设置旁提供这段短说明及现有政策链接：

> Depending on the selected mode, your message and page context may be processed by an external provider. Running a connector locally does not mean the request stays on your device. Clearing chat history on this device does not delete server or provider records.

明确列出各模式的处理方、发送内容、保存时限和删除申请入口；未知期限保持明确未核实，不把工具结果默认的 3 天套给对话或第三方。不要把 /status 的元数据一致性推成对话准确率。

使用统计已有 [Dates and definitions](https://39.106.101.94/statistics/)；保留总访问量、估计访客与任务数三种不同口径。网站流量、数据库更新、文件可用性检查各用独立时间戳。若写成论文采用证据，须先区分真实研究用户、访问次数和自动访问，避免把一个截面的 UV 或任务积累量解释为研究影响。

## 6. 断链处置规则

- 5 个失效目标均有本地候选文件；在确认面向公众、来源适用和内容与生产版一致前，暂时撤下失效的卡片或显示准确的现有页面，不用首页或无关报告伪装成功。
- 开发者页面的 Raw bulk files 推荐直接指向 [Download centre](https://39.106.101.94/download.html) 和 [Download catalogue](https://39.106.101.94/data/download_manifest.json)，而非开放受限目录。目录 403 不等于其下所有文件不可用。
- 本地帮助和开发者文档含未在本次公网页面出现的托管 MCP 说明；不要把整个本地目录覆盖到线上。正式发布以前使用本次实际公开的功能边界。
- 在现有帮助中心增加逐页复核记录：页面、当前公开地址、核查时间、版本、维护负责人、下一次复核时间。页面只展示真实可查的记录。
