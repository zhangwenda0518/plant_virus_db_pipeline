<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

# PVDP · Database construction

These modules describe the reference collections. A module name does not identify a released dataset.

| Submodule | Old # | Role |
| :--- | :--- | :--- |
| [prepare/](./prepare/) | 1 | A–G main pipeline: NCBI/ICTV/KEGG download, cleaning, host classification, sequence extraction, clustering/dereplication, evaluation; incremental updates |
| [build_databases/](./build_databases/) | 2 | Build local databases for 18 downstream tools (metabuli, BLAST, …) |
| [host_classify/](./host_classify/) | 5 | Host classification, cross-kingdom analysis, host probability tables, network delivery |
| [genome_proteome/](./genome_proteome/) | 17 | Genome–proteome universe and structural coverage ledger |
| [protein_annotation/](./protein_annotation/) | 23 | Protein function/domain annotation and Protein Cards |
| [orf_annotation/](./orf_annotation/) | 24 | ORF prediction and annotation (orfann) |
| [ncbi_submission/](./ncbi_submission/) | 28 | NCBI GenBank submission package builder (ncbisub) |
| [sequence_features/](./sequence_features/) | 35 | Unified residue-level sequence features |

[Project home](../../README.md) · [Maintenance](../../docs/MAINTENANCE.md)
