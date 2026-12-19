# BENCHMARKS — the credibility gate for `24.orf_annotation`

Agent B (validation). Every number below is read from a file in this directory;
nothing is estimated. A cell that could not be measured is written **未执行** with
the command that would fill it.

| work item | status | artefact |
|---|---|---|
| GOLD V1 ORF recovery (60 genomes, 195 CDS) | done | `ORF_RECOVERY.md`, `orfs_gold.tsv` |
| GOLD V2 function-transfer precision (50 CDS) | done | `FUNC_PRECISION.md`, `function_precision.tsv` |
| B1 tool matrix (500 CDS, 9 paths) | done | `TOOLS_COMPARE.md`, `b1_matrix.json` |
| B2 contamination probe (50 non-viral proteins) | done | `CONTAMINATION.md`, `b2_matrix.json` |
| A artefact verification | done | `A_ARTIFACTS_VERIFY.txt` |
| **HOLD-OUT: novel-virus benchmark** (8 genera on 4 reference-set rungs, 6 genomes end to end, false-naming probe) | done | `HOLDOUT.md`, `holdout/results/`, `holdout/*.py` |

## Headline numbers

```
ORF recovery - engine (orf_finder --starts ATG, min 100 aa)
  CDS sensitivity, >=100 aa           : 94.7 %  (177/187)
  CDS sensitivity, clean subset       : 100.0 %  (176/176)   [>=100 aa, one
  boundary exactness (stop-adjusted)  : start 96.6 %, end 98.3 %, Jaccard 0.980
  false-positive ORF rate             : 94.7 %  (3136 of 3310 emitted ORFs are
                                        not annotated CDS)

  same panel, maximal-stop-free caller: sens 94.7 %, Jaccard 0.932, fp 63.3 %

Function transfer - GOLD V2 (50 blind CDS, 25 families)
  correct / uncertain / wrong         : 37 / 10 / 3  (74 % / 20 % / 6 %)
  precision excluding 'uncertain'     : 92.5 %  (40 decided)
  rows that are locus labels not roles: 24 of 50

Tool comparison - B1 (500 CDS with GenBank-derived gold labels)
  diamond verysensitive    hit  92.0 % | named  80.8 % | name precision  86.6 %
  refprot, keep-out applied hit  94.4 % | named  50.0 % | name precision  78.0 %
  hmmscan Pfam-A           hit  83.2 % | named  82.2 % | name precision  52.3 %
  hmmsearch VOG+VFAM       hit  90.4 % | named  87.6 % | name precision  62.6 %
  hmmsearch RVDB-FAM       hit  84.6 % | named  26.2 % | name precision  86.3 %
  self-like queries inside RVDB      : 249/500 (50 %) - reported de-leaked too

HOLD-OUT - what happens when the virus is NOT in the reference (HOLDOUT.md)
  see HOLDOUT.md; every figure there is rendered by holdout/h6_report.py
  from holdout/results/ (macro over 8 genera, same queries, same code):
    known virus  -> new genus:  % gene-call   90.8 % -> 16.1 %
                                class coverage 76.0 % -> 47.7 %
                                class precision 90.7 % -> 78.3 %
  whole genomes (6, end to end): 96.2 % of GenBank CDS recovered as ORFs;
    gene-called gold CDS 96.2 % (refprot as shipped) -> 88.5 % (-90 % rel.)
    -> 3.8 % (-30 % rel.); offline lite reference 96.2 % -> 15.4 %
  false naming on 70 proteins nothing names: 3/70 get a class, 1 unsupported

Contamination - B2 (50 human/mammal/animal/yeast proteins)
  RVDB-v31 (virus-only)                  gateA 18/50 hit (16 named) | gateC 3/50
  refprot (A-refset, keep-out applied)   gateA 25/50 hit (15 named) | gateC 3/50
  Swiss-Prot ALL (positive control)      gateA 50/50 hit (49 named) | gateC 47/50

```

## GOLD V1 — the ORF finder finds the genes; selection is the open problem

60 COMPLETE genomes, three per family across the top-20 families, 195 annotated
CDS. Recall does not depend on the start model: ATG-only, ATG+GTG+TTG,
`--no-require-start` and an independent maximal-stop-free caller all recover 94.7 %
of CDS >= 100 aa and **100 % of the clean subset** (>= 100 aa, single segment, no
internal stop). The residual 5.3 % are spliced CDS (7), readthrough CDS with an
internal stop (3) and CDS shorter than 100 aa (6) — all mechanically unreachable for
a stop-free ORF caller.

What does differ is the boundary and the false-positive burden:

| configuration | ORFs/genome | start exact | Jaccard | FP rate |
|---|---|---|---|---|
| engine, ATG only, 100 aa | 55.2 | 96.6 % | 0.980 | 94.7 % |
| engine, ATG+GTG+TTG, 100 aa | 145.2 | 70.6 % | 0.964 | 98.0 % |
| maximal stop-free, 100 aa | 7.9 | 10.7 % | 0.932 | 63.3 % |

ATG anchoring is worth ~0.05 Jaccard for free; GTG/TTG multiply the ORF count 2.6x
and drop exact starts from 96.6 % to 70.6 %. The 94.7 % false-positive rate is a
*candidate-policy* result (every qualifying start is emitted so nested ORFs are not
lost) and it must be followed by a selection step before anything is reported.
Details and per-family tables in `ORF_RECOVERY.md`.

## GOLD V2 — transfer is precise when it commits, but a fifth of calls are unverifiable

682 transfer-cascade calls exist; 50 were sampled blind across 25 families and
judged against every independent evidence line (Swiss-Prot, virus-NR, RVDB, Pfam/
VOG/VFAM domains, synteny, FEDKEA). Verdicts: 37 correct, 10 uncertain, 3 wrong.
Precision excluding the unverifiable rows is 92.5 % (40 decided); strict
accuracy is 74 %.

Two structural observations matter more than the rate:

1. 24 of the 50 sampled calls are **locus labels** (ORF2, P6, 40 kDa, beta V1),
   not molecular roles. They are mostly transferred correctly, but an 'annotated'
   count that includes them overstates functional coverage.
2. `species_sibling` was 0/3 correct (2 uncertain, 1 wrong) — it is the weakest
   source in the cascade and is used with the *highest* confidence label ('high').
   That mismatch should be fixed before the module ships.

The wrong calls:

* `UTQ50900.1` Miraophiovirus ranunculi (Aspiviridae): assigned **37 kDa protein**, verbatim `38 kDa unknown protein` — assigned 37 kDa protein contradicts the CDS own verbatim 38 kDa unknown protein; no evidence line supports 37 kDa; size-only label transferred with no support
* `NP_777316.1` Badnavirus maculakalanchoes (Caulimoviridae): assigned **virion associated protein**, verbatim `hypothetical protein` — assigned virion associated protein is contradicted by both the family consensus (ORF2) and the domain family FAM000251:ORF2 (4/7); no evidence line names a virion-associated protein
* `WNV36292.1` Rubber tree latent virus 1 (Virgaviridae): assigned **movement protein**, verbatim `hypothetical protein` — assigned movement protein rests on one sibling record and is contradicted by both the family consensus (coat protein) and the domain family VFAM01570:Capsid protein

## B1 — HMM or DIAMOND? DIAMOND for naming, HMM for support

The 500 CDS carry a GenBank-derived canonical function, so a returned name can be
scored against gold. `prec alias` is the share of returned names that agree with
the gold function after an alias table for plant-virus gene synonyms.

| path | runtime | %hit | %named | name precision | what it is good for |
|---|---|---|---|---|---|
| diamond fast | 4.0 s | 88.2 % | 77.6 % | 87.9 % | cheapest, loses 19 hits |
| diamond default | 3.8 s | 89.6 % | 78.8 % | 87.6 % |  |
| diamond sensitive | 12.7 s | 91.4 % | 80.4 % | 86.8 % |  |
| diamond verysensitive | 18.3 s | 92.0 % | 80.8 % | 86.6 % | **recommended first pass** |
| refprot, no keep-out | 22.3 s | 99.8 % | 65.2 % | 83.4 % | leaky (queries hit themselves) |
| refprot, keep-out applied | 22.3 s | 94.4 % | 50.0 % | 78.0 % | blacklist misses 29 % of self-hits |
| hmmscan Pfam-A | 288.8 s | 83.2 % | 82.2 % | 52.3 % | domain support; names are domains not genes |
| hmmsearch VOG+VFAM | 376.3 s | 90.4 % | 87.6 % | 62.6 % | domain support; group names |
| hmmsearch RVDB-FAM | 365.1 s | 84.6 % | 26.2 % | 86.3 % | domain detector only (74 % unnamed) |

Reading:

* `%named` is not comparable across tool families: every profile HMM carries a
  model name, so Pfam/VOG can always print something, while a DIAMOND hit on a
  `hypothetical protein` entry has nothing to print. The discriminating column is
  *name precision*: whether the printed name is the right gene.
* DIAMOND `--very-sensitive` returns a gene-level name for 88 % of the queries it
  hits, and 87 % of those names agree with gold. It is the only path that names
  genes rather than domains, and it costs 18 s per 500 ORFs.
* Pfam and VOG/VFAM name almost every hit (99 % / 97 %) but only 52 % / 63 % of
  those names match the gold gene name — they describe domains, not genes. Use
  them to support or to fill gaps, never as the primary naming path.
* RVDB-FAM is a poor namer: 74 % of its hits have no product string at all.
* Half the panel is inside RVDB (249/500 self-like hits), which is unavoidable for
  a GenBank-derived DB; every precision figure is also given de-leaked.

The panel is also **not purely plant virus**: 53/500 queries come from
`NZ_CP011102.1`, a complete bacterial chromosome inside the source pool. On the
447 plant-virus queries only, DIAMOND `--very-sensitive` reaches **99.8 % hit rate
and 88.2 % name precision**. `TOOLS_COMPARE.md` carries both tables.

## B2 — the virus-only reference set is not clean, and the probe found why

| path | gate A (E<=1e-5) | named | gate C (>=40 % id, >=70 % cov) |
|---|---|---|---|
| RVDB-v31 (virus-only) | 18/50 (36%) | 16 | 3/50 |
| refprot (A-refset, keep-out applied) | 25/50 (50%) | 15 | 3/50 |
| Swiss-Prot ALL (positive control) | 50/50 (100%) | 49 | 47/50 |

The expected answer was ~0 false positives from a virus-only set. It is not:
36 % of non-viral proteins hit RVDB at E <= 1e-5 and 50 % hit refprot. The
positive control (50/50 found in Swiss-Prot) rules out a broken query file, and
the hits are real remote homology — GPCRs, ABC transporters, acyl-CoA-binding
protein — not artefacts. Under an identity/coverage gate the rate collapses to
3/50 (6 %) on both paths.

The extra refprot hits are **bacterial**: `refprot.faa` merges the entire CDS
pool, and that pool contains `NZ_CP011102.1` *Paenilisteria weihenstephanensis*
(3,406,292 bp, 3,161 CDS, 10.9 % of all 29,053 CDS, empty `Family`,
`in_42fam=0`). Eight of refprot's gate-A hits have a `WP_`/`NZ_` subject.

Consequence for the module: filter the reference set to virus-only accessions
before building the DIAMOND db, and gate naming on identity *and* coverage rather
than E-value alone. This is the same principle GeSeq applies to organelle
references (separate, taxon-restricted reference sets).

## Agent A artefacts — verified, with two defects measured

```
## files
## counts
refprot.faa sequences        : 715214
keep-out ids (unique)        : 29027
## md5
  c82bfc19b02d76adac5ac91dfe4a9407  refprot.faa
  8e6250e7fad3e9ae654279b8db7d3d47  refprot.dmnd
## stats.tsv
## check 1: does refprot.faa contain our own CDS?
  sampled keep-out ids         : 300
  present in refprot.faa       : 102  (34.0%)
## check 2: 100%-identity subjects OUTSIDE the blacklist
  exact-match rows                    : 17877
  distinct subject ids                : 16861
  subject ids not in the keep-out     : 6616
  exact-match ROWS outside blacklist  : 6837 of 17877 (38.2%)
## check 3: does refprot.dmnd hold exactly the sequences in refprot.faa?
  refprot.faa sequences               : 715214
  refprot.dmnd sequences              : 715214
  -> consistent
## check 4: is one of our CDS actually searchable inside refprot.dmnd?
```

**Defect 1 — the keep-out list is an ID blacklist and does not stop all self-hits.**
Our CDS were clustered at 90 % identity behind other representatives, so a query's
own protein comes back under someone else's accession. Measured: only 34 % of the
blacklisted ids are literal subjects in `refprot.faa`; 38.2 % of the 17,877 rows in
A's own `our_cds_exact_in_ref.tsv` match a subject id that is outside the blacklist;
and on the B1 panel 138 of the 472 still-hit queries (29.2 %) keep a >=99 %/>=90 %
self-hit after the blacklist is applied. Fix: a similarity-based self-filter
(`pident >= 99 and alnlen >= 0.9 x qlen`), which is what `06_bench_b1.py`'s
`self_like_set` does.

**Defect 2 — refprot cannot name our own CDS.** `our_cds.faa` headers carry only
[protein=...]/[location=...] metadata, no product string, so a hit on one of them
returns no usable name. That is why refprot's `%named` (65 % without the keep-out,
50 % with it) is far below RVDB's 88 % despite a higher hit rate.

Both are cheap to fix and both change the module's published numbers, so they are
reported rather than worked around.

## Reading order for the README

1. `ORF_RECOVERY.md` — recall solved (94.7 % of >=100 aa CDS, 100 % of the clean
   subset); the open problem is the 94.7 % false-positive ORF rate, i.e. a
   selection policy, not a detection one.
2. `FUNC_PRECISION.md` — 92.5 % precise when it commits, 6 % wrong, 20 %
   unverifiable; locus labels dominate; `species_sibling` is the weak link.
3. `TOOLS_COMPARE.md` — DIAMOND `--very-sensitive` first, Pfam/VOG for support,
   RVDB-FAM only as a domain detector, de-leak before quoting any precision.
4. `CONTAMINATION.md` — virus-only, taxon-restricted reference set; identity +
   coverage gate; the source pool itself needs cleaning.

## Reproduce everything

```
bash run_bench.sh          # local + server + verification
bash run_bench.sh local    # gold standards only
bash run_bench.sh server   # server benchmarks, download, analysis
bash run_bench.sh verify   # Agent A artefact checks
```


---

## 2026-12-18 update — MMPV-RNA 42-family benchmarks + PVDB4 dark-matter rescue

Source: `MMPV-RNA` session (2026-12-13..18), reports in
`deliverables/final_calls/` and `deliverables/final_calls/orf_final_20261217_opt17final/`.
These are **different cohorts/definitions** from the historical GOLD/B1/B2 panels
above (6,964 truth CDS across 42 families / 2,656 genomes, not 187–500 CDS samples),
so they are listed separately and must not be mixed with the old headline table.

### ORF opt17 (42-family truth, 6,964 CDS / 2,656 genomes)

| metric | value |
|---|---:|
| predictions | 7,636 |
| matched | 6,886 |
| recall | 0.9888 |
| exact | 95.35% (6,640) |
| precision | 0.9018 |
| missed | 78 |
| locus recall | 0.9897 (6,649 / 6,718; missed isoform 9) |

### PVDB functional annotation (6,964 truth CDS / 40 families)

| layers | named | non-hypothetical truth coverage | semantic match |
|---|---:|---:|---:|
| seq (DIAMOND) | 5,459 (78.39%) | 5,114 / 6,409 (79.79%) | 3,912 / 5,524 (70.82%) |
| seq + BFVD + CDD | 6,314 (90.67%) | 5,919 / 6,409 (92.35%) | 4,347 / 5,524 (78.69%) |
| seq + HMM + BFVD + CDD (progressive) | **6,367 (91.43%)** | **5,970 / 6,409 (93.15%)** | **5,083 / 6,061 (83.86%)** |
| plant scope (36 families / 6,522 CDS) | **6,120 (93.84%)** | **5,724 / 6,034 (94.86%)** | **4,842 / 5,686 (85.16%)** |

`hypothetical` in the benchmark panel drops 1,505 → 597 (remaining plant-scope
un-named 402); low-coverage families are `Sedoreoviridae`, `Spinareoviridae`,
`Rhabdoviridae` (curated references added 2026-12-15).

### Dark-matter baseline update (42-family reference, 1,016 E0)

The 233 residual E0 proteins from `analysis/hyp_protein/F_hyp_annotated.tsv` were
re-run through the new PVDB-merged 4-layer cascade (BFVD/HMM/CDD, 2026-12-15 DB):

| step | count |
|---|---:|
| residual E0 before | 233 |
| named hits from BFVD / HMM / CDD | 56 (55 BFVD, 5 HMM, 4 overlap) |
| low-information names filtered (`deleted`, `Secreted protein`, `Phage protein`, `Minor tail protein`, `Plasmodium RESA...`, `REFSEQ ORFY protein`) | 16 |
| new `E6_bfvd` evidence | **40** |
| baseline resolved | **823 / 1,016 (81.0%)** |
| remaining E0 | **193** |

Audit table: `analysis/protein_annotation/E0_PVDB4_ANNOTATION_20261218.tsv`.
