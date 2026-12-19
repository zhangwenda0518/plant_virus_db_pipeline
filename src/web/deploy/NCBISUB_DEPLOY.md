# NCBI 提交包服务（src/db_builder/ncbi_submission / ncbisub）部署清单

**状态：已上线（2026-11-02）。** 线上部署了 **vendor 版引擎**（`vendor_suvtk/` 进程内
模块，不再依赖 suvtk 安装/`SUVTK_BIN`）、解析→编辑→重建、2 小时 TTL 三项特性；
本文同时保留接线与验收步骤，供重建/回滚使用。
模块代码位于 `src/db_builder/ncbi_submission/`。

| 项 | 值 |
|---|---|
| systemd 单元 | `ncbisub-api.service`（仓库：`deploy/ncbisub-api.service`） |
| 入口 | `src/db_builder/ncbi_submission/ncbisub_api.py`（gunicorn `ncbisub_api:app`） |
| 绑定 | `127.0.0.1:8170`（仅回环，公网只经 nginx） |
| 公网入口 | `http://39.106.101.94/ncbisub/` |
| 健康检查 | `GET /ncbisub/healthz` → `{"status":"ok",…}` |
| nginx | `location = /ncbisub` → 301 `/ncbisub/`；`location /ncbisub/` → `http://127.0.0.1:8170/` |
| 上游依赖 | metabuli `http://127.0.0.1:5004`（`METABULI_BASE`）、orfann `http://127.0.0.1:8160`（`ORFANN_BASE`） |
| 外部工具 | `table2asn`（NCBI toolbox linux64；单元用 `TABLE2ASN_BIN` 显式指向，不依赖 `PATH`） |
| 生成引擎 | `src/db_builder/ncbi_submission/vendor_suvtk/`（上游 suvtk 0.2.0 的 comments/table2asn/gbk2tbl 提取版，进程内调用；无 venv、无 `SUVTK_BIN`；失败自动回落直连 table2asn） |
| 包保留 | `PACKAGE_TTL_HOURS`（默认 `2` 小时；到期由后台线程删除，长期保存请下载 zip） |
| 输入 | metabuli 分类 job → `/metabuli/submission_export/<job_id>`；orfann ORF job → `/ncbi_export/<job_id>` |
| 输出 | GenBank 提交包：`submit.fsa` / `submit.tbl` / `submit.sqn` / BankIt 表 |

---

## 0. 前置检查（服务器上执行）

```bash
# 端口必须空闲；有输出就说明已有进程占用，先查清楚再继续
ss -lntp | grep ':8170' || echo 'port 8170 free'

# 两个上游必须在线（build 时要用）
curl -fsS -o /dev/null -w 'metabuli %{http_code}\n' http://127.0.0.1:5004/metabuli/   # 期望 200
curl -fsS http://127.0.0.1:8160/healthz        || echo 'orfann :8160 down'

# 线上 nginx 实际加载的配置（历史部署均为该路径）
nginx -T 2>/dev/null | grep -n 'plant-virus.conf' | head
```

## 1. 同步模块代码

```bash
# 本地仓库根执行；packages/ 是运行期数据（2h TTL），不覆盖线上
rsync -av \
  --exclude '__pycache__/' --exclude 'packages/' \
  src/db_builder/ncbi_submission/ \
  root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/ncbi_submission/

# 没有 rsync 时用 scp（首次）
scp -r src/db_builder/ncbi_submission root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/
```

服务器侧确认入口文件存在：

```bash
ls -l /opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/ncbi_submission/ncbisub_api.py
```

## 2. 安装 table2asn（linux64，NCBI 官方 toolbox）

官方目录：<https://ftp.ncbi.nlm.nih.gov/toolbox/ncbi_tools/converters/by_program/table2asn/>

```bash
BASE=https://ftp.ncbi.nlm.nih.gov/toolbox/ncbi_tools/converters/by_program/table2asn
# 部署时先确认当前 linux64 文件名（2026-11-02 核对为 linux64.table2asn.gz，约 19 MB）
curl -fsSL "$BASE/" | grep -oE 'linux64[^"<]*' | sort -u

mkdir -p /opt/plant_virus_db/3rd/tools/table2asn
cd /opt/plant_virus_db/3rd/tools/table2asn
curl -fLO "$BASE/linux64.table2asn.gz"
gunzip -f linux64.table2asn.gz
chmod +x linux64.table2asn
ln -sf /opt/plant_virus_db/3rd/tools/table2asn/linux64.table2asn /usr/local/bin/table2asn

# 冒烟：能打印用法即可（table2asn 无 --version，-h 第一屏就是 USAGE）
table2asn -h 2>&1 | head -3
```

> 本地 Windows 只用于开发验证：`D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe`
> 同目录有 2 个 dll，运行时 cwd 必须在该目录。服务器一律用上面的 NCBI linux64 版本。

## 2.1 依赖：服务 python3.8（vendor 引擎，无 venv）

引擎已改为仓库内 `src/db_builder/ncbi_submission/vendor_suvtk/` 进程内模块（上游 suvtk 0.2.0
的 comments/table2asn/gbk2tbl 提取版，pandas 补丁见 `vendor_suvtk/PATCHES.md`）。
**不再安装 suvtk，也不再需要 venv / `SUVTK_BIN`**；服务 python 只装三个库：

```bash
/usr/bin/python3.8 -m pip install 'pandas==2.0.3' 'numpy==1.24.4' 'biopython==1.83'
/usr/bin/python3.8 -c "import pandas, Bio, numpy; print(pandas.__version__, Bio.__version__, numpy.__version__)"
# 期望 2.0.3 1.83 1.24.4
```

* 这三个是 py3.8 可用的末版之一（pandas 2.0.3 / numpy 1.24.4 / biopython 1.83）；
  若 pip 解析冲突，放宽为 `pandas>=2,<2.1` `numpy<1.25` `biopython<1.84` 并以
  实测版本为准。
* 服务进程解释器是 `/usr/bin/python3.8`（`/usr/local/bin/gunicorn` 的 shebang）；
  依赖必须装在这个解释器里，不是 venv。
* `package.json` 的 `engine` / `suvtk_status` 如实记录：正常为
  `engine=suvtk-vendor`、`suvtk_status=ok`；vendor 导入/执行失败会自动回落直连
  table2asn（`engine=table2asn`）。

**已废弃：suvtk venv（py3.12）章节（2026-11-02 删除）**

旧方案在 `/opt/plant_virus_db/3rd/venvs/suvtk-venv`（py3.12.13 + `suvtk==0.2.0` +
`site-packages/suvtk/table2asn.py` 顶部手补 `import pandas`），单元用 `SUVTK_BIN`
指向其 `bin/suvtk`。vendor 版上线并 E2E 通过后该 venv 已整目录删除（释放约 0.4 GB）；
其中的 pandas 补丁已随 `vendor_suvtk/PATCHES.md` 登记到仓库。重建环境时**不要**再建
这个 venv，按上面的 2.1 装三个库即可。

## 3. 安装并启动 systemd 单元

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline
install -m 0644 deploy/ncbisub-api.service /etc/systemd/system/ncbisub-api.service
systemd-analyze verify /etc/systemd/system/ncbisub-api.service   # 应无输出
systemctl daemon-reload
systemctl enable --now ncbisub-api
systemctl --no-pager --full status ncbisub-api
journalctl -u ncbisub-api -n 50 --no-pager
```

单元要点（与 `9.metabuli/metabuli-api.service` 同形态）：

* `WorkingDirectory` 是模块目录，`ExecStart` 用 `/usr/local/bin/gunicorn … ncbisub_api:app`；
* `METABULI_BASE` / `ORFANN_BASE` / `PORT=8170` / `TABLE2ASN_BIN` 由单元注入；
  vendor 引擎为进程内模块，**单元不再有 `SUVTK_BIN`**（2026-11-02 删除）；
* 改动单元后必须 `systemctl daemon-reload && systemctl restart ncbisub-api`，并用
  `cat /proc/$(systemctl show -p MainPID --value ncbisub-api)/environ | tr '\0' '\n' | grep -E 'TABLE2ASN_BIN|SUVTK_BIN'`
  确认有 `TABLE2ASN_BIN`、无 `SUVTK_BIN`；
* `PYTHONPATH` 指向仓库根，模块若 `import config` 等根级模块可直接命中；
* 日志：`/var/log/ncbisub-api-access.log`、`/var/log/ncbisub-api-error.log`。

直连验证：

```bash
curl -fsS http://127.0.0.1:8170/healthz
```

## 4. nginx：主配置加 /ncbisub/ 并 reload

主配置是仓库根 `plant-virus.conf`（线上 `/etc/nginx/conf.d/plant-virus.conf`）。已在
`location /orfann/` 块后加入：

```nginx
location = /ncbisub { return 301 /ncbisub/; }
location /ncbisub/ {
    proxy_pass http://127.0.0.1:8170/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Prefix /ncbisub;
    client_max_body_size 50m;
    proxy_read_timeout 300s;
}
```

部署：

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline
cp -p /etc/nginx/conf.d/plant-virus.conf /etc/nginx/conf.d/plant-virus.conf.bak_$(date +%Y%m%d_%H%M%S)
install -m 0644 plant-virus.conf /etc/nginx/conf.d/plant-virus.conf
nginx -t && systemctl reload nginx
curl -sI http://39.106.101.94/ncbisub  | head -3     # 期望 301 → /ncbisub/
curl -fsS http://39.106.101.94/ncbisub/healthz       # 期望 {"status":"ok",…}
```

**副本同步（重要）**：`deploy/nginx_full.conf` 与 `deploy/_new_conf_staging.conf` 是
历史快照，**不是** `plant-virus.conf` 的逐字节副本（本次 diff 核对：两者都没有
2026-11-01 的 `/orfann/` 块，`nginx_full.conf` 还缺 `/reference/protein/`、
`/knowledge/query` 等 2026-10 的块）。它们不是可直接上线的配置；部署时若仍维护这
三份文件，需把上面的 `/ncbisub/` 块同步进另外两份，**不要**用它们覆盖
`plant-virus.conf`。本次只改主 conf，两份副本未动。

## 5. registry / hub（随代码走，无需单独操作）

* `src/web/api_gateway/registry.py` 新增 `SERVICES` 条目：`public_url`、`local_url`、
  `health='/ncbisub/healthz'`、`capability=['submission']`、中文描述。
  说明：`src/web/api_gateway/app.py` 当前只消费 `DATASETS / PASSTHROUGH / CUSTOM_ROUTES`，
  `SERVICES` 是声明式目录；`/api/v1` 目录页要展示它需要网关侧后续接入（不在本次改动范围）。
* `src/web/site/index.html` 在 Analysis Tools 区、orfann 卡片之后新增「NCBI Submission / NCBI 提交」
  卡片，链接 `/ncbisub/`。src/web/site/ 是静态根，随代码同步即生效；建议 `curl -s` 检查首页含
  `href="/ncbisub/"`。

## 6. E2E 验收（全部在服务器上跑）

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline

# 6.1 直连 + 反代健康检查
curl -fsS http://127.0.0.1:8170/healthz
curl -fsS http://39.106.101.94/ncbisub/healthz

# 6.2 demo 基因组 → orfann job
LOC=$(curl -s -o /dev/null -D - \
  -F fasta_file=@src/db_builder/orf_annotation/tests/demo3/genomes.fna \
  http://127.0.0.1:8160/submit | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}')
JOB=${LOC##*/}; echo "orfann job: $JOB"

# 6.3 取 orfann 提交导出 zip（应含 submit.fsa / submit.tbl / ncbi_product_check.tsv / README.txt）
curl -fsS -o /tmp/orfann_$JOB.zip "http://127.0.0.1:8160/ncbi_export/$JOB"
unzip -l /tmp/orfann_$JOB.zip

# 6.4 ncbisub build（build 端点以 src/db_builder/ncbi_submission/README 为准；
#     模块与本文档并行开发，若端点名不同以模块 README 为准）
curl -fsS -X POST http://127.0.0.1:8170/build \
  -H 'Content-Type: application/json' \
  -d "{\"orfann_job\":\"$JOB\"}" | tee /tmp/ncbisub_$JOB.json

# 6.5 产物与 table2asn 校验：val 必须 0 ERROR
#     若 build 是异步任务，先按模块 README 的状态端点轮询到 done，再执行本节
#     产物目录以 build 响应 / 模块 README 为准；默认形态是 jobs/<job_id>/
JOB_DIR=${JOB_DIR:-src/db_builder/ncbi_submission/jobs/$JOB}
find "$JOB_DIR" -maxdepth 2 -type f | sort
# 期望看到 submit.fsa / submit.tbl / submit.sqn / BankIt 表 / *.val
awk '/^ERROR/{n++} END{print "ERROR lines:", n+0; exit (n>0)}' "$JOB_DIR"/*.val
```

验收口径：

1. `/ncbisub/healthz` 直连与反代都返回 `status=ok`；
2. orfann job 产出 `submit.fsa` + `submit.tbl`（334 ORF / 3 genome 的 demo）；
3. ncbisub build 产出 `.fsa`、`.tbl`、`.sqn`、BankIt 表；
4. `table2asn` 的 `.val` 中 `ERROR` 行数为 **0**（上一条 awk 退出码 0）。

## 6.6 Cenote 四项改进（2026-11-02）

借鉴 Cenote-Taker3 的 gcode / 分型 / 元数据 / 占位命名做法，本次上线四项改动。
模块代码与测试均已在服务器 `/usr/bin/python3.8` 实测，服务重启后线上复验通过。

### 6.6.1 `source_kind`：语义与默认变更

| 值 | comments.cmt | 引擎 |
|---|---|---|
| `isolate`（**新默认**，缺省/空值都落这里） | `##Genome-Assembly-Data-START##` + `##Genome-Annotation-Data-START##` | 直连 table2asn |
| `metagenome` | `MIUVIG:5.0-Data` 表格 | `vendor_suvtk` 链（失败回落直连 table2asn） |

* 只接受 `isolate` / `metagenome`，其他值 `BuildError`；manifest 同时记录
  `source_kind` 与 `cmt_type`（`Genome-Assembly-Data` 或 `MIUVIG:5.0-Data`）。
* **默认变更**：116 版只有 MIUVIG 一种写法；现在不传 `source_kind` 一律按
  `isolate` 处理，需要 MIUVIG 必须显式传 `metagenome`（表单下拉已同步）。

### 6.6.2 新元数据列

metadata TSV / 编辑 CSV 新增 5 列：`bio_project`、`bio_sample`、`sra`、
`isolation_source`、`topology`（编辑表还接受 `Bioproject` / `Biosample` 等别名）。

* `sequences.fsa` defline 紧随 `[collection_date=…]` 之后按固定顺序写
  `[Bioproject=…] [Biosample=…] [SRA=…] [isolation_source=…] [topology=…]`
  （大小写照抄 Cenote-Taker3 的实证写法）；空值不写。
* `bankit_metadata.tsv` 表头在 `Note` 前插入 `BioProject` / `BioSample` / `SRA` /
  `Isolation Source` / `Topology`，旧列顺序不变。

### 6.6.3 gcode 效果（GenCodeMismatch 清零实测）

* 每条 defline 在 `[organism=…]` 之后**总是**写 `[gcode=11]`（与 `.tbl` 的
  `transl_table 11` 同源，`transl_table` 显式入参可覆盖）。
* 实测：旧版包 `pkg_20261102_210209_35d52f.val` 有 **6 条**
  `[SEQ_FEAT.GenCodeMismatch]`；本次 isolate 直连包为 **0 条**，metagenome
  vendor 包同样 0 条。
* `.val` 仍会剩 `Genome Coverage is missing` 的 warning（2 条，已知），以及
  `Info: BadStrucCommInvalidFieldValue`（Info 级，不计 ERROR）。

### 6.6.4 占位命名规则

metabuli 未分类 contig 的占位种名（确定性，rebuild 不变）：

* 有 genus → `{genus} sp. ct{md5(seqid) 前 4 位}`，例如 `Tsukamurella sp. ct1a2b`；
* 无 genus → 维持 `unclassified virus`；
* 两种情况都会写 warning「占位种名已生成 / 没有 genus … 提交前替换」。
  该命名口径与 Cenote-Taker3 `make_sequin_fsas.py` 的 `sp. ct` 一致。

### 6.6.5 `authors` 必填语义（引导，不是缺陷）

table2asn 必须要 `template.sbt`，所以无 `authors` 时仍会写占位
（`submitter_name` → `Submitter Name`）；但 NCBI 会以
`[GENERIC.BadSubmissionAuthorName] Bad last name 'Name'` 拒绝该占位。因此：

* `build_package` 与 `/api/build` 响应的 `warnings` 显式增加：
  「authors 未提供：.val 将含 BadSubmissionAuthorName ERROR；请在 edit 页填写真实作者后 rebuild」；
* `pre_submit_checklist` 新增独立条目 `authors`：`authors` 为空，或 first/last/
  middle 命中 `Name` / `Placeholder` / `TODO` / `占位` → `fail`；真实作者 → `ok`；
* 实测：无 `authors` → `.val` 恰好 2 条 ERROR，全部是 `BadSubmissionAuthorName`，
  checklist `authors=fail`；带 `authors=Doe, Jane` → `val.errors=[]`，
  checklist `authors=ok`。
* 结论：**`authors` 是提交前必填项，不是构建硬门槛**；无 authors 时的 ERROR 是
  引导信号，不是本次四项改动引入的缺陷。

### 6.6.6 两处事实修正

1. **`comments.cmt` 是 TSV，不直接含 `##MIUVIG`**：metagenome 包的
   `StructuredCommentPrefix` 列值是 `MIUVIG:5.0-Data`（没有 `##` 前缀）；
   table2asn 展开后才会在 `.gbf` / `.sqn` 里出现
   `##MIUVIG:5.0-Data-START##` / `##MIUVIG:5.0-Data-END##`。回归时应 grep
   `MIUVIG:5.0-Data`（cmt）或 `##MIUVIG:5.0-Data-START##`（gbf/sqn），
   不要 grep cmt 的 `##MIUVIG`。
2. **`.gbf` 只有 suvtk-vendor 引擎产出**：`source_kind=isolate` 的直连 table2asn
   路径没有 `.gbf`（包内是 `.sqn/.val/.stats`）。`/api/gbk2tbl` 回归必须拿
   `metagenome`（vendor）包的 `.gbf`，不能假设 isolate 包有。

### 6.6.7 本次实测记录

```text
备份路径: /opt/plant_virus_db/backup_ncbisub_v3_cenote_20261102.tar.gz
        md5 20077d0095f0aa5aac6f5f4bd1d0c9f8（218871 B，60 条目）
本地测试: TABLE2ASN_BIN=D:/桌面/植物病毒分析平台/3rd/tools/table2asn/table2asn.exe
        RESULT: 156 passed, 0 failed（原 150 + authors 相关 6）
服务器测试: RESULT: 156 passed, 0 failed
线上复验: 无 authors -> warning + checklist authors=fail + 2 条 BadSubmissionAuthorName
        带 authors -> val.errors=[] + checklist authors=ok
公网: http://39.106.101.94/ncbisub/ -> 200，<select name="source_kind"> 含
        <option value="isolate" selected>
```

## 7. 回滚

```bash
systemctl disable --now ncbisub-api
rm -f /etc/systemd/system/ncbisub-api.service
systemctl daemon-reload

# nginx 还原到部署前备份（部署时已 cp -p）
BACKUP=$(ls -t /etc/nginx/conf.d/plant-virus.conf.bak_* | head -1)
echo "restoring $BACKUP"
cp -p "$BACKUP" /etc/nginx/conf.d/plant-virus.conf
nginx -t && systemctl reload nginx
```

可选清理（确认无回滚需求后）：删除 `src/db_builder/ncbi_submission/` 模块目录、`/usr/local/bin/table2asn`
软链与 `jobs/` 运行数据；`registry.py` / `src/web/site/index.html` 的改动随代码版本回退。

## 8. 备注

* 服务只绑 `127.0.0.1:8170`，公网入口只有 nginx 的 `/ncbisub/`；不要给 8170 开安全组。
* **包 TTL = 3 天（`PACKAGE_TTL_HOURS=72`）**：`packages/<pkg_id>/` 按目录 mtime
  到期即删（启动清一次 + 每 10 分钟后台线程 + 每次 build 前懒清）。用户需要保留
  时**先下载整包 zip**；不要依赖 `packages/` 当长期存储。
* **磁盘注意（2026-11-02：`/` 已用 98%；删除 suvtk venv 后剩余约 1.4 GB）**：每个包是 MB 级，
  TTL 只延迟清理、不减少峰值占用。上线/压测期间先 `df -h /`，剩余
  **< 500 MB 就停手**，先清旧包（`find packages -mindepth 1 -maxdepth 1 -type d -mmin +30 -exec rm -rf {} +`）
  或清理其他临时文件后再继续。`suvtk_input/` 与 `.sqn/.stats` 只在包目录内，
  随 TTL 一起删除。
* `client_max_body_size 50m` 与 orfann 对齐；若提交包需要更大的基因组，调大该值并同步
  `proxy_read_timeout`。
* 本文件不承诺 `src/db_builder/ncbi_submission` 的 build 端点名；以该模块 README 为最终契约。

## 6.7 对照 BankIt 流程补齐（2026-11-03）

- Citations：`pub_status`(unpublished|in_press|published) + ref_title/ref_journal/ref_year/doi
  → sbt Cit-gen 结构块（`journal { name .. }` + `date std { year N }` + title 尾附 doi）。
  实测 table2asn 1.29.324 拒绝 `Citator-Num/Citator-Text` 与 `HoldUntilDate` 字面量；
  延迟公开用 Submit-block 的 `reldate str "YYYY-MM-DD"`（上限提交日起 4 年，超限 400）。
- Contact 电话：`submitter_phone` → Contact-info 外层 `phone "..."`。
- metagenome 强校验：`source_kind=metagenome` 时 bio_project/bio_sample/sra 缺一 → checklist fail
  （NCBI 对宏基因组 UViG 要求 reads 入 SRA 并关联 BioProject/BioSample）。
- needs_new_species checklist 附 BankIt 新分类元提案口径。
- README.txt How-to-submit 按 BankIt 八步重写（Submitter→Reference→Project→Organism→
  Molecule→Sequences→Release date→Submit），官方口径：病毒必须走 SP-GenBank/BankIt，
  Genome(WGS) 工具原文 "Not for viral, phage, or single locus sequences"。
- 测试 156→190 项（本地+服务器均 190 passed）；产线验证见 pkg_20261103_155647_c0a728。

## 6.8 自动化四件套（2026-11-03）

- 一键全链：`POST /ncbisub/api/pipeline`（multipart fasta_upload）→ 异步四步编排
  orfann_submit → metabuli_classify → merge → build，进度 `GET /ncbisub/pipeline/<id>`
  （产线实测 FASTA→包 24s：metabuli 8.1s + orfann 3.5s）。metabuli 降级继续（占位
  organism），orfann 失败管道 fail 带上游原文。实现抽公共层 ncbisub_common.py，
  organism 合并逻辑全服务唯一。
- 提交台账：ledger/ledger.jsonl 不受 2h TTL 清理；build/rebuild 自动记录，
  `POST /ncbisub/api/ledger/<pkg>` 补 BankIt 受理号/状态/备注；`/ncbisub/ledger`
  页 + `/ncbisub/ledger.csv`（过期包标注"包已过期"）。
- accession 回填：`POST /ncbisub/api/fetch_metadata`（SAMN/SRR/NC_ 前缀分发，
  eutils 属性映射到元数据列）；`GET /ncbisub/api/reference_scaffold?acc=NC_…`
  参考基因组一键 .tbl 底稿（复用 gbk2tbl 公共函数）。env：NCBI_EMAIL/NCBI_API_KEY
  （无 key 每请求 sleep 0.34s）。
- 批量出包：`POST /ncbisub/api/build_batch` 按 isolate（回退 organism）分组分包，
  `/ncbisub/batch/<id>` 状态页 + `<id>.zip`（zip-of-zips + 合并 bankit 表 +
  README）；实测修复合并 bankit 表头重复缺陷。
- 测试 235→287（本地+服务器双 287 passed）；备份 backup_ncbisub_v5_20261103.tar.gz。

## 6.9 partial CDS 自动标注（2026-11-05，真实数据驱动）

- 一键全链真实样本（potexvirus- 7313bp）暴露：末端无终止密码子的边缘
  ORF（6938..7312，span=125*3）按完整 CDS 写出 → table2asn SEQ_FEAT.NoStop ERROR。
- 新增检测：按链提取翻译，末位密码子非 stop 时——贴 contig 边界（正链
  end>=len-2 / 负链 start<=3）→ 自动按 NCBI partial CDS 写 5 列 `<`/`>` 前缀；
  不贴边（frameshift 类）→ 不自动修，checklist no_stop=fail 人工核查。
- **实证修正**：负链 3' 截断正确写法是 `高\t>低`（如 `375\t>1`）；
  `高\t<低` 会被 table2asn 拒（rc=1）。负向探针已固化为测试。
- 测试 287→313（含生产同型 7313bp/6938..7312 场景 0 ERROR 复现）。
  产线修复包 pkg_20261105_234034_c03df5：NoStop 清零，仅剩作者占位引导。

## 6.10 orfann 坐标口径修正：stop 并入 + 3' 延伸（2026-11-06）

- 6.9 的检测假设被产线数据推翻（potexvirus- 7313bp 双链实证）：orfann 的
  ORF 坐标**不含**终止密码子，stop 紧跟在 span 之后。旧逻辑只翻译 span
  → 把 6 条正常 ORF 误报"无 stop 不贴边"，且 partial 未吸收末端残余碱基
  （table2asn 报 PartialProblemNotSpliceConsensus3Prime）。
- 新语义：span 内有 stop → 完整；span 后紧邻 3nt（链感知）是 stop →
  **并入坐标**（NCBI 要求 CDS 含 stop；86..4837 → 86..4840）；后方无
  stop 且贴边 → partial 且 **3' 延伸到 contig 末端**（6938..7312 →
  6938..>7313）；不贴边 → internal 人工核查。
- checklist no_stop：merge 事件在最终 tbl 上不可见，从 manifest
  partial_cds.merged 回读计入。
- 测试 313→328（新增 section 31：双链 merge/延伸单元 + 真实 table2asn
  0 ERROR + 无 NotSpliceConsensus + checklist orfann 口径 detail）。
  产线重建包 pkg_20261106_000315_0ad6b8：6 merge + 1 partial 全部正确，
  仅剩作者占位引导。

## 6.11 作者占位硬拦截（2026-11-06）

- 四次产线运行均未填作者后，表单从「引导」升级为「拦截」：index 三个构建
  模式的 submitter_name/submitter_email/authors 加 required + 必填标注
  （浏览器层拦截；API 直调保持宽松语义，仅 warning，不破坏契约）。
- 包页面红横幅新增行动条：检测到 BadSubmissionAuthorName 时直接给出
  「编辑元数据 → ④项目与作者联系人 → 保存并重建」的操作路径。
- 良性警告备忘：CST 00:00-08:00 间 table2asn 自动盖本机日期（CST 已跨日
  而 UTC 未跨日），val 可见 Generic.BadDate "citation date is in the
  future"，属时区边现象，无害可忽略。
- 本地全周期验证：无作者构建 → 红横幅+行动条；edit 填作者 rebuild →
  绿横幅+0 ERROR。产线 pkg_20261106_002830_21b291 已见行动条。

## 6.12 真实数据全链验收 + BadDate 定性（2026-11-06）

- 用户真实测试数据（potexvirus-全长.fasta，7313bp，poly-A 尾）一键全链：
  metabuli 鉴定 Potexvirus ecsadenii（taxid 3433820）→ 7 CDS：6 merge +
  1 partial（3' 延伸 >7313）+ 0 internal，**val 0 ERROR**。
- GENERIC.BadDate「Submission citation date is in the future」定性实验：
  Submit-block 顶层 date/Cit-gen date str、Cit-gen date std（authors 前/
  后）、Seqdesc 引用 date std（2026-11 / 2025-09 / 2025-10）共 8 种形态
  全部实测——引用日期无论过去未来均报，基准点是 **table2asn 二进制内部
  固定参考**（NCBI linux64 发布停在 2025-09-16，已过期一年余，与工具
  自带 age banner 同源）。结论：工具侧伪影，Warning: valid 不影响 .sqn
  受理，无法从我方代码消除；升级 NCBI 官方构建后自然消失。
- 全字段 pipeline（含 annotation_software）构建警告仅剩 7 条信息性
  （6 merge + 1 partial 说明），无占位/缺字段告警。
