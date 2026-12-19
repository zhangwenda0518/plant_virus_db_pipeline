# NOTICE — SQUINT browser/WASM engine (Virus-Evolution aligner)

Mirrored into `docs/tools/evolution/vendor/squint/` on 2026-12-15 for use as an
optional browser-local aligner inside Virus-Evolution. No standalone SQUINT page
is shipped by PlantVirusDB; only the Rust/WASM worker and its module are used by
`/tools/evolution/app/index.html`.

- Upstream: https://github.com/veg/squint (branch `main`, commit `c605371f24559606108771f1b9eb9187204f2065`)
- Mirror source: `docs/worker.js`, `docs/pkg/squint.js`, `docs/pkg/squint_bg.wasm`
- License: MIT (see `LICENSE`)
- Citation: SQUINT preprint, doi:10.64898/2026.12.11.773213

## Files and SHA-256 (as mirrored)

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `worker.js` | 3203 | `a872b74223045d2600d4f83c70c84ec674a9a03b9a7128b3f853231910bd40de` |
| `pkg/squint.js` | 15030 | `f5ba019717d8f0e4910ad8e4a64a9fa084c3ae36aa5782674e3484646d82414a` |
| `pkg/squint_bg.wasm` | 1275838 | `48b8f180d50d10a72cde85ea84ad5417da629b70ba72c1759188a069477302f8` |
| `LICENSE` | 1082 | `4b2cc1f43409e1b05bcc6500d2015df0c73beed57507fe2dc459c41772bcfa44` |

## Local use

Virus-Evolution calls the worker directly (`align_cohort` with `mode: "dna"` then
`export_fasta`); no upstream HTML, external fetch/relay, NCBI/ENA query, or Hugging
Face streaming code is included. Sequences stay in the browser tab until the user
submits the aligned FASTA to the normal job service.
