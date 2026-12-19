# Table 1. Comparison with representative plant-virus resources

Comparison of PVDP with representative plant-virus resources. Filled circle, first-class curated feature; half circle, partial or derived; em dash, not available. Units differ by column (accession, species, isolate, datasheet) and totals are therefore not comparable across columns. Counts for PVDP are from the frozen snapshot VERSION=2026-12-07; counts for PVDive and PVDCDB are from their published papers/APIs; capability cells for DPV, PLVdb and ViralZone are qualitative and taken from their official sites (accessed 2026-12-07).

| Dimension | PVDP | PVDive | PVDCDB | DPV | PLVdb | ViralZone | ICTV VMR |
|---|---|---|---|---|---|---|---|
| **Primary record unit** | ● GenBank accession → sequence / species | ● Isolate / sample (DSMZ collection) | ● Curated virus record (AVD-V) | ● Virus description (datasheet) | ● Species / sequence record | ● Family / genus entry | ● Species taxon |
| **Taxonomic baseline** | ● ICTV MSL41 (2026-03-20) + NCBI taxid; 5,189 labels (NR) | ● DSMZ names; WFO / ChecklistBank host backbone | ● Internal AVD-V identifiers | ● Names as used per datasheet | ● Own species labels | ◐ ICTV-aligned, family / genus level | ● Authoritative |
| **Plant-virus species coverage** | ● 2,607 official MSL41 species; 2,603 / 2,782 (93.6%) of strict plant universe | ● 2,832 virus names | ● ~5,000 virus / subviral records | ◐ Datasheets only (count not asserted) | ◐ Per-site count (not measured here) | ◐ Family / genus level | ● 17,554 species; 2,782 with plant hosts |
| **Sequence records** | ● 8,575 NR refs (8,787 clustered); 213,112 full records | ◐ 1,141 accessions | ◐ 38,272 accessions | — | ◐ Sequences per record | — | — |
| **Genome annotation** | ◐ CDS tables (QC-flagged) + maps; below DPV curation for some taxa | ◐ Sequence viewer; no CDS tables | ◐ Sequence retrieval; no CDS tables | ● Curated descriptive text + figures | — | ◐ Schematic genomes | — |
| **Detection primers** | ● 83,830 PCR / qPCR pairs (4,789 species) + 21,740 LAMP sets (7,235 rank-1) | — | — | ◐ Some assays in text | — | — | — |
| **3D structures** | ● 48,795 RVPSD models (4,224 species); 14,508 best (4,067); 13,519 Atlas (4,448) | — | ◐ 4,962 (AFDB 4,668 + PDB 294) | — | — | ◐ Some PDB links | — |
| **Host / vector / transmission** | ● 15,657 host links (3,260 hosts); 1,910 viruses with vector associations (2,092 triplets; 1,768 unique); evidence tiers | ● 267 standardized hosts | ● ~1,900 hosts; virus-host links | ◐ Narrative | ◐ Host fields | ◐ Narrative | ◐ Host source only |
| **Disease / symptom** | ◐ 379 disease entities (88.9% supported); 7,122 photos (10.9% of species have ≥1) | ◐ Weak (host / isolate-centric) | ● 4,831 diseases; 4,870 disease-symptom relations | ◐ Plate figures | — | — | — |
| **Control / quarantine** | ● 7,649 records; 3,048 strategy relations; 1,954 quarantine entries / 33 jurisdictions | — | ● 2,156 records + EPPO 455 | ◐ Narrative | — | — | — |
| **Literature linkage** | ● 33,325 tracked records; 6,525 AI-assisted readings | — | — | ◐ References per datasheet | — | ◐ Selected references | — |
| **Bulk download** | ● FASTA / TSV / JSON / SQLite | ◐ API only (no bulk page observed) | ◐ Entity CSV links broken (measured) | — | — | — | ◐ MSL download |
| **Programmatic API** | ● REST, OpenAPI 3, 72 datasets + 57 custom routes, MCP server (13 tools, 6 resources, 3 prompts) + 3 agent skills | ● REST v1.1.0, field-level provenance | ◐ JSON, undocumented | — | — | — | — |
| **Update model** | ● Monthly incremental + versioned snapshots (DATA_VERSION) | ● Collection-driven | ◐ Snapshot (2026-07) | ◐ Periodic editions | ◐ Not stated | ◐ Periodic | ● Annual MSL release |
| **Reuse licence** | ● Code MIT; curated layers CC BY 4.0 | ● CC BY 4.0 | ◐ Free, no login (terms not stated) | ◐ Per-site terms | ◐ Per-site terms | ◐ Per-site terms | ◐ Free download (MSL) |

**Footnotes**
1. PVDP: 8,575 non-redundant reference sequences (8,787 clustered records) and 213,112 full sequence records; 2,607 official MSL41 species, 2,603 of which have plant hosts (93.6% of the strict plant universe of 2,782). Counting rules: docs/data/NUMBERS.md.
2. PVDive (DSMZ; NAR 2026; doi:10.1093/nar/gkag1085): 832 isolates, 2,832 virus names, 267 host plants and 1,141 accessions in REST API v1.1.0 (dataset 2026-09-30).
3. PVDCDB (CCNU; NAR 2026; doi:10.1093/nar/gkag1094): data as of 2026-07; ~5,000 virus/subviral records, 38,272 accessions, 4,831 disease names, 4,962 structures, 25,380 molecules.
4. ICTV VMR MSL41 (2026-03-20): 17,554 species; 2,782 species with plants in their host source (strict plant-virus universe).
5. DPV, PLVdb and ViralZone are included as complementary reference resources; no counts are asserted for them here because they do not publish machine-readable totals in a comparable unit.
6. PVDive and PVDCDB cover isolates/diseases, respectively; PVDP covers sequences, structures and tools. The three are complementary rather than substitutable.

Symbols: ● first-class curated feature; ◐ partial or derived; — not available.
