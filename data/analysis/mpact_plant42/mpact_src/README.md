# MPACT source used in this analysis

- Upstream: https://github.com/gruberlab/mpact
- File: `MPACT.py` v1.00 (2025-01-24), `3Di_matrix.txt`
- Downloaded 2026-11-02; copied here for reproducibility.

## Patches applied (algorithm unchanged)

1. `run_tmalign`: replaced `TMalign ... -o <pair_dir>/<pair>` with stdout
   redirection to `<pair_dir>/<pair>.log`; removed the >90-char filename rename
   workaround. Newer TMalign treats the `-o` argument (a directory path) as a
   file and aborts.
2. TM-score protocol: `create_range_table(..., mean, std)` was called before
   `mean, std = save_matrix(...)`; moved the assignment up.
3. 3Di protocol: `entry_last_name_dir` was taken from `args.s` when `args.o`
   had no `/`, producing paths like `out//abs/path/pdb_3Di.fasta`. Now always
   uses the basename of `args.s`, both in `run_foldseek` and the main block.
4. `run_needle3Di`: hard-coded author path
   `/home/geninfo/isantos/programação/3A-DGT/3Di_matrix.txt` replaced with the
   local `3Di_matrix.txt` (must be in the working directory).

## Environment

- EMBOSS `needle` 6.6.0
- MAFFT 7.x
- IQ-TREE 2.0.6 (`iqtree2`)
- TM-align (mambaforge)
- Foldseek 10.941cd33 (conda env)
- Python 3.10, Biopython 1.87, pandas 2.3, seaborn 0.13
