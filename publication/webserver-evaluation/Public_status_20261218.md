# PVDP｜公开状态查询与跨入口验收（2026-12-18，北京时间）

**已上线：版本与下载状态查询。整个平台一致性：仍需复核。RC2：HOLD。**

## 读者如何复核

- [首页助手](https://39.106.101.94/#pvai-mount) 输入 /status 或“下载状态”。该命令直接读取公开元数据，不调用生成模型、不启动分析任务。浏览器校验快照清单和下载清单的 SHA-256；不一致时停止显示数字。
- [REST](https://39.106.101.94/api/v1/stats/platform)；MCP 读资源 pvdb://stats/platform；解压 Skills 包后运行 python skills/plant-virus-db/scripts/pvdb.py stats。见[开发者说明](https://39.106.101.94/help/api.html#release-status)。两个客户端使用 HTTPS，可通过 PVDB_API_URL 调整 API 地址。
- [数字页](https://39.106.101.94/numbers.html#edition-contract)的 9 项定义和值与 inventory.fields 对照；[下载中心](https://39.106.101.94/download.html)展示核查时间。
- 项目根目录运行 python -B publication/webserver-evaluation/status_check.py。依赖 requests、beautifulsoup4、mcp、Playwright 及 Chromium。校验公开 ZIP 与本地可信副本的哈希，只执行本地客户端代码。测试真实浏览器、标准输入输出 MCP 客户端和 Skills CLI；不代表已验证远程 MCP、自由问答、模型对工具的选择或每一个业务端点。

## 三种时间不能混用

| 字段 | 本次观测及含义 |
|---|---|
| generated / stats | 在线统计生成于 2026-12-12 06:13:27 UTC，原 25 个键值保留。 |
| inventory | 2026-12-17-rc2 论文候选清单，冻结口径，未正式放行。 |
| downloads.checked_at | 2026-12-17 17:54:33 UTC 核查，之后定期滚动。不是建库时间。 |

REST、下载包 MCP 和 CLI 返回的完整 JSON 相同。助手 9 个状态字段和数字页 9 个快照字段分别与接口一致。浏览器拦截测试使用一份错误摘要的本地响应，助手拒绝展示，未修改公网数据。8 条目标路径分别请求 identity、gzip、br 共 24 项，解码后的内容全部一致。

**仍待复核**：服务器目录与本地注册表分别有 72/75 个数据集、34/34 个文档、57/60 个自定义入口。目录列出的 164 项方法与路径组合均能在公开 OpenAPI 中找到，但这不是 164 项运行测试。在线 stats 没有单独的同版证据，不能继承 inventory 的身份。网页候选值与旧统计中父层记录数 8798/8785、TaxID 数 6694/6695 均保留，不按同一批次判错。

## 维护与例外

服务 pvdp-public-status.service 和同名 timer 已启用，按 UTC 00:25、06:25、12:25、18:25 复核。发布完成后可额外运行 systemctl start pvdp-public-status.service；用 systemctl show pvdp-public-status.service -p Result 和 systemctl list-timers pvdp-public-status.timer 复核。首次执行成功，未来轮次需查日志。日程不是数据库更新日程。

64 张卡片、84 个文件链接：74 项在站点磁盘计算摘要并核对 HTTP 大小，7 项只有大小，3 项 404。未对所有资源从公网下载后逐字节比对。新增或改变链接、恢复原先缺失的链接、校验失败或检测到并发修改时，需人工复核。不要用本地候选清单整体覆盖线上清单。脚本逐文件原子替换并处理压缩副本，异常时尝试回滚。域名启用时还要更新站点与证书、客户端地址、文档和服务配置 PVDP_ORIGIN，再按新的 --origin 重测。

三项缺失资源均不在 RC2 的 15 项源文件摘要内。Plant_Virus_Ref.nonplant.tsv 与 Plant_Virus_proteins_rep.faa 缺少匹配生产批次的依据。auto_full_list_docs.zip 虽通过 ZIP CRC，但 Germany/oj.html、Italy/oj.html、Latvia/document.html、Lithuania/oj.html 均为零字节，另有一个路径与页面标题所指国家不符。未将其作为完整的 18 份法规文件发布。

## 投稿边界

RC2 本地 15 个源文件摘要、清单和计数表摘要、29 个计数单元与 19 个版本标签复算通过。四处配套问题仍在：父层两侧各 308 个未对应项；全量两侧分别 1982/1981；旧映射表和旧去重审计各一项。此次为自动复核，不是第三方签字。

两批用户试验、专家复评与人机阅读对照均未收到有效回收。不得把分配数当参与人数。未发放旧版时按 [v2 协调卡](../webserver-study/Coordinator.md) 组织独立评价，已发旧版则保留原分配；勿共享私有批次或盲底。
