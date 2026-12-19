# AutoDock Vina 1.2.7 — WebAssembly pthread build

Browser build used by `/docking/wasm/` when HTTPS + COOP/COEP are available.
Same Vina version as the server (1.2.7); multi-threaded through Emscripten
pthreads, so the browser uses 2–4 cores instead of 1.

## Provenance

- Vina 1.2.7 source: PyPI sdist `vina-1.2.7.tar.gz` (sha256 `79e5288d…`).
- Emscripten 4.0.23 (release `aaa4339…`).
- Boost 1.83 headers: Ubuntu 24.04 `libboost1.83-dev` `.deb`.
- Build script and Boost shims are derived from TCMScience
  `studio/scripts/build_vina_wasm.py` + `studio/vina-wasm/` (their single-thread
  1.2.7 port). Their repo has no top-level license; Vina is Apache-2.0 and
  Boost is Boost-1.0 (see `LICENSES-vina.txt`).

## Changes vs. the single-thread port

- `parallel.h`: replaces Boost.Thread with `std::thread` / `std::atomic`;
  static partitioning for `parallel_for<F,false>`, dynamic index handout for
  `parallel_for<F,true>`. `parallel_iter` and Vina's task/merge order are
  unchanged, so seeded results match the single-thread build.
- `vina_wasm.cpp`: reads `cpu` from the JS params and passes it to
  `Vina v(sf, cpu, seed, 0)`.
- Boost thread shims: `boost::mutex` → `std::mutex`; `hardware_concurrency()`
  → `std::thread::hardware_concurrency()`.
- Link flags: `-pthread`, `-sPTHREAD_POOL_SIZE=4`,
  `-sPTHREAD_POOL_SIZE_STRICT=0`, `-sDEFAULT_PTHREAD_STACK_SIZE=8MB`.
  The pool is 4; the page exposes 2/4 threads.

## Build

On a Linux host with node, dpkg-deb/ar/zstd, and network access:

```bash
# layout expected by build_mt.py:
#   <root>/studio/vina-wasm/   (this directory: parallel.h, vina_wasm.cpp, shim/, LICENSE-Boost-1.0.txt)
#   <root>/studio/scripts/build_mt.py
python studio/scripts/build_mt.py --cache <cache-dir>
```

Outputs `studio/web/js/scientific/dock/vendor/vina-1.2.7-mt.mjs` and
`vina-1.2.7-mt.wasm`. The loader hardcodes the pthread worker URL as
`vina-1.2.7-mt.mjs`; the site serves it as `vina-1.2.7-mt.js`, so after
renaming replace that one string in the loader (or keep `.mjs` and serve it
with a JS MIME type).

## Parity

1xdn + ATP (raw PDBQT), `exhaustiveness=8`, `seed=42`, 4 threads:

- top1 `-10.139295973825051` — **identical** to the 1.2.7 single-thread build;
- 30.8 s vs 93.2 s single-thread (local 20-core desktop, same box).
