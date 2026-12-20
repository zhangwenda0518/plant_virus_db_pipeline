# PVDP submission readiness — 20 December 2026

This is an internal status record, not a journal decision or submission receipt.

| Area | Status | Evidence or remaining action |
|---|---|---|
| English language-switch label on shared pages | Done | `src/web/site/i18n.js`; live pages show `ZH` in English mode |
| Output-format page | Done and deployed | Generated headings, downstream titles, table-of-contents labels and footer links use English/Chinese pairs; live browser checks in both languages returned zero findings |
| Tool API reference language separation | Done and deployed | `help/api-tools.html`; paired English/Chinese spans and parser-safe language CSS |
| Expanded public English check | Done | 43 public routes returned HTTP 200 in an unauthenticated browser; no Han text in page content. The two frozen literature examples retain a language-switch label reading “中文”; the scanner excludes the switch control and records it separately. |
| Current GitHub Actions | Green on `3fb8e8dc28` | All six configured workflows succeeded, including full Conda pytest and i18n-check; see `GitHub-CI-impact-assessment.md` |
| Optional anonymous browsing | Verified at page level | No page had a required email input; the site set the disclosed first-party `pvdb_guest` cookie |
| Private task storage and deletion | Not verified | Requires a separate non-destructive privacy workflow test; do not claim end-to-end completion from page loads |
| NAR proposal V5 | Internal draft | One-page PDF and editable DOCX generated; author details must be supplied |
| English manuscript working draft | Internal draft | v0.1 skeleton with explicit evidence boundaries |
| Main figures | Drafts | Four PNG/PDF figures generated for layout review; replace with final vector artwork before submission |
| Comparison table | Draft | Separates same-domain resources from phage design references |
| Data Availability and supplement plan | Draft | Final fixed edition/software identifiers still required |
| RC2 database edition | HOLD | Identifier and mapping/audit discrepancies remain; not reported as a released snapshot |
| Complete software release | Done | Public GitHub release `pvdp-software-2026.12.20` at `12fdd2865d`; source archive asset is 219,302,055 bytes with SHA-256 `94ac1d45794bcfd64c923c4524a05ef2bb401882a3b551c4f529cc66f209319a` |
| Zenodo software DOI | Pending | Deposit metadata and upload checklist are prepared; Zenodo has not returned a published DOI and creator attribution still needs team confirmation |
| Independent expert evaluation | Pending | 0/2 returns; do not claim completed independent validation |
| Independent user study | Pending | 0/28 returns; do not claim completed comparative user benefit |
| Current NAR online form and email address | Pending manual check | Official pages were blocked by Cloudflare from this environment; inspect in a normal browser immediately before sending |
| Author names, affiliations and corresponding author | Requested | Complete `Author-and-submission-intake.md` |
| Related prior work and prior proposal history | Requested | Complete `Author-and-submission-intake.md` |
