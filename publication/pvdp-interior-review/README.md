# PVDP 内页视觉验收 · 本地版

[50 张可放大截图及对照](preview.html) · [桌面预览](Preview.png) · [前后对比](Before-After.png) · [测试汇总](summary.json)

**智能体工作区默认浅色。** 未设置个人偏好时，即使操作系统为深色也从浅色开始；仅手动切换后记住个人选择。预览中的中英文工作区均为浅色，使用本地虚构空项目，不连接真实模型。

参考 [PhageScope](https://phagescope.deepomics.org/) 的白色导航、阅读层次及留白，保留 PVDP 识别色和现有入口。调整病毒档案五模块、Explore 维度导航与图表、表格、下载中心、帮助与开发者文档、资源目录、账号和任务模板、AI 助手。未更改网站访问权限或科研算法，未部署生产。

## 验证范围

- 189 个页面及模板，9 档宽度（320–1920 px）× 两种语言请求，共 3,402 个页面布局状态，未检测到整页横向溢出或导航重叠。静态检查关闭业务脚本；不是全站逐字翻译或科研服务验收。另核对 19,827 个生成页的共享导航引用，并非逐个渲染。
- Chrome、Edge、Firefox 各通过 109 项前端交互、78 个模拟角色布局。Firefox 初测 320 px 管理员布局出现一次 16 px 瞬时溢出；等待字体就绪和两个绘制帧后复测 78 项通过，初次记录保留在 interactions-firefox.json。非真实登录测试。
- 最新主题修改后，三款浏览器分别在系统深色环境重测 28 个工作区状态，含默认浅色、手动切换和刷新保留。未执行服务器写入。整站布局数据来自默认主题调整前的同轮测试。
- 静态清单 317 个文件、11 个入口版本一致。静态引用检查有 39 条需要在实际服务上核实的提醒，不能据此认定为 404。项目回归 53 通过、1 失败：冻结书目示例的搜索框未使用站点防自动填充保护。保留原件和归档的一致性，未更改测试条件。

## 本地复核

在仓库根目录执行（需 Python、Playwright、lxml、rg、相应浏览器），输出到独立目录：

    python -B publication/pvdp-interior-review/check_pages.py --out .local-ui/layout --widths 1920,1440,1366,1280,1200,1024,768,390,320 --langs en,zh
    python -B publication/pvdp-interior-review/check_interactions.py --out .local-ui/chrome --shots --actions --roles --widths 1440,390,1280,1920,320
    python -B publication/pvdp-interior-review/check_workspace.py --browser firefox --out .local-ui/workspace
    python -B publication/pvdp-interior-review/check_generated.py
    python -B scripts/build_static_manifest.py --check
    python -B scripts/version_assets.py --check
