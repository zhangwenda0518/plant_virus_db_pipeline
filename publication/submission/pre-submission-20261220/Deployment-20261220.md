# Production deployment record — 20 December 2026

This record describes UI/deployment checks completed on the live PVDP service. It is not evidence of manuscript submission or journal acceptance.

- Public base: https://plantvirusdb.top/
- Server backup for the shared language control: `/opt/backups/manifest_backup_20261220_033039.tar.gz`
- Server backup for the API-tools language fix: `/opt/backups/manifest_backup_20261220_033737.tar.gz`
- Production static manifest observed after deployment: version `202612190016`, 324 files, 106 compressed variants, 0 manifest errors, 0 warnings.
- Shared language control: `https://plantvirusdb.top/i18n.js` returned HTTP 200 and matched the intended local source when checked by SHA-256.
- API/tool guide: `https://plantvirusdb.top/help/api-tools.html` returned HTTP 200 and the English render contained zero visible Han content after the paired-language markup was deployed. The server normalizes its internal data path to the legacy production layout, so the served HTML is not expected to be byte-identical to the five-layer local source.
- Expanded unauthenticated browser check: 43 public routes, all browser navigation status 200 and independent HTTP status 200, zero visible Han content in page bodies. Two frozen literature examples retain a `中文` label on their own language-switch control; the scanner records that control separately and excludes it from page content.
- Cookie observed in a fresh context: first-party `pvdb_guest`, Secure, HttpOnly, SameSite=Lax; its use is disclosed in the privacy page.
- Limits: no form submission, account creation, private-job creation, deletion test, REST/MCP invocation, or real login session was performed in this anonymous page check.

The machine-readable evidence is in `preflight-web-expanded-20261220.json`. The scanner is in `preflight_web.py`.
