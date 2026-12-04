# ESMFold supplement report (structure backlog)

- generated: 2026-11-18 07:47 UTC
- endpoint: `POST https://api.esmatlas.com/foldSequence/v1/pdb/`
- scope: `20.coverage_audit/out/external/structure/` only; the main structure index, `docs/` and `data/` were not modified

## Headline

- species in the no-AFDB queue: **27**
- species with a foldable protein (80-400 aa): **3**
- models obtained: **3** (downloaded 3, reused 0)
- failed API calls: **0**
- too_long (no protein <= 400 aa, no model faked): **0**
- no_protein (species absent from the protein FASTA): **2**
- too_short (all proteins < 80 aa): **0**

## Per-species outcome

| species | accession | protein | length | pLDDT | status | in main index | note |
|---|---|---|---:|---:|---|---|---|
| Babuvirus cardamomi | NC_038815.1 | YP_009508037.1 | 117 | 56.68 | downloaded | none | selected_longest_in_80_400; role=primary; bfactor_raw_mean=0.5668; residues=117; plddt_scale=x100 |
| Begomovirus capsicummusivi | NC_004101.1 | NP_671475.1 | 348 | 90.13 | downloaded | none | selected_longest_in_80_400; role=primary; bfactor_raw_mean=0.9013; residues=348; plddt_scale=x100 |
| Alphaendornavirus oryzae | - | - | - | - | no_protein | none | ref_rows=1; accessions=1; none present in Plant_Virus_proteins.faa |
| Begomovirus solanumseveri | DQ347947.1 | ABC74536.1 | 344 | 90.18 | downloaded | none | selected_longest_in_80_400; role=primary; bfactor_raw_mean=0.9018; residues=344; plddt_scale=x100 |
| Mastrevirus digitariae | - | - | - | - | no_protein | none | ref_rows=2; accessions=1; none present in Plant_Virus_proteins.faa |

## Length distribution (models obtained)

| window (aa) | n |
|---|---:|
| 105-129 | 1 |
| 330-354 | 2 |

min 117 / median 344 / max 348 aa

## pLDDT distribution (models obtained, 0-100 scale)

| pLDDT bin | n |
|---|---:|
| 50-59 | 1 |
| 90-99 | 2 |

min 56.7 / mean 79.0 / median 90.1 / max 90.2

ESM Atlas stores pLDDT in the PDB B-factor column on a 0-1 scale; `plddt_mean` rescales it by 100. Values are not directly comparable to AlphaFold DB per-residue pLDDT summaries, but the usual >70 / 50-70 / <50 confidence bands still apply.

## Overlap with the existing structure index

- queue species already represented in `15.uniprot_plant_virus_structures/structures_index.tsv`: **0**
- local AlphaFold DB models under `out/external/structure/models/` for queue species: **0**
- the ESMFold models are new predictions for proteins that had no experimental/AFDB model; they are not copies of index entries.

## Failures and caveats

- no API failures in this run.

- single-sequence ESMFold predictions are low-throughput and should be treated as hypotheses; they are not a substitute for experimental structures.
- no truncation was performed: sequences longer than 400 aa were skipped as `too_long` rather than folded as fragments.

## Suggested next steps

1. Keep `esmfold_supplement.tsv` as the provenance table for these models and join it into the structure coverage report.
2. For `no_protein` species, fetch the missing genomes/proteins into `Plant_Virus_proteins.faa` (or fold from a RefSeq CDS translation) before retrying.
4. Optionally run a second model (e.g. ColabFold/AF3) for the low-pLDDT cases and report agreement between the two predictions.

