# PVDB | 2026-12-17-rc2 publication gate

**HOLD** · local inventory only, not the production service.

Edition: 2026-12-17-rc2 · prior pipeline stamp: 2026-12-07.

**Scope of this decision.** The reference collection is scheduled for monthly incremental updates and the literature index for weekly refreshes (docs/about.html). This report checks the files present in the local candidate against each other and its saved manifest. It does not query the public website, API or MCP, or verify that scheduled jobs ran. Different publication dates across channels cannot by themselves trigger these holds. A mix of local build dates is possible but not established. A hold concerns the proposed publication scope, not the validity of the entire live service.

| Layer | Headers | Metadata rows | Exact ID order |
|---|---:|---:|---|
| Full | 213,195 | 213,194 | Hold |
| Ref | 8,798 | 8,798 | Hold |
| Ref.nr | 8,567 | 8,567 | Pass |
| Ref.species_rep | 7,083 | 7,083 | Pass |

The table describes the saved receipt. Any drift below invalidates its use as a current inventory.

## Release exceptions

- Ref: exact ordered identifier check failed
- Full: exact ordered identifier check failed
- Prior accession map: different number of rows from parent
- Prior duplicate audit: different input/output counts

## Record accounting · aggregate only

| Layer | Excess headers | Excess rows | Repeated headers | Repeated rows | Blank keys | Classification |
|---|---:|---:|---:|---:|---:|---|
| Full | 1982 | 1981 | 0 | 1 | 0 | Unequal inventories |
| Ref | 308 | 308 | 0 | 0 | 0 | Unequal inventories |
| Ref.nr | 0 | 0 | 0 | 0 | 0 | Aligned |
| Ref.species_rep | 0 | 0 | 0 | 0 | 0 | Aligned |

Excess counts use exact identifiers with multiplicity, independent of order. Repeated counts are occurrences beyond the first, not additional discrepancies. No identifiers are published.

## Artifact and stamp comparisons · 2026-12-17-rc2

| Measure | Artifact or stamp | Candidate | Difference |
|---|---:|---:|---:|
| Map rows vs parent headers | 8,787 | 8,798 | +11 |
| Audit input vs parent headers | 8,787 | 8,798 | +11 |
| Audit output vs nr headers | 8,575 | 8,567 | -8 |
| Stamp: CLUSTER_COUNT | 8,798 | 8,798 | +0 |
| Stamp: REF_NR_RECORDS | 8,567 | 8,567 | +0 |
| Stamp: REF_SPECIES_REP_RECORDS | 7,083 | 7,083 | +0 |
| Stamp: RECORDS_PLANT vs metadata rows | 213,194 | 213,194 | +0 |

## Evidence required for closure

- Ref and Full (data steward, separately): signed same-edition inventory, equal ordered unique identifiers and matching file digests. A net count difference does not identify a cause.
- Map (curator): confirm edition and one-to-one coverage against the accepted parent. A matching row count alone does not establish coverage.
- Duplicate audit (curator): document input and output identities, totals and provenance for the same edition.
- Version stamp (release lead): confirm all dependencies first. Archive the new edition separately, verify public downloads against that edition, then sign off. Never relabel a frozen edition to make totals agree.

Only aggregate inventory facts and their limitations are supported here. A passing pair is not a finding of biological validity or production availability.

## Cross-checks

- Index: 213194 rows less 760 unresolved = 212434
- Historical question-answer and evidence aggregate receipt: matched.
- 2026-12-17-rc2 manifest covers 15 source digests.
- Reference and archive exceptions are not resolved by changing a web-page count. No financial, institutional or licensing assurances are inferred.
