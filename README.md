<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

# PVDP · Plant Virus Database Platform

PVDP (Plant Virus Database Platform) connects plant virus records with taxonomy, published research, disease/quarantine information and online analysis tools. The repository separates the platform into five layers:

1. `src/db_builder/` — plant sequence database construction
2. `src/knowledge/` — knowledge base construction
3. `src/tools/` — analysis tools
4. `src/web/` — website / services
5. `data/` — data layer

Documentation lives in `docs/`. Original PVDP code is released under the MIT license; third-party data, photographs, publications and models keep their own terms (see [reuse guide](publication/pvdp-release/RIGHTS.md)).

**[Open PVDP](https://plantvirusdb.top/)** &nbsp;·&nbsp; [View a completed report](https://plantvirusdb.top/examples/) &nbsp;·&nbsp; [User guide](https://plantvirusdb.top/help/) &nbsp;·&nbsp; [Developer guide](https://plantvirusdb.top/help/api.html)

![Public archives, taxonomy and literature meet in virus profiles. Reports and programmatic interfaces provide access to records and sources.](publication/pvdp-release/readme-overview.svg)

## Explore the platform

| I want to… | Where to start |
| :--- | :--- |
| Find a virus by name and check its identifiers | [Virus profiles](https://plantvirusdb.top/viruspage/) |
| Compare coverage across collections | [Explore data](https://plantvirusdb.top/explore/) · [Collection sizes and definitions](publication/pvdp-release/COUNTS.md) |
| Review the tools available for my data | [Analysis workbench](https://plantvirusdb.top/analyze/) |
| Ask a question and check the cited sources | [Agent workspace](https://plantvirusdb.top/agent/) · [Privacy and data handling](https://plantvirusdb.top/help/agent-privacy.html) |
| Find downloadable files and their descriptions | [Downloads](https://plantvirusdb.top/download.html) |

**New to PVDP?** The [completed report](https://plantvirusdb.top/examples/) opens without starting a job. For a shorter exercise, open the [citation example](https://plantvirusdb.top/help/saved-result.html) and check whether two source links point to independent publications.

## Choose an interface

| Interface | What it provides |
| :--- | :--- |
| [REST API](https://plantvirusdb.top/api/v1/) | A data catalogue for scripts and applications. See the [OpenAPI specification](https://plantvirusdb.top/api/v1/openapi.json). |
| [MCP and Agent Skills](https://plantvirusdb.top/help/api.html#clients) | Public client packages, documentation and checksums. The reviewed MCP package lists 13 tools. Development files may describe additional tools. |
| Local skill packages | See [skills/](skills/) for retrieval, evidence checking and workflow guidance. |

---

## Repository layout

```text
plant_virus_db_pipeline/
├── src/                         # code layer (source, templates, configs)
│   ├── db_builder/              # 1. plant sequence database construction
│   ├── knowledge/               # 2. knowledge base construction
│   ├── tools/                   # 3. analysis tools
│   └── web/                     # 4. website / services
│       ├── site/                #    static site (portal/reference/explore/profiles/help)
│       ├── api_gateway/         #    unified REST API (/api/v1/) and Agent Runtime
│       ├── explore_hub/         #    dimension-based exploration hub (/explore/)
│       ├── tools/               #    site backend job services, build/i18n scripts
│       ├── metrics/             #    platform metric ledger
│       └── deploy/              #    nginx / systemd / deployment scripts
├── data/                        # 5. data layer
│   ├── site/                    #    site runtime data (formerly docs/data/)
│   ├── modules/                 #    per-module datasets
│   ├── genome_annotations/      #    GenBank annotations
│   ├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
│   ├── imports/ out/ analysis/ pvdp_overviews/
│   ├── overrides.json virion_specs.json
│   ├── link_manifest.json       #    local module-data compatibility links
│   └── README.md
├── docs/                        # architecture, module map, migration, reports, methods
├── scripts/                     # repository build / deploy / validation scripts
├── tests/                       # top-level regression tests
├── skills/                      # Agent Skills packages
├── publication/                 # papers, releases and review materials
├── config.py                    # unified path/data configuration
├── virus_names.py               # shared virus-name resolution
├── pixi.toml / pixi.lock / pyproject.toml / requirements.txt
├── CHANGELOG.md / CITATION.cff / LICENSE
└── .github/ .githooks/
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the layer boundaries and [docs/MODULE_MAP.md](docs/MODULE_MAP.md) for the full old-numbered-module mapping.

### 1. Sequence database construction — `src/db_builder/`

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

### 2. Knowledge base construction — `src/knowledge/`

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

### 3. Analysis tools — `src/tools/`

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
| [dsrnamax/](src/tools/dsrnamax/) | — | dsRNA design / off-target analysis |

### 4. Website / services — `src/web/`

| Path | Origin | Role |
| :--- | :--- | :--- |
| [site/](src/web/site/) | `docs/` | Static site (portal, reference, explore, profiles, help, tools, static assets) |
| [api_gateway/](src/web/api_gateway/) | 19 | Unified read-only REST API (`/api/v1/`) and Agent Runtime |
| [explore_hub/](src/web/explore_hub/) | 46 | Dimension-based exploration hub (`/explore/`) |
| [tools/](src/web/tools/) | root `tools/` | Site backend job services (`vgv_jobs`, `analyze_jobs`, …) and build/i18n tools |
| [metrics/](src/web/metrics/) | root `metrics/` | Platform metric ledger (`metrics.json` generator) |
| [deploy/](src/web/deploy/) | root `deploy/` + nginx configs | nginx/systemd configs, route checks and deploy scripts |

Main production routes on `https://plantvirusdb.top/`: `/` portal, `/viruspage/` profiles, `/explore/`, `/analyze/`, `/agent/`, `/reference/`, `/full/`, `/download.html`, `/submit.html`, `/api/v1/`, `/help/`, plus tool routes such as `/primers/`, `/vector/`, `/identify/`, `/structures3d/`, `/foldweb/`, `/docking/`, `/taxablast/`, `/orfann/`, `/sra/`, `/serratus/`, `/knowledge/`, `/literature/`, `/pamirdb/`, `/photos/`, `/genes/`, `/chem/`, `/globe/`, `/tools/walrus/`, `/tools/wasm-consensus/`, `/tools/evolution/`, `/tools/phylo/`, `/tools/sdt/` (full list in [docs/SITE_README.md](docs/SITE_README.md) and [src/web/deploy/plant-virus.conf](src/web/deploy/plant-virus.conf)).

### 5. Data layer — `data/`

```text
data/
├── README.md                 # data layer documentation
├── link_manifest.json        # 95 local links: module-relative data paths -> data/
├── site/                     # site runtime data (formerly docs/data/; nginx /data/ target)
├── modules/<name>/           # per-module data (same internal layout as before)
├── genome_annotations/       # 8,465 GenBank annotation files
├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
├── imports/ out/ analysis/ pvdp_overviews/
├── overrides.json            # manual overrides (must be tracked)
└── virion_specs.json         # virion morphology curation layer (must be tracked)
```

- Module code reaches its data through the local compatibility links recorded in `data/link_manifest.json`:

  ```bash
  python scripts/setup_data_links.py          # Windows: NTFS junction; Linux/macOS: relative symlink
  python scripts/setup_data_links.py --status # verify all links
  ```

- Link paths are git-ignored; the GitHub tree keeps the real files under `data/`. Bulk untracked datasets are ignored by `.gitignore`, while curated data files tracked before the reorganization remain tracked.
- Site data directory is `config.DATA_DIR` (default `PROJECT_ROOT/data/site`, override with `PVDB_DATA_DIR`).

### Documentation — `docs/`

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

---

## Quick start

### Requirements

- Recommended: Linux / Windows, Python 3.10–3.12, Git
- Dependencies: [requirements.txt](requirements.txt), [pyproject.toml](pyproject.toml)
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

### Common entry points

```bash
# Main sequence-database pipeline (A–G stages; see --help)
bash src/db_builder/prepare/run_all.sh --help

# Incremental update
bash src/db_builder/prepare/H0_run_incremental.sh --help

# Downstream database builder
python src/db_builder/build_databases/build_virus_db.py --help

# Rebuild the metrics ledger (writes data/site/metrics.json)
PYTHONPATH=src/web python -m metrics.compute
PYTHONPATH=src/web python -m metrics.compute --check

# Site metadata and quality checks
python scripts/build_site_meta.py
python scripts/check_site_quality.py
```

Read each module's `README.md` for module-specific usage; a top-level script overview is in [docs/SCRIPTS_OVERVIEW.md](docs/SCRIPTS_OVERVIEW.md).

### Deployment (production reference)

- Server root: `/opt/plant_virus_db/plant_virus_db_pipeline/`
- Static site root: `src/web/site/`; site data: `data/site/` (nginx aliases `/data/`, `/reference/data/`, `/photos/data/`)
- nginx sources: [src/web/deploy/plant-virus.conf](src/web/deploy/plant-virus.conf), [plant-virus.norm.conf](src/web/deploy/plant-virus.norm.conf) (plus historical `nginx_full.conf`, `_new_conf_staging.conf`)
- systemd units live with their modules (e.g. `src/tools/virus_explorer/virus-explorer.service`, `src/web/api_gateway/api-gateway.service`, `src/web/tools/vgv_jobs/vgv-jobs.service`); `WorkingDirectory`/`ExecStart` point to the new paths
- Deploy helpers: `src/web/deploy/` and `scripts/` (e.g. `scripts/deploy_metrics.sh`, `scripts/deploy_site.sh`)
- Server-only datasets should be moved under `data/modules/<module>/` and linked via `scripts/setup_data_links.py` before starting services

## Paths and configuration

- Unified entry: [config.py](config.py)
  - `PROJECT_ROOT`: repository root (derived from `config.py` location)
  - `DATA_DIR`: defaults to `PROJECT_ROOT/data/site` (override with `PVDB_DATA_DIR`)
  - `PIPELINE_OUTPUTS` / `PRIMER_OUTPUTS` / `HOST_OUTPUTS` / `PROTEIN_ANN_OUTPUTS` can be overridden by `PVDB_<KEY>` environment variables
- Module code resolves paths via `__file__`-relative expressions or `config.py` constants; cross-layer depth was updated during restructuring.
- Put new datasets under `data/`, never under `src/`. Avoid committing single files >100 MB (GitHub hard limit); use release bundles or download scripts.

## Data definitions and versions

The **live website**, **software** and **data collections** have separate release schedules. For a reproducible citation, record the collection, its counting unit, the edition or access date, and the software tag or commit. The [documentation release](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) is not a frozen database or a complete server distribution. See the [corrected counts](publication/pvdp-release/COUNTS.md) before quoting figures from the archived ZIP.

- Authoritative data version: `data/site/DATA_VERSION`
- Public counts and definitions: `publication/pvdp-release/COUNTS.md`
- Data sources: `docs/DATA_SOURCES_20261212.md`
- Changelog: [CHANGELOG.md](CHANGELOG.md) · [Website updates](https://plantvirusdb.top/help/releases.html) · [GitHub releases](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases)

## Development conventions

1. **Layer boundaries:** `src/` holds code only; `data/` holds data only; `docs/` holds documentation. Do not write datasets into `src/`.
2. **New modules:** place under `src/<layer>/<module>/`, register in the layer `README.md` and [docs/MODULE_MAP.md](docs/MODULE_MAP.md), and add a module-level README.
3. **Data access:** prefer `config.py` or the `data/link_manifest.json` convention; update the link manifest when adding data directories and run `python scripts/setup_data_links.py`.
4. **Tests:** run `python -m pytest tests -q` and `python scripts/check_site_quality.py` when touching site/config/shared paths.
5. **Large files:** do not commit >100 MB single files or bulk harvested corpora (GitHub hard limit 100 MB); use download/rebuild scripts or release archives.
6. **Restructuring history:** the 2026-12-19 migration of 52 numbered modules to the five-layer layout is documented in [docs/MODULE_MAP.md](docs/MODULE_MAP.md) and [docs/MIGRATION_2026-12-19.md](docs/MIGRATION_2026-12-19.md).

## Citation and reuse

Use [CITATION.cff](CITATION.cff) for software attribution and [How to cite PVDP](https://plantvirusdb.top/citation.html) for the website. Cite the original data providers separately.

The [MIT license](LICENSE) applies to original PVDP code. It does not grant blanket rights to third-party data, photographs, publications or models. Check the [reuse guide](publication/pvdp-release/RIGHTS.md) and the [data policy](https://plantvirusdb.top/license.html) for the material you intend to use.
