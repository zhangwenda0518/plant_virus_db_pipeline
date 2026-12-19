# PVDB | Web Server Issue — evaluation kit

**内审版，不是送审附件。** 试点方案和表单已制作；没有真实用户或专家的结果。RC2 发布检查为 HOLD。不要把模拟测试产生的通过状态写成独立用户研究结果。

- 先读 Study_protocol.md、Participant_information.md 和 Release_gate.md。正式招募前需确认机构流程、研究负责人及数据保留和退出政策。
- 未开始发放时，建议只用 private-pilot-v2。若已发放旧版，继续使用旧版方案与原目录，不混批。新旧批次不是两组试验。协调人先读 Coordinator.md。模板 participant.html 和 expert.html 不能直接发放。
- 在项目根目录运行 python publication/webserver-study/study.py status publication/webserver-study/private-pilot-v2 仅看回收进度。封存后按协议运行 score。空样本的估计值为空，不报告为 0%。第三人裁定表按需生成。
- Contribution_matrix.md 为英文原创贡献与验证边界表，实际测试结果见 Browser_checks.tsv。Guide_preview.png 为本地截图，review-example.html 可以离线查看英文教学互动；页面中的站内链接需通过站点打开。网站源文件位于 docs/help/review-example.html，入口位于 docs/help/index.html 的 Worked examples 区域。
- 桌面与窄屏分别为 1440×880 和 390×880 的浏览器视口，非真机。Chrome、Edge、Firefox 使用本地 HTML 和本地证据数据，截断外部请求。测试覆盖三份虚构教学记录、置信度切换与复位、两类实际筛选列表、下载页差异说明入口，以及桌面用户恢复、专家断点和第三人裁定导出；不代表 Safari、生产服务或全站所有计算通过验收。
- 资料压缩包只含说明、汇总报告和演示页面，不含题目、回答、盲底、参与者代码和回收数据。需要重做自动测试时在项目中运行 test_study.py、check_ui.py 及 check_release.py。严格检查未通过时后者会返回非零状态。
