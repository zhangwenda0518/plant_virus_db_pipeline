# CNKI (中国知网) 文献导入

CNKI 对未登录/自动化访问返回“安全验证”页，直接 HTTP 抓取和 headless 浏览器都会被拦
（实测：`https://kns.cnki.net/kns8s/...` 返回 `<title>安全验证</title>`，KNS8 API 返回 403）。
因此不在服务端直接爬 CNKI，改用“浏览器导出 → 本地解析”的方式。

## 导出步骤（在已登录学校账号的 Chrome 里）

1. 打开 CNKI 检索页，按主题/篇名/关键词检索，例如 `植物病毒` 或具体病毒名。
2. 勾选需要的记录（单页最多通常 50 条，可分批）。
3. 点击 **导出/参考文献**。
4. 选择一种格式并保存到本目录：
   - **EndNote**（`.enw` / `.txt`）
   - **RefWorks**（`.txt`）
   - **NoteExpress**（`.txt`）
   - **Excel**（`.xls` / `.xlsx`）或 **CSV**
5. 文件名建议用检索词，例如 `植物病毒_2020_2026.enw`。

## 自动批量抓取（推荐）

`scripts/cnki_cloak_harvest.py` 用 CloakBrowser 打开可见窗口，按页执行
「清除已选 → 全选 → 导出与分析 → 导出文献 → EndNote」，把每一页的题录
（含摘要/关键词/DOI）保存为 `.enw`：

```bash
# 植物病毒 主题词全量（210 页，约 4,189 条）
python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --max-pages 0 --delay 3

# 试跑 / 续跑
python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --max-pages 5
python -I scripts/cnki_cloak_harvest.py --query "植物病毒" --start-page 50
```

输出：`imports/cnki/harvest/<query>/page_NNN.enw` + `manifest.json`。

注意：

- 未登录时 CNKI 每页导出上限是 20 条；选择 50 条/页也只导出前 20 条。
- 如果出现滑块，脚本会等待你在窗口里手动完成（默认 300 秒）。
- 页面切换后必须先点「清除」，否则 CNKI 的“全选”是累加选择，导出会一直返回第 1 页。

## 导入

```bash
python -I scripts/import_cnki_export.py imports/cnki/植物病毒_2020_2026.enw
# 或整批 EndNote 页
python -I scripts/import_cnki_export.py imports/cnki/harvest/植物病毒/*.enw
```

可一次传多个文件：

```bash
python -I scripts/import_cnki_export.py imports/cnki/*.enw imports/cnki/*.xls
```

输出写到 `docs/data/literature_backfill/`：

| 文件 | 内容 |
|---|---|
| `cnki_records.json` / `.tsv` | 去重后的 CNKI 记录（题名、作者、期刊、年份、关键词、摘要、DOI、URL） |
| `cnki_species_map.json` / `.tsv` | 按病毒名匹配到 bundle slug 的映射 |

## 匹配规则

- 英文名：`docs/data/virus_pages/aliases.json`
- 中文名：`docs/data/virus_aliases.json` 里的 330 条中文别名（其中 320 条能解析到 slug）
  + bundle 的 `zh` 字段（193 个）
- 匹配范围：题名、摘要、关键词；中文名按子串匹配，英文名按词边界匹配。

中文名覆盖仍然有限。如果某个病毒在 CNKI 记录里始终匹配不到，优先给对应 bundle
补 `zh` 字段，或在 `virus_aliases.json` 里补中文别名，然后重跑导入脚本。

## 说明

CNKI 记录通常没有 PMID。当前导入结果保存在独立的 `cnki_*` 层，不写入 bundle 的
`literature` 块（页面渲染器目前只认 PMID/DOI）。后续可以在前端增加“CNKI 文献”
区块，或把有 DOI 的记录并入 `species_pmid_map` 的 `cnki` 来源。
