# Structure backlog supplement — staging report

- generated: 2026-11-18 06:10 UTC
- mode: live fetch
- scope: `20.coverage_audit/out/external/structure/` only; the main structure index, `docs/` and `data/` were not modified

## Headline

- species with a `structure` gap in the high-value queue: **54**
- applicable (protein-coding) species attempted: **32**
- skipped as non-coding by definition: **22** (viroids, satellite RNAs)
- species with >=1 UniProt entry: **29** (91%)
- species with >=1 UniProt entry carrying an AlphaFoldDB xref: **2** (6%)
- species with >=1 AlphaFold DB model resolved: **2** (6%)
- model files on disk: **2** across **2** species
- no UniProt entry at all: **3**
- UniProt present but no AFDB model: **27**
- request errors: **0**
- proteins skipped as already indexed: **0**

## Per-family yield

| family | species | with UniProt | with AFDB xref | with AFDB model | files |
|---|---:|---:|---:|---:|---:|
| Geminiviridae | 27 | 26 | 1 | 1 | 1 |
| (unclassified) | 2 | 1 | 1 | 1 | 1 |
| Endornaviridae | 1 | 1 | 0 | 0 | 0 |
| Nanoviridae | 1 | 1 | 0 | 0 | 0 |
| Phenuiviridae | 1 | 0 | 0 | 0 | 0 |

## Why the AFDB numbers are what they are

AlphaFold DB does not model every UniProt entry — it models a curated subset. The script therefore asks UniProt for `(taxonomy_id:...) AND (xref:alphafolddb-*)`, which returns only proteins that already have a prediction. Species with an empty xref set were additionally blind-probed on their top 3 accessions; every one of those probes returned HTTP 404.

Empirical checks run against the API during this task:

| control | accession / taxid | AFDB result |
|---|---|---|
| non-viral positive control | Q9YJC1 (AAV5) | model present, pLDDT 84.2 |
| begomovirus Swiss-Prot | P27258, P27268 (Potato yellow mosaic virus) | HTTP 404 |
| tobamovirus Swiss-Prot | P69687 (TMV coat protein) | HTTP 404 |
| betacoronavirus control | P0C6X7 (SARS-CoV pp1ab) | model present |

So the miss is a property of AlphaFold DB's viral coverage, not a fetch bug: plant-virus proteins — including reviewed Swiss-Prot entries — are largely absent from the database.

## Failure reasons (per protein row)

| reason | count |
|---|---:|
| no_afdb_model | 79 |
| no_uniprot | 3 |

## Overlap with the existing structure index

- species-name collisions: **0**
- accessions already present and skipped: **0**
- the existing index keys proteins by NCBI accessions (`AAS78637.1`-style); this supplement keys by UniProt accession, so the two sets are disjoint by construction. The species-name check is the second guard and also came back empty.

## Skipped species (no structure possible)

| species | family | reason |
|---|---|---|
| Betasatellite abelmoschusmusiviflavi | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Betasatellite gossypimultanense | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Ageyesisatellite agerasingaporense | Alphasatellitidae | non_coding_family:Alphasatellitidae |
| Chilli leaf curl Pakistan alphasatellite | Alphasatellitidae | non_coding_family:Alphasatellitidae |
| Betasatellite abelmoschusinvolutionis | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Cucumber mosaic virus satellite RNA | - | non_coding_name:viroid_or_satellite_rna |
| Betasatellite solanichinaense | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Colecusatellite gossypimultanense | Alphasatellitidae | non_coding_family:Alphasatellitidae |
| Deltasatellite ipomoeaprimi | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Sweet potato leaf curl deltasatellite | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Betasatellite caricae | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Betasatellite malvastrumflavi | Tolecusatellitidae | non_coding_family:Tolecusatellitidae |
| Groundnut rosette virus satellite RNA | - | non_coding_name:viroid_or_satellite_rna |
| Pelamoviroid maculachrysanthemi | Avsunviroidae | non_coding_family:Avsunviroidae |
| Pelamoviroid malleusmali | Avsunviroidae | non_coding_family:Avsunviroidae |
| Apple fruit crinkle viroid | - | non_coding_name:viroid_or_satellite_rna |
| Apscaviroid betaflavivitis | Pospiviroidae | non_coding_family:Pospiviroidae |
| Apscaviroid epsiloncitri | Pospiviroidae | non_coding_family:Pospiviroidae |
| Elaviroid latensmelongenae | Avsunviroidae | non_coding_family:Avsunviroidae |
| Apscaviroid fossulamali | Pospiviroidae | non_coding_family:Pospiviroidae |
| Apscaviroid latenspruni | Pospiviroidae | non_coding_family:Pospiviroidae |
| Apscaviroid etacitri | Pospiviroidae | non_coding_family:Pospiviroidae |

## Recommendation

- **AlphaFold DB is a dead end for this backlog**: only 2/32 species have a single AFDB-linked protein. Do not spend another fetch cycle on AFDB for the remaining 30.
- Keep from this staging table: **Riboviria sp., Begomovirus cucurbitaphilippinense** — the only species with an AFDB model on disk.
- For the rest, the realistic fillers are ESMFold-style predictions (the `vpSAT(ESMFold)` source already in the main index proves the route works for plant viruses) or folding the audit's own `n_full` sequences locally; AlphaFold DB cannot supply them because the proteins were never modelled.
- Do not mark these species as structurally covered on the strength of a UniProt hit alone — an accession without a model is not a structure.

### Where a local fold would pay off first

`n_full` is the number of full-length records the audit already holds for the species — that is the input pool available to ESMFold/AF3 without any new sequence acquisition.

| species | family | n_full | AFDB model | route |
|---|---|---:|---|---|
| Babuvirus cardamomi | Nanoviridae | 1014 | no | local ESMFold/AF3 |
| Begomovirus stanleyi | Geminiviridae | 475 | no | local ESMFold/AF3 |
| Begomovirus capsicummusivi | Geminiviridae | 396 | no | local ESMFold/AF3 |
| Begomovirus solanumpalampurense | Geminiviridae | 318 | no | local ESMFold/AF3 |
| Begomovirus abelmoschusenation | Geminiviridae | 255 | no | local ESMFold/AF3 |
| Begomovirus manihotiskenyaense | Geminiviridae | 191 | no | local ESMFold/AF3 |
| Mastrevirus digitariae | Geminiviridae | 182 | no | local ESMFold/AF3 |
| Begomovirus solanumflavuskanchanaburiense | Geminiviridae | 145 | no | local ESMFold/AF3 |
| Begomovirus solanumkarnatakaense | Geminiviridae | 140 | no | local ESMFold/AF3 |
| Tomato leaf curl Oman virus | Geminiviridae | 140 | no | local ESMFold/AF3 |

- **PDB (experimental)**: not worth a sweep for this batch. The begomovirus capsid/Rep structures that do exist are for a handful of model species (TYLCV, TYMV-like), not for the species in this queue; a per-species RCSB lookup is cheap but expected to return near-zero rows.
- **Local fold**: start with the top rows above. A coat-protein monomer is ~250-270 aa and folds in minutes; Rep is ~360 aa. Folding 1-2 representative proteins per species is enough to clear the `structure` gap for the audit's purposes.
- Two entries here are not real species and should be triaged separately before folding: `Riboviria sp.` (a kingdom-level placeholder; its only UniProt hit is a metagenomic protein) and `Gentian Kobu-sho-associated virus` (unclassified, no UniProt entry at all).

## Files

- `structure_supplement.tsv` — one row per protein (11 requested columns + `status`, `note`)
- `species_status.tsv` — one row per species, the roll-up
- `skipped_species.tsv` — non-coding species with the reason
- `afdb_meta.json` — AlphaFold API metadata cache (idempotent reruns)
- `models/<species>/<acc>.pdb` — downloaded predictions