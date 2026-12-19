# PVDB `end_to_end` analysis engine + job API

Deterministic, pure-Python (stdlib-only; Biopython optional) plant-virus analysis
engine and a Flask asynchronous job API. It takes a FASTA input, screens it against
the local non-redundant reference panel, predicts ORFs, builds an exploratory
neighbour-joining tree, and returns source-linked host/vector, disease/symptom,
regulatory, primer and evidence lookups from the local PlantVirusDB datasets under
`data/site/`.

Everything is computed from local files; no network calls are made.

## Files

| File | Purpose |
|---|---|
| `engine.py` | Analysis engine (library + CLI). No Flask/pandas/numpy imports. |
| `app.py` | Flask async job API (default `127.0.0.1:8073`). |
| `analyze-jobs.service` | systemd unit example (gunicorn, 1 worker + 4 threads). |
| `nginx-analyze.conf` | nginx snippet for `/analyze/api/` (merge into `plant-virus.conf`). |
| `.gitignore` | Ignores `.cache/`, `jobs/`, `__pycache__/`. |

Related generated example: `scripts/build_examples.py` -> `src/web/site/examples/` (worked
TMV example and `index.html` showcase).

## Quick start

```bash
# Engine CLI (flags only)
python tools/analyze_jobs/engine.py --fasta input.fasta --out out_dir \
    [--params '{"min_len":200,"min_containment":0.30,"kmer_k":21,"tree_top_n":5}'] \
    [--title "My analysis"] [--date 2026-12-17]

# Rebuild the worked TMV example (idempotent)
python scripts/build_examples.py

# Job API (development)
pip install flask
python tools/analyze_jobs/app.py            # http://127.0.0.1:8073/health

# Production example (see analyze-jobs.service)
gunicorn -w 1 --threads 4 --chdir tools/analyze_jobs -b 127.0.0.1:8073 app:app
```

Library API:

```python
import sys; sys.path.insert(0, "tools/analyze_jobs")
import engine
result = engine.run_analysis(
    fasta_text, params_dict, out_dir, title="",
    generated_at=None,   # optional fixed ISO timestamp (otherwise $PVDB_ANALYZE_DATE or now UTC)
)
# returns the blocks.json dict plus {"manifest": manifest_dict}; files written to out_dir
```

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PVDB_ROOT` | repo root (`tools/analyze_jobs/../..`) | Repository root; datasets read from `<root>/data/site`. |
| `PVDB_ANALYZE_CACHE` | `tools/analyze_jobs/.cache` | Panel sketch index cache directory (gitignored). |
| `PVDB_ANALYZE_JOBS` | `tools/analyze_jobs/jobs` | Per-job state/input/output directories (gitignored). |
| `PVDB_ANALYZE_PORT` | `8073` | Port for `python app.py`. |
| `PVDB_ANALYZE_DATE` | (unset) | Fixed timestamp for deterministic engine runs (also `--date` / `generated_at`). |
| `PVDB_ANALYZE_QUEUE_MAX` | `64` | Bounded in-process job queue size. |
| `PVDB_JOB_REGISTRY` | `/opt/plant_virus_db/job_registry/jobs.sqlite` | Optional `tools/pvdb_jobs.py` registry path; registry calls are skipped if neither the env var nor `/opt/plant_virus_db/job_registry` exists, and all registry errors are swallowed. |

## Parameters (validated/clamped)

| Param | Default | Range | Notes |
|---|---|---|---|
| `min_len` | `200` | `0..1000000` | Sequences shorter than this are `uncertain` with reason `too_short`. |
| `min_containment` | `0.30` | `0.0..1.0` | Below this -> `uncertain` with reason `below_containment_threshold`. |
| `max_sequences` | `20` | `1..100` | Inputs with more records than this raise `ValueError` (400 in API). Hard cap is 100 records. |
| `kmer_k` | `21` | odd `15..31` | Even values are rounded up (30 -> 31); values outside range are clamped. |
| `tree_top_n` | `5` | `1..10` | Reference hits included with the query in the NJ tree. |
| `title` | `""` | <= 200 chars | Sanitised single-line title (control characters removed). |

Invalid numeric types raise `ValueError` (API returns 400). Unknown parameter keys are
ignored. Input FASTA text is capped at 2 MB characters (2,097,152 chars).

## Engine methods and honest boundaries

- **Input parsing**: robust FASTA (CRLF/LF, blank lines, internal whitespace).
  Uppercase; `U` normalised to `T`; IUPAC nucleotide letters (`ACGTURYSWKMBDHVN`)
  accepted. A record with fewer than 50% valid nucleotide residues is rejected.
  IDs are the first whitespace token of the header; duplicate IDs get deterministic
  `_2`, `_3`, ... suffixes. Raw sequence without a header is accepted as `query_1`.
- **Screening**: scaled MinHash / FracMinHash canonical k-mer sketch against the
  reference panel, preferring `data/site/Plant_Virus_Ref.nr.fasta` when present, else
  `Plant_Virus_Ref.fasta`. Canonical k-mer = min(2-bit forward, 2-bit reverse
  complement); a 32-bit mixed hash is retained when below a fixed absolute threshold
  of 1/16 (expected ~300 hashes per 5 kb, ~2.4M hashes across the 8,567-sequence NR
  panel). Using an absolute threshold makes containment an unbiased estimator even
  for short query fragments. For a query sketch `Q` and reference sketch `R`:
  `containment = |Q ∩ R| / |Q|`, `jaccard = |Q ∩ R| / |Q ∪ R|`. Hits are ranked by
  containment desc, jaccard desc, accession asc. K-mers containing non-ACGT bases are
  skipped. **This is a fast similarity heuristic, not a diagnostic test.** The top
  `tree_top_n+5` hits are reported; top 20 go to `closest_hits.tsv`.
  The panel index is cached under `$PVDB_ANALYZE_CACHE/panel_index_<k>_<mtime>.json`
  (compact JSON, ~24 MB; first build ~15 s, cached load <1 s; regenerated on k or
  panel mtime change).
- **Optional aligned identity**: if Biopython is importable and both the query and
  best-hit reference sequence are <= 20 kb, a local pairwise alignment
  (`Bio.Align.PairwiseAligner`, match 2 / mismatch -1 / gap open -5 / extend -1) is
  run for the primary sequence's best hit. `aligned_identity_pct = identities /
  (identities + mismatches + gap columns) * 100`. If unavailable or skipped the field
  is `null` (and empty in `summary.tsv`). Other top hits have `null` identity.
- **Classification / confidence**: length < `min_len` -> `uncertain/too_short`;
  otherwise best containment < `min_containment` (or no k-mer sketch) ->
  `uncertain/below_containment_threshold`; else `classified`. Confidence for
  classified sequences: `high` if containment >= 0.8 or aligned identity >= 95,
  `medium` if containment >= 0.5, else `low`. Uncertain sequences have confidence
  `low`; `best_hit` is still included as a suggestion. Best similarity hit is not a
  diagnosis.
- **Annotation**: six-frame ORF prediction on the query nucleotide sequence: ATG
  start only, TAA/TAG/TGA stops, standard genetic code, minimum ORF length 100 nt,
  both strands. Within a frame the first ATG opens an ORF to the next in-frame stop;
  an ORF reaching the sequence end without a stop is reported as partial. Sorted by
  length desc, start asc, strand asc; `orf_id` = `q_ORF1...`; top 50 rows per
  sequence in block/`orfs.tsv`, `n_orfs` is the total count. `protein_preview` is the
  first 20 translated residues. No homology/domain annotation is performed.
- **Host/vector**: hosts from `data/site/virus_host_full.json` pairs matching
  `pair[0]` to `species_ictv` or `species_ncbi` (case-insensitive), aggregated by
  host name, top 20 by count desc/name asc `{name, count, source}`; `n_hosts` is the
  number of distinct matched hosts. Transmission evidence from
  `data/site/relation_evidence.json` (`viruses[species_ictv]`, fallback
  case-insensitive/stripped key or NCBI name): `vectors`, `relation_hosts`, and
  `transmission` items `{host, vector, mode, evidence_doi}` (`h`, `vec`, `t`,
  `dois[0]`), up to 20. Missing rows are reported honestly as empty/zero.
- **Symptoms**: `data/site/disease_layers_index.json` `virus_index` lookup using the
  lowercase-alphanumeric key of `species_ictv` first, then `species_ncbi`, then
  `name_map`, then a case-insensitive value scan for exact `ictv`/`name`. Up to 20
  diseases `{id, name, symptoms:[label_en...], evidence_status}`; `photo_count`,
  `control_count`, `regulatory_count` from the matched entry's `counts`;
  `n_diseases` from its disease list.
- **Quarantine**: `data/site/virus_regulatory_status.json` rows where
  `virus_ictv_name` equals `species_ictv` (case-insensitive). Only if none match,
  fallback to case-insensitive / normalised-alphanumeric equality of
  `virus_name_raw` or `virus_ictv_name` against `species_ictv`/`species_ncbi`.
  Deduped by `(iso3, status_group, status_raw)`, sorted by iso3/status_group/
  status_raw/status_id, up to 25 rows `{iso3, name, status_group, status_raw,
  coverage, source_url}` plus `n_rows`, `n_jurisdictions`, `jurisdictions`. Note:
  status varies by jurisdiction and edition; consult the official source; a missing
  row means "not curated", not "not regulated".
- **Primers**: streams `data/site/primers/primer_reference.tsv` once per run and
  matches its `Species` column (case-insensitive, accent-normalised, alnum-only)
  against `species_ictv`, `species_ncbi`, `species_canonical` and aliases from
  `data/site/virus_aliases.json` (alias targets pointing to the canonical species
  index are expanded). Reports `species_key` (matched raw Species value), `n_rows`
  (matching table rows), `n_pairs` (unique `(Type, Fwd_Seq, Rev_Seq)`), and top 10
  unique rows `{type, fwd, rev, pair_id}`. Zero rows is reported as 0 with an honest
  note listing checked labels; source `validation_status` is `not_in_release`.
- **Phylogeny**: neighbour-joining in pure Python on k-mer Jaccard distance
  `d = 1 - jaccard` clipped to `[0,1]` between the query and its top `tree_top_n`
  reference hits (up to `n = 1 + tree_top_n` tips; n=2 -> `(q,ref);`, n=1 ->
  `q;`). Distances use the query/reference sketches. Tip names are sanitised:
  `query_<id>` / `ref_<accession>` (colons replaced by `_` because `:` is reserved
  in Newick). Negative NJ limb lengths are clamped to 0; lengths formatted `%.5f`.
  Exploratory only: no substitution model, alignment, or bootstrap.
- **Evidence**: `data/site/evidence.json` records with strict case-insensitive
  species equality to `species_ictv` or `species_ncbi`; if none, `records: []` and
  `count: 0` (no fuzzy fallback). Always includes `sources`: one entry per layer
  actually consulted `{layer, dataset, version, url, n}` where `n` is the number of
  records matched/consulted from that layer (`screening_panel` = panel size). Note:
  evidence records are source-linked candidates; check `review_status`; empty does
  not mean absence.

## Output files (engine `out_dir`)

- `summary.tsv` - one row per input sequence; columns:
  `query_id, length, status, reason, confidence, best_accession, species_ictv,
  species_ncbi, family, genus, kmer_containment, aligned_identity_pct, n_orfs,
  n_hosts, n_vectors, n_diseases, n_regulatory_rows, n_primers, n_evidence_records,
  title`. Values sanitised (no tabs/newlines). `kmer_containment` `%.4f`,
  `aligned_identity_pct` `%.2f` or empty.
- `blocks.json` - UTF-8 JSON (keys sorted, indent 2) with `schema` (`pvdb-analyze/1`),
  `engine_version`, `generated`, `data_version`, `title`, `primary_query_id`,
  `params`, `summary` (`n_sequences, n_classified, n_uncertain, total_nt,
  primary_query_id, rows`), `sequences` (mini classification per input sequence),
  `blocks` (`classification, identity, annotation, host_vector, symptoms,
  quarantine, primers, phylogeny, evidence`), and top-level `sources`.
  Blocks describe the primary = first input sequence. For uncertain sequences the
  species columns and lookup counts in `summary.rows` describe the best-hit
  suggestion only; `status` governs interpretation.
- `closest_hits.tsv` - primary sequence's top 20 screening hits; columns:
  `query_id, rank, accession, species_ictv, species_ncbi, family, genus,
  containment, jaccard, aligned_identity_pct, length`.
- `orfs.tsv` - top 50 ORFs per input sequence; columns:
  `query_id, orf_id, strand, start, end, length_nt, length_aa, protein_preview`.
  `start`/`end` are 1-based inclusive coordinates on the input sequence.
- `tree.newick` - exploratory NJ Newick string (single line, ends with `;`).
- `manifest.json` - `schema` (`pvdb-analyze-manifest/1`), `engine_version`,
  `generated_at`, `data_version`, `input` (`title, n_sequences, total_nt, sha256`),
  `params`, `files` (relative path -> `{bytes, sha256}` for every other output file),
  `datasets` (`[{path, role, version}]`), `method_notes`.
- `README.txt` - self-describing plain-text description of all files, columns, trees,
  methods and boundaries.
- `uncertain/reasons.json` - always written; `{seq_id: {reason, best_containment,
  best_accession}}` for uncertain sequences (`{}` when none).
- `uncertain/unclassified.fasta` - uncertain sequences wrapped at 70 nt; present only
  when at least one sequence is uncertain.
- `uncertain/README.txt` - always written; notes on reason codes and files.

Determinism: same input, params and timestamp -> byte-identical `summary.tsv`,
`blocks.json`, `closest_hits.tsv`, `orfs.tsv`, `tree.newick`, `README.txt`,
`uncertain/*` and `manifest.json`. `build_examples.py` passes a fixed
`generated_at` (`--date`, default `2026-12-17` -> `2026-12-17T00:00:00Z`), so
regeneration is stable. Normal API jobs use the current UTC time.

## Flask API contract

Nginx maps `/analyze/api/` to this service root (`proxy_pass http://127.0.0.1:8073/;`),
so routes below are served without the `/analyze/api` prefix. All JSON responses set
`Cache-Control: no-store`.

### `POST /jobs`

Accepts JSON `{"fasta": "...", "params": {...}, "title": "..."}` (body <= 2.5 MB) or
multipart/form-data with a `files` (also `file`/`fasta_file`) FASTA upload or a
`fasta` form field; optional `params` (JSON string) and `title` form fields.

Validation: body size, non-empty fasta string, `params` object, engine param
normalisation, FASTA parse (valid residues, record count, 2 MB text cap). Invalid ->
`400 {"ok": false, "error": "..."}`. Queue full -> `503 {"ok": false, "error":
"queue_full"}`.

Success `202`:

```json
{
  "ok": true,
  "job_id": "anl_YYYYMMDD_HHMMSS_<8 hex>",
  "status": "queued",
  "status_url": "/analyze/api/jobs/<id>",
  "result_url": "/analyze/api/jobs/<id>/result",
  "download_url": "/analyze/api/jobs/<id>/download.zip",
  "result_page": "/analyze/?jobID=<id>"
}
```

Job IDs match `^[A-Za-z0-9_-]{6,64}$`; path-unsafe or malformed IDs return `400
{"ok": false, "error": "invalid_job_id"}`.

### `GET /jobs/<id>`

`200`:

```json
{
  "ok": true, "job_id": "...", "status": "queued|running|complete|error",
  "progress": 0, "stage": "queued", "message": "...", "title": "",
  "created": "ISO UTC", "finished": "ISO UTC or ''",
  "result_url": "/analyze/api/jobs/<id>/result",
  "download_url": "/analyze/api/jobs/<id>/download.zip",
  "result_page": "/analyze/?jobID=<id>",
  "params": {"min_len": 200, "min_containment": 0.3, "max_sequences": 20,
             "kmer_k": 21, "tree_top_n": 5, "title": ""}
}
```

Progress stages: queued 0 -> running 10 (starting) / 20 (analyzing) -> 90
(finalizing) -> complete 100 (done). Engine errors -> `status: "error"`, `message`
truncated to 500 chars. Missing job -> `404 {"ok": false, "error": "not_found"}`.

### `GET /jobs/<id>/result`

If complete: `200` merged result JSON:
`{ok: true, job_id, status: "complete", schema, engine_version, generated,
data_version, title, primary_query_id, params, summary, sequences, blocks, sources,
manifest}`. Not complete (queued/running/error): `409 {"ok": false, "error":
"not_ready", "status": "<status>"}`. Missing job -> 404.

### `GET /jobs/<id>/files/<path:name>`

Serves whitelisted files inside the job's output directory only: top-level
`summary.tsv`, `blocks.json`, `closest_hits.tsv`, `orfs.tsv`, `tree.newick`,
`manifest.json`, `README.txt`, and `uncertain/{reasons.json, README.txt,
unclassified.fasta}`. `..`, absolute paths and anything else -> `404 {"ok": false,
"error": "not_found"}`. JSON as `application/json; charset=utf-8`, others
`text/plain; charset=utf-8`, with `X-Content-Type-Options: nosniff`.

### `GET /jobs/<id>/download.zip`

If complete: zip of the output directory, `Content-Disposition: attachment;
filename="pvdb_analyze_<id>.zip"`, `application/zip`. Not complete -> 409
`{"ok": false, "error": "not_ready", "status": "<status>"}`. Missing job -> 404.

### `GET /health`

`200 {"ok": true, "service": "pvdb-analyze", "version": "1.0.0", "queued": 0,
"running": 0}`.

### `GET /queue`

Small local view: `200 {"ok": true, "queue": [{"job_id", "title", "status",
"created"}...], "totals": {"queued": 0, "running": 0}}`. The global Task Center
reads the platform registry (`tools/pvdb_jobs.py`, service `"analyze"`), which this
service updates (best-effort) on submit and every status change.

## Deploy / run notes

- **Development**: `python tools/analyze_jobs/app.py` binds `127.0.0.1:8073`.
- **Production**: use `analyze-jobs.service` (adjust paths to the server layout:
  `/opt/miniconda3/bin/gunicorn`, `--chdir tools/analyze_jobs`). Keep exactly **one**
  gunicorn worker (`-w 1 --threads 4`): the bounded queue and daemon worker thread
  are in-process. State is on disk under `PVDB_ANALYZE_JOBS/<job_id>/state.json`;
  jobs left `queued`/`running` when the process restarts are not auto-resumed.
- **nginx**: merge `nginx-analyze.conf` into `plant-virus.conf` (the coordinator
  wires this and the `/analyze/` frontend page). It requires the existing
  `limit_req_zone ... zone=pvdb_api` definition and sets `client_max_body_size 3m`.
- **Dependencies**: Flask only for `app.py`; `engine.py` uses the Python standard
  library. Biopython is optional (enables `aligned_identity_pct`).
- **Cache**: `$PVDB_ANALYZE_CACHE` is regenerable and gitignored; a fresh cache is
  built automatically on first analysis (~15 s for the NR panel at k=21). Do not
  commit it. `PVDB_ANALYZE_JOBS` is also gitignored.
- **Retention**: job directories are kept indefinitely by this service. For cleanup,
  prune terminal job directories older than N days, e.g. `find "$PVDB_ANALYZE_JOBS"
  -mindepth 1 -maxdepth 1 -type d -mtime +7 -exec rm -rf {} +`, and optionally call
  `pvdb_jobs.cleanup(days=7)` for registry rows. Active (`queued`/`running`) jobs
  should never be pruned.
- **Tests**: `python -m pytest tests/test_analyze_engine.py -q` (engine tests do not
  need Flask; API tests use Flask's test client with a temporary jobs dir). Run
  `python scripts/build_examples.py` first to warm the panel index cache.
