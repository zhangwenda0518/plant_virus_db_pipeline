# NOTICE — ChronAeon clock-audit workbench (Virus-Evolution embedded card)

Mirrored into `docs/tools/evolution/vendor/chronaeon/` on 2026-12-15 as an
embedded clock-audit panel inside Virus-Evolution's Dynamics view. It is not
exposed as a standalone homepage/nav card.

- Upstream: https://github.com/veg/chronaeon (branch `main`, commit `0e4333c063fb75340e77ad048d644bf08feb91a2`)
- License: MIT (see `LICENSE`)
- Citation: ChronAeon / Zenodo replication package doi:10.5281/zenodo.23560893

## Local modifications (`index.html` / `cluster_config.json` only)

1. Removed the three Google Fonts `<link>` tags (mainland network could block the page).
2. Added embedded mode (`?embed=1` or iframe): hides the topbar/nested banner.
3. Disabled external telemetry / cluster offload in embedded mode; `cluster_config.json`
   sets `gatewayUrl: ""` and `telemetryEnabled: false`. No new network endpoints added.
4. Added `postMessage` bridge for the parent page:
   - child → parent: `chronaeon_ready`, `chronaeon_done`
   - parent → child: `chronaeon_load_data` (`rawText` aligned FASTA with dates in headers,
     `filename`) → `runFullIngest({ rawText, sourceInfo })`
   In embedded mode the benchmark catalog is not fetched (no 404 noise / traffic).
5. Core WASM engine and worker are unmodified.

## Files and SHA-256 (as mirrored)

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `index.html` | 255336 | `3605f687ea35b8cbf91ddf42ae3f3416cde6ca9f893379c664124c25afc90014` |
| `worker.js` | 4780 | `365570103888b2edce16bce216f38350a4353187123d1ca0666bcbb0f2467807` |
| `pkg/chronaeon_wasm.js` | 13718 | `1d9eee58dc48614fb4e3c9e8b764f86a317473485eacb10a17e6f576646075be` |
| `pkg/chronaeon_wasm_bg.wasm` | 512248 | `67e8329e91c3a8c2b8e6e4661364d20c03c5c492cbefca73e37621bbbd6fd5d3` |
| `cluster_config.json` | 79 | `839dd1e42aeb56bfb5427ee2949cdd8f4d74844c0edb7fe3b3ae72238fdc3675` |
| `LICENSE` | 1109 | `e3292eb8e393f93251ae2911921f8a50ce2c78f0e0a00124e83cd2730358665b` |
