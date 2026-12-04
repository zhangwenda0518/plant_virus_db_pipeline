# Virus evidence packs

`docs/data/virus_evidence/<slug>.<lang>.json` is the committed 10-slug pilot;
the full corpus lives outside `docs/` as
`data/virus_evidence/<slug>.<lang>.json.gz`. A pack is a per-virus, offline
evidence bundle assembled from the local database: facts, attributed source
excerpts, structured literature claims, coverage, gaps, and quality warnings.

The builder makes **no network calls and no LLM calls**. It reads only files
under `docs/data/` and writes JSON or gzip JSON. The full corpus contains
4,966 slugs from `docs/data/virus_pages/index.json`; the 10 pilot files remain
in `docs/data/virus_evidence/` and are left untouched by full builds.

## Build

```bash
# 10 pilot slugs, Chinese output suffix
python -I scripts/build_virus_evidence.py --pilot --lang zh

# one slug
python -I scripts/build_virus_evidence.py --slug begomovirus-coheni --lang zh

# several slugs, custom excerpt limit
python -I scripts/build_virus_evidence.py \
  --slugs begomovirus-coheni tobamovirus-tabaci \
  --lang zh --limit-text 1200
```

Options:

| Option | Meaning |
|---|---|
| `--slug` | Slug or comma-separated slugs; repeatable. |
| `--slugs` | One or more slugs as separate arguments. |
| `--pilot` | The 10 pilot slugs listed below. |
| `--all` | Every slug in `docs/data/virus_pages/index.json` (4,966 at the time of writing). |
| `--lang` | Filename language suffix only (`zh`, `en`, ...). Evidence text stays in the source language (English for all current sources). |
| `--limit-text` | Maximum characters per source/claim excerpt. Default `1500`. |
| `--out-dir` | Output directory. Default `data/virus_evidence` with `--all`, otherwise `docs/data/virus_evidence`. |
| `--gzip` | Write `<slug>.<lang>.json.gz`. |
| `--quiet` | Print only failures. |

### Full corpus

The full corpus is deliberately kept outside `docs/` and compressed:

```bash
mkdir -p /c/Users/17711/AppData/Local/Temp/pvdb_services
python -I -u scripts/build_virus_evidence.py \
  --all --gzip --out-dir data/virus_evidence --lang zh \
  > /c/Users/17711/AppData/Local/Temp/pvdb_services/evidence_all.log 2>&1
```

The 10 committed pilot files in `docs/data/virus_evidence/` are left untouched.
`--all` without `--out-dir` defaults to `data/virus_evidence`; `--gzip` writes
`<slug>.<lang>.json.gz`. The full build does not write into `docs/`.

Pilot slugs:

```
begomovirus-coheni
tobamovirus-tabaci
potyvirus-yituberosi
cucumovirus-cmv
closterovirus-tristezae
tobamovirus-fructirugosum
potyvirus-plumpoxi
orthotospovirus-tomatomaculae
capillovirus-mali
barley-yellow-dwarf-virus
```

The output filename is deterministic. Only `built` changes between runs.

## Inputs

| Input | Used for |
|---|---|
| `docs/data/virus_pages/<slug>.json` | `facts`, local counts, host/vector/symptom/control/detection summaries. |
| `docs/data/VMR_MSL41.txt` | ICTV VMR species record: taxonomy, exemplar isolate, genome, accession. |
| `docs/data/viralzone/plant_factsheets.json` | Genus/family factsheet text (virion, genome, replication, host, ecology, host interaction). |
| `docs/data/dpv_descriptions.json` | DPVweb section text. |
| `docs/data/eppo_datasheets.json` | EPPO datasheet section text (HTML converted to text). |
| `docs/data/taxa/wiki/index.json` + `pages/<pageid>.json` | Wikipedia summary and section text. |
| `docs/data/host_literature.json` | Host-association claims. |
| `docs/data/vector_literature.json` | Vector/transmission claims. |
| `docs/data/impact_literature.json` | Impact/yield claims. |
| `docs/data/resistance_literature.json` | Resistance/tolerance claims. |
| `docs/data/compound_literature.json` | Compound activity papers and quantitative activity hits. |

The page bundle's `dpv` and `eppo` sections are often stubs with
`external_only: true`; the pack uses the full DPV/EPPO JSON stores instead.

## Top-level schema

Schema id: `pvdb-virus-evidence/1`.

```json
{
  "schema": "pvdb-virus-evidence/1",
  "slug": "begomovirus-coheni",
  "name": "Tomato yellow leaf curl virus",
  "ictv": "Begomovirus coheni",
  "lang": "zh",
  "built": "2026-12-01T00:00:00Z",
  "generator": "scripts/build_virus_evidence.py",
  "names": {},
  "facts": {},
  "sources": [],
  "claims": [],
  "coverage": {},
  "gaps": [],
  "quality": {},
  "provenance": {}
}
```

| Field | Meaning |
|---|---|
| `slug` | Local page slug. |
| `name` | Display/common name from the page bundle. |
| `ictv` | ICTV species name from the page bundle. |
| `lang` | Requested output suffix. Does not translate evidence. |
| `names` | Name lists used for matching: primary, acronyms, synonyms, DPV species/aliases, EPPO names, VMR names/abbreviations, and `accepted_for_matching`. |
| `facts` | Structured facts derived from the page bundle. |
| `sources` | Attributed evidence excerpts with citation IDs `E1`, `E2`, ... |
| `claims` | Structured literature claims with IDs `C1`, `C2`, ... |
| `coverage` | Present/missing evidence types, counts, claim status counts, populated/missing fact fields. |
| `gaps` | Machine-readable missing evidence and warning list. |
| `quality` | Notes, counts, matching policy, and text limit. |
| `provenance` | Input paths and page-bundle generator metadata. |

## `facts`

`facts` is a copy/condensation of the local page bundle, not new research.

| Field | Contents |
|---|---|
| `taxonomy` | Non-empty ranks from the page: realm through species, plus lineage when present. |
| `genome` | Type, topology, length, sequence counts, year range, primer/structure/photo/paper counts. |
| `hosts` | `total`, `cultivated`, category counts, and top 15 host rows by record count. |
| `vectors` | `total`, transmission modes/routes/sources, and up to 15 vector rows with example hosts. |
| `symptoms` | `total`, term/part counts, and up to 12 example symptom rows. |
| `distribution` | Country count, top countries (ISO3), year range. |
| `control` | Up to 12 strategies and 8 control records. |
| `detection` | Detection summary, primer types, primer/LAMP row counts, and up to 8 records. |
| `counts` | The page bundle's full local count object. |
| `ids` | ICTV, NCBI taxid, EPPO code, DPV number when present. |

All counts are **local database counts**, not official prevalence or incidence
estimates. Do not turn `counts.hosts = 137` into "137 natural host species";
say "the local database contains 137 host records/rows" unless another source
supports the stronger statement.

## `sources[]`

Every source item has:

```json
{
  "id": "E1",
  "type": "ictv",
  "subtype": "taxonomy",
  "title": "ICTV VMR: Begomovirus coheni",
  "section": "VMR species record",
  "text": "...",
  "text_chars": 502,
  "truncated": false,
  "url": "https://ictv.global/vmr",
  "doi": "",
  "pmid": "",
  "license": "...",
  "license_url": "...",
  "attribution": "...",
  "meta": {}
}
```

| Field | Meaning |
|---|---|
| `id` | Stable citation ID within the file: `E1`, `E2`, ... |
| `type` | `ictv`, `viralzone`, `dpv`, `eppo`, `wikipedia`, or `literature`. |
| `subtype` | Source-specific: VZ section key, literature claim kind, Wikipedia `summary`/`section`, etc. |
| `title` | Human-readable source title. |
| `section` | Section heading or claim kind. |
| `text` | Cleaned excerpt, at most `--limit-text` characters. |
| `text_chars` | Length before trimming. |
| `truncated` | True when `text` was cut. |
| `url` / `doi` / `pmid` | Locators when available. |
| `license` / `license_url` | License or attribution note. |
| `attribution` | Required attribution string. |
| `meta` | Source-specific identifiers (pageid/revid, DPV no., EPPO code, VZ id, claim counts, etc.). |

### Source types

- **`ictv`** — One derived record per species from ICTV VMR MSL41. The text is
  assembled from VMR columns (taxonomy path, genome, exemplar isolate,
  accession, names), not a verbatim quotation. Cite as ICTV VMR.
- **`viralzone`** — Genus/family-level factsheet text from ViralZone. It is
  **not species-specific**; the pack adds a `viralzone_genus_level` note.
- **`dpv`** — DPVweb description sections. The page bundle may only have stub
  `external_only` entries; this uses the full `dpv_descriptions.json` text.
- **`eppo`** — EPPO datasheet sections with HTML converted to text. Some
  entries are identity-only in the local snapshot.
- **`wikipedia`** — Wikipedia summary and substantive sections. Reference,
  external-link, and table content is skipped. Pages may be shared by more than
  one taxon or may be disease-level pages; check quality notes.
- **`literature`** — A grouped paper/sentence source for claims. One source is
  created per `(claim kind, DOI/PMID)` group; its `text` joins the matched
  sentences up to the limit. Compound sources use the paper title.

## `claims[]`

Claims are structured restatements of rows from the literature claim files.
They are not new assertions. Common fields:

```json
{
  "id": "C1",
  "kind": "host",
  "virus": "Tomato yellow leaf curl virus",
  "sentence": "...",
  "sentence_chars": 170,
  "sentence_truncated": false,
  "evidence_status": "supported",
  "evidence_class": "natural_infection",
  "attribution": "shared_sentence",
  "source_kind": "abstract",
  "doi": "10.1094/PDIS-01-17-0118-RE",
  "pmid": "30682949",
  "match": {"virus_name": "Tomato yellow leaf curl virus", "method": "primary_name"},
  "source_id": "E57"
}
```

Kinds and extra fields:

| Kind | Extra fields |
|---|---|
| `host` | `host.latin`, `host.common`. |
| `vector` | `vector.term`, `vector.genus`, `vector.type`, `vector.virus_accession`. |
| `impact` | `impact.crop`, `impact.value_raw`, `impact.value_type`, `impact.context_word`. |
| `resistance` | `resistance.claim_type`, `resistance.host_latin`, `resistance.host_common`, `resistance.source_note`. |
| `compound` | `compounds[]`, `activity_hits[]`, `paper`, `paper_viruses`, `multi_virus_paper`, `target_in_activity_sentence`, `compound_link`, and optional `other_paper_compounds`. |

`evidence_status` values come from the source files (`supported`, `candidate`)
or are `reported` for compound activity rows. Treat `candidate` as weaker.
`source_id` points to the grouped `literature` source item.

### Conservative name matching

A claim is attached only when its `virus` value:

1. normalizes exactly (Unicode NFKC, lowercase, dash/whitespace normalization)
   to the target primary name or an accepted alias; and
2. is not a primary name of another local virus page, and is not an alias of
   another page unless it is also a primary name of the target.

Names that are accepted for the target but collide with another page are
omitted and listed in `quality.matching_policy.ambiguous_names_skipped` and
`quality.notes`. The builder does not fuzzy-match, stem, or infer strain
synonyms. A claim using an unlisted strain name will therefore be missing.

`compound` matching has two additional guards:

- Papers with no quantitative `activity_hits` are not turned into claims;
  they are counted in `compound_papers_without_activity_hits`.
- If a paper lists multiple viruses and the activity sentence does not name
  this virus, the paper is omitted and counted in
  `compound_multi_virus_activity_skipped`.
- `compound_link` is `activity_sentence` when at least one compound name occurs
  in the activity sentence, otherwise `paper_level`. `compounds[]` is filtered
  to the activity-sentence compounds when possible; other paper compounds are
  kept in `other_paper_compounds` for context. A `paper_level` row must not be
  presented as proof that every listed compound was active.

## `coverage`, `gaps`, `quality`

`coverage.evidence_types` lists:

```
ictv_taxonomy, viralzone, dpv, eppo, wikipedia,
literature_host, literature_vector, literature_impact,
literature_resistance, literature_compound
```

Each has `present` and `count`. `coverage.present` / `coverage.missing` are
short lists of the same keys. `counts_by_source_type` counts source items;
`counts_by_claim_kind` counts claims. `facts_fields_present` /
`facts_fields_missing` report empty fact blocks.

`gaps` is a list of `{code, severity, detail}`. It includes missing evidence
types, missing fact fields, and every warning/high quality note.

`quality.notes` is the full note list; `quality.counts` gives totals;
`quality.matching_policy` documents the rule and skipped ambiguous names.

Common note codes:

| Code | Meaning |
|---|---|
| `page_name_aliased_to_ictv` | Display name differs from ICTV name but is bridged by an alias. Usually informational. |
| `page_name_unresolved` | Display name is not confirmed by DPV/EPPO/synonym data. |
| `ictv_species_row_missing` | No exact VMR species row. |
| `ictv_name_is_species_complex` | No exact row, but VMR has several species whose names begin with this name (e.g. `Barley yellow dwarf virus`). Do not merge them silently. |
| `taxonomy_conflict_local_vs_ictv` | Local family/genus differs from VMR. |
| `dpv_no_record` | No DPVweb description. |
| `dpv_species_name_differs` | DPV species name differs from the local name; inspect before quoting. |
| `eppo_identity_only` | EPPO snapshot has only an identity section. Use for nomenclature, not biology. |
| `eppo_limited_sections` | EPPO has only one substantive section. |
| `viralzone_genus_level` | VZ evidence is genus/family-level. |
| `wikipedia_shared_page` | One Wikipedia page maps to multiple taxa. |
| `wikipedia_redirect_match` | The page was reached through a redirect. |
| `wikipedia_alias_match` | The page was matched through a synonym. |
| `wikipedia_title_not_virus_name` | Wikipedia page looks disease-level or otherwise off-name. |
| `wikipedia_stub` | Very little Wikipedia text. |
| `candidate_claims_present` | Some claims are only `candidate` status. |
| `claim_name_ambiguous_skipped` | A name matched the target but was not unique; rows were omitted. |
| `compound_papers_without_activity_hits` | Compound papers were co-mentions only. |
| `compound_multi_virus_activity_skipped` | Activity could not be attributed to this virus. |
| `evidence_text_truncated` | Some excerpts hit the limit. |

## Licenses and attribution

| Source | License / use | Required attribution |
|---|---|---|
| ICTV VMR MSL41 | Taxonomy metadata; cite ICTV. | ICTV (International Committee on Taxonomy of Viruses), VMR MSL41. |
| ViralZone | CC BY 4.0. | ViralZone, SIB Swiss Institute of Bioinformatics. Link to the factsheet. |
| DPVweb | Descriptions reproduced for research/teaching with attribution. | Original DPV author, DPV number, `https://www.dpvweb.net/`. |
| EPPO Global Database | Datasheet content reproduced for research/teaching with attribution. | EPPO Global Database, taxon code/URL. |
| Wikipedia | CC BY-SA 4.0. | Wikipedia contributors, article title, revision ID, article URL. |
| Literature | Short excerpts; copyright remains with authors/publisher. | Cite DOI/PMID and the original paper. Do not redistribute full text. |

Wikipedia text is share-alike. If a generated summary reproduces or adapts
Wikipedia wording, the adapted output must carry the CC BY-SA 4.0 attribution
and share-alike terms. Quoting a short excerpt with attribution is the safer
route. DPV/EPPO text should be quoted as excerpts, not silently rewritten as
if it were the database's own prose.

## How a future LLM prompt should use a pack

The prompt should pass the **entire JSON** for one virus, not a pre-digested
snippet. Do not impose a word cap on the answer. The evidence selection, not a
length limit, controls the summary.

Recommended prompt contract:

1. **Use the pack as the only factual basis.** Do not add facts from model
   memory. If the pack is silent, say so or omit the point.
2. **Cite every externally checkable sentence** with the source ID in square
   brackets, e.g. `[E12]`. Multiple sources: `[E12][E31]`. The citation must
   point to a `sources[]` item whose `text` supports the sentence.
3. **Use `facts` for structured metadata and local counts.** Label counts as
   local database counts. Do not convert record counts into prevalence,
   incidence, or "number of host species" without source support.
4. **Prefer `supported` claims; label `candidate` claims as tentative.** A
   candidate claim may be mentioned only with an explicit hedge and its
   `[E...]` citation. Do not promote candidate to fact.
5. **Respect source scope.** ViralZone is genus/family-level. EPPO
   `identity_only` is nomenclature only. A shared Wikipedia page or a
   disease-level Wikipedia page may describe other taxa. The pack's
   `quality.notes` and `gaps` are part of the input, not decoration.
6. **Do not merge species complexes.** If
   `ictv_name_is_species_complex` is present, state that the name covers
   multiple ICTV species and avoid assigning a strain-specific claim to the
   complex as a whole.
7. **Handle conflicts explicitly.** If two sources disagree (e.g. local
   taxonomy vs VMR, or DPV vs EPPO), report both with citations rather than
   choosing silently.
8. **Use claims as evidence rows, not as a narrative.** Host/vector/impact/
   resistance claims each carry a sentence and DOI/PMID. Compound claims are
   paper-level: check `compound_link`, `target_in_activity_sentence`, and
   `multi_virus_paper` before saying a compound was active against this virus.
9. **Mention material gaps.** If `coverage.missing` contains a type the answer
   would need (e.g. no vector claims, no DPV record, identity-only EPPO), say
   that the evidence pack lacks it. Do not fill the gap by invention.
10. **Preserve names and hierarchy.** Use the ICTV species name from `ictv`
    and the display name from `name`; keep strain names exactly as quoted.
11. **Output language is independent of `lang`.** `lang` is the filename
    suffix; it is not a translation of the evidence. Write the summary in the
    requested target language, but keep taxon names, gene names, and DOI/PMID
    identifiers unchanged.

Minimal prompt skeleton (use the real path, not a placeholder):

```
You are writing an evidence-driven profile of the virus in
docs/data/virus_evidence/begomovirus-coheni.zh.json.

Read the entire JSON. Use only its facts, sources, and claims.
- No word cap.
- Cite source IDs as [E1], [E2], ... after every checkable statement.
- Use facts.counts only as local database counts.
- Mark candidate claims as tentative; do not upgrade them.
- Obey quality.notes and gaps; explicitly state material missing evidence.
- Do not invent taxonomy, hosts, vectors, symptoms, control, detection,
  impacts, resistance, or compound activity.
- If sources conflict, present both with citations.
- Write in Chinese; keep taxon names and identifiers unchanged.
```

Suggested answer structure (adapt to the evidence, do not force sections that
have no evidence):

1. Identity and taxonomy.
2. Genome and virion.
3. Hosts and symptoms.
4. Vectors and transmission.
5. Distribution and impact.
6. Control and detection.
7. Resistance and compounds.
8. Evidence limitations.

Each section should be assembled from `sources` and `claims`, not from a
generic virus template. A section with only `facts` can cite the page bundle
provenance in prose, but a section with external assertions needs `[E...]`.

## Known limitations

- **Full corpus is gzip-only and outside `docs/`.** The committed pilot stays
  in `docs/data/virus_evidence/`; `--all` writes `data/virus_evidence/*.json.gz`.
  It is generated but intentionally not committed (see `.gitignore`).
- **Exact/unique name matching only.** Strain names, unlisted synonyms, and
  acronyms that collide across pages are intentionally not matched. This
  trades recall for precision. Missing claims are visible in `coverage` and
  `quality.matching_policy`.
- **Claims are source rows, not adjudicated truth.** `candidate` claims and
  shared sentences are weaker evidence. The pack preserves the source status.
- **Compound rows are usually paper-level.** Activity hits often do not name
  the compound or the virus in the same clause. `compound_link` and
  `target_in_activity_sentence` expose that uncertainty.
- **Wikipedia is a snapshot.** Page revisions are recorded in `meta.revid`;
  the text can change upstream. Shared/disease pages are flagged, not
  rewritten.
- **DPV/EPPO are local snapshots.** Missing sections mean "not in this local
  snapshot", not "does not exist in the source database".
- **ViralZone is genus/family-level.** It is useful for virion/genome/
  replication context, not for species-specific host range.
- **ICTV VMR export contains a stray non-UTF-8 byte.** The reader uses
  replacement characters; taxonomy rows for the pilot species parsed
  correctly. Verify any unusual species name containing `�`.
- **`Barley yellow dwarf virus` is a species-complex name in this corpus.**
  The VMR has no exact row; related species are reported, not merged.
- **Capillovirus mali / Citrus tatter leaf virus naming.** The local display
  name differs from the ICTV/DPV name; the pack bridges it through EPPO/DPV
  aliases and notes the difference.

## Verification

```bash
python -I - <<'PY'
import json, glob
for path in sorted(glob.glob("docs/data/virus_evidence/*.zh.json")):
    pack = json.load(open(path, encoding="utf-8"))
    source_ids = {s["id"] for s in pack["sources"]}
    assert all(c["source_id"] in source_ids for c in pack["claims"])
    assert all(len(s["text"]) <= pack["quality"]["text_limit_chars"] for s in pack["sources"])
    assert all(len(c["sentence"]) <= pack["quality"]["text_limit_chars"] for c in pack["claims"])
    print(path, len(pack["sources"]), len(pack["claims"]))
PY
```

`built` is the only field expected to change on a clean rerun with the same
inputs and options.

Full-corpus verification (gzip):

```bash
python -I - <<'PY'
import gzip, glob, json
for path in sorted(glob.glob("data/virus_evidence/*.zh.json.gz")):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        pack = json.load(fh)
    ids = [s["id"] for s in pack["sources"]]
    assert ids == [f"E{i}" for i in range(1, len(ids) + 1)]
    assert all(c["source_id"] in set(ids) for c in pack["claims"])
    assert all(len(s["text"]) <= pack["quality"]["text_limit_chars"] for s in pack["sources"])
print("ok", len(glob.glob("data/virus_evidence/*.zh.json.gz")))
PY
```
