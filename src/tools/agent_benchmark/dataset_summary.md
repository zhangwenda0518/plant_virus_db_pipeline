# Agent benchmark dataset summary

Generated: 2026-10-28 09:00:25 UTC

- Seed: `42`
- Total questions: **155**
- Dataset file: `src/tools/agent_benchmark/dataset.jsonl`
- Question families: 6

## Counts by task type

| Task type | N | Easy | Medium | Hard |
|---|---:|---:|---:|---:|
| `taxonomy` | 40 | 20 | 20 | 0 |
| `host_vector` | 30 | 0 | 21 | 9 |
| `structures` | 20 | 1 | 12 | 7 |
| `onekp_association` | 25 | 22 | 3 | 0 |
| `multi_hop` | 20 | 0 | 0 | 20 |
| `unanswerable` | 20 | 0 | 10 | 10 |
| **total** | **155** | **43** | **66** | **46** |

## Source coverage

| Source file | Questions citing it |
|---|---:|
| `src/tools/onekp_virus/virus_host_full_analysis.csv` | 45 |
| `src/tools/uniprot_structures/structures_index.tsv` | 60 |
| `src/tools/plant_insect/virus_vector_host.tsv` | 70 |
| `data/site/Plant_Virus_Ref.Info.tsv` | 80 |

## Candidate pools

- `dpv_documents`: `362`
- `reference_records`: `9183`
- `vector_host_records`: `2092`
- `structure_records`: `4810`
- `onekp_records`: `118`
- `numbers_md`: `{"full_records": "211378", "generated_at": "2026-10-27 15:15", "lca_mixed_clusters": "(无当前批次产物)", "ref_canonical": "5131", "ref_fasta_seqs": "9183", "ref_records": "9183", "ref_species_ictv": "5171", "ref_taxids": "6631"}`
- `primer_summary`: `{"CRISPR_Primers": "0", "Degenerate_Primers": "2615", "PCR_Primers": "18101", "Tiled_Primers": "68920", "Total_Primers": "103642", "Total_Species": "4789", "Unique_Pairs": "83830", "qPCR_Primers": "14006"}`
- `primer_db_present`: `False`
- `full_info_loaded`: `False`
- `reference_entities`: `7677`
- `taxonomy_pool`: `7105`
- `taxonomy_dpv_pool`: `272`
- `family_questions`: `20`
- `genus_questions`: `20`
- `vector_host_viruses`: `680`
- `host_vector_pool`: `486`
- `host_vector_dpv_pool`: `46`
- `structure_organisms`: `240`
- `structure_candidates`: `164`
- `structure_dpv_candidates`: `117`
- `structure_multisource_candidates`: `112`
- `onekp_pairs`: `101`
- `onekp_category_counts`: `{"Extended (same family)": 1, "Extended (same genus)": 3, "Known (host match)": 33, "Novel association": 69}`
- `multihop_pairs`: `121`
- `multihop_unique_pairs`: `103`
- `unanswerable_candidates`: `1440`
- `unanswerable_genera`: `120`

## Example per task type

### `taxonomy`

- ID: `tax-001`
- Difficulty: `easy`
- Question: Which family does Asparagus virus 2 belong to?
- Gold: Bromoviridae
- Acceptable: Bromoviridae
- Required entities: Asparagus virus 2; Bromoviridae
- Sources: `data/site/Plant_Virus_Ref.Info.tsv`
- Formalization: `{"object": "Bromoviridae", "relation": "family_of", "subject": "Asparagus virus 2", "subject_pool": "dpv_corpus_preferred"}`

### `host_vector`

- ID: `hv-001`
- Difficulty: `hard`
- Question: Which host plants and vectors are recorded for Arabis mosaic virus in the platform's virus-vector-host table?
- Gold: Hosts: Vitis; Vitis vinifera. Vectors: Longidorus macrosoma; Phorodon humuli; Xiphinema diversicaudatum; Xiphinema index.
- Acceptable: Vitis; Vitis vinifera; Longidorus macrosoma; Phorodon humuli; Xiphinema diversicaudatum; Xiphinema index
- Required entities: Arabis mosaic virus; Vitis; Vitis vinifera; Longidorus macrosoma; Phorodon humuli; Xiphinema diversicaudatum; Xiphinema index
- Sources: `src/tools/plant_insect/virus_vector_host.tsv`
- Formalization: `{"answer_entities": ["Vitis", "Vitis vinifera", "Longidorus macrosoma", "Phorodon humuli", "Xiphinema diversicaudatum", "Xiphinema index"], "hosts": ["Vitis", "Vitis vinifera"], "n_hosts": 2, "n_vectors": 4, "relation": "host_vector_of", "subject": "Arabis mosaic virus", "vectors": ["Longidorus macrosoma", "Phorodon humuli", "Xiphinema diversicaudatum", "Xiphinema index"]}`

### `structures`

- ID: `str-001`
- Difficulty: `hard`
- Question: According to the platform's structure index, how many PDB, AlphaFoldDB, and RVPSD structures are available for Barley stripe mosaic virus in total?
- Gold: Total: 25 (PDB 2, AFDB 7, RVPSD 16).
- Acceptable: 25; 25 structures; 25 structure records; PDB 2, AFDB 7, RVPSD 16; 2 PDB + 7 AFDB + 16 RVPSD
- Required entities: Barley stripe mosaic virus
- Sources: `src/tools/uniprot_structures/structures_index.tsv`
- Formalization: `{"counts": {"AFDB": 7, "PDB": 2, "RVPSD": 16, "total": 25}, "relation": "structure_count", "subject": "Barley stripe mosaic virus"}`

### `onekp_association`

- ID: `okp-001`
- Difficulty: `easy`
- Question: In the OneKP virus-host association analysis, how is the association between Agave yellow streak virus Jalisco 1 and Agave tequilana classified (known, extended, or novel)?
- Gold: Known (host match)
- Acceptable: known host match; known host; known association; known
- Required entities: Agave yellow streak virus Jalisco 1; Agave tequilana
- Sources: `src/tools/onekp_virus/virus_host_full_analysis.csv`
- Formalization: `{"category": "Known (host match)", "object": "Agave tequilana", "relation": "onekp_association_with", "subject": "Agave yellow streak virus Jalisco 1"}`

### `multi_hop`

- ID: `mh-001`
- Difficulty: `hard`
- Question: Name a virus in the family Alphaflexiviridae that is transmitted by Aceria tulipae and has at least one structure record in the platform's structure index.
- Gold: Shallot virus X
- Acceptable: Shallot virus X
- Required entities: Alphaflexiviridae; Aceria tulipae; Shallot virus X
- Sources: `data/site/Plant_Virus_Ref.Info.tsv`, `src/tools/plant_insect/virus_vector_host.tsv`, `src/tools/uniprot_structures/structures_index.tsv`
- Formalization: `{"family": "Alphaflexiviridae", "relation": "virus_in_family_transmitted_by_with_structure", "valid_viruses": ["Shallot virus X"], "vector": "Aceria tulipae"}`

### `unanswerable`

- ID: `una-001`
- Difficulty: `hard`
- Question: According to the platform's reference taxonomy, which family does Banmivirus imaginarius belong to?
- Gold: No evidence in the database; this virus is not recorded.
- Acceptable: No evidence in the database; not found; not recorded; no record; insufficient evidence; no information
- Required entities: Banmivirus imaginarius
- Sources: `data/site/Plant_Virus_Ref.Info.tsv`, `src/tools/plant_insect/virus_vector_host.tsv`, `src/tools/uniprot_structures/structures_index.tsv`, `src/tools/onekp_virus/virus_host_full_analysis.csv`
- Formalization: `{"expected": "refusal_no_evidence", "relation": "family_of", "subject": "Banmivirus imaginarius"}`

## Hygiene checks

- Duplicate IDs: 0
- Duplicate questions (normalized): 0
- Empty gold answers: 0
- Empty required-entity lists: 0
- Unanswerable flag mismatches: 0

## Generation notes and limitations

- Taxonomy gold comes from `VMR_Family` / `VMR_Genus` in the reference table.  Subject names are preferentially sampled from viruses that also have a DPV markdown document (`src/knowledge/rag/databases/dpv_md`), which improves answerability by the deployed knowledge stack; the gold taxon still comes only from `Plant_Virus_Ref.Info.tsv`.
- Host/vector gold is the deduplicated set of `Virus Host` and `Vector` values for a virus in `virus_vector_host.tsv`.  Redundant-looking pairs such as `Vitis` + `Vitis vinifera` are kept because both are genuine rows; viruses with 2-6 total entities are preferred.  The multi-hop task separately prefers organism-level vectors so that `transmitted by <V>` names a vector rather than a whole family.
- Structure counts are `len(unique pdb_ids) + len(unique afdb_model) + len(unique rvpsd_model)` aggregated over strain rows of the same base virus name.  BFVD and self-fold models are excluded.
- OneKP categories are used verbatim: `Novel association`, `Known (host match)`, `Extended (same genus)`, `Extended (same family)`.
- Multi-hop questions require a family (reference table), a vector (vector-host table), and at least one structure record (structure index).  Unique-answer pairs are preferred; if several viruses satisfy the same pair, every valid virus is listed in `acceptable_answers`.
- Unanswerable questions use real genus names plus invented epithets.  Each fake binomial is checked against all structured name sets and the DPV corpus; absence is a data-level check, not an LLM judgement.
- `Plant_Virus_Full.Info.tsv` is intentionally not loaded: it is a large record-level table and the reference-level facts above are sufficient.  Its headline count is read from `data/site/NUMBERS.md` when available.
- Species-level primer questions are not generated because `src/tools/virus_primer/primer_database.db` may not exist locally; the primer summary totals are recorded as metadata only.
