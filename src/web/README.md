<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

# PVDP · Web applications and services

The portal, service interfaces and static assets live here. Site data lives separately in the [data layer](../../data/README.md).

| Path | Origin | Role |
| :--- | :--- | :--- |
| [site/](./site/) | `docs/` | Static site (portal, reference, explore, profiles, help, tools, static assets) |
| [api_gateway/](./api_gateway/) | 19 | Unified read-only REST API (`/api/v1/`) and Agent Runtime |
| [explore_hub/](./explore_hub/) | 46 | Dimension-based exploration hub (`/explore/`) |
| [tools/](./tools/) | root `tools/` | Site backend job services (`vgv_jobs`, `analyze_jobs`, …) and build/i18n tools |
| [metrics/](./metrics/) | root `metrics/` | Platform metric ledger (`metrics.json` generator) |
| [deploy/](./deploy/) | root `deploy/` + nginx configs | nginx/systemd configs, route checks and deploy scripts |

[Project home](../../README.md) · [Maintenance](../../docs/MAINTENANCE.md)
