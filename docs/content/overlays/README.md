# Community overlays · 社区修订

本目录是 `/viruspage/` AI 全页导读的 **社区修订层**。生成的数据（`docs/data/virus_ai_guides/`）
是只读 base；用户修改不改 base，而是新增/修改这里的 overlay，经 PR 审核合并后，
构建脚本把 overlay 合并进页面。

## 文件命名

```text
content/overlays/<slug>.<lang>.json
# 例如
content/overlays/tobamovirus-tabaci.zh.json
content/overlays/tobamovirus-tabaci.en.json
```

`<slug>` 使用 `/viruspage/?v=<slug>` 的 slug；`<lang>` 为 `zh` 或 `en`。

## Schema

```json
{
  "schema": "pvdb-content-overlay/1",
  "slug": "tobamovirus-tabaci",
  "lang": "zh",
  "base_version": "2026-12-01",
  "editor": "github-handle",
  "updated_at": "2026-12-01T12:00:00Z",
  "summary": "补充 2025 年寄主范围文献；修正传播方式表述。",
  "sources": [
    {"title": "Author et al. (2025) Journal", "doi": "10.xxxx/xxxx", "url": ""}
  ],
  "sections": {
    "overview": "Markdown 正文，覆盖 base 的 overview 小节。",
    "detection": "只写需要修改/补充的小节。"
  },
  "key_facts": [
    {"label": "寄主 / Hosts", "value": "..."}
  ],
  "gaps": ["补充说明：某国分布缺少原始文献"]
}
```

- `sections` 的 key 必须属于：`overview`、`taxonomy`、`genome`、`hosts_symptoms`、
  `transmission`、`epidemiology`、`detection`、`control`、`research`。
- 只写需要改的小节；未写的小节保留 base。
- 每条新增/修改的事实必须给 `sources`（DOI/PMID/URL/DPV/EPPO 记录）。
- `base_version` 填生成 guide 的 `data_version`；审核时确认没有覆盖更新的 base。
- 社区文本按 **CC BY-SA 4.0** 提交；引用第三方图文时需单独确认许可。

## PR 流程

1. Fork 仓库或新建分支。
2. 新增/修改 `content/overlays/<slug>.<lang>.json`。
3. 提 PR，填写：改了哪些小节、依据来源、是否涉及分类/寄主/传播等敏感字段。
4. 审核人检查：
   - 来源可访问、DOI/PMID 正确；
   - 不与 ICTV/DPV/EPPO 冲突；若冲突需并列说明；
   - 不删除原有引用；不把 AI 推断写成事实；
   - `base_version` 未过期。
5. 合并到 `main` 后运行：

```bash
python scripts/build_virus_ai_guide.py --all --lang zh
python scripts/build_virus_ai_guide.py --all --lang en
python scripts/build_content_history.py
```

6. `/viruspage/` 显示 `社区修订` 徽章；`/history/?page=<slug>` 显示版本、作者、diff 和旧版快照。

## 边界

- 不直接编辑 `docs/data/virus_ai_guides/`：那是生成产物，重建会被覆盖。
- 不直接编辑 `docs/data/taxa/`、DPV/EPPO 原文：这些是上游数据。
- 匿名用户不能直接写入；GitHub 账号 + PR 审核是当前权限模型。
- 需要更细的角色/审核队列时，再引入内容服务与数据库；当前 Git 方案先保证可追溯、可回滚。
