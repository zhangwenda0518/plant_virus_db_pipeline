<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

# PVDP · Plant Virus Database Platform

PVDP connects plant virus records with taxonomy, published research and disease information. Browse a virus profile, explore a collection or review an analysis of your own data. Reports distinguish **results calculated from the submitted data** from **observations reported in earlier studies**.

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

## Versions and reproducibility

The **live website**, **software** and **data collections** have separate release schedules. For a reproducible citation, record the collection, its counting unit, the edition or access date, and the software tag or commit. The [documentation release](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) is not a frozen database or a complete server distribution. See the [corrected counts](publication/pvdp-release/COUNTS.md) before quoting figures from the archived ZIP.

[Website updates](https://plantvirusdb.top/help/releases.html) · [GitHub releases](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases) · [Change log](CHANGELOG.md)

<details>
<summary><strong>Repository layout and deployment scope</strong></summary>

- **Source code (`src/`):** four layers — [src/db_builder/](src/db_builder/) (plant sequence database construction), [src/knowledge/](src/knowledge/) (knowledge base construction), [src/tools/](src/tools/) (analysis tools) and [src/web/](src/web/) (website: static site `src/web/site/`, REST API gateway, explore hub and deployment configs).
- **Data layer (`data/`):** canonical reference datasets, site runtime data (`data/site/`), genome annotations, structures, literature and per-module datasets. See [data/README.md](data/README.md).
- **Documentation (`docs/`):** platform architecture, module map, migration notes and technical reports. See [docs/README.md](docs/README.md).
- **Dependencies:** the [Python requirements](requirements.txt), [Pixi environment](pixi.toml) and [lockfile](pixi.lock) describe dependencies, not a complete deployment.
- **Hosting:** the public service uses Linux, Python 3.10–3.12, Flask, Dash, FastAPI, SQLite and Qdrant. Nginx handles HTTPS and systemd manages services. Self-hosting requires separate data, service configuration, credentials and applicable third-party permissions.
- **Publication materials:** [public documentation](publication/pvdp-release/) covers citation, counts and reuse. A development checkout is not a verified data edition.

[Archived module directory and deployment notes (Chinese)](https://github.com/zhangwenda0518/plant_virus_db_pipeline/blob/5efb747cd32b4bcd6c96f0c55401a3f407549a47/README.md#L36) · Historical reference only.

</details>

## Citation and reuse

Use [CITATION.cff](CITATION.cff) for software attribution and [How to cite PVDP](https://plantvirusdb.top/citation.html) for the website. Cite the original data providers separately.

The [MIT license](LICENSE) applies to original PVDP code. It does not grant blanket rights to third-party data, photographs, publications or models. Check the [reuse guide](publication/pvdp-release/RIGHTS.md) and the [data policy](https://plantvirusdb.top/license.html) for the material you intend to use.
