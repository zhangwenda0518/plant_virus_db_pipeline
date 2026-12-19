# Vendored phylodynamics cores

These files are vendored so the Evolution Analysis job service can call the
upstream R/Shiny analysis engines headlessly (no Shiny server needed).

| Upstream | Commit | License | Files used |
|---|---|---|---|
| https://github.com/BioEasy/DeepPoW | `46ca48e25dfcf802234de3f7e9f3df3f27e9d188` (2026-10-26) | MIT | `code/tree_parser.R`, `code/pow_modeling.R`, `code/pow_multitree.R` |
| https://github.com/BioEasy/EvoTempo | `5cda18aa1e1c2e8c91fcff75f04a56bf64bfbd71` (2026-11-10) | MIT | `R/utils_temporal.R`, `R/utils_xml.R` |

Upstream README/APP/LICENSE files are kept intact for attribution. The full
upstream `app.R` / Shiny modules are not executed by the job service.

## Local patches

- `DeepPoW/code/pow_multitree.R`: `num_cores` now honours `DEEPPOW_CORES`
  (clamped to `sample_size`) instead of always taking `detectCores() - 1`, so
  Mode B runs within the shared ECS CPU budget.

## Citation

- Ghafari et al. (2021) *Current Biology* — PoW framework.
- DeepPoW: Zhang et al. (2026, manuscript in preparation).
- EvoTempo: Li et al. (2026, manuscript in preparation); Murray et al. (2016)
  *Methods in Ecology and Evolution* (Mantel / DRT algorithms).
