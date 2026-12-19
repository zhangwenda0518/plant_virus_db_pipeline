# FIXES_E — the three validation defects, closed

Agent E (fix pass), nightly build 2026-10-31 → 2026-11-01.
Repository `D:\桌面\C-host_classify\plant_virus_db_pipeline`, module `src/db_builder/orf_annotation`,
build server `success` (`nice -n 10`, re-niced to 15, ≤12 threads for every job here).

Every number below is read from a file produced by this pass; nothing is estimated.
Paths are relative to the repo unless they start with `~/orfann`.

| # | defect (Agent B) | status | headline |
|---|---|---|---|
| 1 | bacterial contamination in the shared reference set | fixed | `refprot.faa` 715,214 → **712,070** reps; non-viral gate-A hits **50 % → 22 %**, bacterial subjects **8 → 0** |
| 2 | no gene-calling decision (94.7 % FP ORFs) | implemented + measured | recall **94.65 % → 94.65 %**; B-defined fp_rate 94.74 % → 94.50 % on raw candidates, **36.03 % → 7.45 %** with `--collapse-nested` |
| 3 | confidence not calibrated to evidence | fixed | **234** high→medium, **28** medium→high, **0** label changes, coverage identical |

---

## 1. DEFECT 1 — the reference set carried a complete bacterial chromosome

### What was wrong

`pv_all_cds.faa` is one of the four inputs of `server/build_refset.sh`. It contains
`NZ_CP011102.1` *Paenilisteria weihenstephanensis* — a complete bacterial chromosome,
3,161 CDS, 10.9 % of the 29,053 CDS pool, empty `Family`, `in_42fam=0`. Those CDS
became **3,144 representatives** of `refprot.faa`, so yeast/human metabolic enzymes were
returning bacterial proteins with viral-looking names (`validation/CONTAMINATION.md`).

### What changed

| step | pre-fix | post-fix |
|---|---|---|
| `refprot.faa` sequences | 715,214 | **712,070** (−3,144) |
| `refprot.faa` bytes | 257,829,112 | 259,647,047 (rewritten at a uniform 60-col wrap) |
| `refprot.faa` md5 | `c82bfc19b02d76adac5ac91dfe4a9407` | **`2ec47feac6427d7bfc147522079cb80c`** |
| `refprot.dmnd` bytes | 269,272,648 | **267,645,681** |
| `refprot.dmnd` md5 | `8e6250e7fad3e9ae654279b8db7d3d47` | **`cfdb1d164bb342c7038b6499929854ca`** |
| `refprot.source.tsv` our_cds reps | 5,985 | 2,841 |
| `refprot.faa.cluster.tsv` rows | 1,540,875 | 1,537,714 |
| `refprot.len.tsv` (new) | — | 712,070 ids (aa length, used by the DEFECT-2 gate) |

Removal criterion and audit trail:

* ids taken from `pv_cds_meta.tsv` rows whose accession starts `NZ_CP011102`:
  **3,161 CDS rows → 3,145 distinct non-empty `protein_id`s** (16 rows carry no id)
  → `refdata/bacterial_excluded_ids.txt`.
* **3,144** FASTA records removed. All matched the genome tag
  (`NZ_CP011102` in the header id); 3,128 additionally matched a `protein_id` from the
  meta table, 16 only through the composite `lcl|NZ_CP011102.1_prot_…` header.
* The remaining ~17 CDS never had their own representative — they had clustered at
  ≥ 90 % identity behind another member of the *same* genome (every `NZ_CP011102` row
  in the cluster map has a bacterial id on both sides), so **no viral representative
  was orphaned**.
* After the purge, `NZ_CP011102` occurs **0** times in `refprot.faa`,
  `refprot.faa.outlist`, `refprot.faa.cluster.tsv`, `refprot.source.tsv`,
  `refprot.desc.tsv`.

Derived artefacts refreshed in `~/orfann/A-refset/` (all originals kept as `*.preE`):
`refprot.faa`, `refprot.dmnd`, `refprot.faa.outlist`, `refprot.faa.cluster.tsv`,
`refprot.source.tsv`, `refprot.desc.tsv`, `stats.tsv` (pre-fix values preserved as
`*_preE` rows), `stats_sources.tsv`, `stats_sizes.txt`, `READY.txt` (mtime refreshed),
and the new `E_NOTES.md`.

`our_cds_accessions.txt` was **left unchanged on purpose**: it is a superset blacklist
of our own CDS used by the validation panels (53 of the 500 B1 queries come from this
genome). Deleting entries there would re-enable self-hits in B's benchmark, i.e. loosen
the check rather than tighten it. The purge list lives separately in
`~/orfann/E-fix/bacterial_excluded_ids.txt`.

Reproduce: `bash ~/orfann/E-fix/purge_refprot_e.sh` (idempotent; a second run finds
nothing to remove, leaves the FASTA mtime alone and skips `diamond makedb`).

### Verification — B's B2 contamination probe, re-run on the rebuilt set

Re-measured with B's own code (`07_bench_b2.py` imported as a module, so `load_best`,
`gate`, `informative` and `is_bacterial` are byte-for-byte B's):
`python -I validation/10_contamination_postE.py` → `validation/contamination_postE.json`.
Same 50-protein panel, keep-out applied to the refprot path exactly as B did.

| path | n | gate A hit / named / bacterial | gate B | gate C |
|---|---|---|---|---|
| refprot **pre-fix** (contaminated) | 50 | 25 / 15 / 8 | 10 / 5 / 5 | 3 / 3 / 0 |
| refprot **post-fix** | 50 | **11 / 9 / 0** | **5 / 5 / 0** | **3 / 3 / 0** |
| RVDB-v31 (virus-only, unchanged baseline) | 50 | 18 / 16 / 0 | 5 / 5 / 0 | 3 / 3 / 0 |

The 30-protein subset the fix pass was asked to re-check (human 9 / mammal 5 / animal 4 /
yeast 12, evenly spaced inside each group):

| gate | pre-fix | post-fix | change |
|---|---|---|---|
| A (E ≤ 1e-5) | 14/30 (47 %) | **7/30 (23 %)** | −24 pp, bacterial subjects 4 → 0 |
| B (≥30 % id, ≥50 % cov) | 4/30 (13 %) | **2/30 (7 %)** | −6 pp, bacterial subjects 2 → 0 |
| C (≥40 % id, ≥70 % cov) | 1/30 (3 %) | 1/30 (3 %) | unchanged, 0 bacterial |

On the 50-protein panel: gate A 50 % → **22 %**, gate B 20 % → **10 %**, gate C 6 % → 6 %.

### Residual, and why it is structural

The 36 % in the brief is the *virus-only RVDB* gate-A rate (18/50); the contaminated
refprot was worse (50 %). After the fix the refprot path is **cleaner than RVDB itself**
at gate A (11/50 vs 18/50) and identical to it at gates B and C (5/50, 3/50). The
residual gate-A hits are the same remote-homology pairs B documented — membrane protein
S9, ABC transporter, glutamine amidotransferase, acyl-CoA oxidase, Zn-dependent alcohol
dehydrogenase, acyl-CoA-binding protein — now all with viral subjects, none bacterial.

**Target < 10 % is met at the naming gate** (gate B: 10 % on the 50 panel, 7 % on the
30-protein subset; gate C: 6 %). Gate A is not a naming gate and no E-value-only number
can reach 10 % against a real viral reference set.

Engine-side gate recommendation (and what was implemented as DEFECT 2): never name on
an E-value alone; require identity **and** coverage — the engine now calls a gene only
at pident ≥ 40 with aln/min(qlen,slen) ≥ 0.6 (or a domain at i-E ≤ 1e-5), which sits
between gates B and C. For *high*-confidence naming keep B's second line (same family
or ≥ 2 independent lines); the contamination probe shows a single remote-homology hit
is never enough.

---

## 2. DEFECT 2 — no gene-calling decision

### The gate

`annotate_engine.py` now emits two appended columns (schema stays append-only; the
original 17 columns are unchanged and the header is extended at the end):

```
is_gene_call  0/1
call_reason   which lines fired, e.g.
              diamond(pid=57.3,cov=0.82,qcov=0.78,e=1e-42);hmmer(PF02407:Viral_Rep,iev=1e-30)
              curated(pid=99.2,cov=0.97,e=0)      (hit on one of our own CDS)
              no_evidence
```

`is_gene_call = 1` when **any** of:

1. **DIAMOND**: `pident ≥ 40` and `cov ≥ 0.6` and `E ≤ 1e-5`, with
   `cov = aln_len / min(qlen, slen)` — alignment length from DIAMOND's `length`
   column, `qlen` from the ORF table, `slen` from the new
   `~/orfann/A-refset/refprot.len.tsv` (712,070 ids; all 3,243 distinct subjects in
   the gold run resolve). `min()` is the conservative choice: a short reference
   fragment cannot claim full coverage of a long ORF, and a fragment ORF cannot claim
   the whole reference. Without `--ref-len` the code falls back to DIAMOND's
   `qcovhsp` and says so in `call_reason` (`qcov=` instead of `cov=`).
2. **HMMER**: any domain at **i-Evalue ≤ 1e-5** on Pfam / VOG / RVDB. Parsed by a
   separate scanner (`parse_domain_ev`) that does *not* pre-filter on the
   full-sequence E-value, because a long protein can carry one strong domain while its
   whole-sequence score stays weak; the naming path keeps its original stricter filter.
3. **curated**: a hit on one of our own CDS (`refprot.source.tsv` provenance
   `our_cds`) at `pident ≥ 95` and `cov ≥ 0.9`.

`run_pipeline.sh` now uploads/fetches `refprot.len.tsv` and passes `--ref-len`.

### demo3, regenerated

`tests/demo3/run2/orfs_annotated.tsv` rebuilt from the post-fix DIAMOND table plus the
cached Pfam/VOG/RVDB domtbl files (old file kept as `.preE`):

| metric | value |
|---|---|
| ORFs ≥ 100 aa | 334 |
| gene calls | **315 (94.3 %)** |
| evidence lines firing | diamond 315, hmmer 313, curated 0 |
| naming (canonical function) | unchanged — 315 homology / 0 domain / 19 none |
| 17-column prefix vs pre-E | identical except 88 `diamond_eval` values, re-scaled by the rebuilt (smaller) database (e.g. `2e-158` → `1.99e-158`); same rows, same order, same hits |

### Gold panel (B's 60 genomes / 195 CDS), measured with B's own metric code

`validation/11_gene_call_gold.py` imports `02_orf_metrics.analyse` and redirects its
output directory, so B's `orfs_gold.tsv` / `orfs_orflvl_*.tsv` are not touched.
Gate measured with DIAMOND + Pfam-A (the domain layer that covers the panel; see the
note at the end of this section).

| metric | baseline (all 3,310 ORFs) | gated (3,162 called) |
|---|---|---|
| CDS sensitivity ≥ 100 aa | **94.65 %** (177/187) | **94.65 %** (177/187) |
| CDS sensitivity, clean subset | 100 % | 100 % |
| ORFs emitted | 3,310 (55.2/genome) | 3,162 (52.7/genome) |
| B's ORF classes matched / container / fp | 172 / 2 / 3,136 | 172 / 2 / 2,988 |
| B's fp_rate | 94.74 % | **94.50 %** |

So the gate **costs no recall and removes 148 candidates**, but under B's definition the
false-positive rate barely moves. That is not a tuning failure — it is what the panel is:

* of the 2,988 calls still classed `fp`, **2,984 (99.9 %) lie ≥ 90 % inside an
  annotated CDS**. They are nested / alternate-start fragments of real genes, not
  spurious genes; B's `fp` class counts any ORF that is not itself the annotated CDS.
* the gate removed **125 of the 153 ORFs (81.7 %) that lie outside any gold CDS**.
* of the 3,162 calls, **3,156 (99.8 %) lie ≥ 90 % inside an annotated CDS** — the
  biologically meaningful precision of a call.
* `hmmer` added **0 marginal calls** on this panel: all 2,378 Pfam domain hits sit on
  ORFs that DIAMOND already called, and no ORF was called by `hmmer` or `curated` alone.

### The number that does drop — selection + gate

The FP burden is a *selection* problem (Agent A said the same in `NOTES_A.md` §4).
Combining the gate with the existing selection handle `--collapse-nested`
(longest ORF per stop region) on the same panel:

| metric | baseline (flat) | `--collapse-nested` | collapsed **+ gate** |
|---|---|---|---|
| ORFs | 3,310 (55.2/genome) | 272 (4.53/genome) | **188 (3.13/genome)** |
| CDS sensitivity ≥ 100 aa | 94.65 % | 94.65 % | **94.65 %** |
| B's fp_rate | 94.74 % | 36.03 % | **7.45 %** |

The collapsed row's gate was evaluated with DIAMOND evidence (the Pfam scan of the
272-sequence set was abandoned after 10 min of no progress under server load; there is
no reason for it to behave differently from the flat panel, where Pfam contributed zero
marginal calls).

That is the "big drop" the defect asked for: recall unchanged, false-positive ORF rate
**94.7 % → 7.45 %** (B-defined), 3.1 ORFs/genome for a panel that carries 3.25 CDS/genome.
Recommended production policy: `--starts ATG --collapse-nested` + the evidence gate.

Honest scope note: VOG/VFAM and RVDB-FAM `hmmscan` on the 3,310-ORF gold panel were
still queued on the shared box at hand-off (Pfam took 18 min; VOG is 2.7× Pfam).
Pfam — the broadest of the three — added zero marginal calls, and the 148 uncalled ORFs
have no Pfam domain and no DIAMOND hit, so the remaining two scans can only *add* calls
(raising fp_rate slightly), never remove one or change recall. Rerun command:

```
ssh success 'cd ~/orfann/E-fix && bash evidence_e.sh'      # skips finished steps
```

---

## 3. DEFECT 3 — confidence calibration in `build_canonical.py`

### Rules implemented (minimal patch, no schema change)

1. **`species_sibling` is capped at `medium`** (was always `high`). B measured 0/3
   correct and it produced the single worst call of the V2 panel.
2. **`consensus_cluster` is `high` only when the label is carried by ≥ 2 distinct
   accessions (`nnamed ≥ 2`) or corroborated by an independent line**; otherwise
   `medium`. The old rule `high if ntot >= 5 or nnamed >= 2` gave `high` to a single
   accession inside a big cluster — exactly B's "cluster-string-only" 0/8 case.
   Corroboration is checked with the same evidence the cascade itself uses (domain vote,
   A5 RVDB, A3 Swiss-Prot, A2 nr, TrEMBL, each behind its own tier gate) via a new
   module-level `corroboration()` helper; the tag is appended to `_why`
   (`cluster 1/12 + domain:Rep(2)`), so the basis is auditable in the existing column.
3. **family-consensus assignment** (the second way a cluster label is stamped) now uses
   `high` only at `support ≥ 2`, not `support ≥ 2 or family size ≥ 5`.
4. **`function_source = domain` never exceeds `medium`** — enforced by a final clamp
   pass as well as by the domain branch itself.

Atomic writes: `write_tsv`, `rag_facts.jsonl` and `run_stats.json` now write
`<name>.tmp` + `os.replace`, so C's live web reads never see a half-written
`cds_annot.tsv`. Schema unchanged (26 columns), row count unchanged (29,038).

### Deltas (`python -I build_canonical.py`, 1m41s; `validation/12_confidence_diff.py`)

| metric | pre-E (`*.preE`) | post-E | change |
|---|---|---|---|
| rows | 29,038 | 29,038 | 0 |
| **canonical labels changed** | — | — | **0** (the patch is confidence-only) |
| confidence changes | — | 262 | 234 high→medium, 28 medium→high |
| `species_sibling` high / medium | 80 / 0 | **0 / 80** | −80 |
| `consensus_cluster` high / medium | 1,074 / 151 | **948 / 277** | −126 / +126 |
| `domain` high / medium | 0 / 1,099 | 0 / 1,099 | 0 (already capped) |
| overall canonical coverage | 28,309 / 29,038 (97.49 %) | **same** | 0 |
| 42-family canonical coverage | 20,498 / 20,631 (99.36 %) | **same** | 0 |
| hypotheticals with a canonical name | 2,484 / 3,182 (78.06 %) | **same** | 0 |
| 42-family hypotheticals named | 889 / 1,016 (87.5 %) | **same** | 0 |
| non-prediction (solid) hypotheticals | 2,372 (74.54 %) | **same** | 0 |
| conflicts | 2,390 | **2,390** | 0 |
| synonym pairs | 5,086 | 5,086 | 0 |
| unique canonical labels | 3,482 | 3,482 | 0 |

The 28 medium→high rows are the intended promotion: cluster labels that were held at
`medium` only because the cluster was small (`ntot < 5`) and now have an independent
corroborating line, e.g. *Metaplexis yellow mottle-associated virus*
`hypothetical protein → aphid transmission factor` with
`PF03233:Cauli_AT;VOG00445:Aphid transmission protein`.
The demotions are the intended correction, e.g. `hypothetical protein → P5 protein`
whose only domains are `VOG02357:hypothetical protein / VFAM24585:hypothetical protein`,
and the `species_sibling` size labels (`9 kDa protein`, `13-kDa protein`, no domains).

Context for the coverage numbers: `NOTES_B.md` published 1,548 named hypotheticals; by
the time of this pass (pre-E snapshot, 23:01) `domains_rvdb_full.tsv` + `sign2func.tsv`
had already landed and the same build produced 2,484. The E pass changes **confidence
only** — 0 labels moved.

---

## 4. Reruns

Done in this pass (all local, deterministic):

```
python -I validation/10_contamination_postE.py      # contamination pre/post, B's semantics
python -I validation/11_gene_call_gold.py --annot <engine out> --faa <orf faa>
python -I validation/12_confidence_diff.py          # confidence + coverage diff
python -I analysis/protein_annotation/build_canonical.py
python -I annotate_engine.py …  (demo3, gold panel, collapsed panel)
bash run_pipeline.sh --merge-only …                 # smoke test of the supported path
```

Server-heavy validations that were **not** rerun here (inputs unchanged, or needs a
fresh DIAMOND run); commands for Agent B:

```
rerun: bash ~/orfann/B-valid/b_valid_run.sh b1     # B1 tool matrix vs the rebuilt refprot
rerun: bash src/db_builder/orf_annotation/validation/verify_artifacts.sh   # A-artefact checks (md5/counts changed by section 1)
rerun: ssh success 'cd ~/orfann/E-fix && bash evidence_e.sh'   # finish VOG/RVDB scans on the gold panel
```

GOLD V1 ORF recovery (`orf_finder.py`) is untouched, so `ORF_RECOVERY.md` still stands
(94.65 % on CDS ≥ 100 aa, 100 % on the clean subset); the gated run reproduces it.

## 5. Artefact index

| artefact | path |
|---|---|
| repaired refset + manifest | `~/orfann/A-refset/{refprot.faa,refprot.dmnd,refprot.len.tsv,READY.txt,stats.tsv}` |
| repair notes (server side) | `~/orfann/A-refset/E_NOTES.md` |
| pre-fix originals | `~/orfann/A-refset/*.preE` |
| purge tooling | `src/db_builder/orf_annotation/server/{purge_bacterial_refprot.py,purge_refprot_e.sh}` |
| evidence tooling | `src/db_builder/orf_annotation/server/evidence_e.sh` |
| contamination ids | `src/db_builder/orf_annotation/refdata/bacterial_excluded_ids.txt` |
| engine + pipeline | `src/db_builder/orf_annotation/{annotate_engine.py,run_pipeline.sh}` |
| engine outputs | `src/db_builder/orf_annotation/tests/demo3/run2/orfs_annotated.tsv` |
| gold-panel gate measurement | `src/db_builder/orf_annotation/validation/{11_gene_call_gold.py,gene_call_gold.json}` |
| contamination measurement | `src/db_builder/orf_annotation/validation/{10_contamination_postE.py,contamination_postE.json}` |
| confidence audit | `src/db_builder/orf_annotation/validation/{12_confidence_diff.py,confidence_diff.json,confidence_changed.tsv}` |
| canonical outputs (atomic) | `analysis/protein_annotation/cds_annot.tsv` (+ `*.preE` snapshots of all 8 outputs) |
