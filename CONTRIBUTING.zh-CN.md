[English](CONTRIBUTING.md) · **简体中文**

# 参与 PVDP 项目

## 反馈文档问题

在 [GitHub 问题区](https://github.com/zhangwenda0518/plant_virus_db_pipeline/issues) 提供页面、语言、日期或提交号、预期和实际表现。反馈数字问题时，请注明数据集和计数单位。请勿公开账号资料、私人报告和未发表材料；敏感问题请私下联系维护者。

## 提交修改

1. 从主分支创建独立分支，每次只解决一类问题，排除无关文件和自动导出内容。
2. 同步更新中英文。仓库文件使用相对链接；截图不含个人信息，历史数字注明时点。
3. 提交后运行 **python scripts/check_doc_links.py --rev HEAD --base origin/main**。该命令检查仓库路径，不核验外站与章节锚点。请分别预览两个版本，并打开修改过的外链。
4. 在合并请求中写明范围、测试和已知限制。新增素材需注明来源和许可，历史引用变化需单独说明。

[项目首页](README.zh-CN.md) · [维护说明](docs/MAINTENANCE.zh-CN.md) · [许可说明](publication/pvdp-release/RIGHTS.zh-CN.md)
