# 28.ncbi_submission · ncbisub

NCBI GenBank 提交包构建服务。把 pipeline 的 ORF 注释（orfann）与分类结果
（metabuli）拼成可直接走 BankIt 或 table2asn / gb-sub 的提交包。

| 项 | 值 |
|---|---|
| 服务名 | `ncbisub` |
| 端口 | `127.0.0.1:8170` |
| 公网前缀 | `/ncbisub/`（nginx `X-Forwarded-Prefix: /ncbisub`） |
| 入口 | `ncbisub_api.py`（模块级 `app`） |
| 启动 | `gunicorn -w 1 --threads 4 -b 127.0.0.1:8170 ncbisub_api:app` |
| 上游 | orfann `ORFANN_BASE`（默认 `http://127.0.0.1:8160`）、metabuli `METABULI_BASE`（默认 `http://127.0.0.1:5004`） |
| 输出 | `packages/<pkg_id>/`（`packages/.gitignore` 已忽略运行期内容；默认保留 2 小时后自动删除） |
| 测试 | `python tests_build.py`（190 项，含真实 table2asn、vendor_suvtk 全链、gbk2tbl 闭环；已在卸载 suvtk 后验证） |

## 文件

```
28.ncbi_submission/
├── ncbisub_api.py          Flask 应用（无 import 副作用，启动块在 __main__）
├── build_submission.py     生成引擎（本体只用 stdlib；vendor 走 lazy import）
├── vendor_suvtk/           suvtk 0.2.0 的 GPLv3 仓库内 vendor 子集
│   ├── comments.py         MIUVIG comments（去 rich_click，普通函数）
│   ├── table2asn.py        table2asn 调用（修上游 pandas import；参数化二进制）
│   ├── gbk2tbl.py          GenBank -> Sequin .tbl（返回统计 dict）
│   ├── utils.py            上游工具（Exec / get_available_cpus）
│   ├── __init__.py         只导出 comments/table2asn/gbk2tbl/utils
│   ├── LICENSE             GPLv3 原文（来自上游仓库）
│   ├── README.md           provenance / 依赖 / 用法 / 为什么 vendor
│   └── PATCHES.md          与上游 0.2.0 的逐条差异登记
├── templates/
│   ├── index.html          构建表单（中文 + English，自包含 CSS）
│   ├── package.html        包状态页（文件/val/warnings/核对清单/下载/编辑入口）
│   └── edit.html           元数据编辑页（表格 + CSV/TSV 整表替换）
├── fixtures/
│   └── make_fixture.py     合成 2 条 ~3 kb 基因组、19 列 ORF TSV、metadata、
│                           orfann zip、metabuli JSON
├── tests_build.py          单元 + 真实 table2asn + Flask test_client
├── packages/.gitignore     `*` / `!.gitignore`
└── README.md
```

`build_submission.py` 本体只依赖标准库；vendored 引擎在函数内 lazy import
`vendor_suvtk`（运行时需要 pandas + biopython，缺失时自动回落直连 table2asn）。
API 通过 HTTP 调 orfann / metabuli，不 import 它们，也不 import 24.orf_annotation
的代码（只在 fixtures 里按参考路径调用一次 `cds_to_tbl.py` 生成测试 zip）。

## 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | `{"status":"ok","service":"ncbisub","port":8170}` |
| GET | `/` | HTML 表单 |
| POST | `/api/build` | 构建；multipart 或 JSON。`/build` 是等价别名 |
| POST | `/api/gbk2tbl` | 上传 `.gbk/.gb/.gbf` → 返回 `.tbl` 下载；`X-Gbk2tbl-Stats` 带解析摘要 |
| GET | `/package/<pkg_id>` | 状态页：文件、val、warnings、提交前核对清单、下载、编辑入口 |
| GET | `/package/<pkg_id>/edit` | 编辑页：表格式逐序列元数据 + 文件级字段 + CSV/TSV 上传 |
| POST | `/package/<pkg_id>/rebuild` | 保存编辑并重跑引擎；支持表单 / multipart CSV / JSON `rows` |
| GET | `/package/<pkg_id>/download/<fname>` | 单文件下载（`secure_filename` + 拒绝 `..`/分隔符） |
| GET | `/package/<pkg_id>/zip` | 整包 zip |

### POST /api/build 输入

两种模式，二选一：

**(a) 任务模式**（`orfann_job` 非空）

```json
{
  "orfann_job": "3f2a9c1b8d4e",
  "metabuli_job": "9c0b7a6d5e21",
  "genome_type": "RNA",
  "source_kind": "metagenome",
  "project_name": "Plant virome survey",
  "submitter_name": "Doe, Jane",
  "submitter_email": "jane@example.org",
  "affiliation": "Example Institute",
  "authors": "Doe, Jane, Li, Si"
}
```

* `source_kind`：`isolate`（**默认**）| `metagenome`。默认已从旧的 MIUVIG
  链改为 isolate → `##Genome-Assembly-Data##`；需要 MIUVIG 时显式传
  `metagenome`（行为变更，见下文“4 项改进”）。

* `GET $ORFANN_BASE/ncbi_export/<job>`（30 s timeout）→ `submit.fsa` + `submit.tbl`。
  非 200 / 连接失败 / 缺成员 → HTTP 400，错误消息带 URL 与状态码。
* `GET $METABULI_BASE/metabuli/submission_export/<job>` → `contigs[]`。
  404 / 连接失败 / JSON 非法 → **只记 warning，不失败**（organism 用占位）。
* 对齐规则：`sanitize(contig)` 与 orfann fsa 的 seqid 一致；生成的新 fsa 加
  source qualifier，`.tbl` **原样保留**（seqid 不变，仍配对）。

**(b) 上传模式**（无 `orfann_job`）

multipart 字段：

| 字段 | 必需 | 说明 |
|---|---|---|
| `fasta_upload` | 是 | FASTA 序列 |
| `orfs_tsv_upload` | 否 | 19 列 ORF 表（有则生成 `featuretable.tbl`） |
| `metadata_tsv_upload` | 否 | 见下；缺省时用 `organism` 单值生成最小 metadata |
| `genome_type` | 否 | `RNA`（默认）/ `DNA` |
| `source_kind` | 否 | `isolate`（默认，Genome-Assembly-Data）/ `metagenome`（MIUVIG） |
| `project_name` / `submitter_name` / `submitter_email` / `affiliation` | 否 | 占位符会记 warning |
| `authors` | 否 | 逗号/换行/分号分隔；`Last, First` 请用换行分隔。**提交前必填**：为空时 `.val` 会含 `BadSubmissionAuthorName` ERROR，响应 warnings 与 checklist 的 `authors` 项都会显式提示 |
| `submitter_phone` | 否 | 写入 `template.sbt` 外层 Contact-info 的 `phone ""`（缺省空字符串） |
| `pub_status` | 否 | `unpublished`（默认）/ `in_press` / `published`；写 Citations 块与 `Citation Status` 标记 |
| `ref_title` / `ref_journal` / `ref_year` / `doi` | 否 | 发表信息；`ref_year` 必须 4 位数字，`doi` 不含 `doi:` 前缀 |
| `hold_until` | 否 | `YYYY-MM-DD`；写入 sbt `reldate`，最长提交日起 4 年，超限 400 |
| `organism` / `isolate` / `host` / `country` / ... | 否 | 无 metadata 时的单值回退 |

JSON 模式用 `fasta_text` / `orfs_tsv_text` / `metadata_tsv_text` 传文本。

**metadata TSV 列**

* 必需：`sequence_name`、`organism`
* 可选：`isolate`、`strain`、`mol_type`、`host`、`collection_date`、`country`、
  `geo_loc_name`、`lat_lon`、`note`
* 提交加分项（非空才写进 defline）：`bio_project`、`bio_sample`、`sra`、
  `isolation_source`、`topology`
* metagenome / vendor 链额外识别：`segment`、`metagenomic`、`metagenome_source`
* 缺必需列 → 400，消息含“表头第 1 行”；某行缺 `organism` → 400，消息含行号。

**ORF TSV 19 列**（`24.orf_annotation/annotate_engine.py` 的 `OUT_COLS[:19]`）

```
orf_id genome strand start end length verbatim canonical_function
function_source function_confidence domains diamond_ref diamond_pid diamond_eval
tier diamond_desc naming_ref is_gene_call call_reason
```

`canonical_function` > `product` > `verbatim` 作为 `product`；负链自动写成
`start > end`。multi-span（`spans` 多段）在 v1 按 `min..max` 单 span 写出并记
warning。

**返回**

```json
{
  "package_id": "pkg_20261102_160056_96f483",
  "files": ["README.txt", "bankit_metadata.tsv", "..."],
  "file_details": [{"name": "...", "size": 123, "sha256": "..."}],
  "val": {"errors": [], "warnings": ["Warning: valid [...]"]},
  "table2asn": "ok",
  "engine": "table2asn",
  "suvtk_status": "not_applicable:source_kind=isolate",
  "source_kind": "isolate",
  "cmt_type": "Genome-Assembly-Data",
  "warnings": [],
  "counts": {"sequences": 2, "cds": 6, "cds_bases": 3378, "metadata_rows": 2},
  "package_url": "/ncbisub/package/pkg_...",
  "zip_url": "/ncbisub/package/pkg_.../zip"
}
```

`table2asn` 取值：`ok` / `not_configured`（未设 `TABLE2ASN_BIN`）/
`failed:binary_not_found` / `failed:validation_errors` / `failed:rc_<n>` /
`failed:no_feature_table`。

`suvtk_status` 在 `source_kind=metagenome` 且 vendor 成功时为 `ok`、
`engine` 为 `suvtk-vendor`；默认 `isolate` 不跑 vendor，`engine=table2asn`。

## 包内容

| 文件 | 内容 |
|---|---|
| `sequences.fsa` | `>seqid [organism=..] [gcode=11] [isolate=..] [strain=..] [mol_type=genomic RNA\|genomic DNA] [host=..] [country=..] [collection_date=..] [Bioproject=..] [Biosample=..] [SRA=..] [isolation_source=..] [topology=..] [note=..]`；70 列换行；空值不写（`gcode` 例外，总是写） |
| `featuretable.tbl` | 5 列；`>Feature seqid`、`start\tend\tCDS`、`product/protein_id/transl_table`；负链 `start>end` |
| `template.sbt` | ASN.1 Submit-block；缺省中性占位，文件头有 `--` 注释提醒替换；含 Contact `phone`、Citations（pub/gen）、可选 `reldate`（hold_until）与 `Citation Status` 标记 |
| `source.src` | 序列清单 + organism 摘要（给人看） |
| `comments.cmt` | 结构化注释，按 `source_kind` 分型：`isolate`（默认）→ `##Genome-Assembly-Data-START##`（Assembly Method / Genome Coverage / Sequencing Technology）+ `##Genome-Annotation-Data-START##`（Annotation Provider / Annotation Software）；`metagenome` → `MIUVIG:5.0-Data` 表格 |
| `bankit_metadata.tsv` | BankIt 表单可粘贴列：`Sequence ID/Organism/Molecule/Isolate/Strain/Host/Collection Date/Country/Geo Location/Lat-Lon/BioProject/BioSample/SRA/Isolation Source/Topology/Note/CDS Count/Total CDS Length`（新列插在 Note 前） |
| `<pkg_id>.sqn` | table2asn 产出（配置了 `TABLE2ASN_BIN` 且存在 feature table 时） |
| `<pkg_id>.val` | table2asn 校验输出；`parse_val` 收集 ERROR/WARNING |
| `<pkg_id>.stats` | table2asn 附带的统计文件（随工具生成） |
| `package.json` | manifest（文件 sha256、counts、val、warnings、engine、revisions、table2asn tail） |
| `README.txt` | BankIt / SP-GenBank 8 步提交指引（Submitter→Reference→Project→Organism→Molecule→Sequences→Release date→Submit）+ 病毒必须走 SP-GenBank/BankIt、Genome(WGS) 不收病毒的官方原文 + 必须人工核对项 |
| `suvtk_input/` | 走 vendor_suvtk 时生成的输入 staging（source.src / miuvig.tsv / assembly.tsv / taxonomy.tsv / comments.cmt），不参与 zip |

## 特性 1：包保留 2 小时（TTL 自动删除）

`packages/<pkg_id>/` 按目录 mtime 超过 TTL 后删除。TTL 由环境变量
`PACKAGE_TTL_HOURS` 控制（默认 `2`，接受小数；测试可用 `0.001` ≈ 3.6 s）。

三处触发：

1. **启动时**清一次（模块 import 时执行；`NCBISUB_NO_SWEEP=1` 可关闭）；
2. **后台守护线程**每 `600` 秒（10 分钟）强制扫一次（`daemon=True`）；
3. **每次 build 前**懒清一次（`POST /api/build` 开头 `force=True`）。

删除只针对 `packages/` 根下的真实目录（不碰符号链接、不递归进子目录）；单个目录
删除失败只记 `app.logger.warning`，不影响服务和构建。package 页顶部显示：

> 包保留 2 小时，到期自动删除，需要长期保存请下载 zip。

（小时数随 `PACKAGE_TTL_HOURS` 动态显示。）需要长期保存时先下载整包 ZIP。

## 特性 2：解析 → 编辑 → 重建

`build_submission.py` 新增纯函数：

| 函数 | 作用 |
|---|---|
| `parse_fsa_deflines(path)` | 解析 `>seqid [k=v] [k=v]`，值可含空格；返回 `{seqid: {qual: value}}` |
| `parse_source_src(path)` | `source.src` TSV → 行 dict 列表 |
| `parse_edit_table(text)` | 上传的 CSV/TSV → 行 dict（表头兼容 metadata TSV / BankIt 列名） |
| `rows_from_package(pkg_dir)` | 从 `sequences.fsa` defline + `package.json` 还原元数据行（按 fsa 顺序） |
| `package_file_level(pkg_dir)` | 还原姓名/邮箱/单位/作者/项目 + comments.cmt 的文件级字段（MIUVIG 表格或 Genome-Assembly-Data key/value 都能读）+ `source_kind` |
| `check_edits_completeness(pkg_dir, new_rows)` | `sequence_name` 集合必须与现包完全一致；不一致抛 `BuildError`，消息带缺失/多余 ID |
| `apply_edits(pkg_dir, rows, file_level, mode)` | 重写包并重跑引擎，返回新 val / revision（沿用现包 `source_kind` 与 `transl_table`） |
| `pre_submit_checklist(pkg_dir)` | 提交前核对清单 `[{key,item,status,detail}]` |
| `run_generation_engine(...)` | 统一引擎入口（`isolate` 直连 table2asn；`metagenome` 走 vendor_suvtk，失败回落直连） |

`apply_edits` 只重写元数据相关文件：

* `sequences.fsa`：只换 defline qualifiers（含 `[gcode=N]` 与新 qualifier），序列本身不变；
* `source.src`、`bankit_metadata.tsv`；
* `template.sbt`：`authors` / `affiliation` / `submitter_name` / `submitter_email` / `project_name`；
* `comments.cmt`：按现包 `source_kind` 保持类型（isolate 仍是 Genome-Assembly-Data，
  metagenome 仍是 MIUVIG；旧值打底，编辑值覆盖）；
* **`featuretable.tbl` 不动**（CDS 无变化），CDS 统计复用原表；`transl_table` 从
  `package.json` 沿用，保证 defline 的 `[gcode=N]` 不漂移；
* 然后重跑生成引擎（isolate 直连 table2asn；metagenome 默认 vendor_suvtk，
  vendor 导入/执行失败或未配置 `TABLE2ASN_BIN` 时直连 table2asn）；
* `package.json` 写 `revisions: n` 与 `revision_log`（时间、mode、changed_rows、engine、val 计数）。

`POST /package/<pkg_id>/rebuild` 支持三种输入：

1. **表单**：`row_<i>_<field>` + `row_count`（编辑页默认）；
2. **CSV/TSV 整表替换**：multipart 字段 `metadata_file`（或 `metadata_csv`）；
3. **JSON**：`{"rows": [...], "file_level": {...}}` 或 `{"csv_text": "..."}`。

`sequence_name` 集合与现包不一致 → 表单请求返回 400 编辑页（带 diff），JSON 请求返回
`{"error": "..."}` 400。重建成功后在 package 页显示新 val 分级 / revision。

**部分编辑**：行里未出现的字段沿用现包值；显式给空串才会清空。因此 JSON
`{"rows":[{"sequence_name":"x","host":"新宿主"}]}` 只改 host，其余字段保留；
CSV 只给部分列时同理（整表替换请给全列）。

### 提交前核对清单

package 页渲染 `pre_submit_checklist`，状态 `ok` / `warn` / `fail` 三色：

| key | 核对项 | 规则 |
|---|---|---|
| `val` | table2asn val 0 ERROR | 有 ERROR → fail；未运行/无 val → warn；0 ERROR → ok |
| `placeholders` | 姓名/邮箱/单位/项目/作者占位符 | 含 `placeholder`/`TODO`/`占位` 或默认占位 → fail |
| `authors` | 真实作者（独立条目） | 空 / first/last 命中 `Name`/`Placeholder`/`TODO`/`占位` → fail；真实作者 → ok |
| `organism` | 每序列 organism | 空 / `NA` / `unclassified virus` / `unclassified plant virus` → fail |
| `isolate` | 同 organism 的 isolate 一致 | 多个不同非空 isolate → fail；部分为空/全空 → warn |
| `collection_date` | 日期已填 | 有缺失 → warn（推荐填写） |
| `bio_project_bio_sample` | BioProject / BioSample | 有值 → ok；全无 → warn（可选加分项） |
| `metagenome_reads` | 宏基因组 reads 关联 SRA/BioProject/BioSample | `source_kind=metagenome` 时三列任一缺失 → fail（NCBI 对 UViG 的硬要求）；isolate → ok（不强制） |
| `needs_new_species` | 新分类元提案（organism 不在 Taxonomy 时） | 占位种名 `{genus} sp. ctXXXX` / 未分类 organism → warn，detail 给出 BankIt 新分类元提案表单口径 |

## 特性 3：vendor_suvtk 集成（comments + table2asn，进程内）

目标服务器磁盘紧张，**不再安装 `suvtk` 包**。`vendor_suvtk/` 是 suvtk 0.2.0
的仓库内 GPLv3 副本（只含 `comments.py` / `table2asn.py` / `gbk2tbl.py` /
`utils.py`），`source_kind=metagenome` 时引擎进程内调用，不再使用 `SUVTK_BIN`
子进程。`source_kind=isolate`（默认）不走 vendor：它的 `process_comments`
只认 MIUVIG 表格，会改坏 Genome-Assembly-Data 两段式 cmt，因此直接调用
table2asn（`-w comments.cmt`）。

引擎流程（输入契约与旧版一致）：

1. 生成 `suvtk_input/` 输入文件：
   * `source.src`：13 列 `Sequence_ID/Organism/Isolate/Collection_date/geo_loc_name/Lat_Lon/Bioproject/Biosample/SRA/Segment/Metagenomic/Metagenome_source/Host`
     （`Isolate` 为空时用 seqid 兜底，避免把全部序列归为同一组；
     `Metagenomic`/`Metagenome_source` 不硬编码，避免与 `strain` 冲突触发
     `StrainWithEnvironSample`）；
   * `miuvig.tsv` / `miuvig_features.tsv`（`MIUVIG_parameter\tvalue`）；
   * `assembly.tsv`（`Assembly_parameter\tvalue`，`Assembly-Data` 前缀）；
   * `taxonomy.tsv`（`contig` + `pred_genome_type` + `pred_genome_struc`）；
2. 进程内
   `vendor_suvtk.comments.comments(taxonomy=..., features=..., miuvig=..., assembly=..., checkv=None, output=<staging>/comments)`
   → `<staging>/comments.cmt`；
3. 进程内
   `vendor_suvtk.table2asn.table2asn(input=sequences.fsa, output=<prefix>, src_file=source.src, features=featuretable.tbl, template=template.sbt, comments=comments.cmt, table2asn_bin=TABLE2ASN_BIN)`
   → `<prefix>.sqn` + `.val` + `.gbf`。vendor 版把二进制所在目录前置到子进程
   `PATH`（Windows 同目录 DLL），并用 argv 列表避免中文/空格路径被 shell 拆坏。

`package.json` 语义：

* `engine`：`suvtk-vendor`（vendor 成功）或 `table2asn`（直连；isolate 默认路径
  与 metagenome 的回落路径）。
* `suvtk_status`：`ok` / `not_applicable:source_kind=isolate`（默认路径不走
  vendor）/ `skipped:no_feature_table` / `skipped:no_rows` /
  `not_configured`（未设 `TABLE2ASN_BIN`）/ `binary_not_found` /
  `vendored_import_failed:<err>`（vendor 导入失败，如 pandas/biopython 缺失）/
  `failed:comments` / `failed:table2asn`。
* vendor 导入或执行失败**不阻断构建**：记 warning，回落直连 table2asn；
  `engine` 与 `suvtk_status` 如实反映实际路径。

### vendor_suvtk 依赖与维护

* 服务端 Python 需要 **pandas**（comments/table2asn）与 **biopython**
  （gbk2tbl 的 `Bio.SeqIO`）。不再需要 rich-click / click / psutil /
  pyrodigal-* / scipy / taxopy。
* 上游版本 **0.2.0**（commit `d8ef68f`），提取日期 2026-11-02；来源仓库
  https://github.com/LanderDC/suvtk，许可见 `vendor_suvtk/LICENSE`。
* 与上游的逐条差异登记在 **`vendor_suvtk/PATCHES.md`**，源码内对应位置有
  `# [ncbisub-vendor]` 行注释，可直接 `diff -u` 对照。
* 已修复上游 0.2.0 的已知缺陷：`table2asn.py` 使用了 `pd` 却缺少
  `import pandas as pd`。
* `gbk2tbl` 通过 `POST /api/gbk2tbl` 暴露：上传 `.gbk/.gb/.gbf` → 返回 `.tbl`
  下载；响应头 `X-Gbk2tbl-Stats` 是 JSON 摘要（`records_total` /
  `contigs_written` / `contigs_skipped` / `feature_counts` / `cds` 等）。
* vendor 代码保持 Python 3.8 语法兼容（服务器 gunicorn 为 `/usr/bin/python3.8`）。

直连 table2asn 路径也统一修复了旧问题：**不再传 `-l`**（参考构建的 `-l` 是
linkage evidence，不是日期），也不再有“去掉 -l 重跑”的自动重试；存在
`comments.cmt` 时统一用 `-w` 一并提交。多序列 FASTA 仍自动加 `-a s`。

### table2asn 实测注意（本机参考 exe）

`D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe`（同名目录含
`ncbi-vdb-md.dll`、`nghttp2.dll`，cwd 必须在该目录）：

1. **不再传 `-l`**。该构建的 `-l` 是 “linkage evidence”，不是日期；本模块已
   直接删除该参数，也没有自动重试。`run_table2asn` 的 `date_str` 参数仅为向后
   兼容保留、不再使用。
2. **多条 FASTA 必须 `-a s`**。不加时 rc=2 且输出
   `Problem: File ... contains multiple sequences`。`run_table2asn` 检测 fsa 记录数
   > 1 时自动加 `-a s`（FASTA set），tail 里记录。
3. **ASN.1 只接受 ASCII**。`template.sbt` / `comments.cmt` 中的中文姓名、单位、
   项目名会被移除并记 warning；请用拼音/英文。非 ASCII 作者会替换为
   `AuthorA`、`AuthorB`…（纯字母，NCBI 不接受数字作姓氏字符）。
4. `-V v` 生成 `.val`（**只有存在校验消息时才落盘**；0 消息时没有 `.val`，
   `parse_val` 返回空列表）。defline 带 `[gcode=N]` 后，真实测试的 `.val`
   已不再出现旧的 `SEQ_FEAT.GenCodeMismatch`（CDS code 11 与 BioSource
   code 0 冲突），0 ERROR。isolate 包若未提供 `Genome Coverage`，`.val`
   会有 `Required field Genome Coverage is missing` warning（不是 ERROR）。

### MIUVIG 前缀说明（仅 `source_kind=metagenome`）

契约里写的是 `##MIUVIG-1.0`。NCBI 当前实际注册、真实 GenBank 记录
（OP880254）与本机 table2asn 接受的是 **`MIUVIG:5.0-Data`**。
`comments.cmt` 的 `StructuredCommentPrefix` 列因此写 `MIUVIG:5.0-Data`
（table2asn 会展开成 `##MIUVIG:5.0-Data-START## ... ##MIUVIG:5.0-Data-END##`）。
已用 `table2asn -w comments.cmt` 实测：`.sqn` 正常生成，0 ERROR。
如需强制其他包名，可在 `file_level` 里传 `structured_comment_prefix`
（默认 `MIUVIG:5.0-Data`）；写成未注册的名字 GenBank 处理端可能拒绝。

## 借鉴 Cenote-Taker3 的 4 项改进

### 改进 1：defline `[gcode=N]`（消除 GenCodeMismatch）

`write_fsa` 在 organism 之后写 `[gcode=<transl_table>]`。`transl_table` 与
`featuretable.tbl` 同源：显式入参 > `.tbl` 里第一个 `transl_table` > 默认 `11`；
`package.json` 记录 `transl_table`，rebuild 沿用。真实 table2asn 实测：fixture
原本 6 条 `SEQ_FEAT.GenCodeMismatch`（CDS code 11 vs BioSource code 0）清零，
isolate / metagenome 两条链都没有该 warning。

### 改进 2：comments.cmt 按 `source_kind` 分型（**默认行为变更**）

`source_kind` 是文件级输入（build 表单下拉 / JSON / `file_level`），取值
`isolate`（**新默认**）| `metagenome`。

| source_kind | comments.cmt | 引擎 |
|---|---|---|
| `isolate`（默认） | `##Genome-Assembly-Data-START##`：Assembly Method / Genome Coverage（可选）/ Sequencing Technology；紧跟 `##Genome-Annotation-Data-START##`：Annotation Provider / Annotation Software | 直连 table2asn（`-w` 该 cmt） |
| `metagenome` | `MIUVIG:5.0-Data` 表格（行级 collection_date / geo_loc_name / lat_lon + 文件级软件三段式） | vendor_suvtk comments → table2asn（旧行为不变） |

字段口径参考 `Cenote-Taker3/src/cenote/python_modules/make_sequin_cmts.py`
（Assembly Method / Genome Coverage / Sequencing Technology / 注释软件），并按
本机 table2asn 的校验规则落地（实测结论，写在该文件模块 docstring）：

* `Assembly Method` 必须是 `<name> v. <version>`（如 `SPAdes v. 4.3.0`）；
  缺省写 `unknown v. unknown` 并记 warning；来自 `assembly_software` 三段式时
  取前两段转换。
* `Annotation Software` **不能**放进 Genome-Assembly-Data（`BadStrucCommInvalidFieldName`
  → ERROR），因此放到 NCBI 的 `##Genome-Annotation-Data##` 块（该块必须带
  `Annotation Provider`，默认 `plant_virus_db_pipeline`）。默认值
  `plant_virus_db_pipeline orfann;not_provided;default parameters` 并记 warning
  提示替换版本。
* `Genome Coverage` 只在有值时才写（纯数字自动补 `x`：`45` → `45x`，
  `45.2` → `45.2x`）；必须排在 Sequencing Technology 之前，否则
  `BadStrucCommFieldOutOfOrder`。
* 未提供 Genome Coverage 时 table2asn 会给 `Required field Genome Coverage is
  missing` **warning**（0 ERROR）。

manifest 记录 `source_kind` 与 `cmt_type`（`Genome-Assembly-Data` /
`MIUVIG:5.0-Data`）；build 表单新增 source_kind 下拉（默认 isolate）；
package 页显示 cmt 类型徽标。**旧调用方不传 `source_kind` 时行为从 MIUVIG
变为 isolate**——需要 MIUVIG 请显式传 `metagenome`。

### 改进 3：元数据列扩展

`load_metadata_tsv` 可选列新增 `isolation_source`、`topology`（`bio_project` /
`bio_sample` / `sra` 原已支持）。非空才写进 defline（大小写照抄 Cenote 实证
写法）：

```
[Bioproject=..] [Biosample=..] [SRA=..] [isolation_source=..] [topology=..]
```

`bankit_metadata.tsv` 追加 `BioProject/BioSample/SRA/Isolation Source/Topology`
（插在 Note 前，旧列顺序不动）。`parse_fsa_deflines` / `rows_from_package` /
`apply_edits` 能往返这些 qualifier（测试覆盖 CSV 全表替换 + 部分编辑）。
`fixtures/make_fixture.py` 的 metadata 已补样例值。

### 改进 4：未分类 contig 的占位命名

metabuli 合并逻辑（`ncbisub_api._job_inputs`）里，organism 缺失 / `NA` /
`unclassified virus` 时：

* metabuli 行有 `genus` → `{genus} sp. ct{md5(seqid) 前 4 位}`（确定性，
  rebuild 不变；`sp. ct` 命名照 Cenote-Taker3 `make_sequin_fsas.py`），
  warnings 记「占位种名已生成，提交前可替换为新种提案名」；
* 无 `genus` → 维持 `unclassified virus` + warning。

helper：`bs.is_placeholder_organism()` / `bs.placeholder_organism_name()`。

## NCBI BankIt 流程对齐（4 项缺口，2026-11）

### 缺口 1：Citations 发表信息块

新增 file-level 字段 `pub_status`（`unpublished` 默认 | `in_press` |
`published`）、`ref_title`、`ref_journal`、`ref_year`、`doi`。
`write_sbt` 生成 Citations 块；`_parse_sbt_file` /
`package_file_level` 能回读（round-trip）。

**本机 table2asn 1.29.324 实测结论（必须按实测调整）**：

* 任务书里的 `Citator-Num` / `Citator-Text` **不是**有效 ASN.1 字段名；
  写进 `template.sbt` 会直接 `Error loading template file`（解析失败）。
* `Cit-gen` 实际字段顺序：`cit → authors → muid → journal → volume →
  issue → pages → date → serial-number → title → pmid`。顺序错会解析失败。
* `Cit-gen.cit` 是 VisibleString，但 GenBank 校验只接受 `unpublished` /
  `submitted` 这类未发表文本；写 `In press` / `published` 会报
  `GENERIC.MissingPubRequirement`（ERROR）。
* `journal` 的类型是 `Title`（SET OF CHOICE），文本写法必须是
  `journal { name "Journal of Virology" }`；直接写
  `journal "..."` 解析失败。
* `date` 是 CHOICE，文本写法 `date std { year 2025 }`（或
  `date str "2025"`）；`date "2025"` / `year "2025"` 都解析失败。
* `Cit-gen` 没有 DOI 字段；DOI 拼进 `title` 末尾（`<title>. doi:<doi>`），
  回读时剥离。
* 因此：`unpublished` → `cit "unpublished"` + authors + title；
  `in_press` / `published` → authors + `journal { name }` +
  `date std { year }` + title。真正的状态另写一个
  `Seqdesc ::= user` 的 `Submission` / `AdditionalComment`：
  `data str "Citation Status:In press"`（同样被 table2asn 接受并保留在
  `.sqn`），用于 sbt round-trip。

三种状态均已用真实 table2asn 跑通：`.val` **0 ERROR**。

### 缺口 2：HoldUntilDate（延迟公开）

新增可选 file-level 字段 `hold_until`（`YYYY-MM-DD`）。真实 sbt 字段名是
`reldate`（Submit-block 的 Date CHOICE），**不是** `HoldUntilDate`；实测
`HoldUntilDate "..."` 解析失败，`reldate str "YYYY-MM-DD"` 放在 `subtype`
之前被接受（0 ERROR）。校验：

* 非 `YYYY-MM-DD` → `BuildError`（API 400）；
* 超过提交日起 4 年（NCBI 上限）→ `BuildError`；正好 4 年接受；
* 早于今天只记 warning（NCBI 会按立即公开处理）。

package 页显示 release 语义：未设置 → “立即公开”；设置 → “hold 到
YYYY-MM-DD（NCBI 上限提交日起 4 年）”。

### 缺口 3：Contact 电话

新增可选 file-level 字段 `submitter_phone`。写入 `template.sbt` 外层
`Contact-info.phone`（`contact { phone "...", contact { ... } }`）；缺省写
空字符串 `phone ""`。实测外层 phone 被 table2asn 接受并保留在 `.sqn`；
放进内层 Author/affil 会解析失败。

### 缺口 4：metagenome reads 强校验 + 新分类元提案指引

`pre_submit_checklist` 新增：

* `metagenome_reads`：`source_kind=metagenome` 时，每条序列的
  `bio_project` / `bio_sample` / `sra` 任一缺失 → `fail`，detail 明确写
  「NCBI 对宏基因组组装的 UViG 要求 reads 存入 SRA 并关联
  BioProject/BioSample」；`isolate` 不强制（`ok`）。
* `needs_new_species`：占位种名 `{genus} sp. ctXXXX` / 未分类 organism →
  `warn`，detail 追加「BankIt 提交时 organism 选不在分类库 → 走新分类元
  提案表单，占位种名 {genus} sp. ctXXXX 可替换为提案名」。

### 包内 README 的 BankIt 步骤

`README.txt` 的 How to submit 段按 BankIt 实际流程重写：
Submitter → Reference → Project → Organism（含新分类元提案口径）→
Molecule → Sequences（`sequences.fsa` + `featuretable.tbl` +
`bankit_metadata.tsv`）→ Release date → Submit；并写明病毒基因组必须走
SP-GenBank/BankIt，Genome (WGS) 工具明确不收病毒，引用官方
`https://submit.ncbi.nlm.nih.gov/about/genome/` 原文：
“Not for viral, phage, or single locus sequences (for example: 16S rRNA).
Submit those to SP-GenBank.”

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `ORFANN_BASE` | `http://127.0.0.1:8160` | orfann 服务根 |
| `METABULI_BASE` | `http://127.0.0.1:5004` | metabuli 服务根 |
| `TABLE2ASN_BIN` | 空 | table2asn 可执行文件或所在目录；空 = 跳过 .sqn（vendor 与直连共用） |
| `SUVTK_BIN` | 空 | **已弃用**：服务不读取；旧调用方显式传 `suvtk_bin` 时只记 warning |
| `PACKAGE_TTL_HOURS` | `2` | 包保留小时数（接受小数，如 `0.001` ≈ 3.6 秒） |
| `NCBISUB_NO_SWEEP` | 空 | 设为 `1` 时不启动 TTL 清理线程（测试用） |
| `NCBISUB_PACKAGES_DIR` | `<模块>/packages` | 输出根 |
| `NCBISUB_PREFIX` | 空 | 挂载前缀；nginx 已用 `X-Forwarded-Prefix` |
| `PORT` / `HOST` | `8170` / `127.0.0.1` | 仅 `python ncbisub_api.py` |

## 本地测试

```bash
cd 28.ncbi_submission
python -I fixtures/make_fixture.py     # 重新生成 fixtures
python tests_build.py                  # 190 checks；自动用参考 table2asn + vendor_suvtk
# 或指定 table2asn：
TABLE2ASN_BIN=/path/to/table2asn python tests_build.py
```

`tests_build.py` 覆盖：sanitize、metadata 行号错误、fsa/tbl/sbt/cmt/bankit、
parse_val、无 table2asn 与真实 table2asn（贴真实 `.val`，断言 0 ERROR 且无
GenCodeMismatch）、Flask test_client 的上传/包页/zip/下载/穿越拒绝、本地假
orfann+metabuli HTTP 服务的 job 路径与 metabuli 降级；defline 解析回读（含
`[gcode]` 与 Bioproject/Biosample/SRA/isolation_source/topology）、CSV 全表
替换 → rebuild 后 defline 变更 + 新 qualifier/gcode 往返 + val 重新分级、
sequence_name 集合不一致 400 + diff、checklist 三态、TTL sweeper（秒级 TTL
实测删除）、engine 选择与回落（isolate 直连 / metagenome vendor）、
vendor_suvtk 导入独立性（`pip uninstall suvtk` 后 `python -c "import suvtk"`
必须失败）、`engine=suvtk-vendor` 全链（comments → table2asn → `.sqn`，
0 ERROR）、vendor ImportError → `engine=table2asn` 回落、cmt 双向分型
（isolate Genome-Assembly-Data ↔ metagenome MIUVIG:5.0-Data）、
占位种名确定性（`Tsukamurella sp. ctXXXX` 两次构建一致）、`/api/gbk2tbl`
闭环（table2asn 产物 `.gbf` → `.tbl`，CDS 数与 `.gbf` 一致，且 `.tbl` 能再被
table2asn 接受）；新增 Citations 三种 `pub_status` 真实 table2asn 0 ERROR、
`sbt` round-trip、`hold_until` 4 年边界/超限、Contact phone、metagenome
reads 强校验、needs_new_species 指引、package 页 release 语义与 README
BankIt 8 步。最近一次真实执行（已卸载 suvtk）：
**190 passed, 0 failed**；直连 table2asn 与 vendor_suvtk 全链 `.val` 均 0 ERROR，
GenCodeMismatch 清零。

## 部署（未执行）

`deploy/ncbisub-api.service` 已存在，`WorkingDirectory` 为本模块目录，启动
`gunicorn ... ncbisub_api:app`。nginx 的 `/ncbisub/` 块（见
`deploy/NCBISUB_DEPLOY.md` 与 `plant-virus.conf`）会把前缀剥掉并注入
`X-Forwarded-Prefix: /ncbisub`，模板里的 `u()` 据此生成 `/ncbisub/...` 链接。

```bash
curl -fsS http://127.0.0.1:8170/healthz
curl -fsS http://127.0.0.1:8170/
curl -fsS -X POST http://127.0.0.1:8170/api/build \
  -H 'Content-Type: application/json' -d '{"orfann_job":"<job>"}'
# deploy 文档里的 /build 也保留为等价别名
```

## 安全边界

* `pkg_id` 只允许 `[A-Za-z0-9._-]` 且必须以字母/数字开头；下载文件名先检查
  `..`、`/`、`\`、NUL，再 `secure_filename` 并要求与原值完全一致。
* 上传总大小 50 MB（`MAX_CONTENT_LENGTH`）。
* 上游 job id 同样做 `[A-Za-z0-9._-]` 校验后再拼 URL。
* 不在 import 时启动服务或扫描目录；`packages/` 只在请求时按需创建。
