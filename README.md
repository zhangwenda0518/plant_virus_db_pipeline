<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

[![PVDP · Plant Virus Database Platform](publication/pvdp-release/banner.svg)](https://plantvirusdb.top/)

**[Open PVDP](https://plantvirusdb.top/)** &nbsp;·&nbsp; [View a completed report](https://plantvirusdb.top/examples/) &nbsp;·&nbsp; [User guide](https://plantvirusdb.top/help/) &nbsp;·&nbsp; [Developer guide](https://plantvirusdb.top/help/api.html)

[![Code license: MIT](https://img.shields.io/badge/code-MIT-007D73)](LICENSE) [![Software release: 2026.12.20](https://img.shields.io/badge/software-2026.12.20-0A7E8C)](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-software-2026.12.20) [![Documentation release](https://img.shields.io/badge/docs-2026.12.19.1-17466B)](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19.1)

**PVDP (Plant Virus Database Platform)** brings together plant virus sequences, taxonomy, literature and disease records. Start with a virus profile to check identifiers and follow references, or open a completed report to see how results are presented without submitting data.

[![Preview of the PVDP website](publication/pvdp-release/site-preview.png)](https://plantvirusdb.top/)

<sub>Desktop previews. Counts in these screenshots reflect the capture date.</sub>

## Explore the platform

| I want to… | Where to start |
| :--- | :--- |
| Find a virus by name and check its identifiers | [Virus profiles](https://plantvirusdb.top/viruspage/) |
| Compare coverage across collections | [Explore data](https://plantvirusdb.top/explore/) · [Collection sizes and definitions](publication/pvdp-release/COUNTS.md) |
| Review the tools available for my data | [Analysis workbench](https://plantvirusdb.top/analyze/) |
| Ask a question and check the cited sources | [Agent workspace](https://plantvirusdb.top/agent/) · [Privacy and data handling](https://plantvirusdb.top/help/agent-privacy.html) |
| Find downloadable files and their descriptions | [Downloads](https://plantvirusdb.top/download.html) |

**Check a citation.** In the [saved example](https://plantvirusdb.top/help/saved-result.html), do the two links refer to different publications or to the same paper?

<details>
<summary><strong>How records, sources and reports connect</strong></summary>

![Public archives, taxonomy and literature meet in virus profiles. Reports and programmatic interfaces provide access to records and sources.](publication/pvdp-release/readme-overview.svg)

</details>

## Choose an interface

| Interface | What it provides |
| :--- | :--- |
| [REST API](https://plantvirusdb.top/api/v1/) | A data catalogue for scripts and applications. See the [OpenAPI specification](https://plantvirusdb.top/api/v1/openapi.json). |
| [MCP and Agent Skills](https://plantvirusdb.top/help/api.html#clients) | Public client packages, documentation and checksums. The reviewed MCP package lists 13 tools. Development files may describe additional tools. |
| Local skill packages | See [skills/](skills/) for retrieval, evidence checking and workflow guidance. |

## Repository layout

| Layer | Directory | Contents |
| :--- | :--- | :--- |
| 1. Sequence database | [src/db_builder/](src/db_builder/README.md) | Source records, classification and update history |
| 2. Knowledge base | [src/knowledge/](src/knowledge/README.md) | Literature, disease records and supporting evidence |
| 3. Analysis tools | [src/tools/](src/tools/README.md) | Individual tool modules and their documentation |
| 4. Website and services | [src/web/](src/web/README.md) | Portal, API, background services and deployment files |
| 5. Data collections | [data/](data/README.md) | Tracked resources and local data links |

[Documentation](docs/README.md) · [Architecture](docs/ARCHITECTURE.md) · [Module map](docs/MODULE_MAP.md)

<details>
<summary><strong>1. Sequence database · src/db_builder/</strong></summary>

| Submodule | Old # | Role |
| :--- | :--- | :--- |
| [prepare/](src/db_builder/prepare/) | 1 | A–G main pipeline: NCBI/ICTV/KEGG download, cleaning, host classification, sequence extraction, clustering/dereplication, evaluation; incremental updates |
| [build_databases/](src/db_builder/build_databases/) | 2 | Build local databases for 18 downstream tools (metabuli, BLAST, …) |
| [host_classify/](src/db_builder/host_classify/) | 5 | Host classification, cross-kingdom analysis, host probability tables, network delivery |
| [genome_proteome/](src/db_builder/genome_proteome/) | 17 | Genome–proteome universe and structural coverage ledger |
| [protein_annotation/](src/db_builder/protein_annotation/) | 23 | Protein function/domain annotation and Protein Cards |
| [orf_annotation/](src/db_builder/orf_annotation/) | 24 | ORF prediction and annotation (orfann) |
| [ncbi_submission/](src/db_builder/ncbi_submission/) | 28 | NCBI GenBank submission package builder (ncbisub) |
| [sequence_features/](src/db_builder/sequence_features/) | 35 | Unified residue-level sequence features |

</details>

<details>
<summary><strong>2. Knowledge base · src/knowledge/</strong></summary>

| Submodule | Old # | Role |
| :--- | :--- | :--- |
| [rag/](src/knowledge/rag/) | 6 | Knowledge retrieval and RAG QA (keyword engine + Qdrant/embedding/rerank stack) |
| [literature_tracker/](src/knowledge/literature_tracker/) | 7 | Multi-source literature tracking, AI summaries, daily reports |
| [symptom_harvest/](src/knowledge/symptom_harvest/) | 21 | Symptom photo/text harvesting |
| [disease_entities/](src/knowledge/disease_entities/) | 31 | Disease entity and evidence layer (PVDB-D) |
| [quarantine_registry/](src/knowledge/quarantine_registry/) | 34 | Plant virus quarantine regulatory registry, host tree and MaxEnt pilot |
| [sirna_antiviral/](src/knowledge/sirna_antiviral/) | 37 | siRNA/RNAi antiviral evidence and sequence layer |
| [virus_descriptions/](src/knowledge/virus_descriptions/) | 39 | DPVweb full-text descriptions |
| [virus_profiles/](src/knowledge/virus_profiles/) | 40 | Per-virus profile aggregation across five modules |
| [literature_gapfill/](src/knowledge/literature_gapfill/) | 47 | Literature gap-filling pipeline |
| [outbreak_context/](src/knowledge/outbreak_context/) | 51 | Outbreak context collection layer |

</details>

<details>
<summary><strong>3. Analysis tools · src/tools/</strong></summary>

| Submodule | Old # | Role |
| :--- | :--- | :--- |
| [virus_explorer/](src/tools/virus_explorer/) | 3 | Dash interactive data explorer (space-time, variation, vector networks, profiles) |
| [virus_primer/](src/tools/virus_primer/) | 4 | Five-stage diagnostic primer pipeline, LAMP design, web service |
| [plant_insect/](src/tools/plant_insect/) | 8 | Virus–vector–host relation database (VH + WUR) |
| [identify/](src/tools/identify/) | 9 | Metagenomic contig classifier Identify |
| [virus_photos/](src/tools/virus_photos/) | 10 | Multi-source symptom photo gallery and harvesters |
| [antiviral_genes/](src/tools/antiviral_genes/) | 11 | Antiviral gene atlas (NLR/sRNA/UPS/miRNA) |
| [pamirdb/](src/tools/pamirdb/) | 12 | PV-miRNA target prediction workbench |
| [onekp_virus/](src/tools/onekp_virus/) | 13 | 1KP transcriptome virus dashboard |
| [rvpsd_structures/](src/tools/rvpsd_structures/) | 14 | RVPSD protein 3D structure viewer |
| [uniprot_structures/](src/tools/uniprot_structures/) | 15 | UniProt/representative-genome structure reconciliation atlas |
| [fold_web/](src/tools/fold_web/) | 16 | ColabFold batch prediction platform |
| [homology_modeling/](src/tools/homology_modeling/) | 18 | Modeller homology modelling batch pipeline |
| [coverage_audit/](src/tools/coverage_audit/) | 20 | Full-library coverage audit and gap layers |
| [agent_benchmark/](src/tools/agent_benchmark/) | 22 | Agent benchmark dataset and runner |
| [lucaprot/](src/tools/lucaprot/) | 25 | LucaProt RdRP discrimination |
| [serratus_explorer/](src/tools/serratus_explorer/) | 26 | Serratus SRA plant-virus explorer |
| [acvirus_plant/](src/tools/acvirus_plant/) | 27 | ACVirus plant-virus reference library implementation |
| [chemistry/](src/tools/chemistry/) | 29 | Antiviral chemistry and activity layer |
| [docking/](src/tools/docking/) | 30 | Compound × viral protein docking and structure-prediction API |
| [immunity_inducers/](src/tools/immunity_inducers/) | 32 | Plant immunity inducer structured layer |
| [mirna_targets/](src/tools/mirna_targets/) | 33 | miRNA targets and host chain |
| [rna_structure/](src/tools/rna_structure/) | 36 | RNA secondary structure layer |
| [symptom_differential/](src/tools/symptom_differential/) | 38 | Host + symptom → candidate virus differential view |
| [genome_maps/](src/tools/genome_maps/) | 41 | Genome maps (gbdraw → SVG) |
| [wasm_consensus/](src/tools/wasm_consensus/) | 42 | In-browser consensus sequence builder (WASM) |
| [sdt_wasm/](src/tools/sdt_wasm/) | 43 | SDT sequence demarcation tool (WASM/JS) |
| [phylo_synteny/](src/tools/phylo_synteny/) | 44 | Phylogeny + genome synteny viewer |
| [taxablast/](src/tools/taxablast/) | 45 | ICTV TaxaBLAST integration |
| [virus_globe/](src/tools/virus_globe/) | 48 | k-mer composition 3D virus globe |
| [marker_phylo/](src/tools/marker_phylo/) | 49 | Marker-gene phylogeny |
| [sra_surveillance/](src/tools/sra_surveillance/) | 50 | SRA plant-virus surveillance |
| [control_detection/](src/tools/control_detection/) | 52 | Control and detection layer |

</details>

<details>
<summary><strong>4. Website and services · src/web/</strong></summary>

| Path | Origin | Role |
| :--- | :--- | :--- |
| [site/](src/web/site/) | `docs/` | Static site (portal, reference, explore, profiles, help, tools, static assets) |
| [api_gateway/](src/web/api_gateway/) | 19 | Unified read-only REST API (`/api/v1/`) and Agent Runtime |
| [explore_hub/](src/web/explore_hub/) | 46 | Dimension-based exploration hub (`/explore/`) |
| [tools/](src/web/tools/) | root `tools/` | Site backend job services (`vgv_jobs`, `analyze_jobs`, …) and build/i18n tools |
| [metrics/](src/web/metrics/) | root `metrics/` | Platform metric ledger (`metrics.json` generator) |
| [deploy/](src/web/deploy/) | root `deploy/` + nginx configs | nginx/systemd configs, route checks and deploy scripts |

</details>

<details>
<summary><strong>5. Data collections · data/</strong></summary>

Large datasets are not bundled with the source code. See the [data guide](data/README.md) and [link manifest](data/link_manifest.json) for local paths.

</details>

<details>
<summary><strong>Reference documents and historical reports</strong></summary>

| Document | Content |
| :--- | :--- |
| [docs/README.md](docs/README.md) | Documentation index |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Five-layer architecture, boundaries, runtime paths and deployment changes |
| [docs/MODULE_MAP.md](docs/MODULE_MAP.md) | Full old-numbered-module → new-path mapping |
| [docs/MIGRATION_2026-12-19.md](docs/MIGRATION_2026-12-19.md) | 2026-12-19 restructuring record and rollback notes |
| [docs/TECHNICAL_REPORT.md](docs/TECHNICAL_REPORT.md) | Technical report (historical) |
| [docs/PVDP_Methods_20261210.md](docs/PVDP_Methods_20261210.md) | Methods and data definitions |
| [docs/DATA_SOURCES_20261212.md](docs/DATA_SOURCES_20261212.md) | Data sources |
| [docs/REF_ANNOTATION.md](docs/REF_ANNOTATION.md) | Reference annotation notes |
| [docs/SITE_README.md](docs/SITE_README.md) | Static site routes and file structure |
| [docs/reports/](docs/reports/) | Audit, evaluation, deployment and review reports |

</details>

## Developer setup

The repository is not a complete server image. Local checks depend on the installed packages and available datasets.

<details>
<summary><strong>Requirements and local checks</strong></summary>

### Requirements

- Recommended: Linux / Windows, Python 3.10–3.12, Git
- Dependencies: [requirements.txt](requirements.txt) · Test settings: [pyproject.toml](pyproject.toml)
- Cross-platform environment: [pixi.toml](pixi.toml) + [pixi.lock](pixi.lock) (`pixi install`)
- Services: Flask, Dash, FastAPI, SQLite, Qdrant; analysis tools additionally need BLAST, MAFFT, FastTree, mmseqs2, ViennaRNA/gbdraw, etc. (see each module README/script)

### Local setup and checks

```bash
# 1. Create local data-layer links after cloning
python scripts/setup_data_links.py
python scripts/setup_data_links.py --status

# 2. Verify unified configuration and core data paths
python config.py

# 3. Run top-level regression tests
python -m pytest tests -q

# 4. Site quality gate (requires full site data)
python scripts/check_site_quality.py
```

</details>

[Contributing](CONTRIBUTING.md) · [Maintenance](docs/MAINTENANCE.md) · [Configuration](config.py) · [Scripts](docs/SCRIPTS_OVERVIEW.md)

## Data definitions and versions

The **live website**, **software** and **data collections** have separate release schedules. For a reproducible citation, record the collection, its counting unit, the edition or access date, and the software tag or commit. The [platform source release](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-software-2026.12.20) is the tagged software archive, while the [documentation release](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) is documentation only. Neither is a released fixed database edition. See the [corrected counts](publication/pvdp-release/COUNTS.md) before quoting figures from the archived ZIP.

- Local site data version: `data/site/DATA_VERSION`
- Public counts and definitions: `publication/pvdp-release/COUNTS.md`
- Data sources: `docs/DATA_SOURCES_20261212.md`
- Changelog: [CHANGELOG.md](CHANGELOG.md) · [Website updates](https://plantvirusdb.top/help/releases.html) · [GitHub releases](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases)

## Citation and reuse

Use [CITATION.cff](CITATION.cff) for software attribution and [How to cite PVDP](https://plantvirusdb.top/citation.html) for the website. Cite the original data providers separately.

The [MIT license](LICENSE) applies to original PVDP code. It does not grant blanket rights to third-party data, photographs, publications or models. Check the [reuse guide](publication/pvdp-release/RIGHTS.md) and the [data policy](https://plantvirusdb.top/license.html) for the material you intend to use.
