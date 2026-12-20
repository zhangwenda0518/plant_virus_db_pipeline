# PVDP｜投稿前工作包（2026-12-20）

**用途：内部编辑与投稿准备，不是投稿回执，也不是已录用证明。** 本包把 Proposal、正式论文、图表、数据可得性与补充材料放在同一目录，便于并行推进；具名作者信息、真实独立评价和最终数据快照仍需按实填写。

## 本轮已完成

- 全站英文界面的语言切换按钮由显示“中文”改为 `ZH`，中文界面显示 `EN`；结果文件说明页及核心路径的英文可见汉字已为 0。
- `/help/api-tools.html` 原先在英文正文中直接显示中文段落的旧版已替换为成对的双语片段，并部署到正式站点。
- 生产环境 `https://plantvirusdb.top/` 的 43 个公开入口已完成只读匿名验收并保存 JSON 回执；英文正文可见汉字为 0（语言切换控件单独统计）。
- 依据 2026 年 NAR Web Server Issue 社论核对了全年提案与年度汇编时间节点。
- 新制一页 Proposal V5、英文论文工作稿、平台对照表、四张主图草案、Data Availability Statement 与补充材料清单。
- 最新提交 `3fb8e8dc28` 的六个 GitHub Actions 工作流全部成功，包括完整 Conda pytest 与 i18n-check；此结论不等同于 RC2 数据快照或独立科学评价通过。

## 现在能推进、且不需要等软件归档的事项

| 项目 | 文件 | 状态 |
|---|---|---|
| NAR 2026 规则核对 | `NAR-policy-check-20261220.md` | 年度时间节点已核对；现行指南页面被 Cloudflare 403 阻塞，正式提交前需由可访问该页面的浏览器复核表单与收件地址 |
| 一页 Proposal | `PVDP-proposal-v5-internal.*` | 已生成可编辑 DOCX 与可点击 PDF，保留 INTERNAL REVIEW 标记 |
| 英文论文工作稿 | `Manuscript-working-draft-v0.1.md` | 已写结构、论证与限制；不填报未经最终快照确认的数值 |
| 平台对照表 | `Comparison-table.md` | 已按“同领域资源”和“设计参照”分开，未作无根据排名 |
| 四张主图草案 | `figures/Figure1-4.*` | 已生成可替换数据的示意图与 PDF/PNG |
| 数据可得性声明 | `Data-availability.md` | 平台软件源码版已发行；软件 DOI 与通过审核的固定数据库 DOI 仍待补入 |
| 补充材料 | `Supplementary-materials-plan.md` | 已列六部分及证据边界 |
| 英文投稿信草稿 | `Cover-letter-draft.en.txt` | 待作者、单位、前作和最终文章编号确认后发送 |

## 仍需本人或团队提供

1. 按顺序排列的英文作者姓名、单位、通讯作者及机构邮箱。
2. 同课题组相关前作及 PMID；是否存在此前向 NAR 提交同一或实质相近服务器的预申请及结果。
3. 学校对“6 月接收毕业”的具体认定：是否需要正式接收函、仅需在线发表或会议/专刊录用证明。期刊不能保证某一天前一定接收。
4. 为已发行的平台软件取得 Zenodo DOI，并完成最终冻结数据快照审核；随后才能把软件 DOI、数据 DOI 和精确统计写入正文、Proposal 与提交系统。
5. 若论文或 Proposal 主张“优于专家/提高效率”，需真实完成独立专家、用户或人机评价；当前不能把内部自动测试写成独立验证。

## 当前公开验收摘要

- 43 个匿名入口均 HTTP 200；页面正文可见 Han 字符 0。`/help/literature-check.html` 与 `/help/review-example.html` 为冻结示例，保留语言切换按钮文字“中文”，扫描器把切换控件单独记录，不把它当作正文。
- 结果文件说明页：`https://plantvirusdb.top/help/output-formats.html`。
- 匿名浏览器出现 1 个第一方 Cookie：`pvdb_guest`，Secure、HttpOnly、SameSite=Lax；隐私政策已披露其用途。该测试不提交表单、不启动分析任务，因此只证明页面与 Cookie 披露一致，不替代私人任务存储与删除的端到端测试。
- 详细回执：`preflight-web-expanded-20261220.json`。
- 另见 `Submission-readiness-20261220.md`、`Author-and-submission-intake.md`、`Evidence-ledger.md`、`Deployment-20261220.md` 与 `GitHub-CI-impact-assessment.md`。

