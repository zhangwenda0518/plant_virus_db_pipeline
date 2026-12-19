# Table 1 / Fig. 6 — submission-grade comparison assets

Built 2026-11-29 from `publication/nar-compare/build_comparison_assets.py`.

## Files

| File | Use |
|---|---|
| `table1_capability_comparison.md` | Master copy: caption + table + footnotes (edit wording here first) |
| `table1_capability_comparison.csv` | Machine-readable; feed to Excel/Word or a data-availability check |
| `table1_capability_comparison.tex` | Booktabs/tabularx snippet (`table*`, full width) |
| `fig6_comparison.pdf` / `.png` | Vector + 300 dpi figure: (A) breadth of this resource, (B) capability matrix |

Regenerate:

```bash
python publication/nar-compare/build_comparison_assets.py
```

## Why a table, not a comparison figure

The comparison is categorical plus exact counts. Reviewers verify cell by cell,
so Table 1 carries the claim. A heatmap of the same cells adds no information and
duplicates the table; Fig. 6B is therefore optional (drop it if the table is used).
Fig. 6A is the part a table cannot carry: measured per-dimension breadth over
5,098 species (sequence 100%, host 97.7%, primer 93.7%, geography 88.0%,
structure 71.8%, literature 53.1%, symptom 39.8%, vector 37.7%, photo 10.9%,
DPV link 5.9%).

## Number provenance

- This platform: `docs/data/DATA_VERSION` (VERSION=2026-11-29), `docs/numbers.html`,
  `docs/data/coverage_matrix.json` (5,098 species; recomputed, not transcribed).
- PVDive: REST API v1.1.0 snapshot (dataset 2026-09-30); NAR 2026, doi:10.1093/nar/gkag1085.
- PVDCDB: NAR 2026, doi:10.1093/nar/gkag1094; data as of 2026-07; `PVDCDB_ABSORPTION_20261103.md`.
- ICTV: MSL41 (2026-03-20), 17,554 species; strict plant universe 2,782.
- DPV / PLVdb / ViralZone: qualitative codes only, from official sites (2026-11-29).
  No counts are asserted because no comparable machine-readable total exists.

## Before submission

1. Re-run against the final `DATA_VERSION` snapshot; numbers here are the 2026-11-29 freeze.
2. Re-check the three external qualitative columns against the sites on the submission date.
3. The `.tex` snippet was not compiled locally (no TeX distribution on this machine);
   it needs `booktabs`, `tabularx`, `amssymb` and a two-column-capable class or `table*`.
4. Caption + footnotes must travel with the table; the units warning is what prevents
   the "832 vs 213,112" reviewer objection.
