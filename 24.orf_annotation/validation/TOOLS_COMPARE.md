# TOOLS_COMPARE — BENCHMARK B1: the same 500 CDS through every search path

Question answered: **HMM or DIAMOND, and at which sensitivity, should the module
use to name an ORF?**

Panel: 500 CDS (seed 20261031) drawn from the 25,729 CDS that already carry a
GenBank product and a canonical function derived from that product
(`function_source=verbatim`). The labels are the input annotation, not the output
of any search, so they are usable as gold.

Best hit per query at E <= 1e-5. `%named` counts hit queries whose best hit has an
informative product string (not hypothetical/unknown/uncharacterized, not a bare
FAM/PF/VOG id). Name precision compares that string with the gold canonical, using
a word-overlap test (`raw`) and the same test plus a documented alias table for
canonical plant-virus gene names (`alias`: CP/capsid, RdRp/replicase, Rep, REn,
TGB, MP, Gemini_AL1/AL3/C4/coat).

| tool | runtime (s) | %hit | %named of hits | %named of all | prec raw | prec alias |
|---|---|---|---|---|---|---|
| diamond fast | 4.0 | 88.2% (441/500) | 88.0% (388) | 77.6% | 74.2% (288) | 87.9% (341) |
| diamond default | 3.8 | 89.6% (448/500) | 87.9% (394) | 78.8% | 73.6% (290) | 87.6% (345) |
| diamond sensitive | 12.7 | 91.4% (457/500) | 88.0% (402) | 80.4% | 73.1% (294) | 86.8% (349) |
| diamond verysensitive | 18.3 | 92.0% (460/500) | 87.8% (404) | 80.8% | 73.0% (295) | 86.6% (350) |
| refprot, no keep-out | 22.3 | 99.8% (499/500) | 65.3% (326) | 65.2% | 63.5% (207) | 83.4% (272) |
| refprot, keep-out applied | 22.3 | 94.4% (472/500) | 53.0% (250) | 50.0% | 60.0% (150) | 78.0% (195) |
| hmmscan Pfam-A | 288.8 | 83.2% (416/500) | 98.8% (411) | 82.2% | 38.2% (157) | 52.3% (215) |
| hmmsearch VOG+VFAM | 376.3 | 90.4% (452/500) | 96.9% (438) | 87.6% | 39.3% (172) | 62.6% (274) |
| hmmsearch RVDB-FAM | 365.1 | 84.6% (423/500) | 31.0% (131) | 26.2% | 63.4% (83) | 86.3% (113) |

## Leakage, measured not assumed

249/500 (49.8%) of the 500 query proteins are themselves present in RVDB-v31
(top hit >= 99 % identity over >= 90 % of the query). RVDB is built from GenBank and
so is the gold annotation, so this is unavoidable for any DB of that kind. The
de-leaked column repeats every name-precision figure with those queries removed.

| tool | n after de-leak | %hit | %named of all | prec alias |
|---|---|---|---|---|
| diamond fast | 251 | 76.5% | 64.1% | 79.5% (128) |
| diamond default | 251 | 79.3% | 66.5% | 79.0% (132) |
| diamond sensitive | 251 | 82.9% | 69.7% | 77.7% (136) |
| diamond verysensitive | 251 | 84.1% | 70.5% | 77.4% (137) |
| refprot, no keep-out | 167 | 99.4% | 72.5% | 72.7% (88) |
| refprot, keep-out applied | 362 | 92.3% | 62.2% | 77.3% (174) |

### A-refset keep-out

`refprot.faa` merges our own 29,053 CDS into the searchable set (stage 1 of
`build_refset.sh`) and publishes `our_cds_accessions.txt` as the keep-out list.
The two refprot rows above show exactly what that costs: without the keep-out the
best hit for most queries is the query itself, so every number looks perfect and
means nothing. Any consumer of `refprot.dmnd` must filter `sseqid` against
`our_cds_accessions.txt`. In the module that filter belongs in the code.

## Manual check of the name-matching heuristic (20 rows)

Ten rows the heuristic called `match` and ten it called `nomatch`, drawn from the
`diamond verysensitive` pass, were read by hand against the gold label
(`spotcheck20.tsv`).

```
heuristic 'match' rows            : 10, all 10 were true matches -> precision 10/10
heuristic 'nomatch' rows          : 10, of which 9 were actually the same gene
  synonyms the token test misses  : AC1/Rep, AV1/V1, AV2/pre-coat, AC4/C4,
                                    C2/TrAP, betaC1, G protein/glycoprotein,
                                    replicase/replication-associated protein
not comparable (gold is a locus)  : 1
```

So the heuristic has **no false positives and a large false-negative rate**. The
precision columns above are therefore a *lower bound* on real name agreement, not
an overstatement. The honest reading is: DIAMOND returns a genuinely usable gene
name far more often than the 87 % alias figure suggests, because plant-virus
nomenclature has many equivalent designations (AC1 = Rep, AV2 = pre-coat).


## The panel is not purely plant virus: 53/500 queries are bacterial

The source pool (`pv_cds_meta.tsv`) contains one complete bacterial chromosome,
`NZ_CP011102.1` *Paenilisteria weihenstephanensis* (3,406,292 bp), contributing
3,161 CDS = 10.9 % of all 29,053. Its `Family` is empty and all of its CDS are
`in_42fam=0`, so the gold panels (V1, V2) never contained it, but a uniform sample
of the pool does - 53 of the 500 here. The table repeats every tool on the 447
plant-virus queries only.

| tool | %hit (pv-only) | %named of all | prec alias |
|---|---|---|---|
| diamond fast | 98.0% | 86.4% | 88.1% (340) |
| diamond default | 99.3% | 87.2% | 88.2% (344) |
| diamond sensitive | 99.3% | 87.2% | 88.2% (344) |
| diamond verysensitive | 99.8% | 87.5% | 88.2% (345) |
| refprot, no keep-out | 99.8% | 72.7% | 83.4% (271) |
| refprot, keep-out applied | 93.7% | 55.7% | 77.9% (194) |

## Reading of the matrix

* `--very-sensitive` buys 19 more hit queries than `--fast` (441 -> 460) and
  16 more informative names, for 18.3 s vs 4.0 s of wall clock on 500 queries.
  At this scale there is no reason to use anything but the sensitive setting.
* Pfam is the most expensive path (289 s) and returns an informative name for
  99% of the queries it hits — but it names *domains*, not genes, which is why
  its alias-aware agreement with the gold gene name is 52%.
* RVDB-FAM HMMs cover 85% of queries but only 31% of hits carry a usable
  product string: the FAM models have no built-in names, so they are a domain
  detector, not a naming tool.
* VOG+VFAM names 97% of its hit queries and matches gold for 63% of those.

## Inference rules the module should adopt

1. First pass: DIAMOND `--very-sensitive` against the taxon-restricted reference set.
   Seconds per 500 ORFs, highest recall, and the only path that returns gene-level
   names rather than domain names.
2. Accept a name only if the best hit carries an informative product string. A bare
   accession, `hypothetical protein` or `FAMxxxxxx` must not become an annotation.
3. Use Pfam/VOG for domain-level support and for the queries where DIAMOND finds no
   hit at all; do not make them the primary naming path.
4. Apply the keep-out list on every search into refprot, and de-leak before quoting
   any precision figure, because both RVDB and refprot contain the gold proteins.

## Provenance

```
server    : ~/orfann/B-valid/  (Agent B space)
command   : bash ~/orfann/B-valid/b_valid_run.sh b1
raw files : bench_raw/b1_diamond_*.tsv, bench_raw/*.domtbl, bench_raw/rvdb_names.tsv,
            bench_raw/our_cds_accessions.txt, bench_raw/timing.tsv
```
