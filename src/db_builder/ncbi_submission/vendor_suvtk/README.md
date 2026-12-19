# vendor_suvtk

`suvtk` 0.2.0 的仓库内 vendor 子集，供 `src/db_builder/ncbi_submission` 进程内直调。

| 项 | 值 |
|---|---|
| 上游仓库 | https://github.com/LanderDC/suvtk |
| 上游版本 | `0.2.0`（commit `d8ef68f`） |
| 提取日期 | 2026-11-02 |
| 提取文件 | `comments.py` / `table2asn.py` / `gbk2tbl.py` / `utils.py` |
| 上游许可 | GNU General Public License v3（全文见 `LICENSE`） |
| 本仓库修改 | 见 `PATCHES.md`（源码内以 `# [ncbisub-vendor]` 标记） |

## 为什么 vendor

1. **磁盘**：目标服务器磁盘约 98% 占用，安装 suvtk 会额外拉起
   rich-click / psutil / pyrodigal-gv / pyrodigal-rv / scipy / taxopy 等依赖，
   约 410 MB 的 venv 开销；本服务只需要三个子命令的核心逻辑。
2. **可维护**：上游 `table2asn.py` 0.2.0 有已知 bug（用了 `pd` 却没
   `import pandas as pd`），vendor 后可以直接修并保留 diff 记录。
3. **可控**：上游硬编码调用 PATH 上的 `table2asn`；vendor 版接受
   `table2asn_bin` 参数（默认 `TABLE2ASN_BIN` env 或 PATH 查找），并把
   二进制所在目录前置到子进程 `PATH`，适配 Windows 同目录 DLL。

本副本**不是** suvtk 官方发行版；上游其余子命令（`taxonomy`、`features`、
`co_occurrence`、`virus_info`、`download_database`）没有 vendor。

## 依赖

运行时只需要：

```
pandas>=2.2.3        # comments.py / table2asn.py
biopython>=1.83      # gbk2tbl.py (Bio.SeqIO)
```

不再需要 `rich-click`、`click`、`psutil`、`pyrodigal-*`、`scipy`、`taxopy`。
本仓库服务端（gunicorn，`/usr/bin/python3.8`）需确保这两个包已安装。

## 用法（进程内）

```python
from vendor_suvtk import comments, table2asn, gbk2tbl

cmt_path = comments.comments(
    taxonomy="taxonomy.tsv", features="miuvig_features.tsv",
    miuvig="miuvig.tsv", assembly="assembly.tsv",
    checkv=None, output="/tmp/pkg/comments")

result = table2asn.table2asn(
    input="/tmp/pkg/sequences.fsa", output="/tmp/pkg/pkg_001",
    src_file="source.src", features="featuretable.tbl",
    template="template.sbt", comments=cmt_path,
    table2asn_bin=r"D:/tools/table2asn/table2asn.exe")
# result = {rc, cmd, stdout, stderr, sqn, val, unexpected, ok}

stats = gbk2tbl.gbk2tbl(
    input="annotation.gbk", mincontigsize=0, prefix="/tmp/out/featuretable")
# stats = {records_total, contigs_written, contigs_skipped,
#          feature_counts, cds, tbl_path, fsa_path, ..._bytes}
```

`src/db_builder/ncbi_submission/build_submission.py` 的 `run_generation_engine()` 默认走
`comments → table2asn`，成功时 manifest `engine = "suvtk-vendor"`；vendor
导入失败或执行失败时回落直连 `table2asn`，`suvtk_status` 如实记录原因。

## 独立调试入口

四个文件都可以脱离 Flask 单独运行（argparse）：

```bash
python -m vendor_suvtk.comments  -t taxonomy.tsv -f features.tsv \
    -m miuvig.tsv -a assembly.tsv -o /tmp/comments
python -m vendor_suvtk.table2asn -i sequences.fsa -o /tmp/pkg \
    -s source.src -f featuretable.tbl -t template.sbt -c comments.cmt \
    --table2asn-bin /path/to/table2asn
python -m vendor_suvtk.gbk2tbl   -i annotation.gbk -p featuretable
```

直接运行脚本（`python vendor_suvtk/comments.py ...`）也可以：模块检测到
`__package__` 为空时会回退到 `from vendor_suvtk import utils`。

## 与上游的差异

完整清单见 [`PATCHES.md`](PATCHES.md)。要点：

- 去掉 `rich_click`，`click.command/option` 装饰器改为普通函数；
- `table2asn.py` 补 `import pandas as pd`（上游 0.2.0 缺陷）；
- `table2asn` 接受 `table2asn_bin`，改用 argv 列表 + `cwd=bindir`；
- `comments()` 返回 `.cmt` 路径，`gbk2tbl()` 返回统计 dict；
- 所有 Python 代码保持 3.8 语法兼容。

## 许可

本目录代码来自 GPLv3 的 suvtk，副本整体继续以 GNU GPL v3 分发；
`LICENSE` 为上游 GPL v3 原文。`gbk2tbl.py` 上游 docstring 里写的
“GNU GPL 2.1” 是历史注释，suvtk 仓库 `pyproject.toml` 声明的是 GPLv3，
本副本按仓库声明执行。
