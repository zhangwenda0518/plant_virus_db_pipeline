# NOTICE — MUSCLE 3.8.1551 browser WASM aligner (Virus-Evolution)

Mirrored into `docs/tools/evolution/vendor/muscle/` on 2026-12-15 for use as an
optional browser-local aligner inside Virus-Evolution (alongside MAFFT and
SQUINT). Reused from the existing SDT WASM asset set `43.sdt_wasm/tools/muscle/`.

- Engine: MUSCLE 3.8.1551 (biowasm build; MUSCLE 3.8 was donated to the public domain by Robert C. Edgar)
- Local files: `pkg/muscle.js`, `pkg/muscle.wasm`; `worker.js` is a minimal MSA-only wrapper adapted from `43.sdt_wasm/web/worker.js` for Virus-Evolution.
- Citation: Edgar RC. MUSCLE: multiple sequence alignment with high accuracy and high throughput. Nucleic Acids Res. 2004.

## Files and SHA-256 (as mirrored)

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `pkg/muscle.js` | 84625 | `b59ac6196f162075caf381130b20f7a1cabb9950696a3b17966474d7b16025ac` |
| `pkg/muscle.wasm` | 208264 | `0140a65647e5ee8a8e55e189ae95cf4df742a9038efaa5e696f0450153dce5ba` |

No network requests, telemetry, or server-side upload are added; alignment runs
inside the browser worker. The resulting aligned FASTA is then submitted to the
normal Virus-Evolution job service, exactly like the SQUINT path.
