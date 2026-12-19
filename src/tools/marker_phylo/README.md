# Plant-virus marker-gene phylogeny (`/tools/phylo-marker/`)

A separate page/worker from the whole-genome `/tools/phylo/` builder, implementing the plant-virus **core-gene marker tree** workflow.

## What it does

1. Input: nucleotide FASTA (six-frame ORF translation, standard genetic code) or protein FASTA.
2. Marker search: DIAMOND blastp against `data/marker_ref.faa` (marker reference proteins classified from `Plant_Virus_proteins.faa` + `Plant_Virus_Ref.Info.tsv`, one best protein per species per marker; `data/marker_ref.dmnd`).
3. Thresholds: both query/reference coverage ≥ `mcov` (default 50) and identity ≥ `mpident` (default 25). Long polyprotein queries (Potyviridae, Secoviridae, etc.) are accepted when reference coverage ≥ `mcov` and query length ≥ 1.5× reference; only the aligned marker slice enters the tree.
4. Alignment: per marker, a genus-balanced reference panel (default ≤60 species, pre-aligned and cached by MAFFT FFT-NS-2) plus query marker sequences added with `mafft --add`; trimAl (`-automated1` or `-gt 0.8 -st 0.005`) or no trim.
5. Concatenation: **AND** (intersection: sequence must carry every selected marker) and/or **OR** (union: missing marker blocks padded with gaps; gap fraction is reported/warned). References are grouped by species across markers.
6. Tree: FastTree protein LG (`FastTree -quiet -lg`) or IQ-TREE 2 (`-m MFP -B 1000`, with one `charset` per marker via `-p combined_{mode}.nex` for multi-marker runs; slower).
7. Outputs (`output/`): `result.json`, `manifest.json`, `marker_hits.tsv`, `marker_stats.tsv`, `marker_coverage.tsv`, `queries.orf.faa`, `alignments/*.trimmed.fa`, `combined_{and,or}.msa.fa`, `tree_{and,or}.nwk`, `combined_{and,or}.nex`, `overlay.json` (Archaeopteryx genome tracks / genus bands / query→reference marker homology links).

## 62-family / 285-genus core-gene catalog

`data/source/` contains the curated ICTV-2026 tables copied from MMPV-RNA deliverables:

- `FULL_ICTV_62_FAMILY_THRESHOLDS_METHODS.tsv` — 62 families, `phylogeny_molecule`, core replication/structure genes.
- `FULL_ICTV_62_GENUS_THRESHOLDS_METHODS.tsv` — 285 genera, `phylogeny_molecule`, species gene targets.
- `CORE_GENES_GENOME_ORG_BY_FAMILY.tsv` / `..._BY_GENUS.tsv` — detailed core-gene / genome-organization descriptions.

`build_ref_db.py` merges these with `data/site/Plant_Virus_Ref.Info.tsv` and `data/site/Plant_Virus_proteins.faa` and writes:

- `data/marker_ref.faa` + `data/marker_ref.meta.tsv` (ref_id, family, marker, accession, protein_id, genus, species, product, location/start/end, genome_length, aa_len, is_refseq, in_panel)
- `data/catalog.json` (family/genus info, markers with species/genus counts, defaults, limits)

Current build: 62 families, 50 ready with protein markers (others are viroid/satellite or lack reference protein annotations), 7,520 marker rows, 11+ marker categories.

## Backend service (`app.py`)

Flask async job API on `127.0.0.1:8074`, unit `pvdb-marker-phylo.service`, nginx routes in `nginx-marker-phylo.conf`:

- `GET /health`, `GET /catalog`
- `POST /jobs` JSON: `{fasta, family, genus?, markers?, input_type?, concat_mode?, trim?, tree_method?, mcov?, mpident?, min_len?, min_orf_aa?, max_refs?, threads?}`
- `GET /jobs/<id>`, `GET /jobs/<id>/result`, `GET /jobs/<id>/files/<name>`, `GET /jobs/<id>/download.zip`, `GET /queue`

State is persisted per job in `$MARKER_JOBS_DIR/<job_id>/state.json`; a single background worker thread consumes the queue. Running/queued jobs are marked error on restart.

Environment (service unit):
`PVDB_ROOT`, `MARKER_DATA_DIR`, `MARKER_JOBS_DIR=/opt/plant_virus_db/marker_phylo/jobs`, `MARKER_CACHE_DIR=/opt/plant_virus_db/marker_phylo/cache`, `MARKER_DIAMOND`, `MARKER_MAFFT`, `MARKER_TRIMAL`, `MARKER_FASTTREE`, `MARKER_IQTREE`.

## Build / deploy

```bash
# rebuild reference DB + catalog (local)
python src/tools/marker_phylo/build_ref_db.py

# web assets served at /tools/phylo-marker/
mkdir -p src/web/site/tools/phylo-marker/examples
cp src/tools/marker_phylo/web/{index.html,style.css,app.js} src/web/site/tools/phylo-marker/
cp src/tools/marker_phylo/data/catalog.json src/web/site/tools/phylo-marker/
cp src/tools/marker_phylo/web/examples/*.fa src/web/site/tools/phylo-marker/examples/

# server (39.106.101.94)
# 1) copy src/tools/marker_phylo/ to /opt/plant_virus_db/plant_virus_db_pipeline/src/tools/marker_phylo/
#    and build data/marker_ref.dmnd with `diamond makedb --in data/marker_ref.faa -d data/marker_ref`
# 2) chown pvdb-evo /opt/plant_virus_db/marker_phylo/{jobs,cache}
# 3) install pvdb-marker-phylo.service and `systemctl enable --now pvdb-marker-phylo.service`
# 4) add the nginx location block (see nginx-marker-phylo.conf) and reload nginx
```

## Frontend

`web/index.html` + `app.js` + `style.css`:
- left: FASTA input (examples TMV/CSMV/TBSV), 62-family selector (populated from `catalog.json`), optional genus filter, marker checkboxes, parameters (mcov/mpident/min length/min ORF/concat/trim/FastTree vs IQ-TREE/max refs), submit + progress;
- right: summary cards, warnings, Archaeopteryx viewer (reuses `/tools/phylo/vendor/archaeopteryx/`), tree tabs (AND/OR), download links, coverage/hits/stats tables, cross-check links to `/phylo/` and `/phylo/molecular/`.

## Notes / limitations

- FastTree uses LG; IQ-TREE multi-marker partitioned MFP+UFBoot takes minutes (UI labels it slower).
- Families with no annotated marker proteins in the local reference (viroids, some satellite/uncharacterized families) are marked `no_protein_markers`; use `/tools/phylo/` whole-genome trees instead.
- Segmented viruses should be built per segment; recombination-prone genera (e.g. Begomovirus) should be checked with `/tools/sdt/`.
- `src/tools/phylo_synteny/web/refs/` was rebuilt from the current `Plant_Virus_Ref.fasta` with one sequence per species (RefSeq > complete > longest) and the Unclassified genus dropped (`src/tools/phylo_synteny/build_refs.py`); 79 families / 283 genera / 2,907 sequences.
