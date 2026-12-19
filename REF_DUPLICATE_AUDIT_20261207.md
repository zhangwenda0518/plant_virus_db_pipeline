# Ref virus duplicate audit — 2026-12-07

Trigger: reviewer feedback on <https://39.106.101.94/reference/> — "the ref virus list has duplicates".

The complaint is valid. Three different things were being called "duplicates"; only two are
bugs. This report separates them, lists the evidence, and records the fixes applied to the
site and the downloadable data.

## TL;DR

| Layer | Count | Status |
|---|---:|---|
| Clustered reference records (`Plant_Virus_Ref.Info.tsv`) | 8,787 | parent set, kept for provenance |
| Unique molecules (md5, case/whitespace-normalised) | 8,575 | new non-redundant layer |
| Exact duplicate groups | 193 (405 records) | 212 records are redundant |
| RefSeq + GenBank pairs | 149 groups | NC_ plus the original submission |
| Cross-TaxID duplicate groups | 168 | old/new NCBI taxonomy or isolate TaxIDs |
| Groups whose members carry different species labels | 71 | annotation conflicts, aliases merged |
| Species-representative set (one per species per segment) | 7,091 | new download, 5,154 species keys |
| Live site data actually served (before fix) | 8,809 × 29 cols | stale vs local 8,787 × 35 cols |

## 1. What the reviewer saw

Two visible problems, both real:

1. **The non-segmented browser listed one row per isolate.** `table.js` only merged rows on
   the segmented page (`isGroupedView()` returned `currentIsSeg && groupByVirus`). On the
   non-segmented page the same virus appeared dozens of times:
   - *Begomovirus coheni* (TYLCV): 55 clustered records / 47 non-segmented records.
   - *Dioscorea bacilliform virus*: 49 clustered records / 34 non-segmented records.
   - *Bhendi yellow vein India virus*: 47 records.
   - 312 species had more than one non-segmented record (852 extra rows).

2. **The downloadable FASTA/TSV contains the same molecule more than once.** The pipeline
   is supposed to remove 100% identical sequences (`seqkit rmdup`), but monthly increments
   re-introduced RefSeq/GenBank pairs and re-deposited isolates. md5 of the uppercased,
   whitespace-stripped sequence finds **193 groups / 405 records / 212 redundant records**.
   The parent table already marked them (`Duplicate_Group`, `Duplicate_Of`), but the public
   files still shipped all 8,787 rows and the site did not use the flags.

There is also a deployment-drift problem: the live site serves 8,809 records with 29 columns,
while the local audited table is 8,787 records with 35 columns. The Dec-6 fixes (including
`Duplicate_Group`/`Duplicate_Of`) were never deployed, so reviewers saw the older state.

## 2. Root causes

### 2.1 Dedup key is TaxID, not species

`dedup_ref_redundancy.py` keeps one record per `(Taxid, Segment_std)` (segmented) or per
`Taxid` (non-segmented). NCBI assigns every isolate its own TaxID, so seven TYLCV isolates
become seven TaxIDs and all seven survive. This is correct for a strain-level sequence set,
but it is not a "one row per virus" reference view.

### 2.2 Monthly increments bypass the global sequence dedup

The parent set is built with seqkit + MMseqs + vclust, but `merge_to_ref.py` adds new records
per TaxID and does not re-run the global md5 pass. Result: the 193 exact-duplicate groups.
149 are RefSeq + GenBank pairs; 168 span different TaxIDs (old/new taxonomy or isolate taxa).

### 2.3 Species_ICTV carries isolate labels

`Species_ICTV` is not a clean species key. Examples: `Dioscorea bacilliform virus Cu1Da`,
`Tomato yellow leaf curl virus-[Almeria]`, `TYLCCNV-[Y322] satellite DNA beta`. Grouping by
raw `Species_ICTV` splits one species into many "viruses". `Species_Canonical` fixes most of
this, but it has its own bug (2.5).

### 2.4 Segment labels are inconsistent

815 rows have `Segment != Segment_std` (`DNA A`/`DNA-A`, `1`/`RNA1`, `Truncated RNA-3`/`RNA3`).
The older 29-column live table has no `Segment_std`, so the same segment can appear twice.

### 2.5 Canonical builder strips trailing digits

`build_species_canonical.py` used `re.sub(r"[_-]?\d+$", "", s)`. The optional separator also
removed the trailing number of official names, so `Polerovirus PEVYV1`, `PEVYV5`, `PEVYV6`
and `PEVYV10` all canonicalised to `Polerovirus PEVYV10`; the same happened to TPV1/TPV2,
CPPV1/CPPV2 and CBTV1/CBTV2. Six rows / four canonical groups are affected. The regex is
fixed in this change (requires `-`/`_` before the number), but the published canonical column
must be rebuilt with the same VMR snapshot before replacing it; do not apply a partial rerun.

### 2.6 Deployment drift

Live `/reference/data/Plant_Virus_Ref.Info.tsv` (8,809 × 29) ≠ local (8,787 × 35). Any fix
that is not deployed will not reach the reviewer.

## 2.7 Pipeline-level root cause (file:line)

This is the part the reviewer's "duplicates" trace back to; it is not one bad row.

1. **F4's "100% exact dedup" is taxon-aware, so it re-adds exact duplicates.**
   `F4_seqkit_mmseqs_rescue.py:79-89` builds the rescue trait as
   `(Taxid, Species_ICTV, Segment)`. `seqkit rmdup --by-seq` first keeps one copy,
   then `:163-179` puts every trait group back into `rescue_accessions`, and
   `:184` unions them with the kept set. If two TaxIDs/species labels share a
   100%-identical molecule, both are written back. The MMseqs stage does the same
   at `:226-247`. This is why the 193 groups exist even in a clean full rebuild;
   it is not only monthly drift.
2. **G2 keeps the whole cluster on a segment/taxonomy conflict, and keeps every
   RefSeq candidate.**
   `G2_vclust_cluster.py:311-313` does `final_keep_ids.update(pool)` when a
   segmented cluster is flagged `Category_Mix` / `Segment_Name_Mix` / tax conflict.
   The pool is the full cluster, so identical sequences inside it survive.
   Separately, `:215-228` sets `chosen_reps = refseq_candidates` (all RefSeq
   accessions in the cluster, not one), so a cluster containing several RefSeq
   copies keeps all of them.
3. **The monthly path never runs F4/G2 or any md5 gate.**
   `monthly_update.sh:102-128` does `merge_to_ref` and field repairs only.
   F4/G2 live in `run_all.sh` (full rebuild); monthly increments are merged
   record-by-record. Sequence-level dedup is simply absent from the monthly path.
4. **`merge_to_ref.py` dedups by TaxID/accession, not by sequence.**
   Existing TaxIDs: `:121-180` pick `old_best` vs `new_best` by `rank_record`
   and copy rows; no md5 comparison. New TaxIDs: `:260-312` keep the best record
   (or one per segment) under that TaxID; an identical molecule already present
   under another TaxID is accepted.
5. **V1 bypasses clustering entirely and only checks accession presence.**
   `V1_vmr_directed_collect.py:156-181` builds `ref_accs` and skips an accession
   already in Ref; `:245-260` appends new accessions/sequences directly to the
   G-cluster output. It never runs F4/G2 or any md5 comparison. The 2026-12-06
   audit measured **1,112 V1 records appended outside the clustering pass**
   (`.cache/gcluster/final.cluster.ref_info.tsv` 8,464 rows, intersection with
   the published 8,787 only 6,941). A different accession carrying the same
   molecule is therefore accepted.
6. **The existing cleanup script is TaxID-scoped.**
   `audit/dedup_ref_redundancy.py:87-106` groups `by[Taxid]` and then by
   `(Species_ICTV, Segment_std)`. Cross-TaxID duplicate groups (168 of 193) are
   outside its scope, and it is not called by `monthly_update.sh`.
7. **Segment traits use raw labels, not `Segment_std`.**
   `F4_seqkit_mmseqs_rescue.py:72` uses `clean_segment_name(row.get("Segment"))`;
   `1` and `RNA1` (or `DNA A`/`DNA-A` before normalization) are different traits,
   so identical segments are rescued as "different" records (20 of 193 groups).

## 3. Fixes implemented in the working tree

### 3.1 New non-redundant layer (no data deleted)

Script: `scripts/dedupe_ref_sequences.py`.

- Reads the parent Info + FASTA, maps versionless FASTA headers to metadata accessions.
- Groups by md5; chooses a keeper per group:
  completeness > current ICTV name (`Species_ICTV == VMR_Species`) > RefSeq > newer
  release > longer > accession.
- Merges species labels that only existed on dropped records into the keeper's
  `Virus name(s)` (168 aliases), so name search still finds them.
- Writes:
  - `docs/data/Plant_Virus_Ref.nr.Info.tsv` — 8,575 rows, 35 columns.
  - `docs/data/Plant_Virus_Ref.nr.fasta` — 8,575 records, md5-unique.
  - `docs/data/Plant_Virus_Ref.species_rep.Info.tsv` / `.fasta` — 7,091 records,
    one per `(species, Segment_std)`.
  - `docs/data/Plant_Virus_Ref.duplicates.tsv` — one row per group with keeper,
    dropped accessions, TaxIDs, species/segment conflicts and merged aliases.
  - `docs/data/Plant_Virus_Ref.nr.audit.json` — machine-readable counts.
- The parent `Plant_Virus_Ref.*` files are **not overwritten**; they remain the provenance
  layer with `Duplicate_Group` / `Duplicate_Of`.

### 3.2 Browser now groups by virus on both pages

`docs/table.js`:

- `isGroupedView()` is no longer segmented-only; "Group by virus" is visible and on by
  default on the non-segmented page too.
- Group key prefers `Species_Canonical` (with a guard for the PEVYV-style trailing-digit
  collision), falls back to `Species_ICTV`/`Species_NCBI`, and strips `[...]`/`(...)` tags.
- Members are sorted so the best-supported record (complete > current ICTV > RefSeq > newest)
  is the displayed accession and the first expanded row.
- Badges and tooltips say "records" on the non-segmented page and "seg" on the segmented page.

Result: *Begomovirus coheni* is one row (47 records), *Dioscorea bacilliform virus* is one row
(34 records), and expanding either row still shows every isolate/segment.

### 3.3 Site uses the non-redundant layer

- `table.js` source `ref` → `data/Plant_Virus_Ref.nr.Info.tsv` (cache-busted `?v=3`).
- Reference dashboard q-redirect → `nr.Info.tsv`; KPI row now shows **8,575 Sequences**.
- `dashboard_stats.json` regenerated from the NR layer: 8,575 records, 6,550 TaxIDs,
  5,189 species labels, 2,595/2,637 ICTV species covered.
- `download.html` now leads with the NR FASTA/TSV, the species-representative FASTA/TSV and
  the duplicate audit; the 8,787 clustered parent remains downloadable with a clear label.
- Updated `docs/data/DATA_VERSION`, `docs/data/NUMBERS.md`, `docs/data/Plant_Virus_Ref.audit.json`,
  `docs/numbers.html`, `docs/index.html`, `README.md`, `docs/README.md`, `scripts/site_pages.py`.

### 3.4 Canonical bug

`1.Prepare_plant_virus_pipeline/lib/build_species_canonical.py`: trailing-digit stripping now
requires an explicit `-`/`_` separator. A full canonical regeneration was tested but not
applied because the current builder version does not reproduce the existing 98.9% coverage
(the published column came from a newer/patched run). Rebuild it with the original VMR
snapshot before replacing the column.

### 3.5 Pipeline gate (prevents recurrence)

- `scripts/dedupe_ref_sequences.py --check` exits 1 when any exact duplicate exists;
  suitable for CI/monitoring.
- `monthly_update.sh` Phase 4.5b runs the gate **after V1 and before dashboard stats**,
  logs `N exact groups / M redundant records`, regenerates the NR layer, and sets
  `FAILED=1` if the gate crashes (stale NR layer must not be published silently).
- Phase 4.6 now passes `--ref "$DATA/Plant_Virus_Ref.nr.Info.tsv"` to
  `generate_dashboard_stats.py`; KPIs no longer count collapsed duplicates.
- `run_all.sh` G2c runs the same gate on the full-rebuild `G-cluster` output before
  G3/G4, and symlinks the NR/species-rep/duplicates outputs into
  `3.final-ref-virus.db/`.
- F4's rescue behaviour is now documented in-code as taxon-aware rather than
  sequence-unique; `audit/dedup_ref_redundancy.py` documents that it is TaxID-scoped
  and points to the cross-TaxID gate.
- The gate script and both pipeline scripts are deployed to the server
  (`scripts/dedupe_ref_sequences.py`, `1.Prepare_plant_virus_pipeline/monthly_update.sh`,
  `1.Prepare_plant_virus_pipeline/run_all.sh`); `--check` passes under the production
  `python3.8` and correctly reports 193 groups.

## 4. Verification

- `Plant_Virus_Ref.nr.fasta`: 8,575 headers, 8,575 distinct md5 values, 0 duplicate groups;
  header set exactly equals the 8,575 accessions in `nr.Info.tsv`.
- `Plant_Virus_Ref.species_rep.*`: 7,091 records, one per species/segment key.
- `Plant_Virus_Ref.duplicates.tsv`: 193 groups, 405 records, 212 redundant; 149 RefSeq+GenBank,
  168 cross-TaxID, 71 species conflicts, 20 segment conflicts, 168 aliases merged.
- Playwright (local static server):
  - non-segmented page: toggle visible + checked; `Begomovirus coheni` → 1 row with 47 records;
    `Dioscorea bacilliform virus` → 1 row with 34 records; expand shows the member records.
  - segmented page: `Fijivirus boryzae` → 1 row, 31 segment records; no JS errors.
  - reference dashboard: KPIs include `8,575 Sequences`, source note says
    "non-redundant representatives; 6,550 TaxIDs".
- `node --check docs/table.js` passes.
- **Production deployed 2026-12-07** (19 files; backup `/opt/backups/ref_dedup_20261207_0127.tar.gz`).
  Live readback: `/reference/data/Plant_Virus_Ref.nr.Info.tsv` 8,575 rows,
  `nr.fasta` 8,575 headers, parent 8,787 × 35, `duplicates.tsv` 193 groups.
  Live Playwright: non-segmented `Begomovirus coheni` → 1 row / 47 records; dashboard
  `8,575 Sequences`; no JS errors.

## 5. Remaining issues (not silently fixed)

1. **Deployment done, but other modules still index the parent set.** The reference site
   (`/reference/`) now serves the NR layer; `/viruspage/`, `/features/` and the structure
   modules still read `Plant_Virus_Ref.Info.tsv` / `.fasta`. That is intentional for
   provenance, but if those pages should also hide exact duplicates they need the same
   NR switch or a `Duplicate_Of = ''` filter.
2. **5 non-plant records remain** in both layers (`Plant_Scope=0`): PX942074.1 (Bos taurus),
   PX703877.1 (bat), PX941720.1 (Bos taurus), PX733330.1 (bat astrovirus), PZ726164.1
   (Homo sapiens). They are flagged but not removed; decide whether to drop them from the
   published plant reference.
3. **71 duplicate groups span different species labels.** The keeper uses the current ICTV
   name and the other labels are preserved in `Virus name(s)`; a curator should confirm the
   choice for groups where neither record has `VMR_Species` (e.g. recent MAGs such as
   PP187356/PP236417/PP828953, three names for one 1,915-nt sequence).
4. **315 non-segmented species still have multiple isolate records** in the NR layer (811
   extra records). These are distinct sequences, not exact duplicates. The browser now shows
   them as one row; `Plant_Virus_Ref.species_rep.*` is the one-per-species download.
5. **The canonical column is still the old one.** Six rows carry the PEVYV/TPV/CPPV/CBTV
   over-merge; the UI works around it with the trailing-number guard, but downstream tables
   should be rebuilt after the canonical fix is rerun.

## 6. Reproduction commands

```bash
# rebuild the non-redundant + species-representative layers
python -I scripts/dedupe_ref_sequences.py

# regenerate the reference dashboard (NR layer)
python -I docs/data/generate_dashboard_stats.py \
  --full docs/data/Plant_Virus_Full.Info.tsv \
  --ref  docs/data/Plant_Virus_Ref.nr.Info.tsv \
  -o docs/data/dashboard_stats.json

# syntax check
node --check docs/table.js
```
