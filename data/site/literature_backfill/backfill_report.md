# Literature backfill report

Generated: 2026-12-01T09:41:29.956964+00:00

## Input

- zero-literature bundles: **1678**
- target bundles mapped: **4966** (`--all`)
- virus / satellite / viroid / other: 1458 / 197 / 5 / 18
- bundles with >1 query name (synonym): 187
- species with RefSeq/GenBank accessions: **4177** (7595 accessions)
- ambiguous ref rows skipped: 0

## Result

- recovered (>=1 PMID/DOI): **4** (0.2%)
- still zero: **1674**
- all target species with >=1 record: **3283** / 4966
- species with PMID: 3
- species with DOI: 4
- merged paper records (zero gap): 4
- merged paper records (all target): 28025

By source (species with >=1 record):

- PubMed: 0
- GenBank linked refs: 4
- Europe PMC: 0

## Top recovered

| species | merged | PMID | top title |
|---|---|---|---|
| Faba bean necrotic stunt alphasatellite 2 | 1 | 24515973 | Genome diversity and evidence of recombination and reassortment in nanoviruses from Europe |
| Cotton bunchy top virus 1 | 1 |  | Host range and genetic diversity of two polerovirus species associated with cotton bunchy  |
| Soybean ilarvirus I | 1 | 36100874 | Detection and discovery of plant viruses in soybean by metagenomic sequencing. |
| Tomato necrotic spot tospovirus | 1 | 25465801 | Identification of a new tospovirus causing necrotic ringspot on tomato in China. |

## Notes

- PubMed query is an exact phrase in Title/Abstract for each bundle name, ICTV name, synonym and reverse-alias name.
- GenBank links come from GBReference_pubmed on the RefSeq/GenBank records mapped to each species; they catch papers whose title does not contain the virus name.
- Europe PMC is queried only for species with no PubMed/GenBank hit, in batches; attribution is title-level.
- Remaining zero list: `zero_lit_remaining.tsv`.
