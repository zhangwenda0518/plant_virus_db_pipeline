# NOTICE — RhizAeon recombination scanner (Virus-Evolution embedded tab)

Mirrored into `docs/tools/evolution/vendor/rhizaeon/` on 2026-12-15 as an
embedded recombination-analysis panel inside Virus-Evolution (Recombination tab).
It is not exposed as a standalone homepage/nav card.

- Upstream: https://github.com/veg/rhizaeon-code (branch `main`, commit `8d4d04f1bfdaa4cdc78ebaaaf3e39744d4a0afe3`)
- License: MIT (see `LICENSE`)
- Citation: RhizAeon preprint, doi:10.64898/2026.10.19.760237 (Zenodo project)
- Mirror source: `docs/index.html`, `docs/pkg/`, `docs/assets/rhizaeon_emblem.png`,
  `docs/examples/` (PVY/HIV/SARS2/mtDNA presets)

## Local modifications (`index.html` only)

1. Added `embedded` mode (`?embed=1` or iframe): hides the masthead; the full app
   remains usable inside Virus-Evolution.
2. Added `postMessage` bridge for the parent page:
   - child → parent: `RHIZAEON_READY`, `RHIZAEON_SCAN_DONE`
   - parent → child: `RHIZAEON_LOAD_ALIGNMENT` (`fasta`, `filename`, `autoRun`)
   The bridge uses the existing `setFastaContent()` / `runScanner()` functions;
   analysis still runs 100% locally in the iframe's WASM engine.
3. No network fetch, telemetry, or external CDN was added. The only existing
   `fetch()` calls remain local `examples/*.fasta` reads for the preset buttons.

## Files and SHA-256 (as mirrored)

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `index.html` | 84954 | `eaf36cb29b27150b24ff012f3a1645230b9c9928a5da2e3dead62a3416966666` |
| `pkg/rhizaeon_wasm.js` | 21658 | `620155003aca87ecc4878ce91dc38e959f83550525b1dab9ecd55fa7e9fd30f2` |
| `pkg/rhizaeon_wasm_bg.wasm` | 754437 | `4b1fa5d07cc0d57292993a38d342f44cb7656a86a0fc0035f34dac339cd7027e` |
| `assets/rhizaeon_emblem.png` | 114261 | `93a48d746e124ef7e012a40cbb0c968230d8cb758b8122d3e06ce0524abc521c` |
| `examples/pvy_example1.fasta` | 246900 | `13168c06d2d74c282e09f913a92d064f2621252dd93f831f8e9a63d5de79664a` |
| `examples/hiv1_kal153_crf02_ag.fasta` | 89631 | `2c8e7107bcb5f9a5c25f4296d76ad57870dfe8becf0ed96b3a057e63d10de147` |
| `examples/human_mtdna.fasta` | 1316964 | `505d56348b7ba26a04fcafcae91e158be33ebebcb504ef22787b6ce0ae9083a5` |
| `examples/sars2_xbb_spike.fasta` | 27375 | `963818702a27139a042c2a0648b8dea2157057f17d201ac1ac3f6dbd03c820b2` |
| `LICENSE` | 1138 | `612f436794a9e41f1617b48e8e44d07bce74ed397047ae3cc74ff2bc5e4ebc81` |
