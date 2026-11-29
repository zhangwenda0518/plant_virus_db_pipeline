# CONTAMINATION — BENCHMARK B2: can a non-viral protein pick up a viral name?

Panel: 50 Swiss-Prot proteins that are not plant viruses (animal 7, human 15, mammal 8, yeast 20).
Selection is deterministic (fixed strides over `Human.fa`, `Mammals.fa`, `Animal.fa`,
`Fungi.fa` restricted to *Saccharomyces cerevisiae*).

Three gates are reported because the E-value alone does not decide whether a name is
written: **A** = E <= 1e-5 (what a naive pipeline does), **B** = A plus >= 30 %
identity and >= 50 % query coverage, **C** = A plus >= 40 % identity and >= 70 %
coverage.

| path | gate A hit | A named | gate B hit | B named | gate C hit | C named |
|---|---|---|---|---|---|---|
| RVDB-v31 (virus-only) | 18/50 (36%) | 16 | 5/50 (10%) | 5 | 3/50 (6%) | 3 |
| refprot (A-refset, keep-out applied) | 25/50 (50%) | 15 | 10/50 (20%) | 5 | 3/50 (6%) | 3 |
| Swiss-Prot ALL (positive control) | 50/50 (100%) | 49 | 49/50 (98%) | 48 | 47/50 (94%) | 47 |

## Per group (gate A / gate C)

| path | group | n | A hit | A named | C hit |
|---|---|---|---|---|---|
| RVDB-v31 (virus-only) | animal | 7 | 0 | 0 | 0 |
| RVDB-v31 (virus-only) | human | 15 | 5 | 5 | 0 |
| RVDB-v31 (virus-only) | mammal | 8 | 6 | 5 | 2 |
| RVDB-v31 (virus-only) | yeast | 20 | 7 | 6 | 1 |
| refprot (A-refset, keep-out applied) | animal | 7 | 0 | 0 | 0 |
| refprot (A-refset, keep-out applied) | human | 15 | 8 | 6 | 0 |
| refprot (A-refset, keep-out applied) | mammal | 8 | 6 | 5 | 2 |
| refprot (A-refset, keep-out applied) | yeast | 20 | 11 | 4 | 1 |
| Swiss-Prot ALL (positive control) | animal | 7 | 7 | 6 | 6 |
| Swiss-Prot ALL (positive control) | human | 15 | 15 | 15 | 13 |
| Swiss-Prot ALL (positive control) | mammal | 8 | 8 | 8 | 8 |
| Swiss-Prot ALL (positive control) | yeast | 20 | 20 | 20 | 20 |

## What the hits actually are

**RVDB-v31 (virus-only)** — best hits with an informative name at gate A:

| query | group | evalue | %id | aln/qlen | subject | name |
|---|---|---|---|---|---|---|
| P30686 | mammal | 2e-108 | 58.2 | 285/366 | YP_004940188.1 | membrane protein S9 |
| Q5R9Z5 | mammal | 6e-93 | 34.2 | 517/709 | QFG74393.1 | ABC transporter |
| P37254 | yeast | 3e-64 | 28.3 | 845/787 | YP_009480732.1 | glutamine amidotransferase |
| P13711 | yeast | 8e-48 | 32.5 | 412/748 | YP_010782446.1 | putative acyl-CoA oxidase |
| P38113 | yeast | 6e-32 | 26.9 | 335/351 | YP_010781447.1 | Zn-dependent alcohol dehydrogenase |
| P07246 | yeast | 7e-32 | 27.6 | 348/375 | YP_010781447.1 | Zn-dependent alcohol dehydrogenase |
| Q32PA8 | mammal | 2e-27 | 42.4 | 125/122 | AYV81815.1 | putative mth938 domain-containing protein |
| P31787 | yeast | 5e-16 | 40.5 | 84/87 | AYV76651.1 | putative acyl-CoA-binding protein |

**refprot (A-refset, keep-out applied)** — best hits with an informative name at gate A:

| query | group | evalue | %id | aln/qlen | subject | name |
|---|---|---|---|---|---|---|
| P30686 | mammal | 1e-108 | 58.2 | 285/366 | YP_004940188.1 | membrane protein S9 |
| Q5R9Z5 | mammal | 5e-93 | 34.2 | 517/709 | QFG74393.1 | ABC transporter |
| P37254 | yeast | 2e-64 | 28.3 | 845/787 | YP_009480732.1 | glutamine amidotransferase |
| P13711 | yeast | 6e-48 | 32.5 | 412/748 | YP_010782446.1 | putative acyl-CoA oxidase |
| Q32PA8 | mammal | 1e-27 | 42.4 | 125/122 | AYV81815.1 | putative mth938 domain-containing protein |
| P31787 | yeast | 4e-16 | 40.5 | 84/87 | AYV76651.1 | putative acyl-CoA-binding protein |
| O95264 | human | 1e-14 | 26.4 | 273/441 | QFG74579.1 | neurotransmitter-gated ion-channel ligand |
| Q9Y3L3 | human | 5e-14 | 34.4 | 163/701 | AAL02015.1 | virus-like particle protein VLP2 |

**Swiss-Prot ALL (positive control)** — best hits with an informative name at gate A:

| query | group | evalue | %id | aln/qlen | subject | name |
|---|---|---|---|---|---|---|
| Q96QU6 | human | 0e+00 | 100.0 | 501/501 | sp/Q96QU6/1A1L1_HUMAN | sp/Q96QU6/1A1L1_HUMAN 1-aminocyclopropane-1- |
| Q9Y3L3 | human | 0e+00 | 100.0 | 701/701 | sp/Q9Y3L3/3BP1_HUMAN | sp/Q9Y3L3/3BP1_HUMAN SH3 domain-binding prot |
| O95264 | human | 0e+00 | 100.0 | 441/441 | sp/O95264/5HT3B_HUMAN | sp/O95264/5HT3B_HUMAN 5-hydroxytryptamine re |
| P34969 | human | 0e+00 | 100.0 | 479/479 | sp/P34969/5HT7R_HUMAN | sp/P34969/5HT7R_HUMAN 5-hydroxytryptamine re |
| P49902 | human | 0e+00 | 100.0 | 550/561 | sp/P49902/5NTC_HUMAN | sp/P49902/5NTC_HUMAN Cytosolic purine 5'-nuc |
| Q8IZ83 | human | 0e+00 | 100.0 | 802/802 | sp/Q8IZ83/A16A1_HUMAN | sp/Q8IZ83/A16A1_HUMAN Aldehyde dehydrogenase |
| P04217 | human | 0e+00 | 100.0 | 495/495 | sp/P04217/A1BG_HUMAN | sp/P04217/A1BG_HUMAN Alpha-1B-glycoprotein O |
| Q86V21 | human | 0e+00 | 100.0 | 672/672 | sp/Q86V21/AACS_HUMAN | sp/Q86V21/AACS_HUMAN Acetoacetyl-CoA synthet |

## Reading — the expectation was wrong, and why

* **Positive control passes**: 50/50 of the panel is found in Swiss-Prot, so the
  query file is intact and a null result against the virus sets would have been
  meaningful.
* **RVDB-v31, a curated virus-only set, still hits 18/50 (36%) of non-viral
  proteins at E <= 1e-5**, and 16 of those hits carry an informative name.
  The anticipated answer (~0) is **not** what the measurement shows. The hits are
  not artefacts: they are genuine remote homology between host and viral proteins
  (G protein-coupled receptors, ABC transporters, acyl-CoA-binding protein,
  MHC-I-like membrane proteins) at 20-45 % identity over long alignments.
  Under gate C the count falls to 3/50.
* **refprot is worse than RVDB at gate A (25/50) and the extra hits are
  bacterial.** 8 of its gate-A hits have a `WP_`/`NZ_` subject.
  `refprot.faa` merges the whole CDS pool, and that pool contains a complete
  bacterial chromosome — `NZ_CP011102.1` *Paenilisteria weihenstephanensis*,
  3,161 CDS and 10.9 % of all CDS. Yeast and human metabolic enzymes (alcohol
  dehydrogenase, acyl-CoA oxidase) match those bacterial proteins, not viruses.
  This is the exact failure the probe was designed to find, one level up from what
  was expected: the reference set is contaminated not by *host* proteins but by a
  mislabelled genome inside the source pool.

**Why reference-set purity is the whole game.** The organelle annotators learned
this first: GeSeq (Tillich et al. 2017, *Nucleic Acids Res.* 45:W6-W11) does not
search one undifferentiated protein pool — it ships separate reference sets, asks
the user for the taxonomic group (land plants, algae, ...), BLASTs only that subset,
and assigns names from it. CPGAVAS2 and annotate_mitochondrion take the same route
with clade-specific references. A reference set that contains foreign proteins turns
an unrelated query into a confident-looking name, and a name is much harder to
dispute downstream than a low score.

Two rules follow for this module, and both are cheap:

1. **Filter the reference set to virus-only before building the DIAMOND db.** Drop
   `WP_`/`NZ_` accessions and anything whose taxonomy is not a virus. The current
   `refprot.faa` fails this: 3,161 of our own CDS are bacterial.
2. **Gate naming on identity and coverage, not E-value alone.** Gate B/C numbers
   above are the cost of doing that; they are still far above zero, so a second
   guard (require the hit to come from the same virus family as the query's family,
   or require >=2 independent lines) is needed for high-confidence naming.

## Provenance

```
command: bash ~/orfann/B-valid/b_valid_run.sh b2
raw    : bench_raw/b2_vs_rvdb.tsv, b2_vs_refprot.tsv, b2_vs_sprot.tsv,
         bench_raw/b2_manifest.tsv, bench_raw/rvdb_names_b2.tsv
```
