# Fig. 1–5 · standalone exports (2026-11-29)

| file | content |
|---|---|
| fig1_overview | 总览 / Overview: sources → curation → capability → delivery |
| fig2_five_layers | 五条用户动线 / Five user journeys |
| fig3_data_planes | 四个数据平面 / Four data planes |
| fig4_architecture | 系统架构 / System architecture |
| fig5_evidence | 证据与质控 / Evidence & quality |

Formats per figure: `*.png` 300 dpi (trimmed to ink + 0.10 in pad) and `*.pdf` vector (cropped to the same box).
Removed from the slide version: page number and source footer; provenance is below.

## Provenance
- Fig.1 — `docs/data/NUMBERS.md`, `19.api_gateway/registry.py`, module READMEs.
- Fig.2 — live routes: /reference/, /structures3d/, /features/, /explorer/, /viruspage/,
  /relations/{host,vector,mode}/, /country/, /control/, /genes/, /primers/,
  /metabuli/, /orfann/, /ncbisub/, /literature/, /knowledge/.
- Fig.3 — same 2026-11 release; vector/host figures reported at the merged level only
  (3,789 entities · 2,092 triplets · 424 vectors · 2,470 hosts · 6 modes).
- Fig.4 — `deploy/plant-virus.conf`, systemd units; ports verified 2026-11-27.
- Fig.5 — `31.disease_entities` (G1–G7), `20.coverage_audit`, `8.plant-insect` evidence tiers.

Regenerate: `python -I publication/nar-compare/export_figures.py --lang en|zh --dpi 300`
