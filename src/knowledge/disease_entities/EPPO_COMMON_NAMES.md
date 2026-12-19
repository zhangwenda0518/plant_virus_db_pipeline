# EPPO datasheet common names -> disease entities

Generated: `2026-11-03T10:05:50Z`  
Source: EPPO datasheet common names (cached harvest)  
Output: `data/site/disease_eppo_datasheet.json` (+ TSV copy in `src/knowledge/disease_entities/data/`)

## Method

1. Read each cached datasheet (`src/tools/control_detection/data/datasheet_cache/*.html`),
   strip `script`/`style`, and take the taxon from `EPPO Datasheet: <i>...</i>`.
2. Harvest **only** literal EPPO text: the full `Common names in English:` line
   (up to the `view more common names online` marker) and naming sentences in
   `Notes on taxonomy and nomenclature` of the form `X disease was first described`
   (or `X disease caused by <agent> was first described`).
3. Drop names containing a standalone `virus`/`viroid` token (they are virus names,
   e.g. `kromnek virus`), strain/isolate labels, and bare generic words.
4. Link every kept name to the datasheet's own taxon. No name transformation is used:
   EPPO published the name and the pathogen on the same page.
5. `virus_latin` is looked up in `data/site/VMR_MSL41.txt` (Species column first,
   then `Virus name(s)`), never inferred. `known_in_curated` compares against
   `disease_index_curated_v2.json` after case/punctuation normalisation and, for
   `of_phrase` names, word reordering (`spotted wilt of tomato` -> `tomato spotted wilt`).

## Stats

| metric | value |
|---|---:|
| datasheets_parsed | 123 |
| datasheets_with_common_names | 70 |
| datasheets_with_notes | 50 |
| common_name_lines | 70 |
| raw_names | 266 |
| names_kept | 259 |
| rejected_virus_name | 6 |
| rejected_generic | 0 |
| rejected_not_disease | 1 |
| first_described_names | 1 |
| entries | 260 |
| diseases_official | 254 |
| known_in_curated_diseases | 16 |
| new_diseases | 238 |
| links | 250 |
| viruses | 65 |

Name styles: `disease_term`=14, `of_phrase`=198, `symptom_name`=48

Pathogen types: `unclassified_virus_taxon`=5, `viroid`=1, `virus`=244, `virus_like_agent`=10

Basis: `eppo_common_names`=259, `first_described_sentence`=1

## TSWV00 (Tomato spotted wilt) name-by-name review

| # | name | decision | name_style | curated match |
|---:|---|---|---|---|
| 1 | bronze leaf of tomato | kept | `of_phrase` | - |
| 2 | spotted wilt of tomato | kept | `of_phrase` | Tomato spotted wilt (reordered) |
| 3 | yellow spot of pineapple | kept | `of_phrase` | - |
| 4 | Tomato spotted wilt disease | kept | `disease_term` | Tomato spotted wilt |
| 5 | kromnek virus | rejected: `rejected_virus_name` | - | - |

## Sample rows (first 15 by EPPO code)

| disease_name | style | virus (EPPO datasheet) | virus_latin | known_in_curated | code |
|---|---|---|---|---|---|
| bark split of plum | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| bark split of prune | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| butteratura of apricot | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| chlorotic leaf spot of apple | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| dark sunken mottle of peach | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| incompatibility and decline of apricot | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| leaf pucker of apple | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| pseudo pox of apricot | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| pseudo pox of plum | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| ring pattern mosaic of pear | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| ring spot mosaic of mountain ash | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| russet ring of apple | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| stayman blotch | `symptom_name` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| viruela of apricot | `of_phrase` | Trichovirus mali | Trichovirus mali | no | ACLSV0 |
| African cassava mosaic | `symptom_name` | Begomovirus manihotis | Begomovirus manihotis | no | ACMV00 |

## Rejected names

| name | code | reason |
|---|---|---|
| chlorotic ring spot virus: cherry | PDV000 | `rejected_virus_name` |
| potato leafroll virus | PLRV00 | `rejected_virus_name` |
| potato phloem necrosis virus | PLRV00 | `rejected_virus_name` |
| necrotic ringspot virus | PNRSV0 | `rejected_virus_name` |
| watermelon mosaic virus 1 | PRSV00 | `rejected_virus_name` |
| tMV - strain: tomato | TOMV00 | `rejected_not_disease` |
| kromnek virus | TSWV00 | `rejected_virus_name` |

## Limitations

1. **Cache coverage is uneven.** Only 70/123 cached pages contain a `Common names in English` line and only 50/123 contain `Notes on taxonomy`. The remaining pages are IDENTITY-only stubs in this cache, so their datasheets contribute no names (not a statement that EPPO lists none).
2. **EPPO common-name style is heterogeneous.** Many entries are host-qualified symptom phrases (`of_phrase`, e.g. `yellow spot of pineapple`) rather than `<X> disease` names; they are kept verbatim and should be manually reviewed before being promoted to canonical disease entities.
3. **Synonymy is not merged.** The layer is name-level, not concept-level: `spindle tuber of potato` and `Potato spindle tuber disease` remain two rows, and the same name can link to several viruses when several EPPO datasheets print it. `virus_latin` is null when the datasheet taxon is absent from VMR (10 of 123 taxa, mostly viroids/agent taxa and strain-level names).

