# NOTES_C — build log for src/db_builder/protein_annotation

Agent C, 2026-10-31. Module built locally; no SSH, no deployment, no nginx/systemd changes.
Backups created before the only two out-of-module edits:

- `config.py.bak_proteinann` (additive `PROTEIN_ANN_OUTPUTS` block)
- `src/web/api_gateway/registry.py.bak_proteinann` (six datasets + module label)

## Routes

| Method | Route | Output |
|---|---|---|
| GET | `/` | Overview: 6 stat cards, top canonical functions, evidence-tier bars, search box/results |
| GET | `/protein/<path:key>` | Protein Card (canonical vs verbatim, domain track, VM chips, evidence, family, structure) |
| GET | `/proteins` | Filtered list: `q`, `family`, `genus`, `family_id`; 500 rows max |
| GET | `/families` | Viral-family list; `family` → genus-grouped cluster-family tables; `family`, `genus`, `family_id` filters |
| GET | `/heatmap` | Plotly heatmap (top 30 families × top 25 function words) + word bar |
| GET | `/api/protein/<path:key>` | JSON record + parsed domains + features + evidence + family + members + links + structure |
| GET | `/api/families` | JSON `{n, viral_families, families}` (same filters as page) |
| GET | `/api/search?q=` | JSON `{q, count, results}`; missing `q` → 400; `limit` 1–500 |
| GET | `/api/heatmap` | JSON `{families, words, z, bar, n_rows, n_cells, source}` |
| GET | `/healthz` | `{status, module, data_mode, sample_data, n_cds, n_families, sources}` |
| GET | `/local-structure?path=` | Serves a `.cif/.pdb/.mmcif` only if inside repo root |
| GET | `/lib/plotly.min.js` | `src/web/site/lib/plotly.min.js` |
| GET | `/vendor/pdbe-molstar-*` | Read-only Mol* assets from `src/tools/rvpsd_structures/webapp/vendor/` |

All responses: `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`,
`Pragma: no-cache`, `Expires: 0`, `X-Content-Type-Options: nosniff`.

## Data contract assumptions

1. **Column names** follow the Agent B contract exactly. Reading uses `csv.DictReader`
   (`utf-8-sig`, `errors=replace`) and then pandas; missing contract columns are added as
   empty strings. Extra columns are preserved and appear in the evidence table.
2. **Aliases for the older fallback tables** (only used when a contract column is empty):
   `protein_id`, `genbank_product → verbatim_function`, `best_functional_guess /
   A1_cluster_propagated → canonical_function`, `FEDKEA_EC → ec`, `FEDKEA_conf → ec_conf`,
   `pLDDT → plddt`, `C1_tm/STR_tm → tm_score`, `VM_PROFILE → vm_profile`,
   `SYN_label → syn_label`.
3. **Canonical vs verbatim are kept separate.** Canonical is never silently copied from the
   verbatim GenBank product; a record with no propagated canonical function is shown as
   `Unannotated / 未注释` and lowers canonical coverage (sample: 126/200 = 63.0%).
4. **`family_id` fallback** parses `(cluster N/M)` from `A1_cluster_propagated`
   (`cluster_N`, size `M`). Records with a canonical function but no cluster become
   `cf_<md5-prefix>`; fully unannotated records share `unclustered`.
5. **`families.tsv` fallback**: if the real file is absent, families are derived from
   `cds_annot.tsv` (size, species, genera, consensus mode, top signatures, exemplar).
   Dominant genus / viral family are joined from cds rows even when the real families file
   lacks genus columns.
6. **`heatmap.tsv` fallback**: derived by counting `canonical_function` per `family_id`.
   The page/API tokenize canonical functions into words (English stopwords removed:
   protein/putative/unknown/hypothetical/etc.), weight by `n`, and keep top 30 families and
   top 25 words. If `heatmap.tsv` exists, its `n` values are used as weights.
7. **Domain architecture** is parsed from the semicolon list. Supported token forms:
   `PF08464:Gemini_AC4_5_2`, `cd11356:name`, `VFAM40173:name`, `Carla_C4(PF01623.20)`,
   and optional coordinates `PF08464:name:10-90`. DB is inferred from the signature
   (`PF* → Pfam`, `cd* → CDD`, `VOG/VFAM → VOG`, else Other). **The contract has no residue
   coordinates**, so the default track is an equal-width schematic and the page says so;
   the track is built in JavaScript (div/SVG-style segments, hover tooltip =
   signature · name · source DB).
8. **`vm_profile`** tokens (`signal_peptide`, `transmembrane`, `disordered`, `chain_cleave`,
   `disulfide`, `n_glyco`, …) become chips; `not_run`/empty yields a “no profile” message.
9. **Structure is never fabricated.** pLDDT/TM/fold metrics are shown when present; external
   links (NCBI, InterPro, AlphaFold DB, UniProt search/BLAST) are always shown. Mol* is
   embedded only if the row references an existing local `.cif/.pdb` under the repo root via
   `structure_file` / `local_structure` / `structure_path` / `structure_pdb` / `structure_cif`.
10. **Optional tables**: `synonyms.tsv` and `conflicts.tsv` are read for API/overview use but
    the Protein Card does not depend on them. The generated sample currently has 0 conflict
    rows (SYN labels in the fallback table are positional ORF notes, not disagreements), and
    the app renders that gracefully.
11. **`structures_index.tsv`** is declared in config as a read-only fallback path but is not
    required at runtime; structure links work without it.

## Sample vs real mode

Detection is at startup in `_mode_and_sources()`:

- **REAL**: `PROTEIN_ANN_OUTPUTS['cds_annot']` exists (default
  `analysis/protein_annotation/cds_annot.tsv`, overridable via `PVDB_PROTEIN_ANN_CDS`).
  Other real tables are used when present. Missing `families/heatmap/sign2func` are derived
  from the real `cds_annot.tsv` — the module does **not** mix sample families with real CDS.
- **SAMPLE**: real `cds_annot.tsv` absent → `src/db_builder/protein_annotation/sample_data/`.
  A yellow banner on every page says `SAMPLE DATA · 示例数据（非生产）`; `/healthz` reports
  `"sample_data": true`; the header shows a yellow `SAMPLE DATA` pill.

**To switch to real data:** have Agent B write
`analysis/protein_annotation/*.tsv` (or set `PVDB_PROTEIN_ANN_CDS` to another file), then
restart the process. No code change is needed. A pickle cache in `.cache/` is keyed by
`CACHE_VERSION + mode + per-file mtime/size`, so new files rebuild automatically.
Rebuild the sample at any time with `python -I src/db_builder/protein_annotation/gen_sample.py`.

Sample generator: 160 rows selected from `F_hyp_annotated.tsv` (domain/VM/structure/EC
diversity buckets + deterministic fill) plus 40 domain-bearing rows from
`F_all_cds_annotated.tsv`; genus filled from `data/site/plant_virus_taxonomy_crosswalk.tsv`
where the species name matches (241/633 species have a genus in the fallback). Output:
200 CDS, 45 families, 64 heatmap cells, 68 synonyms, 117 signature→function rows.

## Verification actually performed

Server: `PROTEIN_ANN_PORT=8150 python -I src/db_builder/protein_annotation/app.py` (background, local
`127.0.0.1`), then killed after the checks. Final run reported
`SAMPLE data · 200 CDS · 45 families`.

Automated `urllib` suite (48 checks, 48 passed). The checks and observed values:

1. `GET /` → 200; contains `Protein Function`, `SAMPLE DATA`, `示例数据`,
   `Canonical coverage`; `Cache-Control` contains `no-store`.
2. `GET /healthz` → 200 JSON; `data_mode=sample`, `n_cds=200`, `sample_data=true`,
   all six source paths present.
3. `GET /api/search?q=AC5` → 200; `count=11`; results include canonical `AC5` functions.
4. `GET /api/search` (no q) → 400.
5. `GET /api/families` → 200; `n=45`, 29 viral families; first row includes
   `family_id`, `family_size`, `n_species`, `consensus_function`, `exemplar_key`, `genus`,
   `viral_family`, `n_members`.
6. `GET /api/heatmap` → 200; matrix 25 words × 30 families, `n_rows=64`, `n_cells=126`
   (weighted records), `source=heatmap.tsv`; 25 bar rows.
7. `GET /api/protein/AB245142.1%7CBAF95201.1` → 200; canonical
   `nucleic acid binding protein`, verbatim `hypothetical protein`; domains
   `PF01623` (Pfam) + `VFAM40173` (VOG); 11 evidence rows; 3 family members; 6 links.
8. `GET /protein/AB245142.1%7CBAF95201.1` → 200; HTML contains `id="domain-track"`,
   `class="dom-track"`, `id="domain-data"` with `PF01623`; both `Verbatim function` +
   `hypothetical protein` and canonical `nucleic acid binding protein`;
   `Evidence / 证据`, `Family / 家族`, `AlphaFold DB search`, `InterPro search`.
9. `GET /protein/AJ969412.1%7CAI94653.1` → 200; VM chip `CH` + `chain cleavage`; no-domain
   fallback `No Pfam/CDD/VOG` on a row without architecture.
10. `GET /protein/AJ969413.1%7CAI94654.1` → 200; pLDDT metric `36.9`; page states
    `No local structure file` and does **not** contain `pdbe-molstar` (no fabricated embed).
11. `GET /families` → 200; `42-family baseline`, `Viral family`.
12. `GET /families?family=Geminiviridae` → 200; `Genus → cluster families`, `cluster_` rows.
13. `GET /proteins?family_id=cluster_42` → 200; `record(s) matched`, `cluster_42`.
14. `GET /heatmap` → 200; `/lib/plotly.min.js`, `id="heatmap-div"`, `id="bar-div"`.
15. `GET /static/style.css` → 200 (10,440 bytes); `GET /static/table.js` → 200;
    `GET /lib/plotly.min.js` → 200 (3,598,158 bytes).
16. `GET /protein/NOPE` → 404; `GET /api/protein/NOPE` → 404.
17. Prefix behaviour: `GET /` with `X-Forwarded-Prefix: /protein_annotation` contains
    `href="/protein_annotation/proteins"` and
    `/protein_annotation/static/style.css`.
18. Separately, forced real mode with `PVDB_PROTEIN_ANN_CDS` pointing at the sample cds and
    no `families/heatmap/sign2func` files: mode=`real`, derived families=45,
    derived heatmap=55 cells, derived sign2func=117, `SAMPLE_MODE=False`. This exercised the
    missing-table derivation path (and exposed/fixed a heatmap-derivation bug before final
    validation; `CACHE_VERSION` bumped to 2).
19. `GET /proteins` → 200 with `Filtered protein list`; `GET /proteins?q=movement` → 200 with
    `record(s) matched`; `GET /api/families?family=Geminiviridae` → 200, `n=14`,
    `viral_families=29`.
20. `/api/protein/<key>`, `/healthz` return `application/json`; `/protein/<key>` carries
    `no-store`; `GET /api/search?q=movement` → `count=6`; `GET /?q=movement` renders
    `match(es)`; `GET /local-structure?path=../../etc/passwd` → 403 (traversal blocked).

Command used for the final suite (abridged; the full inline script asserts the strings and
dimensions above):

```bash
PROTEIN_ANN_PORT=8150 python -I src/db_builder/protein_annotation/app.py &
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8150/
curl -s http://127.0.0.1:8150/healthz
curl -s 'http://127.0.0.1:8150/api/search?q=AC5'
curl -s 'http://127.0.0.1:8150/api/families'
curl -s 'http://127.0.0.1:8150/api/heatmap'
curl -s 'http://127.0.0.1:8150/api/protein/AB245142.1%7CBAF95201.1'
curl -s 'http://127.0.0.1:8150/protein/AB245142.1%7CBAF95201.1'
curl -s 'http://127.0.0.1:8150/families?family=Geminiviridae'
```

## Real-data verification (after Agent B landed the tables)

Agent B's files appeared during the build. The loader detected them automatically on restart:

- `cds_annot.tsv`: 29,038 rows, 29,038 unique keys, canonical coverage 94.1% (27,333),
  23,402 rows with domain architecture, 238 with pLDDT/EC.
- `families.tsv`: 1,995 cluster families; `heatmap.tsv`: 1,663 family/function rows when
  re-checked (the file was still being refreshed by Agent B; it grew from 1,657 during the
  validation window — the app re-reads on restart and does not hardcode a row count).
- `synonyms.tsv` present; `conflicts.tsv` present but uses free columns
  (`key, accession, species, family, verbatim, canonical, why`) — the app tolerates it
  because conflicts are optional. `sign2func.tsv` was still absent, so the app derived
  117 signature→function rows from the real CDS table.
- Startup log: `src/db_builder/protein_annotation — REAL data · 29038 CDS · 1995 families`; the yellow
  sample banner disappeared and `/healthz` reported `data_mode=real`, `sample_data=false`.

Real-mode checks (29/29 passed):

1. `GET /` → 200; `REAL DATA` present; no sample banner; `Canonical coverage` shows `94.1%`.
2. `GET /healthz` → 200; `n_cds=29038`, `n_families=1995`, `data_mode=real`.
3. `GET /api/families` → 200; `n=1995`, 76 viral families.
4. `GET /api/heatmap` → 200; 25 words × 30 families, `source=heatmap.tsv`,
   `n_rows=1,663` (table still being refreshed by Agent B; no row count is hardcoded).
5. `GET /api/protein/NC_116488.1%7CYP_013024979.1` → 200; canonical
   `replication-associated protein (Rep)` vs verbatim `replication associated protein`;
   domains `PF02407` + `PF00910`; 11 evidence rows; family members present.
6. `GET /protein/NC_116488.1%7CYP_013024979.1` → 200; `id="domain-track"` with both
   signatures; both function strings; `Evidence / 证据`; `Family / 家族` with `F000677`.
7. VM row `NC_077711.1|YP_010839277.1` → 200; `disordered` chip.
8. pLDDT row `NC_078369.1|YP_010840054.1` → 200; `33.1` metric; `No local structure file`;
   no `pdbe-molstar` element (no fabricated local model).
9. No-domain row `NC_116488.1|YP_013024980.1` → 200; `No Pfam/CDD/VOG` fallback.
10. `GET /families` → 200; `GET /families?family=Geminiviridae` → 200 with genus groups
    and `F0...` rows; `GET /proteins?family_id=F000001` → 200 with matched rows.
11. `GET /api/search?q=movement` → 200, 50 results (page limit); heatmap page 200 and loads
    `/lib/plotly.min.js`; 404s for unknown protein/API; prefix link check passes.

After adding the singleton-family fallback (real rows whose `family_id` is a protein key get a
family panel built from the row's own `family_size`/`family_consensus` fields), a compact
10-check real-mode regression suite passed 10/10, including that fallback row
(`NC_116488.1|YP_013024980.1` → `Family /` + `coat protein`) and a fresh `/heatmap` render.

The server was stopped after these checks; no service was left running and no deployment was
performed.

## Files and edits outside the module

- `config.py`: added a clearly marked `PROTEIN_ANN_DIR` / `PROTEIN_ANN_OUTPUTS` block only.
- `src/web/api_gateway/registry.py`: added six `protein_annotation.*` DATASETS entries and one
  `MODULE_LABELS` key only.
- Everything else (`app.py`, `gen_sample.py`, `sample_data/`, `templates/`, `static/`, docs)
  lives under `src/db_builder/protein_annotation/`.
- No nginx file was edited; no systemd unit was created. Proposals are commented in
  `deploy_notes.md`.

## Known limitations

- The sample is not production data; the banner and `/healthz.sample_data=true` make this
  explicit. It is derived from the older hyp_protein tables, not Agent B's final evidence.
- Domain segments are equal-width when coordinates are absent (the contract does not carry
  coordinates), so the track is schematic rather than to scale.
- `heatmap.tsv` word matrices are computed at request time from the small table; for very
  large real tables this is still cheap (the table is family × function aggregates, not per-CDS).
- `/proteins` displays at most 500 rows (the total is shown); use filters or the API for
  larger exports.
- The gateway datasets point at the real Agent B paths; until those files exist, the generic
  `/api/v1/protein_annotation/*` endpoints will report a missing source, while the module's
  own `/api/*` works in sample mode.
