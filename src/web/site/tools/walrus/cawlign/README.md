# cawlign 0.2.0 — browser WebAssembly build

Local Emscripten build of [cawlign](https://github.com/veg/cawlign) 0.2.0
(MIT). It is used by the optional **cawlign WASM (browser)** mode in
`/tools/walrus/app/`; the default WALRUS Stage 1 still uses its built-in
Pair-HMM + POA.

## Files

| File | Purpose |
|---|---|
| `cawlign.js` | Emscripten glue, `createCawlign()` factory |
| `cawlign.wasm` | cawlign 0.2.0 single-thread WebAssembly |
| `cawlign.data` | preloaded `res/scoring` + `res/genetic_codes` |
| `cawlign_worker.js` | classic worker: writes FASTA to MEMFS, calls `callMain`, returns stdout |

The worker sends:

```js
{type: 'align', ref: '>name\nSEQ', queries: '>name\nSEQ\n...'}
```

and receives either `{type: 'aligned', fasta}` or `{type: 'error', error}`.

## Build

Source: `veg/cawlign` tag `0.2.0`, SHA-256
`9038035e0450e1082c3c967d7dbd66370c7ab1e16ab41096c26527cd1e39dde4`.

The checked-in build used Emscripten 4.0.9 (conda-forge) on Windows:

```bash
em++ -O0 -std=c++14 -fsigned-char -I src \
  -DVERSION_NUMBER='"0.2.0"' \
  -DLIBRARY_PATH='"/share/cawlign/"' \
  src/alignment.cpp src/stringBuffer.cc src/tn93_shared.cc \
  src/argparse.cpp src/cawlign.cpp src/configparser.cpp src/scoring.cpp \
  -o cawlign.js \
  --preload-file res@/share/cawlign \
  -sMODULARIZE=1 -sEXPORT_NAME=createCawlign \
  -sINVOKE_RUN=0 -sEXIT_RUNTIME=0 \
  -sEXPORTED_FUNCTIONS=['_main'] \
  -sEXPORTED_RUNTIME_METHODS=['callMain','FS'] \
  -sALLOW_MEMORY_GROWTH=1 -sMAXIMUM_MEMORY=2147483648 \
  -sINITIAL_MEMORY=134217728 -sSTACK_SIZE=16777216 \
  -sENVIRONMENT=web,worker,node -sFORCE_FILESYSTEM=1
```

Notes:

- OpenMP pragmas are compiled out (no `-fopenmp`), so the build is
  single-threaded and needs no `SharedArrayBuffer` / COOP-COEP headers.
- `-O0` was used because the available Binaryen (117) is older than Emscripten
  4.0.9 expects (123), so `wasm-opt` rejects `--no-stack-ir`. The build is
  functionally identical to native cawlign.
- 16 MB stack is required: the 14.9 kb polyprotein cohort overflows the default
  64 KB stack.
- Nucleotide genome mapping uses `-S linear` (linear-space DP). The default
  quadratic matrix for a 19 kb closterovirus pair exceeds 4 GB; linear mode
  uses ~5 MB native and makes the browser extraction path viable.
- Tested against native cawlign 0.2.0: same sequences for the Begomovirus CP
  cohort (output order may differ because native uses OpenMP).

## Measured

Headless Chromium, single thread:

| Cohort | Input | Time |
|---|---:|---:|
| Begomovirus CP | 24 × 774 nt | ~0.19 s warm / ~0.5 s cold incl. assets |
| Alphaendornavirus polyprotein | 3 × 14.9 kb | ~6.1–6.7 s |

Native cawlign on the same 14.9 kb cohort: ~4.4 s, 90 MB peak RSS.

## Caveat

`refmap` keeps the reference length and **drops insertions relative to the
reference**. The browser WASM mode chooses the longest sequence as reference.
It is reference-guided, not a replacement for WALRUS POA in cohorts with large
insertions.
