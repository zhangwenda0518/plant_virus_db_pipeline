# NOTES_D — 蛋白功能/结构域注释层的「月度增量」接入（H 系列）

> 作者：Agent D ｜ 日期：2026-10-31 ｜ 适用范围：`1.Prepare_plant_virus_pipeline/`
> 目标：让 2026-10 那次性的"29k CDS 全量注释"变成**每月自动增量**，
> 并补上此前缺失的「注释率摊薄监控」——新病毒每月入库，若只看总注释率，
> 会被新提交的低质量注释拖低却看不出是哪一类群在拖。

---

## 1. 文件清单（全部新增，前缀 H_）

| 文件 | 作用 | 是否改数据 |
|---|---|---|
| `H0_run_incremental.sh` | 总调度 H1→H5，逐步降级，**恒退出 0** | 否 |
| `H1_fetch_new_cds.py` | 只抓「本轮新增」基因组的 CDS 蛋白 → `docs/data/new_cds_stage.faa` | 只写暂存 |
| `H2_assign_families.py` | 新蛋白 → family_id（基因组继承 / 聚类回比 / 新族） | 只写 `stage/` |
| `H3_domain_scan.sh` | 服务器 hmmscan（VOG / RVDB / Pfam）扫新蛋白 | 只写 `stage/` + 服务器自己的 tag 文件 |
| `H4_refresh_annotation.py` | 跑 Agent B 的 `build_canonical.py`，快照 + delta | 只读 Agent B 产物；写 `analysis/protein_annotation/.snapshot/` 与 `reports/` |
| `H5_quality_report.py` | 月度体检（假定率/覆盖/冲突/分档/42 科/新族） | 只写 `reports/` |
| `monthly_update.sh` | 追加 Phase 9 守卫块（**默认关闭**） | 已备份 `.bak_proteinann_20261031` |
| `stage/.gitignore`、`reports/.gitignore` | 运行产物不入库 | — |

**关键边界**：`Plant_Virus_proteins.faa` 在任何步骤里都**只读**。
新增蛋白只进 `docs/data/new_cds_stage.faa`；何时并库由人决定（见 §7）。

---

## 2. 数据流

```
U1 增量更新 ──> docs/data/incremental_updates/<ts>/incremental_plant_viruses_info.tsv
   (或 .incremental_state.json 的 last_sync_date，或 Full.Info 的蛋白缺口)
        │
        ▼
H1  eutils efetch fasta_cds_aa（≤80 acc/批，限速，断点续抓）
        │  docs/data/new_cds_stage.faa（append-only 暂存）
        ▼
H2  L1 基因组 ICTV Family 继承（离线可跑）
    L2 mmseqs easy-cluster + easy-search vs A1 rep 集（本地工具或 ssh 服务器）
        │  stage/new_families.tsv
        ▼
H3  hmmscan VOG/RVDB/Pfam（--domtblout -E 1e-5 --domE 1e-5, nice -n 10）
        │  stage/domains_{vog,rvdb,pfam}.domtbl
        ▼
H4  python -I build_canonical.py（Agent B）→ 快照 → delta
        │  reports/protein_annotation_delta_<date>.tsv
        ▼
H5  月度体检
        │  reports/protein_annotation_audit_<date>.{tsv,md}
```

`stage/` 里的中间产物按月复用：H1 的 `fetch_done.txt` 记录**已成功的 accession**
（不是批号），所以换窗口/重跑都不会重抓；H2/H3 用 `--tag` 区分批次，
结果文件名固定（`new_families.tsv`、`domains_*.domtbl`），下月覆盖上月。

---

## 3. 开关与用法

### 3.1 月度钩子（默认关闭）

`monthly_update.sh` 末尾新增：

```bash
# Phase 9: 蛋白功能/结构域注释层月度增量（H0：H1抓新增CDS→H2分family→H3结构域→H4重建+delta→H5体检）
#   默认关闭：PROTEIN_ANN=1 或存在 $DIR/.enable_protein_ann 标记文件才跑；失败只告警，不中断月度管线
if [ "${PROTEIN_ANN:-0}" = "1" ] || [ -f "$DIR/.enable_protein_ann" ]; then
    echo "==== $(date) Protein annotation incremental (H0) ====" | tee -a "$LOG"
    bash "$DIR/H0_run_incremental.sh" >> "$LOG" 2>&1 \
        && echo "Protein annotation layer refreshed" | tee -a "$LOG" \
        || echo "WARNING: protein annotation layer failed (non-fatal)" | tee -a "$LOG"
fi
```

开启方式二选一：
- 临时：`PROTEIN_ANN=1 bash monthly_update.sh 2026-11-01`
- 常开：`touch 1.Prepare_plant_virus_pipeline/.enable_protein_ann`

### 3.2 单独跑

```bash
cd 1.Prepare_plant_virus_pipeline
bash H0_run_incremental.sh --dry-run                 # 全链路演练（不发请求、不写产物）
bash H0_run_incremental.sh --since 2026-11-01        # 按 U1 状态/增量表取新增
bash H0_run_incremental.sh --acc-list my_accs.txt    # 指定清单
PA_SKIP_SERVER=1 bash H0_run_incremental.sh          # 服务器离线：只做 L1 + H4/H5

python -I H1_fetch_new_cds.py --source protein-gap --limit 200   # 补历史缺口（默认上限 2000）
bash H3_domain_scan.sh --dbs "rvdb pfam" --dry-run               # 跳过最慢的 VOG
```

### 3.3 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `PROTEIN_ANN` | `0` | 月度钩子总开关 |
| `PA_STAGE` | `<pipeline>/stage` | 中间产物 |
| `PA_REPORTS` | `<pipeline>/reports` | 报告 |
| `PA_STAGE_FAA` | `docs/data/new_cds_stage.faa` | 暂存蛋白 |
| `PA_THREADS` | `24` | 服务器线程（H3 硬压 ≤32；<1000 条时再压到 `PA_SMALL_CPU_CAP`=8） |
| `PA_SKIP_FETCH` / `PA_SKIP_SERVER` / `PA_SKIP_BUILD` | `0` | 跳过对应步骤 |
| `PA_ONLY` | `H1 H2 H3 H4 H5` | 只跑指定步骤 |
| `PA_SSH` / `PA_REMOTE_DIR` | `success` / `hyp_annot_20261029` | 服务器别名 / 远端工作目录 |
| `PA_MIN_PIDENT` / `PA_MIN_QCOV` | `40` / `0.60` | 回比命名阈值（沿用 ANNOTATION_REPORT 的 E3/E4 口径） |
| `PA_MAX_GAP` | `2000` | `protein-gap` 模式单轮上限（防止一次拉 20 万条） |
| `PA_BACKFILL` | `0` | 允许 auto 模式回落到 `protein-gap` 历史补抓（默认关：没增量表的月份不会偷偷去补 20 万条历史） |
| `PA_WARN_HYP_UP` / `PA_WARN_CANON_DOWN` / `PA_WARN_CONFLICT_GROWTH` | `2.0pp` / `1.0pp` / `10%` | H5 阈值 |
| `PA_PYTHON` / `PA_BUILDER_ARGS` | 自动 `3.8→3→python` | 解释器 / 传给 builder 的额外参数 |
| `PA_DBS` / `PA_BATCH` / `PA_DISK_MAX` | `vog rvdb pfam` / `4000` / `92` | H3 扫描范围 / 分批 / 磁盘红线 |

---

## 4. 降级行为（"月度作业不能因注释层而失败"）

| 情形 | 行为 |
|---|---|
| 服务器不可达 | H2 仍输出 L1（基因组科继承）结果并 `notes:["ssh unreachable"]`；H3 写 `domain_scan_status.json: SKIP`；两者退出 0 |
| 本地无 mmseqs/diamond 且无 ssh | 同上：L1 全量可用，`tool=none` |
| NCBI 不可达 / 无 CDS | H1 全部批次失败 → `status=SKIP`，暂存区不变，退出 0；下轮按 accession 续抓 |
| 无新增蛋白 | H1 `NOOP`；H2/H3 `SKIP`（空表/状态文件）；H4/H5 照跑（体检本身有意义） |
| Agent B 产物缺失 | H4 `SKIP`（写 `refresh_status.json`），退出 0 |
| Agent B builder 失败 | H4 `WARN` 后用旧产物做 delta，退出 0 |
| HMM DB 缺失 | H3 逐 DB 跳过，剩余 DB 照跑；全缺 → `SKIP` |
| `/home` ≥92% | H3 直接 `SKIP`（磁盘红线） |
| 任何 H 步骤非 0 退出 | H0 记 `WARN_rcN` 继续下一步，**H0 恒 exit 0** |

---

## 5. 服务器礼仪（共享机）

- 所有 mmseqs/hmmscan 都 `nice -n 10`（与在跑的 D1/D2 全库扫描同级）；
- 线程 ≤32，`PA_THREADS` 默认 24；<1000 条序列时自动降到 8（hmmscan 每个 worker 都会读 HMM 库，
  20 条序列配 24 线程会白读 2.7GB×N 次——实测 VOG 单批即 8.9GB rchar）；
- 输入/输出只落在 `~/hyp_annot_20261029/{input,out,logs}` 里**带本轮 tag 的文件**；
- 从不 kill 别人的进程；脚本内没有 `pkill`。若需人工清理本轮残留，用带方括号的自匹配：
  `pkill -f "H3_[0-9]\{8\}_"`（只匹配本层产物名，不匹配别人的 `D1_/D2_`）。

---

## 6. 实测证据（2026-10-31）

### 6.1 H1（真实 eutils）

```
$ printf "DQ152192.1\nMH396440.1\nMN153807.1\n" > accs.txt
$ python -I H1_fetch_new_cds.py --acc-list accs.txt --dry-run
[H1] source=list:accs.txt ... candidates=3 → DRY-RUN 1 批 × ≤80 = 3 个 accession

$ python -I H1_fetch_new_cds.py --acc-list accs.txt --faa /tmp/.../new_cds_stage.faa
[H1] OK  batch 1/1 +9 proteins (累计 9)
fetch_report: DQ152192.1 OK 1 / MH396440.1 OK 4 / MN153807.1 OK 4
# 再跑一次（幂等/续传）：
[H1] 本轮待抓 0 (跳过已存在 3) → NOOP 无新增需要抓取
```
另测 `--since`（读 `.incremental_state.json` 的 `last_sync_date`）+ U1 增量表的 Accession 列：
`source=1 incremental TSV(s), newest=20261015_030000 candidates=2`。

### 6.2 H2（20 蛋白，服务器真跑）

```
# 情形 A：Full.Info 有科名（正常月份）
[L1] 基因组继承: 20/20（其中 5 个科尚未登记进注释层）  sources={'genome': 20}
# 情形 B：故意抹掉这些基因组（模拟"新类群/无科名"）
[L1] 0/20 → [L2] 服务器回比 20 蛋白 vs 6,160 条 A1 rep（easy-search + easy-cluster）
[L2] 补全 14 条（回比命中）  sources={'novel_cluster': 6, 'cluster_rep': 14}
```
服务器侧产物：`out/H2_smoke20_vs_rep.tsv`（129 行命中）、`out/H2_smoke20_clu_cluster.tsv`。
样本命中：`pident 40.8 / qcov 0.93 → Rhabdoviridae`（正好压在 40%/0.60 阈值上，证明阈值生效）。

### 6.3 H3（同一 20 蛋白，3 个 HMM 库）

```
[H3] DB vog  = /home/zhangwenda/hyp_annot_20261029/work/db/vog_all.hmm
[H3] DB rvdb = /home/zhangwenda/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm
[H3] DB pfam = /home/zhangwenda/database/pfam-v35/Pfam-A.hmm
[H3] /home used=86% (上限 92%)
[H3] OK vog  → domains_vog.domtbl  (30 条 domain 命中)      # 6 min（与别人的全库扫描抢 IO）
[H3] OK rvdb → domains_rvdb.domtbl (236 条 domain 命中)     # <20 s
[H3] OK pfam → domains_pfam.domtbl (18 条 domain 命中)      # ~2 min
[H3] 完成 status=OK dbs_done=3/3
```
真实命中样例（证明不是空跑）：
`VOG05982 / lcl|NC_116488.1_prot_YP_013024979.1_1 e=2.1e-67`、
`FAM000127 e=0`、`Viral_Rep e=1.5e-17`、`Rhabdo_ncap_2 e=4e-32`、`Mononeg_RNA_pol e=1.3e-152`。

### 6.4 H4（快照 + delta，含合成变更验证）

在 `analysis/protein_annotation/` 的**临时副本**上做（不改 Agent B 现场）：

| 轮次 | 改动 | delta 结果 |
|---|---|---|
| TEST1 | 首次 | `baseline=absent`，只有 summary（before 留空，不伪造 0） |
| TEST2 | 删 2 条冲突 + 加 1 条假冲突 + 清空 1 个 family 的 consensus | `new_conflict 1 / resolved_conflict 2 / family_lost_name 1` |
| TEST3 | 2 个无 consensus 的 family 命名 + 20 条 hyp 改具名 | `family_gained_name 2`、`hyp_rate 11.01→10.94 (-0.07pp)`、`canonical 94.17→94.18`、`families_named 1765→1767` |

builder 调用路径也用假 builder 验证过：`python -I <builder>`（cwd = builder 所在目录），
`FAKE_BUILD_OK` 被 H4 收到并继续做 delta；目录为空时 `SKIP` 且 exit 0。

### 6.5 H5（真实 Agent B 产物，2026-10-31）

```
[H5] 数据源=canonical(cds_annot.tsv) CDS=29038 families=1995 基线=42科/200属/2637种
overall   cds_total            29038
overall   hyp_rate_pct         11.01
overall   canonical_coverage_pct 94.17
overall   in42     cds=20631   hyp=4.98%
overall   outside42 cds=8407    hyp=25.82%   ← 摊薄的真正来源
coverage  species_ref_cov      98.75% (2604/2637)   Full 91.2%  Complete 79.45%
new_family  families_unlabeled_ictv  573
```
产物：`reports/protein_annotation_audit_20261031.tsv` + `.md`
（42 科逐科假定率表、分档表、判读表；下月起自动填「上期/Δpp」列）。

**口径说明（为什么不用 98.3% 那种数）**：`crosswalk` 里 2,507 条基线种的
`Species_ICTV ≠ NCBI_Names`、400 条 `NCBI_Taxids` 是多值（`;` 分隔）。按名字或单 taxid 去 join
会凭空丢 169–400 个种——历史报告里的"187 改名物种"就是这么来的。所以 H5 的覆盖率
**一律取 crosswalk 自带的 `Ref_records/Full_records/Complete_records` 列**，不做名字 join。

---

## 7. 首次上线步骤

```bash
cd 1.Prepare_plant_virus_pipeline
# 1) 空跑一遍（不发请求、不写产物）
bash H0_run_incremental.sh --dry-run
# 2) 真实跑一轮（默认抓本轮新增；先看 stage/ 产物是否合理）
bash H0_run_incremental.sh
# 3) 看报告
less reports/protein_annotation_audit_$(date +%Y%m%d).md
less reports/protein_annotation_delta_$(date +%Y%m%d).tsv
# 4) 确认无误后开启月度钩子
touch 1.Prepare_plant_virus_pipeline/.enable_protein_ann
```

**并库是人工动作**（本层刻意不做）：确认 `stage/new_families.tsv` 与
`stage/domains_*.domtbl` 合理后，再把 `docs/data/new_cds_stage.faa` 并入
`docs/data/Plant_Virus_proteins.faa`，并重跑 Agent B 的 `build_canonical.py`（H4 会做）。

---

## 8. 已知限制

1. **VOG 全库扫描是瓶颈**：2.7 GB HMM、53k 模型，新蛋白即使只有几百条也要 ~5-10 分钟
   （服务器负载 60-80 时更久）。月度跑可接受；要提速就 `--dbs "rvdb pfam"`。
2. **H2 的 cluster_id 是 rep key 的 md5 前 8 位**，跨月稳定；但若 A1 rep 集重新聚类，
   同一蛋白可能换 cluster → 新 `NEWF` 编号会变（这是预期：聚类口径变了）。
3. **H3 不解析 domtbl 到功能名**：只落盘原始 domtbl。功能命名（sign2func / domains_*.tsv）
   仍归 Agent B 的 `build_canonical.py`，H4 跑它时自动吸收（builder 文档写明
   `domains_vog_full.tsv` / `domains_rvdb_full.tsv` 存在即合并）。
4. **H1 的 `protein-gap` 模式**在历史缺口很大时（当前 20 万条）会分多月慢慢补，
   单轮上限 `PA_MAX_GAP=2000`；且 **auto 模式默认不启用**（要 `--source protein-gap`
   或 `PA_BACKFILL=1`）——否则"这月没新增"会把 2000 条历史缺口悄悄拉进来，污染月度口径。
5. `docs/data/new_cds_stage.faa` 不受 `.gitignore` 管理（根 .gitignore 不在本层权限内）；
   首次真实运行后如需保持仓库干净，请手动加一行忽略。
6. H4 的 `conflicts` 数取 `cds_annot.tsv` 的 `conflict=1` 行数（与 `run_stats.json` 一致），
   不是 `conflicts.tsv` 的行数——后者可能一个 key 多行。

---

## 9. 测试残留

- 仓库内**只多出**：6 个 H 脚本 + `NOTES_D.md` + `stage/.gitignore` + `reports/.gitignore`
  + 真实体检报告两份 + `monthly_update.sh.bak_proteinann_20261031`。
- 所有合成数据、假 builder、快照试验都在系统临时目录
  （`%TEMP%/pa_smoke/...`），已不在仓库里。
- 服务器上留有本轮 tag 的产物：`~/hyp_annot_20261029/{input,out,logs}/H2_smoke20*`、
  `H3_smoke20_*`、`input/H2_new_smoke20*.faa`。确认不需要可自行删除（不影响历史产物）。
