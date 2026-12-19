# PVDP collection sizes: historical figures and their scope

These numbers come from **different editions and collections**, not a single release or a live counter. They must not be summed. The comparison below checks published summaries, not the underlying records. A software release does not certify a database snapshot.

| Collection | Historical figure | Unit, date and interpretation |
|---|---:|---|
| GenBank-derived full collection | 213,112 | Records in the 2026-12-07 baseline [A]. The summary does not establish that every record represents a complete genome. |
| Non-redundant reference collection | 8,575 | Reference records, not the 8,787 parent records [A, 2026-12-07]. |
| Species representatives | 7,091 | Representative records, not unique species. One species can have several segment records [A, 2026-12-07]. |
| Explorer index | 5,512 | Entries **before** the 2026-12-11 scope revision. The revised site count was 4,952 [A]. Neither number is a count of ICTV-recognized species. |
| Knowledge corpus | 49,713 | Indexed documents from six collections, including 36,813 papers. The index also reported 137,227 passages [A, report dated 2026-12-12]. |
| Disease records | 4,588 | **Unverified.** No matching dated collection definition was found. The separate curated index lists 379 entities and 512 links [B, 2026-12-06]; neither confirms this figure. Exclude it from coverage claims. |
| Symptom photographs | 7,122 | Historical gallery count [C, collection date unspecified]. The 2026-12-17 inventory reports 7,820 gallery records [B]. Neither establishes image reuse rights. |
| Host associations | 15,657 | Virus–host links, not unique hosts [B, 2026-12-06]. |
| Vectors | 184 | Normalized vector entries in the merged index, not association rows [A, report dated 2026-12-12]. |
| Regulatory records | 3,658 | Registry entries, including 3,388 matched and 270 unmatched, not distinct regulated viruses [D, 2026-12-09]. |
| Outbreak records | 10,083 | Records in the reporting collection, not necessarily independent outbreak events [E, 2026-11-19]. |
| Control and detection | 7,649 | Audit records, not unique interventions or experimentally supported recommendations [B, 2026-11-03]. |

**Later candidate inventory (2026-12-17-rc2):** the full collection had 213,195 headers and 213,194 metadata rows. The non-redundant and representative collections had 8,567 and 7,083 rows respectively. This candidate was on hold [B]. It does not supersede the historical figures as a verified release. For a manuscript, cite one reconciled edition for the core collections and date each independently updated supplement.

## Evidence key

- **A** — [Data source inventory](../../docs/DATA_SOURCES_20261212.md), lines 3, 16–30, 49, 80, 157 and 216. The report date is not a build date for every collection.
- **B** — [Inventory ledger](../../docs/data/NUMBERS.md), including the candidate status and the keys `photos`, `control_records`, `disease_entities`, `disease_links` and `virus_host_pairs`.
- **C** — [Historical README, gallery row](https://github.com/zhangwenda0518/plant_virus_db_pipeline/blob/d2629ee39/README.md#L122).
- **D** — [Regulatory summary](../../docs/data/virus_regulatory_summary.json), `generated_at` and `total_entries`.
- **E** — [Outbreak summary](../../docs/data/outbreak_summary.json), `generated_at` and `total`.
