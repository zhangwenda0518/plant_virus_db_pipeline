# PVDB analysis report — TMV example (end_to_end)

- **data_version**: `2026-12-07`
- **engine_version**: `1.0.0`
- **generated**: `2026-12-17T00:00:00Z`
- **schema**: `pvdb-analyze/1`
- **primary_query_id**: `NC_001367.1`
- Exported: 2026-12-18T07:44:51Z

## Summary

- Sequences: 1 · classified: 1 · uncertain: 0 · total nt: 6395

| query_id | species_ictv | species_ncbi | family | genus | status | confidence | best_accession | aligned_identity_pct | kmer_containment | length | n_diseases | n_evidence_records | n_hosts | n_orfs | n_primers | n_regulatory_rows | n_vectors | reason | title |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NC_001367.1 | Tobamovirus tabaci | Tobacco mosaic virus | Virgaviridae | Tobamovirus | classified | high | NC_001367.1 | 100.0 | 1.0 | 6395 | 6 | 0 | 104 | 24 | 15 | 7 | 3 |  | TMV example (end_to_end) |


## Classification & closest hits

**Best hit:** `NC_001367.1` · Tobamovirus tabaci · Virgaviridae / Tobamovirus · confidence high · containment 1 · identity 100%

| accession | species | containment | jaccard | aligned_identity_pct |
| --- | --- | --- | --- | --- |
| NC_001367.1 | Tobamovirus tabaci | 1.0 | 1.0 | 100.0 |
| FR878069.1 | Tobamovirus tabaci | 0.071942 | 0.036452 | — |
| DQ211985.1 | Tobamovirus tabaci | 0.064748 | 0.064439 | — |
| NC_009041.1 | Tobamovirus rehmanniae | 0.040767 | 0.021739 | — |
| NC_028478.1 | Tobamovirus fructirugosum | 0.035971 | 0.018519 | — |


## Hosts, vectors & transmission

- Hosts: 104 · vectors: 3 · transmission rows: 4

**Top hosts**

| name | count | source |
| --- | --- | --- |
| Nicotiana tabacum | 624 | virus_host_full |
| Solanum lycopersicum | 29 | virus_host_full |
| Capsicum annuum | 19 | virus_host_full |
| Homo sapiens | 14 | virus_host_full |
| Petunia x hybrida | 10 | virus_host_full |
| Physalis peruviana | 8 | virus_host_full |
| Solanum tuberosum | 8 | virus_host_full |
| Solanum melongena | 7 | virus_host_full |
| Nicotiana benthamiana | 6 | virus_host_full |
| Paris polyphylla | 6 | virus_host_full |


**Vectors:** Cerotoma trifurcata, Mythimna separata, Myzus persicae

| vector | host | mode | evidence_doi |
| --- | --- | --- | --- |
| Myzus persicae | Nicotiana tabacum |  | 10.1002/ps.7817 |
| Cerotoma trifurcata | Nicotiana tabacum |  | 10.1002/ps.7817 |
| Mythimna separata | Nicotiana tabacum |  | 10.1002/ps.7817 |
|  |  | The epidemiology of tomato mosaic. IX. Transmission of TMV by birds | 10.1007/pl00012924 |


## Diseases & symptoms

| id | name | evidence_status | symptoms |
| --- | --- | --- | --- |
| PVDB-D00388 | Tobacco mosaic | supported | Mosaic |
| PVDB-D00668 | Pepper mosaic | curated |  |
| PVDB-D00669 | Tomato mosaic | curated | Mosaic |
| PVDB-D00699 | radish mosaic virus disease | plantpad | Mosaic |
| PVDB-D00706 | pepper virus disease | plantpad |  |
| PVDB-D00711 | tobacco virus disease | plantpad |  |


## Quarantine / regulatory

- Jurisdictions: IND, JOR, MEX, NIC, SDN, STP

| iso3 | name | status_group | status_raw |
| --- | --- | --- | --- |
| IND | India | quarantine | Quarantine pests |
| JOR | Jordan | quarantine | Quarantine pest (Jordan list) |
| MEX | Mexico | quarantine | Quarantine pests |
| NIC | Nicaragua | regulated | Regulated pest (Nicaragua 2023 list) |
| SDN | Sudan | quarantine | Quarantine pest (Sudan, zero tolerance) |
| SDN | Sudan | rnqp | Regulated non-quarantine pest (Sudan, tolerance 0-5) |
| STP | Sao Tome and Principe | regulated | Regulated pest (Sao Tome and Principe list) |


## Detection primers

- Pairs: 15 · rows: 22

| pair_id | type | fwd | rev |
| --- | --- | --- | --- |
| P97879 | PCR | AAAGGCACACGCTGTCAATTC | TTCGAACCCCTAAACACCGAG |
| P97880 | PCR | TCTGAGCAATGAAAGCGGTCT | GAATTGACAGCGTGTGCCTTT |
| P97881 | PCR | AAGAGATGGTCAGTGGTGCAG | TTCGAACCCCTAAACACCGAG |
| P97882 | PCR | AAAGGCACACGCTGTCAATTC | CTGCACCACTGACCATCTCTT |
| P97883 | PCR | GGAACTGTCGGTGCTTAAGGA | GTCCACGAGAACAACCTTTGC |
| P97887 | TILED | acagctaccacatcagctttgtt | gcgcgtcctcttactggtct |
| P97888 | TILED | tccatacttgttacgcagccttt | gctcagaaccgcgactataactttt |
| P97889 | TILED | ggtgatgcattagagatcagggt | cgtaaatgaatcaacggttcgga |


## ORF prediction

- ORFs: 24 (returned 24; min length 100 nt)

| orf_id | strand | start | end | length_nt | length_aa |
| --- | --- | --- | --- | --- | --- |
| q_ORF1 | + | 69 | 3419 | 3351 | 1116 |
| q_ORF2 | + | 3495 | 4919 | 1425 | 474 |
| q_ORF3 | + | 4903 | 5709 | 807 | 268 |
| q_ORF4 | + | 5712 | 6191 | 480 | 159 |
| q_ORF5 | - | 1433 | 1864 | 432 | 143 |
| q_ORF6 | - | 4230 | 4637 | 408 | 135 |
| q_ORF7 | - | 517 | 789 | 273 | 90 |
| q_ORF8 | - | 1157 | 1426 | 270 | 89 |
| q_ORF9 | - | 2474 | 2734 | 261 | 86 |
| q_ORF10 | - | 6096 | 6335 | 240 | 79 |
| q_ORF11 | - | 2325 | 2534 | 210 | 69 |
| q_ORF12 | + | 4066 | 4272 | 207 | 68 |


## Phylogeny (exploratory)

- Method: Neighbor-joining on k-mer Jaccard distance (exploratory)
- Tips: 6

_Exploratory tree from k-mer Jaccard distances (1 - Jaccard, clipped to [0,1]) among the query and top 5 reference hits; not a substitution-model phylogeny._

```newick
(ref_NC_028478.1:0.49509,(ref_DQ211985.1:0.47948,(query_NC_001367.1:0.00000,ref_NC_001367.1:0.00000):0.45608):0.02787,(ref_FR878069.1:0.48223,ref_NC_009041.1:0.49013):0.00200);
```

## Sources & provenance

| dataset | layer | n | version |
| --- | --- | --- | --- |
| docs/data/Plant_Virus_Ref.nr.fasta | screening_panel | 8567 | 2026-12-07 |
| docs/data/Plant_Virus_Ref.nr.Info.tsv | reference_metadata | 10 | 2026-12-07 |
| docs/data/virus_host_full.json | host_range | 104 | 2026-12-07 |
| docs/data/relation_evidence.json | transmission_evidence | 4 | 2026-12-07 |
| docs/data/disease_layers_index.json | diseases_symptoms | 6 | 2026-12-07 |
| docs/data/virus_regulatory_status.json | regulatory_status | 7 | 2026-12-07 |
| docs/data/primers/primer_reference.tsv | primers | 22 | 2026-12-07 |
| docs/data/evidence.json | evidence_records | 0 | 2026-12-07 |


---
_Similarity-based exploratory analysis output, not a diagnostic conclusion. Data version 2026-12-07; cite the dataset id and retrieval date._
