# INGEST — AUTO-INGEST (自动收录) for newly discovered viral proteins

Module: `src/db_builder/orf_annotation` · files: `ingest.py`, `promote_cli.py`,
`templates/submissions.html`, routes appended at the end of `app.py`
(`app.py.bak_ingest` is the pre-change copy) · deployed as part of `orfann.service`.

```
upload ──► job dir ──► collect_job()  ──► submissions.tsv        (status=pending)
                          │                      │
                     novelty score          auto_triage()  ──► accepted / rejected
                                                 │
                                          promote()  ──► submissions_promoted.tsv (+ .faa)
                                                 │
                                    monthly H4 rebuild ──► cds_annot.tsv
```

The last arrow is the only way a new protein reaches the trusted canonical DB,
and it is owned by the monthly rebuild, not by this module.

---

## 1. Why quarantine

`validation/FUNC_PRECISION.md` audited the transfer cascade that names the CDS in
`analysis/protein_annotation/cds_annot.tsv` on a 50-row panel of cascade-called
rows:

| measure | value |
|---|---|
| strict accuracy (correct / all 50) | **74.0 %** |
| precision excluding unsure (n = 40) | 92.5 % |
| uncertain — only the cluster/sibling string supports the call | **20.0 %** |
| wrong | 6.0 % |
| `species_sibling` source alone (n = 3) | 0 correct, 2 uncertain, 1 wrong |

By evidence basis the pattern is blunt: `homolog+domain` 21/21 correct,
`domain_fam` 10/10, `homolog` 3/3 — but `transfer_only` 0/4 and `none` 0/4, i.e.
**a cluster-only call carries no verified gene identity**. `NOTES_B.md` shows the
canonical DB is 94.2 % named overall (99.0 % inside the 42-family baseline) and
that 1,291 conflicts are already flagged, 1,226 of them cluster-only.

A silent auto-merge of uploaded proteins would therefore do three bad things at
once:

1. **Inject unverified labels into the 97.5 %-named reference core.** A new
   genome's predicted ORF is named by whatever it happens to hit; if that hit is
   a cluster propagation, the error rate is the 20 % "uncertain" band above,
   with no reviewer in the loop.
2. **Be irreversible in practice.** `cds_annot.tsv` feeds families, genus
   resolution, RAG facts, structure pages and every downstream cache. Removing a
   wrong row later means re-running the whole cascade and invalidating those
   artefacts — far more expensive than a review click now.
3. **Destroy the meaning of "canonical".** Downstream code treats the table as
   ground truth. If it can also contain unreviewed uploads, no consumer can tell
   the difference, and the 92.5 % precision figure stops describing the file.

So the design is: **quarantine everything, score novelty mechanically, accept
only the narrow intersection where all evidence lines up, and require an
explicit promotion step to leave the quarantine.** The cost is a review queue;
the benefit is that `cds_annot.tsv` keeps a defensible provenance for every row.

---

## 2. Schema

### `analysis/protein_annotation/submissions.tsv` (quarantine, append-only)

| column | meaning |
|---|---|
| `submission_id` | `s` + first 16 hex of `sha256(protein)` — stable across re-uploads |
| `status` | `pending` · `accepted` · `rejected` · `promoted` |
| `novelty` | `novel` · `divergent` · `known` · `unknown` (rules in §3) |
| `job_id` | job directory name (`jYYYYMMDD_HHMMSS_xxxxxx`) |
| `genome`, `orf_id` | as in `orfs_annotated.tsv` |
| `aa_len` | cleaned protein length (terminal `*` removed) |
| `protein_seq_hash` | same hash as in `submission_id`; the dedup key |
| `canonical_function`, `function_source`, `function_confidence`, `domains` | copied from the job row |
| `diamond_ref`, `diamond_pid` | refprot evidence as written by the job (may be empty) |
| `evidence_note` | novelty rationale, then ` \| ` + the triage/promotion decision |
| `submitted_at` | job `meta.json` `created` (fallback: now) |
| `reviewed_by`, `reviewed_at` | `auto_triage`, `promote_cli`, or the caller IP |
| `promoted_family` | reserved for the monthly rebuild; empty here |
| `note` | free text (manual reject reason, promotion note) |

`analysis/protein_annotation/submissions.faa` holds the sequences keyed by
`submission_id`. It is a **sidecar, not a column**, on purpose: job directories
are pruned (`MAX_JOBS_KEPT = 60` in `app.py`), so a promoted row must still carry
its sequence after the job that produced it is gone.

### `analysis/protein_annotation/submissions_promoted.tsv` (hand-off)

The same columns **minus `reviewed_by` / `reviewed_at`**, with `status=promoted`.
`submissions_promoted.faa` holds the promoted sequences. This pair is the
contract with the monthly rebuild; it is append-only and never rewritten by the
monthly job.

### Idempotence and locking

* Dedup is by `protein_seq_hash` across **all** statuses: re-uploading a genome
  does not resurrect a protein a human rejected.
* Every write is a full read-modify-write of the small TSV, serialised by an
  in-process `threading.RLock`, written to `*.tmp` and `os.replace`d (atomic on
  the same filesystem).
* No file lock is used because `orfann.service` runs **one** gunicorn worker
  (`-w 1 --threads 4`). If the worker count is ever raised, add `fcntl.flock`
  around `_write_table()`; the CLI and the web process would otherwise race.

---

## 3. Novelty rules (what "new" means here)

Two independent references, in this order:

**A. Our own canonical DB — `analysis/protein_annotation/cds_annot.tsv` (29,038 rows)**

| check | data | verdict |
|---|---|---|
| exact key | `orf_id`, `genome + "|" + naming_ref`, `genome + "|" + orf_id`, or a GenBank `protein_id` found in `protein_id` | `known` (reason names the key) |
| exact sequence | `sha256` of the protein found in `pv_all_cds.faa` (29,053 proteins; falls back to the lite FASTA when the file is absent) | `known` (reason names the key) |
| near-duplicate | real `blastp` against `static_data/lite_blast` (15,000-protein subsample of the same CDS), best hit **≥ 90 % identity over ≥ 80 % query coverage** | `known` |

**B. The 712k representative set — `refprot`, already searched on the compute box**

| `diamond_pid` | verdict |
|---|---|
| ≥ 40 % | `known` |
| 30 – 40 % | `divergent` (same fold family, new protein) |
| present and < 30 % | `novel` |
| **empty** (`diamond_ref`/`diamond_pid` blank) | `unknown` — novelty cannot be certified |

The refprot search is deliberately **not** repeated here. `run_pipeline.sh` runs
it on the compute box (`success`, `nice -n 10`) and writes `diamond_ref` /
`diamond_pid` into `orfs_annotated.tsv`. A web upload is annotated only against
the lite reference, so its rows are all `unknown` — which is the intended
behaviour: a lite-only job can collect, but nothing in it can auto-accept.

Decision precedence is `known` > `unknown` > `divergent` > `novel`: a positive
"I am already in the DB" always wins, and missing refprot evidence never
masquerades as novelty.

---

## 4. Triage policy (`auto_triage`)

Runs over every `pending` row after each collection (and from cron via the CLI).

```
if novelty == known                       -> rejected   (already in the canonical DB)
elif novelty == novel
     and function_source in {homology, domain, consensus_cluster}
     and function_confidence == high
     and aa_len >= 100
     and artifact_guard == ""             -> accepted
else                                      -> stays pending
```

`artifact_guard` returns a `;`-joined list and is non-empty when any of:

| signal | rule | why |
|---|---|---|
| `internal_stop` | `*` inside the cleaned protein | frame shift / bad join — not a real protein |
| `short_protein` | `< 100 aa` | the app's own prediction floor; below it ORFs are noise |
| `low_complexity` | top-3 residues > 70 % **or** homopolymer ≥ 25 | junk ORF in a repeat region |
| `uninformative_label` | label matches `hypothetical/unknown/uncharacterized/putative protein/UPF…` | the label carries no gene identity (mirrors `build_canonical.py:106`) |
| `cross_kingdom` | name matches `ARTIFACT_RE` (gpcr, dynein, calpain, …) | known bacterial/host contamination signature from `FIXES_E.md` |

Every decision appends `auto_accept: …` / `pending: novelty=unknown; aa_len=…` /
`auto_reject: novelty=known …` to `evidence_note`, and sets
`reviewed_by=auto_triage`, so the table itself records why a row moved.

Note what is **not** accepted automatically even though it is novel:
`divergent` (30–40 % id), `unknown` (no refprot evidence), anything named only by
`verbatim`/`reference`/`species_sibling`, any `medium`/`low` confidence, and any
row with an artefact signal. These are the rows where `FUNC_PRECISION.md` says
the cascade is unreliable; they wait for a human.

---

## 5. Reviewing and promoting

Web (`/submissions`, linked from the nav and from every job's genome page):

* filter by `status` and `novelty`; the table shows the novelty rationale;
* tick rows → **Promote selected / 收录选中** or **Reject selected / 拒绝选中**
  (a reason can be typed in the same toolbar);
* both buttons POST with `confirm=yes`; the JSON endpoints reject any promotion
  without it.

CLI (`promote_cli.py`, `python3.8`, no third-party deps):

```bash
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/orf_annotation

python3.8 promote_cli.py stats                                    # counts
python3.8 promote_cli.py list --status pending --novelty novel    # the shortlist
python3.8 promote_cli.py collect --job j20261101_120000_ab12cd    # quarantine a job
python3.8 promote_cli.py triage                                   # re-apply policy
python3.8 promote_cli.py promote --novelty novel --status accepted # bulk by class
python3.8 promote_cli.py promote --id s1a2b3c4d5e6f --dry-run      # what would happen
python3.8 promote_cli.py reject --id s1a2b3c4d5e6f --reason "host RdRp contaminant"
```

`promote` refuses `rejected` rows unless `--allow-rejected` is passed, and is
idempotent (`already_promoted`). A promotion sets `status=promoted`,
`reviewed_by`, `reviewed_at` in `submissions.tsv` and appends the row to
`submissions_promoted.tsv`, where the approval trail is carried in `note` as
`promoted by <who> at <when>` (that file has no review columns by design).

---

## 6. Monthly hand-off

`cds_annot.tsv` is **never** written by this module. The monthly rebuild (H4)
reads `submissions_promoted.tsv` as one more input and is responsible for:

1. assigning `family_id` / `family_size` / `family_consensus` and
   `promoted_family` for the new proteins;
2. running the same naming + conflict cascade as for any other CDS;
3. deciding whether the promoted protein becomes `in_42fam`, gets an evidence
   tier, and where it sits in the genus/family tables.

Because promotion already records who approved the row and when, the rebuild can
treat the promoted file as trusted input with provenance; it does not need to
re-audit novelty, only to annotate. Once a monthly rebuild has ingested a row,
the row stays in both files (append-only); the rebuild's own bookkeeping decides
what to do with repeats, and `protein_seq_hash` makes that trivial.

---

## 7. Routes added to `app.py`

| route | method | behaviour |
|---|---|---|
| `/api/job/<job_id>/collect` | POST | `collect_job()` + `auto_triage()`; JSON `{job, dry_run, collect:{n_rows,n_qualifying,n_new,n_duplicate,novelty{lite_blast,submission_ids}}, triage:{auto_accepted,auto_rejected,still_pending}}`. `?dry_run=1` computes without writing; `?triage=0` skips triage. 404 for an unknown job. |
| `/submissions` | GET | review table, filters `status` (default `pending`, `all` for everything) and `novelty` |
| `/api/submissions` | GET | JSON `{total, returned, offset, limit, summary{status,novelty}, rows[]}` |
| `/api/submissions/<sid>/promote` | POST | requires `confirm=yes`; 400 otherwise |
| `/api/submissions/<sid>/reject` | POST | requires `confirm=yes`; optional `reason` |
| `/api/submissions/promote` | POST | bulk, `ids` as repeated fields / comma list / JSON array |
| `/api/submissions/reject` | POST | bulk, same body |

The genome page of an uploaded job gains **Collect proteins → 收录** (a POST form
with `confirm=yes`), and the top nav gains **Submissions / 收录**. The 19-column
ORF contract (`ORF_COLS` + `is_gene_call` + `call_reason`) is untouched; every
addition is a new route or a new template.

Submitter address is recorded in `evidence_note` from `X-Real-IP`, else the first
`X-Forwarded-For` hop, else the socket peer. It is advisory only: `X-Forwarded-For`
is client-editable, so it is evidence, never authorisation.

---

## 8. Known limits

* **Lite-only jobs are always `unknown`.** Until a job is re-run through
  `run_pipeline.sh` on the build server, its proteins cannot auto-accept. That is
  the design (§3), not a bug; the fix is to collect such a job from the pipeline
  output directory instead, which carries `diamond_ref`/`diamond_pid`.
* **`novel` means "no hit ≥ 30–40 % id", not "no homolog anywhere".** The refprot
  set is representative, not exhaustive; a distant homolog below 30 % id is
  still `novel` by this definition and will be reviewed like any other.
* **`species_sibling` is not an accepted source.** `FUNC_PRECISION.md` scored it
  0/3 correct; those rows always need a human.
* **One writer assumption.** See §2 for the `fcntl.flock` note if the worker
  count changes.
* **The lite BLAST keeps no identity floor.** Hits down to ~20 % id are reported
  so the evidence note can say what the nearest neighbour was; the 90/80 gate is
  applied in `classify_novelty()`, not in the parser.
* **Promoted rows are not validated biology.** Promotion records a human (or a
  policy) decision; the monthly cascade still has to name the protein and decide
  its family.

---

## 9. Verified on production (2026-11-01)

Service `orfann.service` on `39.106.101.94` (`gunicorn -w 1 --threads 4`, port
8160, nginx `/orfann/`), `/usr/bin/python3.8`:

* `j20261101_024645_24c5ca` — NC_001841 SPFMV uploaded through `POST /api/submit`;
  101 ORFs, 97 gene calls, 97 collected, **all `known`** (exact-sequence and
  near-duplicate against our own CDS), 97 auto-rejected. Nothing entered the
  canonical DB (its `cds_annot.tsv` md5 unchanged).
* `j20261101_999900_noveltest` — synthetic fixture (mutated real proteins +
  pipeline-style `diamond_pid`): 6 rows → novelty `novel 3 / divergent 1 /
  known 1 / unknown 1`; triage `accepted 1, rejected 1, pending 1`, with the
  remaining `novel` row held back by `artifact_guard=uninformative_label`.
* 3 rows promoted (2 through the web endpoints with `confirm=yes`, 1 through
  `promote_cli.py` with `--reviewer monthly-h4`); `submissions_promoted.tsv` has
  18 columns and its own FASTA. `pending` stayed non-empty (1 row), i.e. the
  queue behaves as designed.

---

## 10. Files touched on deploy

```
src/db_builder/orf_annotation/ingest.py            new
src/db_builder/orf_annotation/promote_cli.py       new
src/db_builder/orf_annotation/app.py               +7 routes (backup: app.py.bak_ingest)
src/db_builder/orf_annotation/templates/submissions.html   new
src/db_builder/orf_annotation/templates/base.html          +1 nav item
src/db_builder/orf_annotation/templates/genome.html        +1 collect button (jobs only)
src/db_builder/orf_annotation/static/style.css             +auto-ingest block
analysis/protein_annotation/submissions.tsv          created on first collect
analysis/protein_annotation/submissions.faa          created on first collect
analysis/protein_annotation/submissions_promoted.tsv created on first promote
analysis/protein_annotation/submissions_promoted.faa created on first promote
```
