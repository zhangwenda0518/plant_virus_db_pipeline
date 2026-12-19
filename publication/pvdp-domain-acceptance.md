# PVDP 域名验收 · 2026-12-19 16:08 CST

正式可访问入口：https://plantvirusdb.top/ 和 https://www.plantvirusdb.top/ 。保留 pvdp.cn 独立站点，当前 Google、Cloudflare 和 vip1.alidns.com 查询根域名均无 A 答案。此次没有修改 DNS。旧 IP 的 HTTPS 入口现在临时 307 到 .top；客户端可能缓存此前的 308。

## 发布及恢复依据

- 生产静态清单 202612190013，320 个文件、96 个压缩副本，0 错误，0 警告。本地清单与生产独立。生产域名迁移处理 8490 个候选路径，变更 8289 个文件（含压缩件）；冻结书目页、备份、原始数据不参与。生产原件 /opt/backups/pvdp-domain-2zfu8diz；HTTPS 转发及 robots 修改前 /opt/backups/pvdp-https-c4n11q5b。恢复时核对后续变化，勿整目录覆盖。
- 核心页面已抽查，API 的 base_url 和 OpenAPI servers 已返回 HTTPS。robots 的三个站点地图 HEAD 均为 200；生产缺失的 /i/sitemap.xml 未继续宣传。本地存在该文件，本地与生产不是同一份数据。
- 正式站点 Nginx：plant-virus.conf 与 pvdp-top.conf；更新路由时须同步两者，生成脚本 scripts/pvdp_top_vhost.py。更新生成页后需复核绝对链接、压缩件、引用版本及清单。域名替换脚本 scripts/pvdp_public_domain.py 会写入文件，不是只读检查。

## 交互测试范围

- 公开 ZIP 的 MCP 与 Skills 入口代码和本地 ZIP 相同。公开 MCP 13 个工具，开发源码与发行包不同。以实际 ZIP 进行 stdio 初始化、工具枚举、api_catalog(stats) 调用，与 REST 同模块内容一致。Skills CLI catalog 退出 0，模块名集合与 REST 一致。未覆盖所有工具和第三方客户端。
- Agent skills GET 200；网站帮助问题 plan → run 返回 ok，任务类型 knowledge_query。未测试私人项目或科研作业。
- 公开登录、注册、匿名会话入口 200。隔离测试 email_account_remains_separate、local_next_is_kept、login_rotates_session 均通过。实际登录须由账号持有人完成，验证刷新、同域跳转、重开浏览器与退出；不能根据匿名 200 推断登录态。
- 页脚现有京ICP备2023015306号-6、京公网安备11010802050648号，待核实所属域名、主体及接入商。未变更备案信息或提交新申请。

## 持续检查

本地与源站网络各 6/6 通过。生产 pvdp-web-check.timer 每 15 分钟执行一次 scripts/pvdp_web_check.py 对应脚本，检查两个域名首页、工作台及 API。journalctl -u pvdp-web-check.service --since today 可查日志。无外部告警或独立海外节点，不能据此计算全球长期可用性。可在独立节点运行 python scripts/pvdp_web_check.py 收集 JSON 行，非零退出表示失败。
