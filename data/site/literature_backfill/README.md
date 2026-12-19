# Literature mapping and zero-literature backfill

This directory is produced by `scripts/build_literature_backfill.py`. It maps
virus species to PubMed IDs / DOIs using three independent sources. By default
it fills the `literature` block of the 2,301 bundles that had no literature at
all; with `--all` it maps every one of the 4,966 page bundles.

## Sources

| source | method | catches |
|---|---|---|
| PubMed | E-utilities `esearch`, exact virus-name phrase in `Title/Abstract` | papers whose title/abstract names the virus |
| GenBank / RefSeq | `efetch nuccore` XML, `GBReference_pubmed` and DOI `GBXref` | papers linked by the sequence record, even when the title never names the virus |
| Europe PMC | REST `TITLE_ABS` search, batches of species, title-level attribution | preprints / non-MED records not in PubMed |
| metadata | E-utilities `esummary` | title, journal, year, authors, DOI for every PMID |

The default input set is the 2,301 bundles whose `literature` block is missing
or all zero (local `papers = 0`, `epmc = 0`, no `litmin` evidence). `--all`
expands the mapping to all 4,966 bundles, seeding already-lit pages with their
existing `top_pmid` / `top_doi`; the patch step still only fills the zero gap.

## Outputs

| file | content |
|---|---|
| `zero_lit_species.json` | input list: slug, name, ICTV name, query names |
| `species_pmid_map.json` | per-species merged records (up to 50), counts and top links |
| `species_pmid_map.tsv` | flat table incl. `pmids` / `dois` columns |
| `zero_lit_remaining.tsv` | species that still have no record |
| `bundle_literature_patch.json` | `literature` blocks ready to merge into bundles |
| `backfill_report.md` | generated summary and top recovered examples |
| `cache/` | resumable HTTP caches (PubMed per slug, GenBank per batch, EPMC per batch, esummary) |

## Re-run

```bash
# zero-gap harvest only (incremental: existing caches are reused)
python -I scripts/build_literature_backfill.py

# full database mapping (all 4,966 bundles; patch still zero-gap only)
python -I scripts/build_literature_backfill.py --all

# harvest + patch docs/data/virus_pages/*.json (originals backed up once)
python -I scripts/build_literature_backfill.py --all --apply
```

`--skip-pubmed`, `--skip-genbank`, `--skip-epmc` disable individual sources.
`--limit N` is for debugging only and overwrites the output files with a
partial run, so do not use it against the live `docs/data` tree.

## Apply semantics

- Only bundles with no literature block are patched; locally mined counts are
  never overwritten.
- `papers` stays `0` (the local 33 k corpus was not re-mined); `epmc` holds the
  merged PMID/DOI link count and `top_pmid` / `top_doi` point at the highest
  ranked record. The original record set is in the `backfill` metadata.
- Every touched bundle is copied to `backfill_backup/<slug>.json` before the
  first rewrite.
- `40.virus_profiles/build_profiles.py` reads
  `bundle_literature_patch.json` after `finalize()`, so a full site rebuild
  keeps the backfill unless a bundle gains locally mined literature.

## Zero-literature long tail

`zero_lit_analysis.json` / `.tsv` breaks down the remaining zero species after
the first pass. Typical composition:

- no RefSeq/GenBank accession at all (no sequence anchor);
- accession present, but the GenBank record has only Direct Submission and no
  linked PMID/DOI;
- provisional/new names (`... virus 1/2/3`, `sp.`) with no PubMed name hit.

Second-pass recovery uses accession numbers and all-fields name searches (the
latter only for species without an accession):

```bash
python -I scripts/recover_zero_literature.py
python -I scripts/recover_zero_literature.py --apply
```

Outputs: `species_pmid_map_extra.json`, `bundle_literature_patch_extra.json`,
`zero_lit_recovery_report.md`.  A hit is kept only when the title contains the
virus name or the query was an accession number.

## Caveats

- A link means "the virus name or a sequence record is associated with this
  paper", not that the paper is a species description or a curated reference.
- Europe PMC batch hits are attributed by title only; abstract-only mentions
  are expected to be captured by PubMed or GenBank instead.
- Species renamed to ICTV binomials without a synonym in the bundle may still
  return zero; add the synonym to the bundle/alias layer and re-run.
