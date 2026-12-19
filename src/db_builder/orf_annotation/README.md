# src/db_builder/orf_annotation — ORF prediction & protein annotation for plant viruses

Predict coding regions in plant-virus genomes and attach a
`canonical_function` to each one, with an auditable evidence chain.

Two execution tiers, deliberately separated:

| tier | what runs | where | needs |
|---|---|---|---|
| **offline** | six-frame ORF prediction (`orf_finder.py`), GenBank CDS parsing, BLASTP against the lite reference | this machine, in-process | Python 3.10+, stdlib |
| **server** | DIAMOND `--very-sensitive` vs 715k representatives + hmmscan Pfam-A 35 / VOG+VFAM / RVDB-v31 | build host `success` | `run_pipeline.sh`, ssh |

The Flask app (`app.py`, port **8160**) serves both: uploads are always
predicted offline; annotation falls back to the lite reference and says so.

## Files

| file | role |
|---|---|
| `orf_finder.py` | six-frame ORF prediction, translation tables 1/4/11, deterministic position-encoded ids (`<genome>_<frame><strand>_<start>_<end>`). Stdlib only. |
| `annotate_engine.py` | evidence merge + canonical naming cascade (imports `analysis/protein_annotation/build_canonical.py`). Server tier. |
| `run_pipeline.sh` | orchestrator: local find → scp → DIAMOND/HMMER → scp back → local merge. |
| `app.py` | Flask UI + JSON API (this document's second half). |
| `lite_annotate.py` | offline annotation backend: BLASTP/mmseqs search against the lite reference. |
| `cds_to_tbl.py` | writes the tbl2asn/table2asn 5-column `.tbl` + `.fsa` (CLI; imported by the export route). |
| `ncbi_product_check.py` | stdlib screen for NCBI product-name problems (non-ASCII, bare `ORFxx`, hedge/function mixing, >240 chars, …). |
| `build_lite_ref.py` | builds `static_data/orfann_lite_ref.{tsv,faa}` + the BLAST db from our 29,053 CDS. |
| `templates/`, `static/` | Jinja templates and the CSS/JS for the map and tables. |
| `validation/` | benchmarks (see `validation/BENCHMARKS.md`); `/bench` renders it. |
| `tests/demo3/` | real end-to-end run: 3 genomes, 334 ORFs, 315 annotated. |
| `README_REFSET.md` | the server-side 715,214-protein reference set. |
| `NOTES_A.md` / `NOTES_C.md` | engine notes (Agent A) / web notes (Agent C). |
| `deploy_notes_orfann.md` | nginx + systemd sketches (commented, not deployed). |
| `NOTES_D.md` / `FIXES_E.md` | organelle-layer notes (Agent D) / defect-fix pass record (Agent E). |
| `organelle_mode.md`, `TOOL_SURVEY.md`, `ncRNA_scan.py`, `editing_check.py`, `run_organelle.sh`, `run_qc.sh` | organelle-ready layer: genetic-code presets, ncRNA (tRNAscan/ARAGORN/barrnap), RNA-editing rescue probe, QC gate, 16-tool survey. |

## Data contract — `orfs_annotated.tsv`

Produced by `annotate_engine.py`, and by the web app for uploaded jobs.
The 17 core columns, in the order shipped in `tests/demo3/run2/orfs_annotated.tsv`:

```
orf_id  genome  strand  start  end  length  verbatim  canonical_function
function_source  function_confidence  domains  diamond_ref  diamond_pid
diamond_eval  tier  diamond_desc  naming_ref
```

Since Agent E's fix pass the engine (and therefore the demo table and web jobs)
appends two more columns **after** those 17, leaving the original names and
positions untouched:

```
is_gene_call  0|1 — the evidence gate (DIAMOND pident ≥ 40 ∧ cov ≥ 0.6 at
              E ≤ 1e-5, or any HMMER domain at i-Evalue ≤ 1e-5, or one of our
              own CDS at ≥ 95 % id / ≥ 90 % cov)
call_reason   the lines that fired, e.g. "diamond(pid=73.3,…);hmmer(FAM000106,…)",
              or "no_evidence"
```

The web app writes the same 19 columns for its own jobs
(`lite_ref_homology` / `no_evidence` / `reference_annotation` as the reason) and
reads either shape: 17 columns → gene calls derived from `tier`, 19 columns →
`is_gene_call` wins.

* `function_source` ∈ `homology · domain · none · reference`
  (`reference` = parsed from a GenBank CDS feature, never re-predicted).
* `tier` follows `cds_annot.tsv`'s E-code vocabulary —
  `E1_reference_annotated`, `E3_swissprot_homology`, `E4_rvdb_homology`,
  `E4_nr_virus_homology`, `E4_our_cds_homology`, `E6_domain`, `E0_unannotated`.
* `domains` = `SIG:Name;SIG:Name;…` (Pfam `PF…`, `VFAM…`, `VOG…`, `FAM…`), no
  coordinates — the UI draws equal-width segments and says so.
* `diamond_pid` is a percentage string (`"91.7"`); `diamond_eval` is `%.3g`.

**Additive changes are tolerated.** Agent E may add columns (e.g.
`is_gene_call`) and the loader keeps them: unknown columns land in each row's
`extra_cols` and are shown on the ORF card as `extra: <name>`. No column is ever
renamed. `is_gene_call` is the authoritative gene/ORF selector when present;
otherwise the app derives it as *tier is not the unannotated tier*.

## The lite reference (why, and what it is not)

`build_lite_ref.py` subsamples our own CDS pool
(`analysis/protein_annotation/cds_annot.tsv` + `families.tsv` +
`analysis/hyp_protein/pv_all_cds.faa`, 29,053 proteins) down to **15,000**
proteins so a laptop can search it:

```
python -I src/db_builder/orf_annotation/build_lite_ref.py
```

Selection is deterministic: one exemplar per sequence family (1,645), then one
member per (taxon family, canonical function) key (2,668), then family fill
(3,495), taxon spread (1,182), round-robin fill (6,010). Coverage of the build:
all 2,854 observed (family, function) keys, 76/77 taxon families, 1,779 distinct
canonical functions. The bacterial chromosome that contaminates the CDS pool
(`NZ_CP011102.1`, 10.9 % of records) is excluded — `validation/BENCHMARKS.md`
section B2 shows it is the source of the extraneous reference hits.

Search backends, probed at startup (never assumed):

1. `blastp -db <lite_blast>` — fastest; the db is built by `makeblastdb`.
   Windows caveat: BLAST's LMDB cannot create a database under a non-ASCII path
   (`mdb_env_open: 系统找不到指定的路径`), so `ensure_db()` builds it in the first
   ASCII-only candidate: `$ORFANN_BLASTDB_DIR`, then `static_data/`, then
   `%TEMP%/orfann_lite_blast`, then `%LOCALAPPDATA%/orfann_lite_blast`.
2. `blastp -subject orfann_lite_ref.faa` — no database needed.
3. `mmseqs easy-search` — if BLAST is missing but mmseqs is present.
4. none → the app reports **server-only mode** and still returns the ORF table.

Gates: E ≤ 1e-3, ≥ 30 % identity, ≥ 60 % query coverage; confidence is
`high` (≥90 % id) / `medium` (≥50 %) / `low`, mirroring `annotate_engine.py`.

Quality check on the demo panel: the lite path labels 315/334 demo ORFs, the
same 315 rows the server pipeline labels, with the same function mix
(polyprotein 236 vs 249, coat protein 17 vs 22, movement protein 10 vs 10).

## Two web modes: fast vs full

The form's 模式 selector picks the annotation engine (`app.run_job` →
`engine`):

| | **fast** (`lite_annotate.LiteRef`) | **full** (`full_annotate.FullRef`) |
|---|---|---|
| reference | 15,000 distilled proteins (`orfann_lite_ref.*`) | all 29,027 usable curated CDS (`pv_all_cds.faa` + `cds_annot.tsv`), own db `full_blast` |
| BLAST targets kept | 5 per query | 25 per query (more HSPs for `segment_orfs`) |
| gates | E ≤ 1e-3, ≥30 % id, ≥60 % qcov | E ≤ 1e-5, ≥30 % id, ≥40 % qcov |
| naming | CDS `canonical_function` only | CDS function → cluster consensus (`E1_cluster_propagated`) |
| gene call | `1` when a name was found (`lite_ref_homology`) | pipeline gate: `pident ≥40 & qcov ≥60 & E ≤1e-5`, or curated `≥95 & ≥90` (`call_reason` = diamond / curated) |
| cost | ~1–2 s per genome | ~2–5 s per genome (first call also builds the db, ~20 MB) |

Neither mode runs **de-novo HMM** (hmmscan vs Pfam / VOG / RVDB, the E6
evidence): that needs the build server (8.7 GB profiles) and is invoked with
`run_pipeline.sh`. The production host has 3 GB RAM / ~2 GB free disk and no
route to the build server, so the web app stays on BLAST evidence; both modes
say so in the job's `notes`.

## Run the app

```
python -I src/db_builder/orf_annotation/app.py            # http://127.0.0.1:8160/
ORFANN_PORT=9000 python -I src/db_builder/orf_annotation/app.py
```

| env | default | meaning |
|---|---|---|
| `ORFANN_PORT` | `8160` | listen port |
| `ORFANN_HOST` | `127.0.0.1` | bind address |
| `ORFANN_PREFIX` | – | mount prefix (or let nginx send `X-Forwarded-Prefix`) |
| `ORFANN_DEMO_DIR` | `tests/demo3/run2` | demo run directory (`/demo3`, `/api/demo3`, `/healthz`) |
| `ORFANN_BLASTDB_DIR` | – | where the BLAST db may be built |
| `ORFANN_JOBS` | `src/db_builder/orf_annotation/jobs` | job storage |
| `PROTEIN_ANN_BASE` | – | base URL of the src/db_builder/protein_annotation app for cross-links |

## Routes

| route | purpose |
|---|---|
| `GET /` | submit form (paste or upload FASTA/GenBank), job list, lite-ref status |
| `POST /submit` | run prediction (+ lite annotation), 303 → `/genome/<job>` |
| `GET /genome/<key>` | OGDRAW-style linear map + sortable ORF table; `key` = job id, demo id or genome id |
| `GET /orf/<orf_id>` | ORF card: locus view, evidence, domain bars, sequence, outbound links |
| `GET /demo3` | the preloaded real run (`tests/demo3/run2`; override with `ORFANN_DEMO_DIR`) |
| `GET /bench` | `validation/BENCHMARKS.md` → HTML + parsed headline numbers |
| `GET /fasta/<key>` | genome FASTA (round-trip a dataset) |
| `GET /ncbi_export/<job_id>` | submission zip: `submit.fsa` + `submit.tbl` + product-name check + README (jobs only) |
| `GET /healthz` | liveness, data mode, lite-ref backend, tool paths |
| `GET /api/stats` `· /api/genomes` `· /api/genome/<key>` `· /api/map/<key>` `· /api/orf/<id>` `· /api/demo3` `· /api/bench` `· /api/lite-ref` | JSON mirrors of the pages |
| `POST /api/submit` | JSON `{"fasta": "…", "table": 11, "min_aa": 100, "starts": "ATG", "mode": "fast"}` → 201 + job |

`/api/genome/<key>` accepts `?set=calls|all`, `?limit=N`, `?offset=N`,
`?svg=1`. `/api/map/<key>?set=calls|all` returns the generated SVG string.
Every HTML response carries `Cache-Control: no-store`.

## NCBI submission export

The job page (`/genome/<job_id>`, reached via `/job/<job_id>`) has a
**NCBI 提交导出 (.tbl/.fsa)** button. `GET /ncbi_export/<job_id>` builds the
bundle in memory (`cds_to_tbl.main([...])` over the job's persisted
`orfs_annotated.tsv` + `genomes.fna`) and returns a zip:

| member | content |
|---|---|
| `submit.fsa` | genomes that carry at least one CDS feature |
| `submit.tbl` | NCBI 5-column feature table; minus strand written as `start > end` |
| `ncbi_product_check.tsv` | `orf_id · genome · product · warning_codes · warning_messages` |
| `README.txt` | generation timestamp + table2asn/tbl2asn usage line |

`ncbi_product_check.check_rows()` flags, one warning per rule hit:
`non_ascii`, `forbidden_char` (`% " ' \ ;`), `outer_space`, `double_space`,
`too_long` (>240 chars, truncated by `cds_to_tbl`), `bare_orf` (`ORF7` with no
description) and `putative_mixed` (hedge + function noun that does not follow
"putative X protein" / "X-like protein"). Empty products are skipped — the
`.tbl` writer already substitutes `hypothetical protein`.

The 19-column `orfs_annotated.tsv` contract is untouched: the route only reads
it, and warnings live in the zip member. Unknown jobs → 404 JSON; a job with
no ORF rows → 400 JSON.

## Inputs

* **FASTA** (`.fa .fasta .fna .ffn .fas` or pasted text): six-frame prediction.
* **GenBank** (`.gb .gbk .gbff .genbank`, or text starting with `LOCUS`): CDS
  features are parsed directly by Biopython and shown as *reference-annotated*
  (`function_source=reference`, `tier=E1_reference_annotated`, coordinates and
  product from the deposit). **No ORF re-prediction runs** in this mode; the
  reference CDS are drawn as a second map track.

Limits: 25 sequences, 400 kb per sequence, 8 MB per submission.

## Results you can reproduce

```
curl -s localhost:8160/healthz
curl -s localhost:8160/api/genome/NC_001841.1?set=calls | head -c 400
curl -s -F fasta_file=@tests/demo3/genomes.fna localhost:8160/submit -L
```

`/demo3` (3 genomes, 334 ORFs, 315 annotated) reproduces
`tests/demo3/run2/orfs_annotated.tsv` read-only — the app never rewrites it.


## RV 风格 ORF 基准（含 orfipy）

对齐 [pyrodigal-rv](https://github.com/LanderDC/pyrodigal-rv) 的方法（complete genome、无 N、
closed 模式、pyrodigal 固定遗传密码 1、与 GenBank CDS 逐条比较），并补充 orfipy。

- 脚本：`validation/16_rv_style_orf_bench.py`
- 结果：`validation/RV_STYLE_BENCH.md` / `RV_STYLE_BENCH.tsv`
- 面板：100 个 complete genome / 382 条 GenBank CDS

| 工具 | exact% | recall90% | locus%(≥50%) | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| pyrodigal (meta, -c, -g 1) | 56.5% | 76.2% | 90.1% | 334 | 46 |
| **pyrodigal-rv** | **66.0%** | 79.3% | **92.7%** | 313 | **21** |
| pyrodigal-gv | 57.1% | 76.4% | 90.1% | 333 | 45 |
| orfipy open (min 90 nt) | 58.9% | **92.4%** | 99.5% | 5,462 | 5,072 |
| orfipy open (min 300 nt) | 53.1% | 85.9% | 93.2% | 667 | 322 |

结论：
- **pyrodigal-rv 的 recall90（79.3%）看起来低，是因为 recall90 要求覆盖 ≥90%**；它的 locus 召回是 **92.7%**，
  完全漏掉只有 17/382（4.5%），51 条是“找到位点但边界不同”。
- 短基因（<100 aa）recall90 只有 51.2%，是主要失分点；≥100 aa 的基因在 82.6–82.8%。
- **orfipy 的 92.4% 是 open 模式穷举所有 ORF 换来的**（5,462 条预测 / 382 个基因，5,072 条多余），
  不能与 closed 的 gene caller 直接比召回；它必须靠下游 `is_gene_call` 闸门过滤。


## 混合 ORF 调用（closed + open + 同源证据）

脚本：`validation/17_hybrid_orf.py`；结果：`validation/HYBRID_ORF.md`。

规则：pyrodigal-rv closed 打底 → orfipy open 的 ORF 需有 DIAMOND 同源证据才进入候选 →
同一 locus 内按 bitscore 选更强模型（不是无条件信 rv）。

| 方法 | exact% | recall90% | locus% | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| pyrodigal-rv | 66.0% | 79.3% | 92.7% | 313 | 21 |
| orfipy（仅同源支持） | 58.9% | 92.4% | 99.5% | 425 | 51 |
| hybrid | 67.5% | 84.3% | 98.2% | 339 | 24 |
| **hybrid + 起点纠正** | **75.1%** | **85.9%** | **98.2%** | 339 | 24 |
| oracle（上限） | 68.6% | 84.3% | 97.9% | 788 | 469 |

结论：
- hybrid 相对 rv 单独：exact **+2.6pp**、recall90 **+5.0pp**、locus **+5.2pp**，多余预测只 +5 条。
- oracle 与 hybrid 相同，说明“有同源证据的 open ORF”已经覆盖了上限，再加无证据 ORF 没有收益。
- 剩余 exact 差距主要是**起点选择**（ATG vs 上游 TTG/CTG）。已实现起点纠正：
  在 ±180 nt 内枚举同读框 ATG/GTG/TTG，取与最佳参考蛋白比对得分最高者，exact **67.5% → 75.1%**，
  预测数与多余预测不变。


## 全量植物病毒 ORF 分析（7,319 基因组 / 20,631 CDS）

脚本：`validation/19_all_plantvirus_orf.py`；结果：`ALL_PLANTVIRUS_ORF{,_closed}.md/tsv`。

| 模式 | 工具 | exact | recall90 | locus | 预测数 | 多余预测 |
|---|---|---:|---:|---:|---:|---:|
| open | pyrodigal-rv | 55.6% | 77.1% | 93.1% | 18,105 | 2,949 |
| open | pyrodigal | 48.2% | 74.9% | 91.2% | 18,339 | 3,118 |
| **closed** | **pyrodigal-rv** | **59.5%** | 73.4% | 89.7% | 16,154 | **1,672** |
| closed | pyrodigal | 51.2% | 71.5% | 88.3% | 16,773 | 2,173 |

- **rv 在全库上全面优于 pyrodigal**：exact +7.4pp（open）/ +8.3pp（closed），多余预测少 17–23%。
- **closed 提高 exact、降低 FP，但降低 locus**：完整基因组用 closed；碎片/部分记录用 open 或 hybrid。
- 最差科（closed rv locus）：Betaflexiviridae 79.8%、Alphaflexiviridae 83.1%、Caulimoviridae 84.8%、
  Tombusviridae 84.8%、Solemoviridae 85.1%、Potyviridae 86.2%。
- 最好科：Nanoviridae 99.2%、Tospoviridae 98.9%（exact 96.0%）、Spinareoviridae 98.8%。
- exact 低但 locus 高的科（Solemoviridae 31.6%、Potyviridae 37.1%）是**边界差异**，不是找不到基因；
  起点纠正对这类科收益最大。


## 全库起点纠正（7,319 基因组 / 20,631 CDS）

脚本：`validation/20_all_start_correction.py`；结果：`ALL_START_CORRECTION.md/tsv`。

| 指标 | 基线（rv open） | 起点纠正后 | 变化 |
|---|---:|---:|---:|
| exact | 55.6% | **65.1%** | **+9.5pp** |
| recall90 | 77.1% | 78.0% | +0.8pp |
| locus | 93.1% | 93.4% | +0.3pp |
| 起点被改动 | — | 4,078 个 ORF | — |

- 18,105 个 ORF 中 15,814 个有参考命中，纠正只对这些生效；
- 提升最大的科：Spinareoviridae +57.1pp、Botourmiaviridae +38.2、Phenuiviridae +37.3、
  Alphasatellitidae +35.2、Tospoviridae +28.8；多聚蛋白科收益较小（Potyviridae +6.5、Solemoviridae +6.4）。
- 仍然低的科（Amalgaviridae 47.3%、Solemoviridae 36.2%、Potyviridae 53.3%）主要是
  无参考命中或参考本身边界不同；下一步是对多聚蛋白做成熟蛋白坐标映射，而不是单纯扩大窗口。

## 证据补全：嵌套/重叠 ORF（7,319 基因组）

Prodigal/pyrodigal 用动态规划求一条最优基因路径，节点不能重复使用，
**结构上无法同时输出互相包含的两条基因**。植物病毒里这类嵌套极多
（Geminiviridae 的 AC1/AC4、AC2/AC3，Solemoviridae 的 P1/P2）。

边界诊断（`validation/BOUNDARY_DIAGNOSIS.md`）把 7,207 条不一致 CDS 拆开：
其中 **5,045 条（24.5%）本身就是标准 ORF**（ATG/GTG/TTG 起、终止密码子收、
无内部终止），只是从未被输出 —— 不是起点问题，而是基因集不完整。

`validation/22_orf_completion.py`：orfipy 全库枚举完整 ORF → DIAMOND 比参考蛋白
→ 按证据保留。不使用 GenBank 注释做选择。保留规则：

- E≤1e-5、identity≥40%、qcov≥70%、候选长度/参考长度≥85%；
- 与已有 ORF 同读框且高度互相包含 → 同基因的起止变体，丢弃；
- 与已有 ORF 的参考蛋白属同一 90% 簇 → 同蛋白不同登录号，丢弃；
- 候选的参考蛋白是容器参考蛋白的一段 → 多聚蛋白的成熟蛋白产物，丢弃；
- 候选蛋白整段落在已有 ORF 的蛋白里 → 丢弃。

| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| 基线 pyrodigal-rv | 55.6% | 77.1% | 93.1% | 18,105 | 2,949 |
| + 起点纠正 | 65.1% | 78.0% | 93.5% | 18,105 | 2,896 |
| + 证据补全 | 72.3% | 92.6% | 98.6% | 23,858 | 3,909 |
| **+ 补全 + 起点纠正** | **86.8%** | **93.5%** | **98.7%** | 23,858 | 3,864 |

- 新增 5,753 条 ORF，其中 **4,480 条（77.9%）精确复现 GenBank 注释**；
- Geminiviridae 49.4%→92.7%（+43.4pp，新增 4,211 条），Solemoviridae 29.8%→56.8%，
  Betaflexiviridae 61.5%→91.2%，Tombusviridae 43.5%→69.9%；
- 唯一不划算的是 Potyviridae：新增 153 条只有 5 条命中注释（3.3%），
  这些是成熟蛋白片段而非新基因，后续应加多聚蛋白切割位点映射再处理；
- 仍低的科（Amalgaviridae 47.3%、Potyviridae 54.0%）属于 `nonenum` 类：
  注释 CDS 本身不是标准 ORF（多聚蛋白/读通/非 ATG 起始），需要单独的坐标映射。

产物：`validation/ORF_COMPLETION.tsv`（逐基因组四方案对比）、
`validation/ORF_COMPLETION.md`、`validation/BOUNDARY_DIAGNOSIS.tsv/.md`。

## 生产流程里的补全与起点纠正（`orf_refine.py`）

`validation/22_orf_completion.py` 验证了方法，`orf_refine.py` 是它的生产版：
纯 Python 枚举，不依赖 orfipy CLI，坐标口径与 `orf_finder.predict` 一致
（**`end` 不含终止密码子**）。

```bash
python annotate_engine.py --run --fasta genomes.fna --refine \
    --dmnd refprot.dmnd --ref-faa refprot.faa \
    --orf-faa orfs.faa --orf-tsv orfs.tsv --out annotated.tsv \
    --bin-dir /path/to/bin --workdir work
```

- `--refine`：开启补全 + 起点纠正；不给 `--fasta` 不会触发。
- `--ref-faa`：起点纠正要拿参考蛋白做比对；不给则只做补全。
- `--refine-no-correct`：只补全。
- 阈值：`--refine-min-ident 40`、`--refine-min-qcov 0.7`、
  `--refine-min-len-ratio 0.85`、`--refine-min-aa 30`、`--refine-window 180`。

补全只保留有同源证据、且不是已有基因片段/变体的候选（同读框包含、同参考蛋白、
参考蛋白片段关系都会剔除）。补出来的 ORF 没有 Pfam/VOG/RVDB 的 HMM 结果，
只有 DIAMOND 同源证据——这是设计上的取舍，HMM 扫描仍只跑原始 ORF 集。
失败不阻断注释：`refine` 抛异常时打印一行 `refine skipped (...)` 继续。

全库验证（`validation/23_refine_full_eval.py`，7,319 基因组 / 20,631 CDS）：

| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| 基线（pyrodigal-rv） | 55.6% | 77.1% | 93.1% | 18,105 | 2,950 |
| **补全 + 起点纠正（模块）** | **88.1%** | 93.9% | 98.9% | 27,139 | 4,343 |

新增 9,034 条 ORF、纠正 7,612 个起点；Geminiviridae 49.3%→94.9%、
Alphasatellitidae 42.1%→94.8%、Spinareoviridae 33.5%→95.9%。
Potyviridae 只有 46.7%→54.1%：多聚蛋白/成熟蛋白语义问题，见 `NONSTANDARD_CDS.md`。

方法来源与阈值实验见 `ORF_COMPLETION.md`。

生产路径实测（150 个基因组 / 718 条 CDS，`validation/24_production_baseline.py`）：

| 方案 | exact | recall90 | locus | 预测数 |
|---|---:|---:|---:|---:|
| orf_finder（orfipy 枚举） | 48.3% | 98.3% | 99.4% | 3,235 |
| + refine | **82.9%** | 98.3% | 99.4% | 3,605 |

结论：生产 ORF 集的**位点召回已经 99.4%**，失分全在边界——orfipy 枚举出大量
跨基因的长 ORF，起点不是真实起点。补全只加 370 条（11%），起点纠正改了 227 条，
但 exact 从 48.3% 拉到 82.9%。也就是说，这条路径上**起点纠正是主力，补全是补充**；
对 pyrodigal 那种 DP 单路径的调用器，两者角色反过来。

## 植物病毒专用调用器 `pv_orf.py`

通用基因调用器在植物病毒上有四个系统性失效点，`pv_orf.py` 逐条对冲：

| 植物病毒特征 | 通用调用器的表现 | pv_orf 的做法 |
|---|---|---|
| 嵌套/重叠基因（AC1/AC4、P1/P2） | DP 单路径，无法同时输出两条 | 枚举全部 ORF，不做 DP |
| 短基因（30–100 aa）常见 | min 90–100 aa 直接丢 | `--min-aa 30` |
| 环状基因组（Geminiviridae 等） | 跨原点基因被切断 | `--circular auto`，join 语义 |
| 替代起始 / 读通 / −1 移码 | 只认 ATG/GTG/TTG | 替代起始受证据门控；`--readthrough` |

核心是**顺序反过来**：先穷举、再用同源证据选。所以能输出嵌套基因，又不会像
开放式枚举那样爆出几倍假 ORF。

```bash
python pv_orf.py --fasta g.fa --dmnd refprot.dmnd --ref-faa refprot.faa \
    --out orfs.tsv --circular auto --threads 16 [--readthrough]
```

RV 风格基准（100 个 complete genome / 382 条 CDS，参考库**剔除面板自身蛋白**后重建）：

| 工具 | exact | recall90 | locus | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| pyrodigal（meta, table 1） | 56.5% | 76.2% | 90.1% | 334 | 46 |
| pyrodigal-gv | 57.1% | 76.4% | 90.1% | 333 | 45 |
| orfipy（open） | 58.9% | 92.4% | 99.5% | 5,462 | 5,072 |
| pv_orf | 62.6% | 70.9% | 73.8% | 340 | **33** |
| pyrodigal-rv | 66.0% | 79.3% | 92.7% | 313 | 21 |
| **pyrodigal-rv + orf_refine** | **74.1%** | **87.4%** | **95.8%** | 422 | 52 |

**结论：pv_orf 不是最优。** 它只输出有同源证据的 ORF，留一库下 79 条基因
（占 20.7%）因为没有近缘同源被整条丢掉，recall90 只有 70.9%。
`pyrodigal-rv + orf_refine` 保留无命中的 ORF，exact 高 11.5pp。

pv_orf 的价值在精度：382 条 CDS 只出 340 条预测、多余预测 33（8.7%），
适合“宁可少报也不多报”的入库场景。默认推荐仍是 `pyrodigal-rv + orf_refine`。

定位：**精度优先的规范基因集**。每个基因组只输出一条证据最强的代表，
480 条 CDS 对应 557 条预测（1.16×），多余预测 8%。
如果需要最大召回（例如给新病毒做兜底注释），仍用 pyrodigal-rv + `orf_refine`。

## 产物层 `pv_product.py`：读通与 −1 移码

同一条 CDS 在不同位置切读框，**坐标不变、蛋白不同**。把它塞进 ORF 坐标表会破坏
「一个 ORF = 一段连续编码区」的语义（GFF/EMBL 导出、区间索引、重叠判定全部失效），
所以单独出 `products.tsv`：

```
product_id  orf_id  genome  kind(orf|readthrough|frameshift)
shift_codon  start end strand  aa_len  subject  ref_cov  score
```

判定不看基序，只看证据：对 ORF / 读通 / 每个候选 −1 位点分别构造产物，
与参考蛋白比对，取覆盖最好的。滑序基序（GGGAAAC 等）只做同分加分——不同病毒
滑序差异大，硬编码会漏。

关键实现细节（踩过）：**移码位点必须按 ORF 自身终止密码子定位，不能用注释的
`end`**。融合 CDS 的 `end` 是融合后的终点（polerovirus P1-P2 的 3431），
真实位点在 P1 的终止前（第 654 个密码子）。用 `end` 算窗口会完全错过，
实测恢复率 33% → 70%（60 条抽样）。

全库验证（2,173 条金标准蛋白 ≠ 直译产物的 CDS，参考蛋白用金标准本身做 oracle）：

| 指标 | 数值 |
|---|---:|
| 恢复 ≥95% identity | **1,879 / 2,173 = 86.5%** |
| 副作用（本来正确的 CDS 被改坏） | **0 / 300 抽样 = 0%** |

分科：

| 科 | 非标准 CDS | 恢复率 | 主机制 |
|---|---:|---:|---|
| Virgaviridae | 101 | **96.0%** | 读通 |
| Solemoviridae | 403 | **95.5%** | 读通 + −1/+1 移码 |
| Tombusviridae | 252 | 91.7% | 读通 |
| Caulimoviridae | 128 | 90.6% | +1 移码 |
| Rhabdoviridae | 113 | 89.4% | 混合 |
| Potyviridae | 165 | 87.3% | 移码 |
| Betaflexiviridae | 112 | 85.7% | 混合 |
| Geminiviridae | 417 | 69.3% | 多重移码 / 注释不一致 |

−1 与 +1 覆盖了另外两个读框（+2 等价于 −1），机制上是完备的。剩余 13.5%
集中在 Geminiviridae，多为多重移码或注释本身与参考不一致，不是单点移码能解。

```bash
python pv_product.py --fasta g.fa --orfs orfs.tsv --ref-faa refprot.faa \
    --out products.tsv --faa products.faa [--window 160]
```

### 多重移码：自动判定已实现（`--multi`）

`multi_frameshift_product()` 用递归续切自动决定切几次框：先单点搜索，覆盖率
仍 <95% 就在比对断点附近（±24 密码子）再切一次，最多 `max_events` 次。

全库 293 条残余失败上恢复 **9 条（3.1%）**，是定长两段模型（0.7%）的 4 倍。
默认关闭：只在 `coverage < 0.95` 时触发，正确基因覆盖率≈1.0，进不了这个分支，
所以无副作用、也无额外耗时。

Geminiviridae 128 条仍为 0：其中 106 条的注释坐标/读框与蛋白不自洽，22 条蛋白
在基因组里根本不存在——不是移码次数的问题。详见 `validation/MULTISHIFT_ANALYSIS.md`。


---

## 2026-12-18 data refresh

- Reference browser (`/orfann/reference`): rebuilt from `analysis/protein_annotation/cds_annot_plant.tsv`; 22,110 proteins / 8,110 genomes / 5,851 species; dark-matter baseline 1,016 → **823 resolved (81.0%)**, remaining 193 E0. New tier `E6_bfvd` (40 proteins) comes from re-annotating the 233 residual E0 with the 2026-12-15 PVDB-merged 4-layer cascade (BFVD/HMM/CDD); low-information names were filtered.
- `static_data/product_vocab.tsv`: refreshed from MMPV-RNA `mmpv_common/data/product_vocab.tsv` (158 product IDs).
- Lite reference (`static_data/orfann_lite_ref.*`): rebuilt 2026-12-18, 15,000 refs / 29,053 CDS source pool; 40 `E6_bfvd` entries now carried in the lite table.
- Plant PVDB (`static_data/pvdb`): sequence + metadata refreshed to the 2026-12-15 PVDB-merged library — **37,994 proteins**; BLASTP DB rebuilt 2026-12-18.
- Full reference (`analysis/hyp_protein/pv_all_cds.faa`): 29,053 sequences (same sequence set; 40 canonical functions updated in `cds_annot.tsv`).
- Benchmarks: appended 2026-12-18 MMPV-RNA 42-family ORF/annotation section to `validation/BENCHMARKS.md` (`/orfann/bench`).

- **2026-12-18 HMM layers**: activated `pfamviral` (1,624 models), `profilehmm` (94 custom profiles) and `rvdbaux` (30 models) from the 2026-12-15 PVDB-merged library, wired to `pvdb-v1.0.sign2func.tsv` / `profile_models.tsv`; obsolete `virbot/rdrpcatch/rvdbp` placeholders removed from the runtime layer map.
- **Polyprotein outputs**: job downloads include `genome.fna`, `cds.ffn`, `pep.faa`, `orfs.gff3`, `genomes.gbk`, `orfs.tsv`, `map_linear.svg`, `map_circular.svg`, `report.html`, `bundle.zip`; `orfs.gff3` / `genomes.gbk` now also emit mature-peptide features (`mature_peptide` / `mat_peptide`) when `segments` has >=2 products (e.g. Potyviridae polyprotein). The linear map and gbdraw circular map both render the mature peptides as separate coloured, labelled segments (with a mature-peptide legend on the circular view).
- **Examples**: `/api/examples` now includes `NC_076243.1` (Passionfruit Vietnam virus, Potyviridae, 10,071 bp polyprotein) alongside Dahlia common mosaic virus and Mungbean yellow mosaic virus.
