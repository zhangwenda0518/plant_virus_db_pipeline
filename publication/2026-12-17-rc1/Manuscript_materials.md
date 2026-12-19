# PVDB: linking plant virus records to their sources and review status

**Editorial candidate, 17 December 2026.** Counts below describe a local inventory, not the live server. The inquiry is an unsent draft. Reconcile the public edition, verify access and update the URL before correspondence.

## Abstract

Plant virus databases describe biological materials, nucleotide records and literature findings at different levels of detail. A sequence count cannot be interpreted as a species count, and a link to a paper does not establish that an extracted statement has been reviewed. The Plant Virus Database Platform (PVDB) organises these data around virus profiles and distinguishes record identity, taxonomic labels and evidence states. In the local editorial inventory, the non-redundant catalogue comprises 8,567 records with matching identifiers in the sequence and metadata files, representing 5,183 distinct values in the species-label field. A separate coverage matrix contains 5,058 entries, of which 4,928 are marked as within plant scope. The evidence preview reports 793 candidates by review status and retains source identifiers or links. An accompanying inventory distinguishes checked file pairs from unmatched resources and documents the counting unit for each reported total. These distinctions allow users to assess what a catalogue entry represents before citing or combining records.

## Table 1. Resource inventory by counting unit

| Resource | Unit | Count | Qualification |
|---|---|---:|---|
| Non-redundant reference | Ordered file identifiers | 8,567 | Exact, unique first-token match with the corresponding accession column |
| NR metadata | Distinct non-empty TaxID values | 6,544 | Not a count of recognised species |
| NR metadata | Distinct non-empty species labels | 5,183 | Includes working names |
| Representative panel | Ordered file identifiers | 7,083 | Not one record per species |
| Coverage matrix | Index entries | 5,058 | 4,928 marked in plant scope |
| Literature evidence | Candidate records | 793 | Preview; five workflow states |
| Gallery | Metadata entries | 7,820 | 10 source categories; no blanket right to redistribute |

The parent files both contain 8,798 records but fail the ordered identifier check. The archive contains 213,195 headers and 213,194 metadata rows. Neither pair is included in matched-file claims. Earlier accession maps and duplicate audits are not evidence for this edition.

## Table 2. Complementary plant virus resources

| Resource | Primary unit or role | Relation to PVDB |
|---|---|---|
| [PV Dive](https://doi.org/10.1093/nar/gkag1085) | Isolates and samples anchored in a biological collection | A sample identifier and a sequence accession answer different questions |
| [PlantVirDisConDB](https://doi.org/10.1093/nar/gkag1094) | Linked sequence, phenotype, target and assay records | Separating measured from predicted values complements tracking extraction and review status |
| [DPVweb](https://doi.org/10.1093/nar/gkj023) | Descriptions and annotated sequence features | Authoritative descriptions complement an inventory of source and counting units |
| [PVD](https://doi.org/10.1094/PDIS-07-25-1393-SR) | Plant virome atlas | Atlas-level summaries should not be confused with counts of metadata labels |
| [EPPO-Q-bank](https://qbank.eppo.int/virus/) | Curated material with isolate links where available | Physical provenance differs from file correspondence |
| [viraldb-sh](https://zenodo.org/records/18871290) | Versioned sequence resources | Archival accession and data edition are distinct from a mutable site URL |
| PVDB | Files, profile entries and source-linked claims | Exposes identifier checks, evidence state and scope together |

Comparison reflects documentation and publications rather than comprehensive testing of every service. It does not establish superiority in coverage or accuracy.

## Worked examples

**Record versus label.** In the NR layer the metadata has 8,567 rows, 6,544 distinct TaxID values and 5,183 species-label strings. Reporting the largest number as a species total would conflate three different questions. Matching row counts alone are also insufficient: the parent layer is a counterexample.

**Source versus review.** Each candidate contains at least one non-empty URL, DOI or PMID field. The inventory shows that 314 records require review and 63 remain pending. A researcher citing a finding should consult its primary source and report the record's state. An applied or reconciled status is not an independent validation label.

## Audit methods

We counted FASTA headers and TSV data rows independently. A file pair passed only if both ordered identifier lists were identical, non-empty and unique. The comparison retained version suffixes; a failed check does not identify its cause. We counted distinct non-empty metadata values separately for each field. Coverage and evidence totals were cross-checked against their summaries and evidence identifiers were checked for uniqueness. Licence fields were grouped into empty strings, the exact notice “no reuse licence found”, and all other text. None of these groups certifies permission. SHA-256 digests identify the input files. No source sequences, images or article excerpts are included in this editorial package.

## Figure legends

**Figure 1. Units of observation in PVDB.** Reference records, coverage entries and evidence claims belong to separate indexes. Shared provenance fields support interpretation without combining their denominators.

**Figure 2. Distinct labels and identifiers by reference layer.** Bars show metadata rows, distinct TaxID values and distinct species-label strings. The common zero-based scale compares counting conventions, not levels of taxonomic completeness.

**Figure 3. Workflow states of literature-derived candidates.** Each candidate contributes to one state. A source field indicates traceability information, not confirmation of the extracted statement.

**Figure 4. Completeness of gallery rights metadata.** Bars are normalised within each source. Other licence text includes heterogeneous notices and is not a measure of redistribution permission. This figure is suitable for supplementary material.

## Limits and availability

The current service address is https://39.106.101.94/. The editorial inventory is identified by 2026-12-17-rc1; the earlier pipeline stamp is not a substitute. The inventory has no archival DOI. The relationship between extracted and independently verified statements has not been quantified. Third-party assets retain their original conditions. A formal release requires independent reconciliation of the excluded files or an explicitly reduced release scope.

## Editorial references

[OmniVira](https://doi.org/10.1093/nar/gkag991) provides an example of source-linked evidence. [QPD](https://doi.org/10.1093/nar/gkag1112) and [gcPathogen 2.0](https://doi.org/10.1093/nar/gkag1166) illustrate cross-resource organisation. [UHVDB](https://doi.org/10.1093/nar/gkag1283) is a Data Resources and Analyses article, not the template for a Database Issue submission. Consult the [NAR Database Issue instructions](https://academic.oup.com/nar/pages/ms_prep_database) before sending the inquiry.
