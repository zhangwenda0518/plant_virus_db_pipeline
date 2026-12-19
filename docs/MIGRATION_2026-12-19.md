# 2026-12-19 仓库结构重组记录

## 目标

解决代码层与数据层混放、无意义目录过多、顶层存在 52 个编号模块的问题，重组为明确的五层：

1. `src/db_builder/` — 植物序列数据库构建源码
2. `src/knowledge/` — 知识库构建源码
3. `src/tools/` — 分析工具源码
4. `src/web/` — 网站搭建源码
5. `data/` — 数据层

外加 `docs/` 说明文档、`scripts/`、`tests/`、`publication/`、`skills/`。

## 执行内容

### 1. 模块目录迁移

- 52 个编号模块 + `dsRNAmax/`、`docs/`（站点）、`deploy/`、根 `tools/`、根 `metrics/` 全部迁入 `src/` 四层，并改为可读名称（见 [MODULE_MAP.md](MODULE_MAP.md)）。
- 模块内数据目录（`data/`、`out/`、`results/`、`databases/`、`papers/`、`structures*/`、`models/`、`cache/` 等）迁至 `data/modules/<模块名>/`。
- 顶层 `data/` 保持为数据根；`docs/data/` → `data/site/`；`genome_annotations/`、`imports/`、`out/`、`analysis/`、`pvdp_overviews/` 迁入 `data/`。
- 无意义/历史目录：`archive/`、`oneoff_scripts/` → `_local/archive/`（本地保留，不入库）；`.backups/.cache/.cloak_*/.tools 等保持本地忽略。
- 说明文档：`SOUL.md`、`USER.md`、`TECHNICAL_REPORT.md`、`SCRIPTS_OVERVIEW.md`、`reports/`、`content/`、方法文档迁入 `docs/`；站点 `README.md` 迁为 `docs/SITE_README.md`。

### 2. 路径适配

- Python：用 AST 解析 `__file__` 祖先链（`Path(...).parents[n]`、`.parent`、`os.path.dirname`、`os.path.join`），所有跨出模块的路径层级按新增 `src/<category>/` 两层自动下移；共 372 个文件、406 处表达式。仅改写指向模块外的表达式，模块内相对路径保持不变。
- 文本路径：全仓替换旧模块名、`docs/data` → `data/site`、剩余 `docs/` → `src/web/site/`、`genome_annotations/`、`imports/`、`dsRNAmax`、根 `tools/` 引用；nginx/systemd 中 `/opt/.../plant_virus_db_pipeline/docs` → `.../src/web/site`、根 `tools` → `.../src/web/tools`。
- 站点：`src/web/deploy/plant-virus.conf` 新增 `location ^~ /data/` alias 到 `.../data/site/`；`/reference/data/`、`/photos/data/` 仍指向数据层。
- 配置：`config.py` 的 `DATA_DIR = PROJECT_ROOT/data/site`；`PROTEIN_ANN_DIR`、`ANALYSIS` 等指向 `data/analysis`。
- 测试：`tests/` 中旧 `tools` 包导入改为 `src/web/tools` 路径；相关测试数据路径同步。

### 3. 兼容链接（本地）

- 生成 `data/link_manifest.json`（95 条），记录模块内旧数据路径 → `data/...`。
- Windows 以 NTFS junction 创建，Linux/macOS 由 `python scripts/setup_data_links.py` 创建相对符号链接。
- 全部链接路径写入 `.gitignore`，GitHub 仓库只保留 `data/` 实体数据。
- `.gitignore` 同步更新：旧模块路径规则重写为新路径；新增 `/_local/` 与链接忽略；保留 `/data/*` 批量忽略与 `data/README.md`、`data/link_manifest.json` 例外。

### 4. 保留与说明

- Git 历史保留；本次重组在现有分支 `fix/web-ai-db-connectivity` 工作区完成。原工作区未提交的修改（如站点数据更新、15 号模块删除的部分结构文件）全部保留。
- 原 `docs/PVDP_Methods_20261210.docx` 因被 WPS 占用未能移动，留在 `docs/` 作为方法文档；`src/web/site/` 保留 `.md` / `.pdf` 版本供站点下载链接使用。
- `docs/TECHNICAL_REPORT.md` 与 `docs/SCRIPTS_OVERVIEW.md` 为历史版本，其中的旧目录名未逐一改写，路径以 [ARCHITECTURE.md](ARCHITECTURE.md) 与 [MODULE_MAP.md](MODULE_MAP.md) 为准。
- 数据目录中随数据一起迁移的少量历史脚本（如 `data/analysis/`、`data/modules/coverage_audit/out/`）未做全量路径重写，仅作归档参考。

## 回滚

迁移脚本与清单在 `_local/reorg/`（`manifest.json` 记录全部目录移动，`01_move.py`/`02_fix_py_paths.py`/`03_replace_paths.py` 为迁移过程脚本）。由于原文件改动多在 Git 历史中，可用 `git status` / `git checkout` 对照恢复；数据目录按 `manifest.json` 的 `moves` 逆序移回即可。

## 验证

- `python config.py`：`PROJECT_ROOT`、`DATA_DIR=data/site`、核心数据文件存在。
- `python scripts/setup_data_links.py --status`：95 条链接全部 ok。
- `python -m pytest tests -q`：顶层测试 420+ 通过（其余失败为重组前已存在的站点内容/统计口径差异测试，如旧域名 `39.106.101.94` 断言、覆盖率 5098 vs 5058；非路径迁移引入）。
