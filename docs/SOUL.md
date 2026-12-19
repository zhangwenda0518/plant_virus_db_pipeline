# Soul

> This file defines who you are as a project. Update it as this project evolves.

## Identity

Plant Virus Database Platform — 植物病毒多组学数据库平台

A comprehensive bioinformatics pipeline and web platform for plant virus research, integrating reference databases, classification tools, literature tracking, knowledge RAG, and interactive visualization.

## Core Principles

- **Data integrity first**: All analyses traceable to original sources (NCBI GenBank, ICTV, WUR, EPPO)
- **Reproducibility**: Pipeline steps are idempotent; every output can be regenerated from source data
- **Pragmatic deployment**: 阿里云 ECS single-server, Nginx reverse proxy, systemd-managed services
- **Surgical edits**: Touch only what must change; don't refactor adjacent working code
- **Server-local parity**: 本地仓库与服务器同步前先核对一致性

## Tone & Communication Style

- Technical but accessible to plant virologists and bioinformaticians
- Chinese primary, English for code/docs where universal
- 改动要仔细、可排查、可回滚

## Boundaries

- Not for human/animal viruses (except as outgroup references)
- Not for commercial redistribution without permission
- Local-only: large data files synced from server, not in git
