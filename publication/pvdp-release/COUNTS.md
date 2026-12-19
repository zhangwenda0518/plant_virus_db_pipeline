<p align="right"><strong>English</strong> · <a href="COUNTS.zh-CN.md">简体中文</a></p>

# PVDP collection sizes: editions and counting units

These figures cover different collections and editions. The 19 December review checked three public metrics against their underlying indexes; other historical figures are documentary checks. This is not a frozen data release.

| Collection | Historical figure | Unit, date and interpretation |
|---|---:|---|
| GenBank-derived full collection | 213,112 | Records in the 2026-12-07 baseline [A]. The summary does not establish that every record represents a complete genome. |
| Non-redundant reference collection | 8,575 | Reference records, not the 8,787 parent records [A, 2026-12-07]. |
| Species representatives | 7,091 | Representative records, not unique species. One species can have several segment records [A, 2026-12-07]. |
| Taxonomy catalogue | 5,512 | Entries in the public taxonomy catalogue, not a count of ICTV-recognized species or of species with local records. See F. |
| Knowledge corpus | 39,614 | Distinct (source, title) pairs in the live index. The historical report [A] lists 49,713 documents under a different or unspecified counting rule. See G. |
| Supplementary disease names | 4,588 | Filtered PVDCDB-derived name records, not independently curated disease entities or disease events. See H. |
| Symptom photographs | 7,122 | Historical gallery count [C, collection date unspecified]. The 2026-12-17 inventory reports 7,820 gallery records [B]. Neither establishes image reuse rights. |
| Host associations | 15,657 | Virus–host links, not unique hosts [B, 2026-12-06]. |
| Vectors | 184 | Normalized vector entries in the merged index, not association rows [A, report dated 2026-12-12]. |
| Regulatory records | 3,658 | Registry entries, including 3,388 matched and 270 unmatched, not distinct regulated viruses [D, 2026-12-09]. |
| Outbreak records | 10,083 | Records in the reporting collection, not necessarily independent outbreak events [E, 2026-11-19]. |
| Control and detection | 7,649 | Audit records, not unique interventions or experimentally supported recommendations [B, 2026-11-03]. |

**Later candidate inventory (2026-12-17-rc2):** the full collection had 213,195 headers and 213,194 metadata rows. The non-redundant and representative collections had 8,567 and 7,083 rows respectively. This candidate was on hold [B]. It does not supersede the historical figures as a verified release. For a manuscript, cite one reconciled edition for the core collections and date each independently updated supplement.

## Evidence key

- **A** — [Data source inventory](../../docs/DATA_SOURCES_20261212.md), lines 3, 16–30, 49, 80, 157 and 216. The report date is not a build date for every collection.
- **B** — [Inventory ledger](../../data/site/NUMBERS.md), including the candidate status and the keys `photos`, `control_records`, `disease_entities`, `disease_links` and `virus_host_pairs`.
- **C** — [Historical README, gallery row](https://github.com/zhangwenda0518/plant_virus_db_pipeline/blob/d2629ee39/README.md#L122).
- **D** — [Regulatory summary](../../data/site/virus_regulatory_summary.json), `generated_at` and `total_entries`.
- **E** — [Outbreak summary](../../data/site/outbreak_summary.json), `generated_at` and `total`.

## Corrections to the 2026.12.19 documentation edition

Checked on 19 December 2026 against [public metrics](https://plantvirusdb.top/data/metrics.json) generated at 2026-12-18 20:24:50 UTC. The downloadable documentation ZIP predates these corrections. The checks below are independent of the RC2 hold.

**F — Taxonomy.** The [public catalogue](https://plantvirusdb.top/data/taxa/species_index.json) dated 2026-11-29 has 5,512 rows and 5,512 unique slugs; 2,637 rows carry the MSL41 flag. The same number previously appeared in an Explorer summary [A], but that index has a separate inclusion rule. The GitHub file at commit 375fbbcd67e0 has 5,478 rows. Do not use it to reproduce the live count. The live metadata reports 5,087 entries with records, whereas 5,082 rows have a nonempty records field. Do not report that subset until the definitions are reconciled.

**G — Literature and other knowledge sources.** A read-only count of distinct source-title pairs in the production index matched kb.documents: Papers 36,300; Antivirals 1,670; CountryRegs 926; DPV 365; ICTV 192; ViroidDB 161. Total: 39,614 pairs across six sources, represented by 137,227 passages. This is not a count of unique papers, DOIs or source records. The six values in [A] sum to 49,713; an equivalent distinct-pair count for that report is unavailable. No change in coverage can be inferred by subtraction. See the [counting rule](../../src/web/metrics/registry.py#L715-L721).

**H — Disease names.** The [supplementary index](https://plantvirusdb.top/data/pvdcdb_diseases.json) matches the GitHub file at commit 375fbbcd67e0 byte for byte (SHA-256: 5eaae009ab113d6937e6b6701051e0a8f69cce443fc8aff23097cdd573f09d2a). Its 4,588 rows have 4,588 distinct IDs and 4,588 distinct names after trimming and case folding. The [metric definition](../../src/web/metrics/registry.py#L603-L614) separates this filtered layer from 4,831 source entries. The [curated index](https://plantvirusdb.top/data/disease_index_curated_v5.json) reports 379 entities and 512 links. Its aggregate counts agree with the repository, but its contents differ. Do not add the two layers or equate distinct strings with distinct diseases.
