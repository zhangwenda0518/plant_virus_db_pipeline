# src/tools/phylo_synteny — Phylogeny & Synteny (Archaeopteryx.js)

Static, browser-only viewer for a **Newick tree + comparative genome overlay**:
genus bands, per-tip genome tracks/gene arrows, and cross-genome homology ribbons
coloured by protein identity. The overlay patch is the one used by
`D:\桌面\植物病毒分析平台` (Archaeopteryx.js 3.0.0 + local comparative-genome patch).

Live path: `/tools/phylo/` (static, no server-side upload).

## Why separate from SDT

| | SDT (`/tools/sdt/`) | Phylogeny & Synteny (`/tools/phylo/`) |
|---|---|---|
| Input | unaligned FASTA / aligned codon FASTA | Newick tree + optional overlay JSON |
| Core engine | MUSCLE 3.8 wasm, identity matrix | D3/SVG tree renderer (Archaeopteryx) |
| Output | identity matrix, demarcation stats, CSV/SVG | interactive tree + genome tracks + homology links |
| Dependency | MUSCLE wasm | Newick, GFF/FASTA/DIAMOND-derived overlay |

SDT's small UPGMA tree is only an identity dendrogram; real ML/NJ trees and
synteny belong in this separate page. Keeping them apart avoids loading the
tree/synteny stack for every identity run.

## Sequence → tree workflow (browser)

1. Paste input sequences (FASTA) in **Build a tree from sequences**.
2. Choose a family/genus and click **Sample random refs**; references come from
   `web/refs/<family>__<genus>.fasta`, generated from
   `data/site/Plant_Virus_Ref.fasta` + `Plant_Virus_Ref.Info.tsv`
   (47 families / 245 genera / 8,475 sequences; ~39 MB of per-genus files).
3. **Align, trim & build tree**: MUSCLE 3.8 wasm MSA → gap trim
   (`-gt 0.8`-style, keep columns with ≥80% non-gap) → **FastTree 2.1.11 wasm**
   (`-nt -gtr -gamma`) or NJ fallback → Archaeopteryx viewer.
4. Download the trimmed alignment; the built Newick is rendered immediately.

Limits: input + references ≤ 60 sequences and ≤ 250 kb total. This is a
**FastTree wasm is single precision**; the native double-precision build can
differ in near-zero branches. trimAl has no maintained WASM build here: the page
applies a `-gt 0.8`-style gap filter only, not `-st`. For exact `MAFFT → trimAl →
FastTree` (double precision), run the native upstream pipeline and upload the
Newick.

**Protein names on blocks**: every gene block gets a short label derived from
`gene.product` (RdRp / Hsp / CPm / CP / Hel / MTase / Exo / MP / p6 / p8). Narrow
blocks use the short code and a squeezed text length; hover still shows the full
product and coordinates. If the GFF has no `product`, labels fall back to the
gene ID.

## Page usage

1. Open `/tools/phylo/`; the 17-taxon demo loads automatically.
2. **Upload Newick** (`.nwk/.treefile`) and optionally **Upload overlay JSON**.
3. Both files are read with `FileReader` in the browser; nothing is uploaded.
4. `Load demo` restores the bundled example.
5. The Archaeopteryx control panel (left) toggles Genome Tracks, Genus Bands,
   Homology Links, Identity %, labels, zoom and export.

## Overlay JSON contract

```json
{
  "tracks": [{
    "name": "leaf name or accession",
    "acc": "optional accession",
    "genus": "Potyvirus",
    "length": 9700,
    "genes": [{"id": "ACC_1", "start": 124, "end": 9525, "strand": "+", "product": "polyprotein", "cid": "optional family"}]
  }],
  "links": [{"q": "ACC_1_1", "t": "ACC_2_1", "ident": 87.4}]
}
```

Tracks are matched to tree tips by exact name/accession or substring. Links cite
gene `id`; `ident` may be 0–100 or 0–1. If any gene has `cid`, genes without a
`cid` are drawn grey; omit `cid` for uniform blue arrows.

## Build reference panels

```bash
python src/tools/phylo_synteny/build_refs.py \n  --fasta data/site/Plant_Virus_Ref.fasta \n  --info data/site/Plant_Virus_Ref.Info.tsv \n  --out src/tools/phylo_synteny/web/refs
```

Regenerate after refreshing `Plant_Virus_Ref.fasta` / `Ref.Info.tsv`.

## Build an overlay from GFF + DIAMOND

`build_overlay.py` converts the MMPV-RNA-style deliverables (pyrodigal_rv GFF,
genome FASTA, DIAMOND all-vs-all, metadata TSV) into the contract above.
Links are restricted to **adjacent tips in Newick order** by default:

```bash
python src/tools/phylo_synteny/build_overlay.py \
  --tree  .../tree/Potyviridae/phylogeny.annotated.nwk \
  --gff   .../tree/Potyviridae/all_proteins.gff \
  --fasta .../tree/Potyviridae/analysis_sequences.fasta \
  --diamond .../tree/Potyviridae/diamond_all_vs_all.tsv \
  --metadata .../tree/Potyviridae/tree_metadata.tsv \
  --out overlay.json --min-identity 30
```

For the Potyviridae deliverable this yields 151 tracks / 166 genes / 103
adjacent-tip links. Upload the original `phylogeny.annotated.nwk` plus
`overlay.json` in the page to preview locally.

Options: `--all-pairs` (not just adjacent tips), `--max-links-per-pair`,
`--min-identity`.

## WASM / compute

The display layer is D3/SVG and does not need WASM. MUSCLE wasm remains in SDT
and the Evolution alignment step; this page consumes their Newick + overlay
products. It is fully client-side, so private sample trees can be inspected
without uploading them.

## FastTree WASM

`web/vendor/fasttree/` is built from
[`hyphaltip/phylo-fasttree-wasm`](https://github.com/hyphaltip/phylo-fasttree-wasm)
(FastTree 2.1.11, wasm-bindgen web target). Upstream pins wasm-bindgen 0.2.83,
which current Rust rejects; we built with wasm-bindgen 0.2.100 and the `web`
target. The module is GPL-2.0-or-later (FastTree: © 2008–2015 The Regents of
the University of California). The page default is `-nt -gtr -gamma` with
`-quiet`; single precision.

## trimAl WASM

The default trimming step uses **trimAl 1.5.1 wasm** from the BioChef recipe
[`ieeta-pt/biochef-recipes/recipes/trimal`](https://github.com/ieeta-pt/biochef-recipes/tree/b8a8006f96d47808c0f91e25400478751e5446dc/recipes/trimal)
and its published OCI operation `biochef-plugins-trimal.trim:1.5.1-bc.1`
(`registry.biochef.app`). The files are in `web/vendor/trimal/` (`trimal.js` +
`trimal.wasm`, baked at Emscripten 4.0.18). Default arguments match the MMPV
pipeline:

```text
-gt 0.8 -st 0.005 -in /in.fa -out /out.fa
```

`Gap filter only` remains a fallback in the UI. trimAl is GPL-3.0-or-later.

## Vendor / licence## Vendor / licence

`web/vendor/trimal/` is trimAl 1.5.1 (GPL-3.0-or-later). `web/vendor/fasttree/` is FastTree 2.1.11 (GPL-2.0-or-later). `web/vendor/archaeopteryx/` is copied from the local reference platform:
Archaeopteryx.js 3.0.0 (© Christian M. Zmasek / Yun Zhang / J. Craig Venter
Institute, **LGPL-3.0-or-later**) plus d3 v7, sax, phyloxml, forester, jsPDF,
svg2pdf and Canvg. The `archaeopteryx.js` copy contains the local
comparative-genome overlay patch (see the reference platform's
`src/web/site/vendor_patches/archaeopteryx/README.md`). Keep the original file headers
and licence when redistributing.

## Deploy

Static files to `src/web/site/tools/phylo/`; nginx fragment in `nginx-phylo.conf`
(no WASM/COOP requirements). Portal card links `/tools/phylo/`.
