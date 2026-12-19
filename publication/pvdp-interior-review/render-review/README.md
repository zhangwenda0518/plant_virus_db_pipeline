# PVDP 界面发布验收 · 202612180066

- 生产静态清单 320 个文件，94 个压缩副本。deployed.json 的文件摘要包括两次静态发布、模板补丁及依赖；changed 数字仅指最后一次补丁。服务端 Python 模板保留线上业务代码。服务启动前两次检查作业队列为空。
- http.json：33 个内容摘要相符，/network/ 为 301 兼容入口，不应与旧文件比对。redirect.json 核验最终地址和关系库首页摘要。
- guest-browser.json：6 个公开页面，1366px，英文→中文→英文。仅允许公开资源及访客状态读取，未提交表单。Research 使用 /knowledge/research（无末尾斜杠）。
- merged/report.json 为合并模板阶段布局测试，roles/interactions.json 为模拟导航角色，不代表真实登录或权限验收。browser.json 为生产 Agent 前端搭配合成 API 测试，production-replay 为取回线上渲染资源后离线注入合成文本测试，未调用模型。引用仅按返回字段显示，未核实文献真实性。
- language.json 为语言候选全集，language-new.json 为相对原始基线的新增项。未接受新基线；含模板表达式、专名、双语函数及待核实文本，不能视为全站已完全分离。
- generated.json 核对本地静态页面的导航引用，并非线上逐一运行。未将生产缺失的整套本地生成器发布。
