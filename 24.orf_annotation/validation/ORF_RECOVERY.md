# ORF_RECOVERY — GOLD V1: does the ORF finder recover the annotated CDS?

Agents: B (validation). Engine under test: `24.orf_annotation/orf_finder.py`
(Agent A). Independent yardstick: `validation/gold_orf.py`, a minimal maximal-
stop-free-run caller, so the comparison can run with or without the engine.

## Panel

60 COMPLETE genomes, length >= 3 kb, three per family across the top-20 families by
number of eligible complete genomes, picked at the 15/50/85 % length quantiles of each
family (deterministic). Built by `01_orf_gold.py`, which streams the 412 MB pool and
keeps only the panel.

| family | genomes | CDS |
|---|---|---|
| Alphaflexiviridae | 3 | 16 |
| Amalgaviridae | 3 | 6 |
| Betaflexiviridae | 3 | 15 |
| Bromoviridae | 3 | 4 |
| Caulimoviridae | 3 | 19 |
| Closteroviridae | 3 | 23 |
| Endornaviridae | 3 | 3 |
| Fimoviridae | 3 | 3 |
| Geminiviridae | 3 | 17 |
| Kitaviridae | 3 | 11 |
| Phenuiviridae | 3 | 5 |
| Potyviridae | 3 | 4 |
| Rhabdoviridae | 3 | 16 |
| Secoviridae | 3 | 3 |
| Solemoviridae | 3 | 12 |
| Spinareoviridae | 3 | 3 |
| Tombusviridae | 3 | 9 |
| Tospoviridae | 3 | 5 |
| Tymoviridae | 3 | 7 |
| Virgaviridae | 3 | 14 |
| **total** | **60** | **195** |

Gold intervals come from `pv_cds_meta.tsv` and are parsed for `a..b`,
`complement(a..b)`, `join(...)`, `complement(join(...))` and partial `<`/`>` markers
(`parse_location` in `01_orf_gold.py`).

## Definitions

* **recovered** — a gold CDS whose best same-strand predicted ORF covers >= 90 % of
  the CDS nucleotides (spliced CDS: summed over segments).
* **CDS sensitivity** — recovered / evaluated CDS. Three populations:
  *all* (every gold CDS), *>=100 aa* (what a `--min-aa 100` finder can possibly
  return) and *clean* (>=100 aa, single segment, no internal stop — the subset any
  stop-free caller can represent).
* **boundary** — among recovered CDS: `start raw` and `end raw` compare the predicted
  outer coordinates directly; `stopadj` extends the prediction by the stop codon in
  its own direction first. A stop-free ORF necessarily ends 3 nt before a
  stop-inclusive GenBank CDS, so `end raw` is definitionally ~0 and `stopadj` is the
  number to read. `ATG` is the fraction where the in-frame ATG nearest the gold start
  *is* the gold start (start-codon reachability, independent of ORF length).
* **Jaccard** — overlap_nt / (pred_nt + gold_nt - overlap_nt), mean over recovered.
* **ORF classes** — `matched` (>=90 % of the ORF covered by one gold CDS),
  `container` (the ORF contains a gold CDS at >=90 % but is longer), `fp` (neither).
  **fp_rate** is fp / all predicted ORFs.

## Headline

| configuration | ORFs | ORFs/genome | sens all | sens >=100 aa | sens clean |
|---|---|---|---|---|---|
| A orf_finder, ATG only, 100 aa | 3310 | 55.2 | 91.8% | 94.7% | 100.0% |
| A orf_finder, ATG+GTG+TTG, 100 aa | 8711 | 145.2 | 91.8% | 94.7% | 100.0% |
| A orf_finder, --no-require-start, 100 aa | 129511 | 2158.5 | 92.3% | 94.7% | 100.0% |
| gold_orf.py maximal stop-free, 100 aa | 472 | 7.9 | 92.3% | 94.7% | 100.0% |
| A orf_finder, ATG only, 300 aa | 2404 | 42.2 | 47.2% | 89.7% | 100.0% |
| A orf_finder, ATG+GTG+TTG, 300 aa | 6277 | 108.2 | 47.7% | 89.7% | 100.0% |
| gold_orf.py maximal stop-free, 300 aa | 105 | 1.8 | 50.8% | 89.7% | 100.0% |

| configuration | FP rate | boundary start (stopadj) | boundary end (stopadj) | mean Jaccard | ATG start |
|---|---|---|---|---|---|
| A orf_finder, ATG only, 100 aa | 94.7% | 96.6% | 98.3% | 0.980 | 90.4% |
| A orf_finder, ATG+GTG+TTG, 100 aa | 98.0% | 70.6% | 97.7% | 0.964 | 89.8% |
| A orf_finder, --no-require-start, 100 aa | 99.9% | 10.7% | 97.2% | 0.936 | 89.8% |
| gold_orf.py maximal stop-free, 100 aa | 63.3% | 10.7% | 90.4% | 0.932 | 89.8% |
| A orf_finder, ATG only, 300 aa | 96.4% | 97.7% | 100.0% | 0.994 | 90.8% |
| A orf_finder, ATG+GTG+TTG, 300 aa | 98.6% | 70.1% | 98.9% | 0.975 | 89.7% |
| gold_orf.py maximal stop-free, 300 aa | 11.4% | 11.5% | 90.8% | 0.961 | 89.7% |

`ATG start` is computed against the engine's own ORF boundaries, so for an
ATG-anchored finder it simply re-states the start boundary; for the maximal-run
caller it says 89.8 %, i.e. **the gold start is at an in-frame ATG in ~90 % of CDS**,
which is exactly what justifies start-anchored prediction.

## What the numbers say

1. **Recall does not depend on the start model.** ATG-only, ATG+GTG+TTG,
   no-require-start and maximal-stop-free all reach 94.7 % sensitivity on CDS
   >=100 aa, and **100 % on the clean subset** (>=100 aa, single segment, no
   internal stop). The ORF caller is not the limiting factor for CDS recovery.
2. **Boundaries do.** Start-anchored prediction puts the 5' end exactly right in
   96.6 % of recovered CDS (stop-adjusted), end 98.3 %, mean Jaccard 0.980; the
   maximal-run caller manages 10.7 %, 90.4 %, 0.932. ATG anchoring is worth
   ~0.05 Jaccard and it costs nothing in recall.
3. **Alternative start codons are a net loss here.** Adding GTG/TTG multiplies the
   ORF count 2.6x (3310 -> 8711) while leaving sensitivity at 94.7 %, and drops the
   exact-start rate from 96.6 % to 70.6 %. For plant viruses ATG alone is the
   better default.
4. **The open problem is precision, not recall.** `orf_finder` reports every
   qualifying start, so 55.2 ORFs/genome come out of a genome that carries ~3.2
   annotated CDS: **94.7 % of the emitted ORFs are not CDS** (fp_rate). At 300 aa
   the rate is still 96.4 % for the engine, versus 11.4 % for the maximal-run
   caller at the same threshold — the maximal-run caller emits 105 ORFs in total.

   This is a deliberate design choice (`every qualifying start is reported, so
   nested ORFs inside a polyprotein are not silently dropped`) and it is the right
   *candidate* policy. It is not a usable annotation policy: the module must add a
   selection step before writing a report — one ORF per stop-region, or an ORF
   must earn its place through a reference hit.

## Why the misses are not the finder's fault

```
spliced_cds                  7
below_min_aa                 6
internal_stop_readthrough    3
```

* `below_min_aa` — the CDS is shorter than 100 aa, so a --min-aa 100 run cannot
  return it by definition. 6 of 195.
* `spliced_cds` — the GenBank CDS is a `join(...)` with an intron (Geminiviridae
  C1:C2, Amalgaviridae). A contiguous ORF cannot cover it. 7 of 195. Recovering
  these needs an exon-aware model, which is out of scope for an ORF finder.
* `internal_stop_readthrough` — the annotated CDS contains an in-frame stop
  (readthrough / fusion annotations such as the Solemoviridae RdRp and the
  Tombusviridae replicase). A stop-free ORF cannot span it. 3 of 195.

So the residual 10/187 (5.3 %) misses on the >=100 aa population are all
mechanistically out of reach for this class of tool, not tuning failures.

## Per-family sensitivity (ATG-anchored engine, CDS >= 100 aa)

| family | CDS | recovered | sens | start stopadj | end stopadj | Jaccard |
|---|---|---|---|---|---|---|
| Alphaflexiviridae | 15 | 15 | 100.0% | 100.0% | 100.0% | 0.995 |
| Amalgaviridae | 6 | 3 | 50.0% | 100.0% | 100.0% | 0.997 |
| Betaflexiviridae | 14 | 14 | 100.0% | 85.7% | 92.9% | 0.915 |
| Bromoviridae | 4 | 4 | 100.0% | 100.0% | 100.0% | 0.998 |
| Caulimoviridae | 19 | 19 | 100.0% | 89.5% | 94.7% | 0.937 |
| Closteroviridae | 22 | 22 | 100.0% | 95.5% | 100.0% | 0.993 |
| Endornaviridae | 3 | 3 | 100.0% | 100.0% | 100.0% | 1.000 |
| Fimoviridae | 3 | 3 | 100.0% | 100.0% | 100.0% | 1.000 |
| Geminiviridae | 15 | 14 | 93.3% | 92.9% | 92.9% | 0.949 |
| Kitaviridae | 10 | 10 | 100.0% | 100.0% | 100.0% | 0.996 |
| Phenuiviridae | 5 | 5 | 100.0% | 100.0% | 100.0% | 0.997 |
| Potyviridae | 3 | 3 | 100.0% | 100.0% | 100.0% | 0.999 |
| Rhabdoviridae | 15 | 15 | 100.0% | 100.0% | 100.0% | 0.997 |
| Secoviridae | 3 | 3 | 100.0% | 100.0% | 100.0% | 0.999 |
| Solemoviridae | 12 | 8 | 66.7% | 100.0% | 100.0% | 0.997 |
| Spinareoviridae | 3 | 3 | 100.0% | 100.0% | 100.0% | 0.999 |
| Tombusviridae | 9 | 8 | 88.9% | 100.0% | 100.0% | 0.997 |
| Tospoviridae | 5 | 5 | 100.0% | 100.0% | 100.0% | 0.998 |
| Tymoviridae | 7 | 7 | 100.0% | 100.0% | 100.0% | 0.997 |
| Virgaviridae | 14 | 13 | 92.9% | 100.0% | 100.0% | 0.995 |

Families below 100 % (Amalgaviridae, Solemoviridae, Tombusviridae, Virgaviridae)
are exactly the readthrough/spliced/overlapping-CDS cases listed above, not
systematic frame errors.

## Reproduce

```
python -I 01_orf_gold.py                      # build the 60-genome panel
python -I gold_orf.py --fasta gold_genomes.fna --out orfs_pred_t11.tsv \
        --min-aa 100 --table 11               # reference caller
python -I ../orf_finder.py --fasta gold_genomes.fna \
        --out-faa orfs_A_atg.faa --out-tsv orfs_A_atg.tsv \
        --min-aa 100 --table 11 --starts ATG  # engine
python -I 02_orf_metrics.py --pred orfs_A_atg.tsv --faa orfs_A_atg.faa \
        --label A_ATG_100
python -I 08_orf_report.py                    # this report
```

`orfs_gold.tsv` holds the per-CDS verdict table for the reference caller
(`ref_maximal_100`); each row carries the best-matching ORF, coverage, boundary
deltas, Jaccard, internal-stop count and the miss reason.
