# Relations Explorer — four-axis query

`/relations/explorer/` is a static page over one literature-backed assertion
table.  The four entry points (virus / vector / transmission mode / host) are
`GROUP BY` choices over the same filtered rows; the table, network, Sankey and
matrix are projections of that same row set.

## Data contract

One row = one evidence-bearing assertion:

```json
{
  "virus": "Tomato yellow leaf curl virus",
  "vector": "Bemisia tabaci",
  "host": "Solanum lycopersicum",
  "persistence": "Persistent",
  "mechanisms": ["Circulative", "Propagative"],
  "routes": [],
  "source": "VH",
  "dois": ["10.1000/example"],
  "statuses": ["verified_fulltext"],
  "vector_label": "",
  "title": "",
  "year": "",
  "quote": "",
  "scope": "triplet",
  "claim_kind": "edge",
  "refs": []
}
```

Persistence, mechanism and route are **three separate layers**.  They are
stored in separate fields, filtered by separate controls and displayed in
separate columns.  They are never merged into one `transmission` string.

## Evidence scope

The page exposes **one evidence pool** (4,283 records in the 2026-11-22
snapshot).  The JSON keeps a `source` field and a `claim_kind` field for audit
and rebuilds, but the user interface does **not** show source names, a source
selector, source badges or source-scoped counts.  Legacy AI-mined LIT edges are
excluded from the UI pool (`visibleRow`); audited pair claims and virus-level
literature records are merged into the same evidence list.

Entity pages use the same curated evidence pool: VH relationships plus audited
pair-level claims, shown with their DOIs.  A WUR row may carry several
references (`refs`); the reference list is record-level, not claim-level.

## Build

Run from the repository root:

```bash
python docs/relations/work/build_all.py
```

`build_all.py` runs the three builders in dependency order.  A direct build is
also possible:

```bash
python docs/relations/work/build_assertions.py
python docs/relations/work/build_entity_pages.py
python docs/relations/work/build_mode_pages.py
```

| script | output |
|---|---|
| `build_assertions.py` | `docs/relations/data/relations_assertions.json` |
| `build_entity_pages.py` | `docs/relations/{vector,host}/<slug>/` + directory + `entity_index.json` |
| `build_mode_pages.py` | `docs/relations/mode/` (15 mode pages) + `mode_index.json` + `sitemap-modes.xml` |

The entity-page build takes a couple of minutes because it recomputes
entity-specific evidence for 1,309 pages.  The dataset carries
`data_version`, `source_sha256`, `builder_sha256`, `git_commit` and an input
manifest; the JSON is written atomically.  The transformation is deterministic
for a fixed input (the generated timestamp changes on each rebuild).

## Tests

```bash
python -m pytest tests/test_relations_assertions.py -q
```

The suite checks the schema, layer disjointness, DOI format, vector case/
variant folding, host metadata, mode-page counts, entity-page evidence counts,
the absence of source UI, and the presence of the explorer assets.

## Architecture notes

- **Transmission is an edge attribute**, not a node and not a Sankey stage.
  The Sankey uses three stages (virus → vector → host, rotated by anchor); the
  transmission mode is encoded as link colour.  A four-stage Sankey would
  imply mode → host causation.
- **No vector–host edge is invented.**  A triplet means the virus was recorded
  in that vector and that host; it does not prove the vector feeds on the host.
  The network and Sankey notes state this.
- **Missingness is explicit.**  A row without a mode is not “non-persistent”;
  WUR rows have no vector species/host; mode coverage is shown in the summary.
- **One denominator.**  The summary and all four views use the same filtered
  row set.  Anchor cards show source-scope entity counts, not filtered counts.
- **Vector folding.**  LIT free text is folded onto curated species names
  (`Whitefly (Bemisia tabaci)` → `Bemisia tabaci`); common names
  (`western flower thrips`) map to species where known; generic strings become
  type-level labels (`aphid`, `whitefly`, `multiple vector types`).  Rank is
  inferred (species / genus / family / type).
- **Search matching.**  Free-text entity fields use substring matching
  (`Bemisia`, `Solanum`, `TSWV`).  Tag clicks insert a quoted exact token;
  typing a full canonical mode label is exact even unquoted (`Circulative` ≠
  `Non-circulative`).  Use the three selects for layer-wide filtering.
- **Route Sankey/matrix.**  Route labels are virus-level, so the Sankey uses a
  two-stage route → virus view and the matrix defaults to route × virus.  There
  is no vector/host stage for this layer in the current data.

## Deployment

The explorer, mode pages and entity pages are static files under `docs/`.
`/relations/` is served from the static docs root.  The existing `/vector/`
Flask app (`8.plant-insect/api_server.py`, port 5005) also changed:

- `8.plant-insect/query_api.py` fixes clause-local route negation
  (`not seed borne; sap transmissible` now yields `Sap-transmissible`).
- `8.plant-insect/vector_page.html` adds a link to the new explorer.

Restart the `/vector/` service after deploying those two files.  The static
pages need no restart.
