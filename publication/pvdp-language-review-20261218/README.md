# PVDP 中英文双语界面复核与生产验收（2026-12-18 终版）

本轮在既有语言复核基础上完成了 282 项英文候选、272 项动态/悬停/异常候选的收口与修复，将语言相关改动部署到生产（`root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline`），并完成真实访客、普通用户、管理员、桌面缩放与投稿前最终验收。检查脚本、原始统计与验收 JSON 均在本目录。

## 本轮结论

| 任务 | 结果 |
|---|---|
| 1. 282 项英文候选复核 | 完成。模板 Jinja 注释/标签误报与渲染后由词表/规则覆盖的候选项已归类；真实未翻译 UI 已修复。离线渲染 35 个模块页状态 EN 可见中文 0、EN→ZH→EN restore 一致。 |
| 2. 272 项动态文字/悬停/异常候选 | 完成。修复 `docking`、`variants/dashboard`、`genes/chem`、`diseases`、`viralzone`、`virus360`、`taxa`、`phylo`、`differential`、结构三页、`analyze`、`relations explorer`、`module-shell`、`viruspage`、`heatmap` 等动态文案，统一通过语言 helper / `data-i18n-*` / 词表 / 规则实现可逆翻译。 |
| 3. 生产英文界面与本地一致性 | 通过。生产与本地 md5：docs 39/39、服务端模板/webapp 26/26 全部一致；生产静态 manifest 312 文件、76 个压缩变体校验 0 errors / 0 warnings。`variants/dashboard.html` 的 `.gz`/`.br` 解压后 SHA-256 与源文件一致。 |
| 4. 真实角色双语验收 | 通过。访客 37 个关键页 EN 可见中文 0、JS error 0，未登录时无管理员组且 `/account/`、`/admin/` 跳转登录；普通用户经生产 `/account/register` 真实注册并验收（临时账号已删除）；管理员账号角色真实登录验收（临时管理员已删除，生产原 2 个管理员不变），`Admin` 导航组、账户菜单、管理后台均按角色显示。 |
| 5. 桌面 100%/125%/150% 缩放 | 通过。本地 44 页 × 1440/1152/960（EN/ZH）及 3 个重点页补充 1920/1536/1280；生产 10 个关键页 × 1440/1152/960 横向溢出 0、clip 0、EN 可见中文 0、JS error 0。已修复 `/full/`、`/photos.html`、`/network/` 的窄宽溢出。 |
| 6. 术语表与名称统一 | 完成。`glossary.tsv` 31 条核心中英术语；全站 UI/词表 `寄主`→`宿主`；`Virus Phylogeny` 统一为 `病毒系统发育`、`Serratus Discovery` 统一为 `Serratus 病毒发现`；检查无导航/词表冲突。 |
| 7. 生成页专项语言检查 | 通过。192 个有 EN 候选的生成页 + 60 个 relations 生成页 + 60 个 virus 生成页共 312 页真实 Chrome EN 可见中文 0；中文别名显隐与既有测试一致。 |
| 8. 投稿截图/录屏前最终验收 | 通过。生产 37 个关键页 EN 中文 0；`/analyze/` 10 个工具及帮助展开状态 EN 中文 0；`/variants/dashboard.html` 4 个视图标签 EN 中文 0；首页 5 个访客导航下拉悬停 EN 中文 0；`/explore/symptoms/` 与 `/analyze/` 修复后 EN 中文 0。 |

## 本轮新增修复（收官）

- `docs/analyze/app.js`：动态参数改用当前语言单语显示（工具卡片、工具说明、参数标签、参数帮助、默认值/范围/选项 meta），补充 `pvdb:langchange` 监听实现无刷新语言切换；词表同步占位符英文示例。
- `docs/explore/differential.js`：英文提示与 placeholder 去掉 `番茄` 中文示例，中文侧保留；EN 严格无 CJK。
- 生产部署：`prod-deploy-docs.txt`（37 个 docs 相对路径）、`prod-deploy-fix2.txt`（analyze/differential/vocab 4 项）、`prod-deploy-modules.txt`（26 个模板/webapp）。`deploy_site.sh` 全部 readback 一致，备份位于远端 `/opt/backups/manifest_backup_20261218_*.tar.gz` 与 `/opt/backups/lang_review_20261218/modules_before.tar.gz`。

## 语言门禁现状

`python -B publication/pvdp-language-review-20261218/language_gate.py --report publication/pvdp-language-review-20261218/_gate_report4.json`

- HTML 211 + JS 125，候选 6641，相对 `language-baseline.json` 新增 52。
- 34 条非 `docs/agent` 新增项均为已人工核对的误报：helper 调用 `T('en','zh')` 的第二参数带中文被动态字面量正则命中、Jinja 原始模板中文分支、以及运行时由 `data-i18n-ph`/`T()` 按语言切换的占位符（真实浏览器 EN 已验证 0 可见 CJK）。
- 18 条来自 `docs/agent/index.html`：该页为本轮期间另一并发会话正在新增/修改的页面，本轮未触碰 `docs/agent`；其 zh 模式下存在新增英文 UI 未翻译项，需在并发工作合并后单独处理。
- 因此本轮未自动 `--accept` 覆盖基线，避免吞掉 `docs/agent` 的待办。

## 生产角色验收明细

- 访客：`_prod_visitor_en.json`（37 页 EN 全部 0 CJK / 0 error）。`/` 英文导航 `Sequences/Knowledge/Diseases/Analysis/Resources/Sign in`，中文切换后 `登录`；`data-pvdb-admin` 未设置，`Admin` 组隐藏；`/account/` → `/account/login?next=/account/`，`/admin/` → `/admin/login`。
- 普通用户：`_prod_role_guest_user.json`。通过 `/account/register` 创建临时账号 `i18n-review-user-20261218@example.org`，登录后 `/account/`、`/account/password`、`/task-center/`、`/` EN 可见中文 0；账户菜单 `My jobs / Task Center / Change password / Sign out`，ZH 切换为 `我的任务 / 任务中心 / 修改密码 / 退出登录`；`Admin` 组保持隐藏。验收后已 POST 登出（`whoami` = `logged_in:false`）并从 `evolution.sqlite` 删除临时用户（剩余 0）。
- 管理员：`_prod_role_admin.json`。临时插入并真实通过 `/account/login` 登录管理员角色账号 `i18n-review-admin-20261218@example.org`（`whoami` 返回 `is_admin:true, role:admin`）；`/`、`/account/`、`/admin/`、`/admin/users`、`/task-center/`、`/dev/` EN 可见中文 0、error 0；`Admin` 导航组可见；账户菜单含 `Admin console`，ZH 切换正常。登出后临时管理员行已删除，生产仅保留原 `1771182368@qq.com`、`pvdp` 两个管理员。
- 生产边界说明：当前生产进程的 `/etc/vgv-jobs.env` 未设置 `VGV_ADMIN_PASSWORD`，因此旧 `/admin/login` 应急密码入口显示未配置，管理员登录通过管理员账号完成；生产 `admin.py` 服务代码早于本地 `submissions` 路由（`/admin/submissions` 返回 404），属于服务代码版本差而非本轮语言文件差异，本轮 41 个语言相关文件已逐项 md5 对齐。

## 生产一致性证据

`_prod_consistency.json`：docs 39（37 + fix2 新增）md5 39/39 一致；模板/webapp 26 md5 26/26 一致；远端 `verify_static_assets.py` 312 文件 / 76 压缩变体 0 errors。生产 docs 额外包含生产侧生成数据/页面（manifest 312 文件 vs 本地 251 文件），不属于本轮语言改动文件集。`_prod_final_accept.json` 记录 analyze/dashboard/nav hover/layout 扫描；`_gate_report4.json` 为最终门禁原始结果。

## 历史阶段记录（已完成）

首轮全量单语复核以 `split-inventory.tsv` / `split-review.json` 为底：20,013 个 HTML（含 docs/i、docs/virus 镜像）+ 30 模板 + 18 前端来源共 20,061 个；20,037 个执行 EN→ZH→EN 并恢复；192 个生成页中文别名在 Chrome 按样式显隐验证通过。详见 `comparison.tsv`、`language-phase6.json`、`language-review-queue.json`、`glossary.tsv`。

早期离线扫描器不执行页面业务脚本，`scan_ui.py` 的结果只作为候选定位，不替代真实浏览器验收；真实浏览器与角色验收以本轮生产 JSON 为准。

## 复验命令（仓库根目录）

~~~powershell
python -B publication/pvdp-language-review-20261218/test_navigation.py
python -B publication/pvdp-language-review-20261218/test_aliases.py
python -B publication/pvdp-language-review-20261218/test_display.py
python -B publication/pvdp-language-review-20261218/language_gate.py --report publication/pvdp-language-review-20261218/_gate_report4.json
python -B -m pytest -q -p no:cacheprovider tests/test_i18n_js.py tests/test_i18n_pages.py tests/test_pvdp_public_help.py tests/test_admin_entry_visibility.py
~~~
