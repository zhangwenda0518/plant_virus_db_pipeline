# src/db_builder/protein_annotation — Plant-virus protein function & domain annotation

Flask web module for per-CDS protein function/domain annotation of plant viruses.
It serves searchable **Protein Cards**, a family browser grouped by viral family → genus →
cluster family, and a function-word × family heatmap.

- Default URL (standalone): `http://127.0.0.1:8150/`
- Port env: `PROTEIN_ANN_PORT` (default **8150**)
- Bind env: `PROTEIN_ANN_HOST` (default `127.0.0.1`)
- Optional mount prefix: `PROTEIN_ANN_PREFIX`, or nginx `X-Forwarded-Prefix` header
- Data mode is detected at startup and shown on every page (`REAL DATA` / `SAMPLE DATA`)

## Quick start

```bash
# from the repository root
python -I src/db_builder/protein_annotation/app.py
# or
PROTEIN_ANN_PORT=8150 PROTEIN_ANN_HOST=127.0.0.1 python -I src/db_builder/protein_annotation/app.py
```

Dependencies are the repository's existing set: `flask`, `pandas` (already required by
`requirements.txt` for the explorer). Plotly is served locally from `src/web/site/lib/plotly.min.js`;
the optional Mol* viewer reuses `src/tools/rvpsd_structures/webapp/vendor/` (read-only, not copied).

## Data contract

The module prefers real tables produced by the annotation pipeline in
`analysis/protein_annotation/`:

| File | Key columns |
|---|---|
| `cds_annot.tsv` | `key, accession, protein_id, species, genus, family, in_42fam, verbatim_function, canonical_function, function_source, function_confidence, domain_architecture, family_id, family_size, family_n_species, family_consensus, evidence_tier, ec, ec_conf, plddt, fold_class, tm_score, structure_orphan, syn_label, vm_profile, conflict` |
| `families.tsv` | `family_id, family_size, n_species, n_genera, families, consensus_function, top_domains, n_members_hyp, exemplar_key, exemplar_accession, exemplar_species` |
| `heatmap.tsv` | `family, canonical_function, n` |
| `synonyms.tsv` | `verbatim_normalized, canonical, n_records, sources` |
| `conflicts.tsv` | conflict rows (free columns; commonly `key, accession, species, verbatim_function, canonical_function, note`) |
| `sign2func.tsv` | `signature, type, name, function_text` |

Extra columns are preserved and shown in the Protein Card evidence table. Missing contract
columns are treated as empty. `domain_architecture` is a semicolon list such as
`PF08464:Gemini_AC4_5_2;cd11356:...`; optional residue coordinates (`PF08464:name:10-90`)
are honoured when present, otherwise the track is an equal-width schematic.

If `analysis/protein_annotation/cds_annot.tsv` is absent, the loader falls back to
`src/db_builder/protein_annotation/sample_data/` and the UI shows a yellow **SAMPLE DATA** banner.
The sample is generated from the older `analysis/hyp_protein/F_hyp_annotated.tsv` and
`F_all_cds_annotated.tsv` tables by:

```bash
python -I src/db_builder/protein_annotation/gen_sample.py   # rebuilds sample_data/*.tsv (~200 CDS)
```

Files are re-read automatically when their mtime changes (pickle cache in
`src/db_builder/protein_annotation/.cache/`, keyed by mtime + mode). Do not edit the cache by hand.

## Routes

| Route | Description |
|---|---|
| `/` | Overview: stats, canonical coverage, top functions, evidence tiers, search box |
| `/protein/<key>` | **Protein Card**: canonical vs verbatim function, domain track (SVG/CSS in JS), VM feature chips, evidence table, family members, structure links / optional Mol* embed |
| `/proteins` | Filtered protein list (`q`, `family`, `genus`, `family_id`), max 500 rows displayed |
| `/families` | 42-baseline viral family list → genus → cluster-family table (sortable) |
| `/heatmap` | Plotly heatmap of function words × top-30 families from `heatmap.tsv` (fallback: cluster families) + word-distribution bar |
| `/api/protein/<key>` | JSON for one Protein Card (record, domains, features, evidence, family, links) |
| `/api/families` | JSON families + viral-family aggregates |
| `/api/search?q=` | JSON search over key/accession/protein_id/species/genus/function/family_id |
| `/api/heatmap` | JSON heatmap matrices and word totals |
| `/healthz` | Liveness/status JSON (`status`, `data_mode`, counts, source paths) |
| `/local-structure?path=` | Serves a local `.cif/.pdb` referenced by a data row (must stay under repo root) |
| `/lib/plotly.min.js` | Local Plotly asset used by the heatmap |

All responses send `Cache-Control: no-store`.

## Structure handling

- pLDDT / TM-score / fold class are shown only when present in the annotation row.
- External links are always available: NCBI Nucleotide/Protein, InterPro, AlphaFold DB,
  UniProt entry/search and UniProt BLAST.
- Mol* is embedded **only** when the data row references an existing local structure file
  (`structure_file` / `local_structure` / `structure_path` / `structure_pdb` / `structure_cif`).
  No model path is fabricated; otherwise the page states that no local file is referenced.

## Registration

The module is declared in `src/web/api_gateway/registry.py` as six datasets under the
`protein_annotation` module plus a `MODULE_LABELS` entry. Paths point at the real tables in
`analysis/protein_annotation/`; the gateway's generic `/api/v1/protein_annotation/*`
endpoints become queryable once those files exist.

## Files

```
src/db_builder/protein_annotation/
├── app.py                 # Flask app + loader + APIs
├── gen_sample.py          # sample_data generator (fallback tables -> contract)
├── sample_data/           # generated sample tables (SAMPLE DATA, not production)
├── templates/             # base, overview, protein, proteins, families, heatmap, 404
├── static/                # style.css, table.js (sortable tables)
├── README.md
├── deploy_notes.md        # proposed nginx/systemd snippets (not applied)
└── NOTES_C.md             # routes, assumptions, mode behaviour, curl verification log
```

Deployment snippets are **proposals only** in `deploy_notes.md`; this module does not edit
nginx or create systemd units.
