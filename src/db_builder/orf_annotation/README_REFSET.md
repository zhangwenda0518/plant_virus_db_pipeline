# Reference protein set (DELIVERABLE 1)

Curated viral protein reference set used by `annotate_engine.py` for homology
transfer (the GeSeq / CPGAVAS2 / MFannot paradigm: reference proteins + profile
HMMs + ORF prediction).

Built and stored on the build server (heavy stage), consumed read-only by the
other agents of this module.

## Location

| item | path |
|---|---|
| representative proteins | `~/orfann/A-refset/refprot.faa` |
| DIAMOND database | `~/orfann/A-refset/refprot.dmnd` |
| representative IDs (one per line) | `~/orfann/A-refset/refprot.faa.outlist` |
| cluster membership (rep \t member) | `~/orfann/A-refset/refprot.faa.cluster.tsv` |
| representative provenance | `~/orfann/A-refset/refprot.source.tsv` |
| representative description | `~/orfann/A-refset/refprot.desc.tsv` |
| our-CDS protein_ids (keep-out list) | `~/orfann/A-refset/our_cds_accessions.txt` |
| build script | `~/orfann/A-refset/build_refset.sh` (copy of `server/build_refset.sh`) |
| stats | `~/orfann/A-refset/stats.tsv`, `stats_sources.tsv` |
| readiness manifest | `~/orfann/A-refset/READY.txt` (counts + file inventory) |

The four files other agents may read are `refprot.faa`, `refprot.dmnd`,
`refprot.faa.outlist` (agreed shared interface) plus
`our_cds_accessions.txt` (Agent B's keep-out list).

## Sources (all viral, all protein)

| source | file | sequences |
|---|---|---|
| NCBI RefSeq viral protein release | `~/orfann/A-refset/src/refseq/viral.1.protein.faa` | 722,738 |
| Swiss-Prot viruses | `~/database/uniport_db/swiss_port/Viruses.fa` | 17,478 |
| RVDB v31 external-accession proteins | `~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.EX.acc.fasta` | 771,606 |
| our own CDS (`analysis/hyp_protein/pv_all_cds.faa`) | `~/orfann/A-refset/src/our_cds.faa` | 29,053 |
| **input total** | | **1,540,875** |

RefSeq viral release: only `viral.1.protein.faa.gz` exists in the current NCBI
FTP directory (`viral.2`…`viral.6` are gone/404 — verified 2026-10-31), so the
whole RefSeq source is that one file.

`uniref50-virus` does **not** exist on the server: `~/database/uniport_db/uniref50/`
holds only `uniref50.dmnd` (17 GB) and `sub_db/uniref50.sub.plants.fasta.gz`
(a plant subset, not viral). It was therefore not merged; see NOTES_A.md.

## Dedup

```
mmseqs easy-cluster refprot_input.faa clu90 tmp \
    --min-seq-id 0.90 -c 0.9 --cov-mode 1 --threads 48
```

| metric | value |
|---|---|
| clusters (= representatives) | 712,070 |
| input sequences | 1,540,875 |
| dedup rate | 53.58% |
| `refprot.faa` | 259,647,047 bytes (~248 MB) |
| `refprot.dmnd` | 267,645,681 bytes (~255 MB) |

Numbers are post-E (2026-11-01): 3,144 representatives from the bacterial chromosome
`NZ_CP011102.1` were removed after validation found them contaminating the set; the
pre-fix values (715,214 reps / 257,829,112 B / 269,272,648 B) are kept in
`~/orfann/A-refset/*.preE` and in `stats.tsv` under `*_preE`. See `FIXES_E.md`.

Representative provenance (which source the cluster representative came from):

| source | representatives |
|---|---|
| RefSeq viral | 283,734 |
| RVDB v31 | 423,856 |
| Swiss-Prot | 1,639 |
| our CDS | 2,841 |

Keeping our own CDS in the merge is intentional: the 5,985 proteins that became
representatives are sequences with no ≥90 %-identical relative in RefSeq/RVDB/
Swiss-Prot, i.e. exactly the plant-virus proteins a plant-virus annotator must
not lose. They are flagged by provenance, so validation (Agent B) can exclude
them with the keep-out list.

## Our-CDS redundancy (honest cross-kingdom metric input)

`diamond blastp -q our_cds.faa -d refprot.dmnd --id 100 --query-cover 100`:

| metric | value |
|---|---|
| our proteins exactly present in the refset | 17,878 / 29,053 (61.5%) |
| … of which exactly present in a **non-our-CDS** rep | 11,789 / 29,053 (40.6%) |

`our_cds_accessions.txt` holds the 29,027 unique `[protein_id=]` values parsed
from `pv_all_cds.faa` (29,053 records; 26 protein_ids occur on more than one
record, e.g. the same CDS submitted under several accessions).

## Rebuild / resume

The script is idempotent — every stage skips when its output exists.

```bash
ssh success 'cd ~/orfann/A-refset && bash build_refset.sh'          # resume anywhere
ssh success 'cd ~/orfann/A-refset && THREADS=40 bash build_refset.sh'
```

Fresh rebuild (destroys the current set):

```bash
ssh success 'cd ~/orfann/A-refset && rm -f refprot* clu90* stats* our_cds_* && \
             bash build_refset.sh'
```

Fresh RefSeq download (only needed if NCBI publishes new parts):

```bash
ssh success 'cd ~/orfann/A-refset/src/refseq && \
  curl -sS -O https://ftp.ncbi.nlm.nih.gov/refseq/release/viral/viral.1.protein.faa.gz && \
  gunzip -kf viral.1.protein.faa.gz'
```

## Notes / caveats

- `--cov-mode 1` is target coverage: a short protein is folded into a longer
  representative when ≥90 % of the short one is covered at ≥90 % identity. This
  keeps short viral proteins (e.g. geminivirus C4, ~100 aa) from becoming
  separate clusters of their own only because they are short.
- RVDB FASTA headers (`>UOU15261.1`) carry **no** description; names come from
  `U-RVDBv31.0-prot.info.tab` (`Protein_id <tab> Accession_id <tab> Protein_name
  <tab> Species <tab> TaxID`) and are materialised in `refprot.desc.tsv`.
- The 715 k representatives are above the "few hundred k" guideline because the
  RVDB environmental fraction alone contributes 424 k clusters. DIAMOND search
  of 334 ORFs against 715 k proteins takes ~10 s on 32 threads, so the size is
  operationally cheap; the alternative (cutting RVDB) would lose the
  environmental/dark-matter diversity the module is meant to cover.
- Temporary cluster scratch (`~/orfann/A-refset/tmp`) is removed at the end of
  the clustering stage; nothing is written outside `~/orfann/A-refset`.
