# NOTICE — HyPhy 3 WALRUS browser bundle (local mirror)

Vendored into `docs/tools/walrus/app/` on 2026-12-01 so the workbench is served
from this site instead of a CDN (`raw.githubusercontent.com` is unreachable from
the production network; `cdn.jsdelivr.net` was also reset during testing).

## Upstream

- Repository: https://github.com/veg/hyphy-3
- Branch: `main`
- Directory: `web/`
- License: MIT (see `LICENSE-HyPhy.txt`; upstream `LICENSE` file)

## Files and checksums

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `app/hyphy3_walrus.wasm` | 2,956,795 | `272750c64f94f926bd757b2be789c334242c169a8f10b08fefeed4fb95fe972c` |
| `app/hyphy3_walrus.js` | 85,300 | `4e58b1eadeb00d13ed43e54195bf60f8914fb722daff77f443abbb017bab987f` |
| `app/worker.js` | 10,507 | `9e88bc4f714cdaf862416ad25f2aa76a6b330c1f42daaeb307569eb3544302ba` |
| `app/index.html` | 391,222 → 430,622 | `c1f09ff23421b433f160d7193fef504270553895a0ff13fd7a91415415a2ab99` |
| `app/samples.js` | 98,266 | `598a5ae43e50d65af375aa6286c831296568d83f51b518c3b11a7cec020f013c` |
| `app/cluster_config.json` | 165 → 291 | `07d3159e6377fdfdc07417ec46e721edd4d87d1b1e67566ed1c22e340ea5f287` |

## Local modifications

1. `app/index.html` — the three Google Fonts `<link>` tags were removed so the
   page cannot block on `fonts.googleapis.com` / `fonts.gstatic.com`
   (unreachable from mainland China). The CSS font stack already declares
   system fallbacks.
2. `app/index.html` — a small `<style id="pvdb-mirror-overrides">` block hides
   the cluster-offload controls (`#btnModeCluster`, `#pfBtnCluster`,
   `#btnFooterCluster`, `#clusterModal`, and the sample-card cluster buttons).
3. `app/cluster_config.json` — `endpoint` set to `""` (disabled). Upstream
   pointed at an ephemeral `trycloudflare.com` tunnel for the Temple iGEM
   cluster; the same endpoint also receives automatic error telemetry. With an
   empty endpoint neither offload nor telemetry can leave this site.
4. `app/index.html` — added the **PlantVirusDB CDS** source tab and
   `/tools/walrus/db/` cohort loader. The cohort index and FASTA files are
   generated locally by `tools/walrus_db_export.py` from
   `Plant_Virus_Ref.fasta` + `reference_cds.tsv` + `Plant_Virus_Ref.Info.tsv`;
   they are not an upstream WALRUS sample set.
5. `genes/index.html` — PlantVirusDB gene catalog (888 cohorts, filter/sort,
   one-click POA / cawlign / cawlign WASM with `autorun=1`). The app also
   accepts `?source=plantdb&cohort=<id>&align=<mode>&autorun=1` deep links.
6. `extract/index.html` + `refs/` — Lane 2 cawlign extraction: reference genome
   + reference CDS selection, cawlign nucleotide browser WASM mapping, CDS
   coordinate projection, QC table, and `walrus_pending_fasta` handoff. The
   reference layer is exported by `tools/walrus_ref_export.py`:
   6,971 reference accessions / 244 taxa / 21,174 CDS rows, 36.8 MB static.
7. Visual integration with the main PlantVirusDB site: the global
   `/lib/site-nav.js` + `/i18n.js` navigation is included; colors now use the
   site's `#f4f6f8` page, `#134e6f → #1a5276 → #0f766e` navigation gradient,
   `#1f6fa9` action blue and `#0f766e` teal instead of the upstream orange.
   The WALRUS sticky toolbar uses a JS-synced `--pvdb-nav-h` offset so it sits
   below the global nav at any width.
8. Homepage `docs/index.html` now has an **Analysis Tools** section with cards
   for Browser Workbench (WALRUS), Gene Catalog, cawlign Extract,
   Comparative & Evo (WASM) and Genome Browser (VGV); `lib/site-nav.js` adds
   Gene Catalog and cawlign Extract to the Analysis Tools submenu (v10 query).
9. Stream modal has an optional **Append local sequences** block. Local FASTA
   records are merged with a PlantVirusDB cohort or NCBI/ENA/URL fetch before
   Stage 0; duplicate names get `_localN`. Precomputed cawlign + local falls
   back to WALRUS POA; cawlign WASM aligns the merged cohort.
10. UI simplification: topbar now has one **Data catalog** link instead of separate
    Quick load / Gene catalog buttons; it opens `catalog/index.html`, a scope
    chooser for cross-species / intraspecific / genome→CDS. The start page first
    lane is a **Choose scope** block (Cross-species 888 / Intraspecific 26),
    labels distinguish **Virus family** from **Protein family**, and the local
    merge block is called **Merge local CDS**. The optional middle lane is
    labelled **Prepare (optional)**.
11. `/tools/walrus/index.html` is now a redirect to `/tools/walrus/app/index.html`.
    Homepage, site navigation and catalog pages link directly to the workbench;
    the old overview landing page was removed to avoid an extra click.
12. Intraspecific support: the 888 Gene Catalog cohorts are explicitly
    **cross-species** (one CDS per species). `db/species/` adds same-species
    cohorts (25 cohorts / 20 species / 91 isolates from the reference layer),
    with a separate Species Catalog. `tools/walrus_full_species_export.py`
    expands a species cohort with complete full-database isolates via cawlign
    nucleotide, segment-matched and QC-filtered.

No modification was made to the WASM engine or the worker.

## PlantVirusDB cohorts

`docs/tools/walrus/db/` is a static export of the local reference annotation
layer. Each cohort is one genus + protein family, contains one clean CDS per
species, has the terminal stop codon removed, and excludes non-triplet /
internal-stop records. The browser only fetches the selected cohort; sequences
never leave the machine.

Regenerate after a database update:

```bash
python tools/walrus_db_export.py --out docs/tools/walrus/db
```

Current export: 888 cohorts, 36 viral families / 124 genera, 13.2 MB FASTA, from
8,787 reference genomes / 22,110 annotated CDS rows. Family-level cohorts are
kept separately when the annotation has no genus.

### Optional cawlign refmap alignment

`db/aligned/` contains a reference-guided cawlign 0.2.0 (`-t codon -f refmap
-s BLOSUM62 -c 1 -I`) alignment for 888/888 cohorts. The longest cohort
sequence is used as the reference; `refmap` keeps the reference length and
drops insertions relative to the reference. The WALRUS UI exposes it as
“cawlign refmap” next to the default “WALRUS POA (de novo)” option; it is not
the default because reference choice and insertion dropping can bias
multi-species selection scans. Regenerate with:

```bash
python tools/walrus_cawlign_export.py --db docs/tools/walrus/db \
    --cawlign /opt/cawlign/bin/cawlign
```

### Browser cawlign WASM

`cawlign/` contains a local Emscripten build of cawlign 0.2.0 (MIT), used by
the optional “cawlign WASM (browser)” alignment mode. It is a single-threaded
build (OpenMP pragmas compiled out) with a 16 MB stack and memory growth; it
runs in `cawlign/cawlign_worker.js` with in-memory FASTA files.

| File | Bytes | SHA-256 |
|:--|--:|:--|
| `cawlign/cawlign.js` | 181,442 | `bab422879daff8a23bede55d07277b6fbede10b75c247d891ab6c37555f81fb0` |
| `cawlign/cawlign.wasm` | 399,044 | `21ce0dceba119db7e2843faeda781fee3350e91caf4367a021000e92d8d537b2` |
| `cawlign/cawlign.data` | 43,123 | `9690f736520bb5f554ceb6aaaad5bd59480db0f0dff7b523f38c388277a9bdfb` |
| `cawlign/cawlign_worker.js` | 2,381 | `77e9daf7b6bfcc5131f5e71bc211cc2e3e52dba0385e9ecc68c3341934cc8d21` |
| `extract/index.html` | 19,871 | `5becb2fb34101996cf89b92188913f744cc79b7c3430d5653595eef4c0d3e5a9` |
| `species/index.html` | 10,286 | `99d58c10603c9633798e2b03afbf1665fcd9550cad10a82000c8eaad5c71224f` |
| `catalog/index.html` | 4,070 | `6e6d24a91dca11fe0b3ce3aff40a234a236e457e05f5b60e674967e5698048e3` |
| `genes/index.html` | 11,556 | `65e14e8b822f1e8b38183c2fa85be2a9d857be04faf41d87311f39c8ab55b648` |

Browser measurements (headless Chromium): Begomovirus CP 24 × 774 nt ≈ 0.19 s;
Alphaendornavirus polyprotein 3 × 14.9 kb ≈ 6.1 s (native cawlign ≈ 4.4 s).
The WASM build is `-O0` because the available Binaryen was older than the
Emscripten version; it is functionally identical to native cawlign for the
tested cohort (same sequences; output order may differ).

## Runtime facts verified locally (2026-12-01)

- `hyphy3_walrus.wasm` starts with `\0asm`; the glue contains no
  `SharedArrayBuffer` / `pthread` references, so no COOP/COEP headers are
  required.
- `worker.js` uses `importScripts('hyphy3_walrus.js')`, a relative URL, so the
  bundle works when mounted under a sub-path such as `/tools/walrus/app/`.
- The wasm exports only `walrus_stage0_run` … `walrus_stage3_run`,
  `walrus_ping_run`, `walrus_render_html_from_json`, `walrus_get_last_json`,
  `walrus_get_last_html`, `walrus_get_last_error`. **GARD is not compiled in.**
- Measured in headless Chrome on this machine: 12 begomovirus coat-protein CDS
  (276 codons) completed Stage 0 + 1 + 2 in 17.3 s (temp dir) / 18.1 s
  (`/tools/walrus/app/` mount), 5 MB JS heap, 3 recombination bridges reported.
  Whole-genome DNA-A records were rejected by Stage 0's reading-frame gate
  (12/12).

## Serving requirements

- MIME type `application/wasm` for `.wasm` (nginx `mime.types` normally
  provides it; the site config also sets it explicitly).
- Add `application/wasm` to `gzip_types`; the 2.9 MB binary compresses to
  roughly 1 MB.
- Long cache for the hashed-by-content bundle is fine; the HTML entry point
  should stay `no-cache` so UI updates propagate.
