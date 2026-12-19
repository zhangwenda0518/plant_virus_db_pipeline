# NOTES_C — the web layer of `src/db_builder/orf_annotation`

Nightly build 2026-11-01, Agent C (web). Complements `NOTES_A.md` (engine +
reference set) and `validation/BENCHMARKS.md` (Agent B). Nothing here was
deployed: local Flask on 127.0.0.1:8160 only, no ssh.

## 1. What was built

| artefact | role |
|---|---|
| `app.py` | Flask app (port 8160): submit, genome map, ORF card, demo, benchmarks, JSON API |
| `templates/` | `base`, `index`, `genome`, `_genome_block` (macro), `demo3`, `orf`, `bench`, `404` |
| `static/style.css`, `static/orfann.js`, `static/table.js` | layout, map/chip/row-filter behaviour, sortable tables |
| `lite_annotate.py` | offline annotation backend (BLASTP → mmseqs → none), BLAST db bootstrap |
| `build_lite_ref.py` | builds `static_data/orfann_lite_ref.{tsv,faa}` + BLAST db |
| `static_data/` | `orfann_lite_ref.tsv` (15,000 rows), `orfann_lite_ref.faa`, `LITE_REF_STATS.txt` |
| `README.md` | module readme (engines + web + contract + routes) |
| `deploy_notes_orfann.md` | systemd/nginx sketches, commented |
| `src/web/api_gateway/registry.py` | +2 datasets, +1 module label; backup `registry.py.bak_orfann` |

Conventions mirrored from `src/db_builder/protein_annotation/app.py`: `ORFANN_PORT`-style env
config, `u()` prefix-aware `url_for`, `X-Forwarded-Prefix` + `SCRIPT_NAME`,
`after_request` no-store/no-cache + `nosniff`, jinja `templates/` + `static/`,
real/sample banner pair, jinja filters (`fmt_int`), and the same sortable-table JS.

## 2. Route map

| route | method | what it does |
|---|---|---|
| `/` | GET | submit form (textarea + file), 4 options, lite-ref status, job list, API table |
| `/submit` | POST | predict (+ lite annotate), write `jobs/<id>/`, 303 → `/genome/<job>` |
| `/genome/<key>` | GET | OGDRAW-style SVG map(s) + sortable ORF table; `key` = job id, `demo3`, or genome id |
| `/orf/<orf_id>` | GET | locus SVG, evidence table, domain bars, protein, NCBI/23-module links |
| `/demo3` | GET | the preloaded real run (3 genomes, 334 ORFs) |
| `/bench` | GET | `validation/BENCHMARKS.md` → HTML + 6 parsed headline cards |
| `/fasta/<key>` | GET | genome FASTA download (used by "fill with demo genome") |
| `/job/<id>` | GET | 302 → `/genome/<id>` |
| `/healthz` | GET | status, data mode, lite backend, tool paths, engine note |
| `/api/stats` `· /api/genomes` `· /api/genome/<key>` `· /api/map/<key>` `· /api/orf/<id>` `· /api/demo3` `· /api/bench` `· /api/lite-ref` | GET | JSON mirrors |
| `/api/submit` | POST | JSON body (or form) → 201 `{job, genomes, url, annotation}` |

Query parameters on the data APIs: `set=calls|all`, `limit`, `offset`, `svg=1`.

## 3. Data contract as implemented

Read side (`read_tsv_rows` → `_merge_rows`):

* The 17 canonical columns are addressed **by name, never by position**.
* A short row is padded; a missing column becomes `""`. Unknown columns (Agent E's
  `is_gene_call`, `call_reason`, anything else) survive in `row["extra_cols"]` and
  are rendered on the ORF card (`call_reason` gets the label
  “Gene-call reason / 判定依据”, the rest show as `extra: <name>`).
* `orfs.tsv` is joined on `orf_id` to supply `frame`, `aa_len`, `nt_len`,
  `start_codon`, `stop_codon`, `complete` when the annotated table omits them.
* `is_gene_call`: the column wins when present (truthy = `1/true/yes/y/gene/called`).
  Otherwise it is **derived** as `tier not in {"", "none", "e0_unannotated",
  "unannotated", "na", "n/a", "-"}` (case-insensitive). If the column is present but
  blank, the fallback applies for that row.
* `diamond_pid` stays a string (`"91.9"`); the table sorts it numerically via
  `data-val`, the API returns it unchanged.

Write side (`run_job`): the 17 columns in the same order **plus**
`is_gene_call` and `call_reason` appended at the end — exactly the schema
`annotate_engine.py` writes after Agent E's fix pass (`is_gene_call`,
`call_reason`, appended, original 17 unchanged). Values for a web job:
`1 / lite_ref_homology` when the lite reference named the ORF, `0 / no_evidence`
otherwise; for GenBank input `1 / reference_annotation`.

Verified tolerance (unit-level, no server):

| case | input | result |
|---|---|---|
| A | 9 columns incl. `is_gene_call=1/0/true` + `selection_note` | calls `[True, False, True]`, extra column kept |
| B | 6 columns, no `is_gene_call`, tiers `E4_rvdb_homology / none / "" / E0_unannotated` | calls `[True, False, False, False]` |
| C | only `orf_id, genome` | renders, tier `""`, not a gene call |
| D | 6-column table + full `orfs.tsv` row | `frame=2`, `aa_len=130`, 130 aa protein |
| E | function strings incl. `Coat protein`, `""`, `hypothetical protein` | → `CP`, `unknown`, `unknown` |

End-to-end tolerance test (`sim_run3.py`, scratch): a copy of `run2` was written
as `run3` with the two new columns and a stricter gate (identity ≥ 95 %). Without
a restart the app resolved `run3` (newest mtime), the NC_001841.1 gene-call count
moved 241 → 215 (the column's own answer, not the tier heuristic's), the ORF card
reported `call_reason=diamond_identity_ge95`, and deleting `run3` restored 241.
`run3` was removed afterwards.

**And then it happened for real.** Agent E regenerated
`tests/demo3/run2/orfs_annotated.tsv` at **00:26:11** during this build
(581,787 → 607,010 B, 17 → 19 columns) — the promised additive change, appended in
place with no renames:

```
… naming_ref  is_gene_call  call_reason
call tallies: NC_001841.1 241/256 · NC_001983.1 20/20 · JN032736.1 54/58
19 rows call=0 with call_reason=no_evidence; the rest carry E's evidence string, e.g.
call=1 reason=diamond(pid=73.3,cov=1.02,qcov=1.00,e=0);hmmer(FAM000106:FAM000106,iev=0)
```

No code change was needed: the app picked the new file up by mtime mid-session,
read `is_gene_call` as authoritative (241/20/54 gene calls, identical to the
fallback here because both gates agree on this panel), showed `call_reason` under
“Gene-call reason / 判定依据”, and the full battery passed again afterwards
(71/71). The per-row counts are unchanged, so `/demo3` figures moved only in
bytes (926 KB → 928 KB).

## 4. Map rendering (server-side SVG, no plotting library)

`build_map_svg()` returns a string; there is no Plotly dependency in this page
(Plotly is available at `src/web/site/lib/plotly.min.js` and is *not* used — a static SVG
is smaller, prints, and needs no JS).

* Axis = full genome length with 8 tick labels and a `L bp` end label.
* Each ORF is a `<polygon>` arrow (rect when narrower than 7 px) placed above the
  axis for `+` and below for `−`; greedily packed into ≤5 lanes per strand so
  overlapping/nested ORFs stay readable; overflow draws thin at 45 % opacity.
* Colour by function class: polyprotein `#6a3d9a`, CP `#1f78b4`, MP `#33a02c`,
  Rep/RdRp `#e31a1c`, other non-structural `#ff7f00`, no evidence `#bdbdbd`.
* `<title>` per feature gives id · function · coords · strand · aa · tier; a click
  navigates to `/orf/<id>` (`static/orfann.js`).
* GenBank input adds a second track of reference CDS (`class="ref-cds"`).
* Repeats: `detect_repeats()` marks a terminal inverted repeat (revcomp match at
  k = 30/24/20) and a repeated 5' 40-mer, drawn as ticks with the k in the tooltip.
  It is a heuristic and the page says so.

The chips (`Gene calls only` / `All ORFs`) re-render the map from
`/api/map/<key>?set=…` and filter table rows client-side; without JS the page still
shows the gene-call map and the complete table.

`/orf/<orf_id>` adds `build_locus_svg()`: the genome window around the ORF with
grey neighbours and the focal arrow.

## 5. Offline vs server — what the web app can actually do

```
probe (this machine, 2026-11-01)
  blastp        C:\Program Files\NCBI\blast-BLAST_VERSION+\bin\blastp.EXE  (2.13.0+)
  makeblastdb   present
  mmseqs        absent
  diamond       absent        <- server only
  hmmsearch     absent        <- server only
```

So the submit path is: ORF prediction (stdlib, always) + BLASTP against the lite
reference (when a BLAST db or `-subject` search is possible) → and nothing else.
`mode=full` in the form is documentation: the HMM half cannot run in this process,
and the job notes say so explicitly rather than silently pretending.

The lite reference (`build_lite_ref.py`, deterministic, 4.9 s):

```
cds_rows 29038 · protein_sequences 29053 · viral_candidates 25882
non_viral_dropped 3145 (NZ_CP011102.1 — the bacterial chromosome from B.2)
ref_sequences 15000  (family exemplars 1645 · function cover 2668 · family fill 3495
                      · taxon fill 1182 · round-robin fill 6010)
taxon_families_covered 76/77 · family_function_keys_covered 2854/2854
canonical_functions_covered 1779
```

Windows detail worth keeping: BLAST's LMDB **cannot create a database under a
non-ASCII path** (`mdb_env_open: 系统找不到指定的路径` — this repo lives under
`D:\桌面\…`), so `ensure_db()` builds it in `$ORFANN_BLASTDB_DIR` →
`static_data` → `%TEMP%/orfann_lite_blast` → `%LOCALAPPDATA%/orfann_lite_blast`,
whichever is ASCII and writable, and falls back to `blastp -subject` otherwise.
Here it landed in `%TEMP%\orfann_lite_blast\lite_blast` (1.5 s to build, 1.9 s to
search 20 queries vs 5.3 s with `-subject`).

Sanity of the lite path on the demo panel: **315/334 ORFs named** — the same 315
rows the server pipeline named — with a comparable function mix
(polyprotein 236 vs 249, coat protein 17 vs 22, movement protein 10 vs 10,
P1N-PISPO 5 vs 5). It is a subsample, not a replacement: identities and E-values
differ, and the `tier` is always `E4_our_cds_homology`.

## 6. Benchmarks page

`/bench` parses `validation/BENCHMARKS.md` at request time (regexes over the
"Headline numbers" block) and renders the whole file with `markdown` if the
package is importable, else with a self-contained converter (headings, tables,
fenced code, lists, inline code/bold/links). Parsed today:

```
recovery_100aa 94.7 (177/187) · recovery_clean 100.0 · fp_rate 94.7 (3136/3310)
func_precision 92.5 · func_strict 37/10/3 · diamond_hit 99.8 · diamond_prec 88.2
contam_rvdb 18/50 · contam_ppn 36
```

The DIAMOND sentence wraps across two lines in the file (`… 99.8 % hit rate` /
`and 88.2 % name precision**`), so it needs `\s+` across the break — that was the
one regex that had to be fixed during verification. If a number cannot be parsed
the card shows `—` rather than a guess.

## 7. Verification log (all local, all real)

Server: `python -I src/db_builder/orf_annotation/app.py` with
`ORFANN_PORT=8160 PROTEIN_ANN_BASE=http://127.0.0.1:8150`, startup line
`data=real · lite-ref=blastp-db (15000 refs) · demo: src/db_builder/orf_annotation/tests/demo3/run2 · 3 genomes · 334 ORFs`.

**HTTP battery — 71 checks, 71 passed, 0 failed** (`verify_orfann.py`, run four
times: after the first build, after the schema/precision edits, and twice at the
end — the last run against Agent E's regenerated 19-column demo table). Selected
assertions:

```
/healthz 200 · status ok · data_mode real · lite blastp-db · 15000 refs
        · 3 demo genomes / 334 ORFs · Cache-Control no-store · nosniff
/            200  8.2 KB · form + 4 option selects · REAL DATA · lite backend
             · no DEMO-MISSING banner · Cache-Control no-store
/demo3       200  928 KB · 3 genome blocks · 315 <polygon> · <path class="axis">
             · 334 <tr data-call=…> · polyprotein + coat protein + Rep
/genome/NC_001841.1  200  820 KB · 241 polygons · 256 rows · chips · E4 badge
/orf/NC_001841.1_1+_118_10596  200  51 KB · locus-map + locus-focus · .seq
             · domain-track with PF00767 · NCBI protein link · 23-module link
             (PROTEIN_ANN_BASE) · evidence incl. “Gene-call reason”
/bench       200  18.5 KB · 94.7 · 100.0 · 99.8 · 88.2 · 36 · 92.5 · 4 tables
/healthz · / · /demo3 · /bench · /genome/<gid> · /api/{stats,genomes,genome,
  map,orf,demo3,bench,lite-ref}  -> all 200
/static/{style.css,orfann.js,table.js} -> 200
/api/genome/<key>?svg=1 -> 200 (776 KB, SVG inline)
/api/map/<job>?set=calls|all -> 200 (34.6 KB / 4.6 KB)
404 for /api/genome/DOES_NOT_EXIST, /api/orf/NOPE_1+_1_9, /genome/NOPE
X-Forwarded-Prefix: /orfann  -> links become /orfann/static/…, API still 200
```

Upload round-trip (the check asked for): the first Potyviridae record of
`data/site/Plant_Virus_Full.fasta` (`NC_076243.1`, 10,071 bp — streamed out by a
python generator, not grep) POSTed as a file:

```
POST /submit  ->  303 /genome/j20261101_002434_9a29c3   (16.4 s total)
94 ORFs emitted · 90 gene calls · 90 annotated
methods: 81 polyprotein · 9 coat protein · 4 none
polyprotein hit 69.2 % id (a different species of the same family)
job JSON: functions=['coat protein','polyprotein'] · /fasta/<job> returns the genome
```

GenBank round-trip (`data/data/genome_annotations/Tobamovirus fructirugosum/NC_028478.gb`,
4 CDS): 4 rows, `tier=E1_reference_annotated`, `function_source=reference`,
4 `ref-cds` rects drawn, products (movement protein / coat protein / replicase)
carried through, 0.28 s, no re-prediction.

`POST /api/submit` (JSON) → 201 with `job`, `genomes`, `url`.

Data-mtime discipline: mtimes were re-checked at the end. `orf_finder.py`
00:01:25 and `validation/BENCHMARKS.md` 23:48 were unchanged, but
`tests/demo3/run2/orfs_annotated.tsv` **did** change mid-build (00:01:02 →
00:26:11, 17 → 19 columns) when Agent E landed `is_gene_call` / `call_reason`
together with a regenerated engine (`annotate_engine.py` 00:20:02). The app had
already been written for that case: it re-resolved the table by mtime without a
restart, read the new column, and the final battery (71/71) plus the column
checks (`241/20/54` calls, `call_reason` rendered) were run **after** the change.
No `run3` exists; `tests/demo3/run2` is the demo the app serves.

## 8. Known limits / honest gaps

1. **Annotation depth.** A web job gets ORF prediction + one BLASTP pass. No
   DIAMOND, no Pfam/VOG/RVDB HMM. Function names are therefore coarser than the
   demo table's, and `tier` is always `E4_our_cds_homology` — that is stated on the
   job page, in the job notes, in `/healthz` and in `/api/stats`.
2. **Lite ref is a subsample of our own CDS**, so it can only name genes our CDS
   pool already contains; a genuinely novel protein stays unannotated rather than
   being given a nearest-neighbour guess.
3. **Domain bars are schematic.** `domains` carries `SIG:Name` without
   coordinates, so segments are equal-width; the page says so.
4. **No pagination on the HTML table** — the largest demo genome renders 256 rows
   (~818 KB of HTML). The JSON API has `limit`/`offset`.
5. **Job storage is a directory of TSVs + meta.json** under `jobs/` (gitignored,
   newest 60 kept). No queue, no auth: this is a study/mirror app bound to
   localhost.
6. `mmseqs` is absent on this machine, so that branch of `lite_annotate.py` is
   implemented but **unexecuted** — recorded here rather than claimed as tested.
7. The `mode=full` form option does not run HMMER; it only annotates the job with
   the command a user should run on the build server.
