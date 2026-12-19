# NOTICE — VGV plant-virus adaptation (/tools/vgv/)

## VGV

- Upstream: https://github.com/weiyanle/VGV (Virus Genome Viewer, 2021).
- Upstream repository has **no LICENSE file** and GitHub reports no license.
- **Used with the author's permission**: the PlantVirusDB maintainer obtained
  the author's consent on 2026-12-01 for adapting the genome-browser frontend
  to plant viruses on this academic site. Attribution is retained in the page
  footer and here. Do not redistribute this adaptation outside this site
  without the author's permission.
- Original author contact shown in the upstream page: weiyanle@126.com.

## What was changed for plant viruses

- `static/js/gb.js`: track base changed from `/VGV/track/` to
  `/tools/vgv/track/`; history URLs use `?spe=...`; no rendering algorithm
  changes.
- `gb/index.html`: removed the Spring/Thymeleaf routes, Google Fonts, the
  SARS-CoV-2 module links, UniProt-specific domain sub-tracks and the help
  icon; kept the single-genome browser, toolbar, sequence/CDS/protein/GC
  tracks.
- Data: `tools/vgv_export.py` converts PlantVirusDB FASTA + ORF/CDS tables to
  VGV's `info/seq/refseq/proseq/prodomain.json` schema. `prodomain.json` is
  empty because the local table has domain IDs but no domain coordinates.
- `track/index.json` + `track/tracks.txt`: six demo plant viruses
  (begomovirus DNA-A, closterovirus, potyvirus, tobamovirus, cucumovirus RNA2,
  carlavirus).

## Third-party libraries bundled under `static/`

- jQuery — MIT
- Bootstrap — MIT
- d3 — BSD-3-Clause
- Font Awesome — OFL-1.1 / MIT (fonts and CSS)
- bootstrap-select — MIT
- jquery.cookie / jquery-validation — MIT

Their original license headers/notices are retained in the vendored files.

## Plant-virus additions (2026-12-01)

- **Pfam domains**: coordinates parsed from the local HMMER domtblout
  `analysis/hyp_protein/B1_pfam.domtbl` (18,675 of 22,100 reference proteins
  have at least one hit). Amino-acid coordinates are converted to genome
  nucleotide coordinates using each CDS's start/end/strand.
- **Linear genome browser**: `gb/` renders the reference sequence, CDS, protein
  products, Pfam domains and GC percentage. Circular genomes are linearized at
  base 1; a separate circular viewer was removed on 2026-12-02.
- **Multiple alignment**: `mul/` and `select_sequences/` use VGV's original
  `alnTrack` plus Phylotree.js. Demo jobs were produced with MAFFT + FastTree
  and converted by `tools/vgv_msa_export.py`. The tree renders in an iframe
  with d3 v3; the alignment page uses d3 v5, so the two do not clash.
- Bundled third-party additions: Phylotree.js (MIT), underscore (MIT),
  d3 v3.5.17 (BSD-3-Clause); their license headers are retained.
