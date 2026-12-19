# PVDB — contribution and validation matrix

**Scope:** editorial review of the integrated Web Server manuscript. “Implemented here” denotes a documented software contribution, not proof of priority, copyright title or scientific superiority. A repository test report is distinct from a test rerun in this review.

| Component | Contribution attributable to the project | Reused basis | Evidence and boundary | Trace in checkout |
|---|---|---|---|---|
| Catalogue & release | Layer-specific inventories and explicit file-pair exceptions | Source archives and external taxonomy | Matched local pairs and exceptions are enumerated; this is not taxonomic validation or a production release. | scripts/publication_check.py:37; docs/release/2026-12-17-rc1/manifest.json:20 |
| Virus profiles | A shared record interface linking otherwise separate pages | External annotations and source links | Profile navigation is not proof that every computed output has a curated citation. | 40.virus_profiles/README.md:3; docs/viruspage/app.js:179 |
| Literature links in domain records | The Relations interface displays associations, transmission labels and available DOI links. | Source databases and original publications | Availability varies by record. A DOI link alone does not establish support for every field. The auxiliary extraction index is not a coverage denominator. | docs/help/vector.html:39–45; docs/relations/index.html:391,1932 |
| Coverage | Explicit scope and missing-data conventions | Module-specific data exports | 5,058 index entries, not a count of validated species or of experimentally verified relationships. | docs/coverage/app.js:109; docs/release/2026-12-17-rc1/manifest.json:2 |
| Retrieval | Domain collection and retrieval service | Existing lexical, embedding and ranking methods | Archived query-level top-ten hit rate 558/596. Separate corpus versions preclude a direct improvement estimate against older baselines. | 6.knowledge_rag/eval/kb_eval_20261129.json:1 |
| Knowledge QA | Source-based answer interface and internal paired evaluation | Existing generative and automated scoring models | Full-credit difference +7.07 percentage points in 594 archived pairs. Same model family contributed questions and scoring; no expert result yet. A separate 160-question verification experiment was rolled back. | 6.knowledge_rag/eval/full594_report.md:12–23; 6.knowledge_rag/eval/verify_pass_report.md:1 |
| Agent | Structured routing and test harness | Platform lookup tables and model services | The 155-case run is a smoke test; 115 cases used structured lookup. No standalone reasoning accuracy claim. | 22.agent_benchmark/README.md:3–8 |
| SDT | Browser interface, interactive presentation and handoff | SDT conventions, third-party engines and reference implementations | Local notes report 1,729 checks of a specific compatibility component. These are not 1,729 independent samples or a blanket equivalence claim. | 43.sdt_wasm/README.md:198–215,286 |
| Phylogeny & Synteny | Local visual overlay, controls and integrated view | Archaeopteryx.js, D3 and other upstream components | Prior Chromium demo rendered; rendering is not a validation of the scientific inference. No claim of inventing the underlying method. | 44.phylo_synteny/README.md:3–8,139–147; 44.phylo_synteny/web/app.js:54–83 |
| Consensus | Adaptation and browser presentation | ViralWasm-Consensus fork; GPL-3.0 | Existing engineering tests are reported in the project README; the present review did not rerun them or assess scientific performance. | 42.wasm_consensus/README.md:8–15,208 |
| ORF annotation | Project-specific software and evaluation reports | External references and software | Holdout analyses exist; documented scope exclusions preclude unrestricted generalisation. No new independent benchmark here. | 24.orf_annotation/validation/HOLDOUT.md:124,254; 24.orf_annotation/validation/BENCHMARKS.md:1 |
| API and programmatic access | Access interfaces for multiple services | Existing protocols | Archived endpoint tests describe transport and functionality, not answer correctness. | 19.api_gateway/test_reports/MCP_TOOLS_TEST_SUMMARY_20261208.md:14 |

## What a single paper can defend

PVDB combines interactive analysis of user data with a catalogue built by the project and literature references attached to domain records. Its contribution lies in how users interpret results in context. The controlled pilot assesses metadata presentation, not the performance of the complete platform.

## Checks still needed before claiming superiority

- Compare overlapping tasks with comparable software under identical definitions; a database feature list is not a Web Server benchmark. Distinguish [PV Dive](https://doi.org/10.1093/nar/gkag1085) and [PlantVirDisConDB](https://doi.org/10.1093/nar/gkag1094) as resource comparators from [GeCoViz](https://doi.org/10.1093/nar/gkac367) and [SimpleSynteny](https://academic.oup.com/nar/article/44/W1/W41/2499332) as related visual interfaces. No comparative ranking is asserted.
- Reconcile local and live editions. Confirm component-specific licences; the site footer cannot relicense GPL, LGPL or other third-party code.
- Confirm the claimed links in a complete user session. A didactic metadata example does not replace a real, interactive example of the submitted scientific application.
- Follow the [NAR application and reviewer requirements](https://academic.oup.com/nar/pages/Submission_Webserver). State broad utility, prior publication and any earlier proposal decisions accurately. No acceptance probability is inferred.
