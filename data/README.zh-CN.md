<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# PVDP 数据层

本目录是仓库唯一的**数据层**。源码在 `src/`，说明文档在 `docs/`。

## 目录结构

```text
data/
├── README.md                 # 本文件
├── link_manifest.json        # 模块内旧数据路径 → 本目录的本地兼容链接清单
├── site/                     # 站点运行数据（原 docs/data/，2GB+；nginx /data/ 别名目标）
│   ├── Plant_Virus_Ref.fasta / .Info.tsv
│   ├── Plant_Virus_Full.Info.tsv / .fasta
│   ├── DATA_VERSION, *_gallery.json, primers/, host_analysis/, taxonomy/ ...
├── modules/                  # 各模块原数据目录，按模块名归档
│   ├── prepare/              # 原 1 号模块 data/ stage/ reports/
│   ├── host_classify/        # 网络图审核与交付产物
│   ├── rag/                  # databases/ eval/ sft/ models/ pv_rag/rag-db/
│   ├── literature_tracker/   # data/ backup/ plantvirus_wiki/ ref_lit_batch/ web/data/
│   ├── virus_photos/         # data/ 采集与灰度缓存
│   ├── rvpsd_structures/     # webapp/structures*（3D 结构 PDB）
│   ├── uniprot_structures/   # colabfold_input/ alphafast_input/
│   ├── orf_annotation/       # refdata/ static_data/ validation/
│   ├── chemistry/ data/ ...  # 其余模块见目录
├── genome_annotations/       # 8,465 个 GenBank 注释文件
├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
├── imports/                  # CNKI 等导入数据
├── out/                      # 顶层构建输出
├── analysis/                 # 分析工作区输出（原 analysis/）
├── pvdp_overviews/           # 概览插图（本地，不进版本库）
├── overrides.json            # 人工修正层（必须入库）
└── virion_specs.json         # 病毒形态策展层（必须入库）
```

## 使用方式

模块源码仍按原有模块内相对路径访问数据（例如 `<module>/data/...`）。
本机/服务器克隆后执行一次：

```bash
python scripts/setup_data_links.py          # Windows 创建 NTFS junction；Linux 创建相对符号链接
python scripts/setup_data_links.py --status # 检查全部链接
```

链接映射见 `data/link_manifest.json`。链接路径均已加入 `.gitignore`，不会进入版本库。

## 入库规则

- `.gitignore` 用 `/data/*` 忽略未跟踪的批量数据（原始抓取、语料、模型权重、缓存等）。
- 原本已入库的精选数据继续跟踪（迁移时用 `git add -f` 保留）。
- 新增数据请放到 `data/` 对应类别，不要放进 `src/`。
- 目录型大文件（>100 MB 单文件）不要直接提交，改放发布包或使用下载脚本。

[返回项目首页](../README.zh-CN.md) · [维护说明](../docs/MAINTENANCE.zh-CN.md)
