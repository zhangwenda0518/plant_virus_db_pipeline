# Primer data release (2026-12-06 audit)

| File | Rows | Meaning |
|---|---:|---|
| `primer_reference.tsv` | 103,642 | One row per designed primer pair (PCR/qPCR/TILED/DEGENERATE). |
| `primer_summary.tsv` | metrics | Feature counts; appended `Validation_Status=not_in_release`. |
| `primer_top_species.tsv` | metrics | Species with the most designs. |

## Counting rules

- **103,642 design rows** = the 2026-06-30 design snapshot.
- **83,830 unique pairs** = distinct `(Species, Fwd_Seq, Rev_Seq)` triples.
- **4,789 species** = distinct `Species` values.
- These three numbers are not interchangeable. Cite the one you mean.

## Validation status

This release **does not include** the step3 validation table (BLAST specificity,
dimer check, score, recommendation grade). Every row in `primer_reference.tsv`
is therefore labelled `Validation_Status=not_in_release`.

The deployed `primer_database.db` may contain historical ratings (for example
RECOMMENDED / USABLE / NOT_RECOMMENDED), but that database is not part of this
repository and its ratings cannot be recomputed from the files here. Do not
describe the 83,830 pairs as "validated" or "RECOMMENDED" in a manuscript until
the per-pair validation table is published with a checksum.

To regenerate the validation table:

```bash
python 4.virus_primer/step3_validate_primers.py   # requires NCBI nt / a local virus DB
python 4.virus_primer/step4_build_database.py     # builds primer_database.db
```

Record the BLAST database version, command line, and output checksum with the
release.
