# 24.orf_annotation — ORF prediction & protein annotation for plant viruses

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
python -I 24.orf_annotation/build_lite_ref.py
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
python -I 24.orf_annotation/app.py            # http://127.0.0.1:8160/
ORFANN_PORT=9000 python -I 24.orf_annotation/app.py
```

| env | default | meaning |
|---|---|---|
| `ORFANN_PORT` | `8160` | listen port |
| `ORFANN_HOST` | `127.0.0.1` | bind address |
| `ORFANN_PREFIX` | – | mount prefix (or let nginx send `X-Forwarded-Prefix`) |
| `ORFANN_BLASTDB_DIR` | – | where the BLAST db may be built |
| `ORFANN_JOBS` | `24.orf_annotation/jobs` | job storage |
| `PROTEIN_ANN_BASE` | – | base URL of the 23.protein_annotation app for cross-links |

## Routes

| route | purpose |
|---|---|
| `GET /` | submit form (paste or upload FASTA/GenBank), job list, lite-ref status |
| `POST /submit` | run prediction (+ lite annotation), 303 → `/genome/<job>` |
| `GET /genome/<key>` | OGDRAW-style linear map + sortable ORF table; `key` = job id, demo id or genome id |
| `GET /orf/<orf_id>` | ORF card: locus view, evidence, domain bars, sequence, outbound links |
| `GET /demo3` | the preloaded real run (`tests/demo3/run2`, newest `run*` wins by mtime) |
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
