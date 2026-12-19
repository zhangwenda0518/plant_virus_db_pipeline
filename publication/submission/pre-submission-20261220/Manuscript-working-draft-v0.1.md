# PVDP: an integrated web platform for plant virus data exploration, analysis and evidence-based interpretation

**Internal working draft — 20 December 2026. Author names, affiliations, corresponding author, prior-work identifiers and final audited snapshot values must be supplied by the authors before submission.**

## Abstract

Plant virus research routinely combines newly generated sequence data with pre-existing taxonomy, host and vector associations, disease and management records, and statements drawn from publications. These layers differ in provenance, unit, date and evidential scope, yet conventional interfaces often place them side by side without an explicit boundary. We present the Plant Virus Database Platform (PVDP), an integrated web platform that organizes plant virus resources around virus-centred profiles and lets researchers analyse their own records in that context. PVDP combines an independently maintained, layered catalogue; browser-accessible analysis reports; literature retrieval and cited question answering; and complementary Agent, REST API, Model Context Protocol and agent-skill interfaces. The catalogue distinguishes archival records, non-redundant references and species-representative records, exposing missingness and source dates rather than treating absence as negative evidence. Analysis reports identify fields obtained from submitted input and separate them from retrieved annotations and literature context. We describe the platform architecture, curation rules and implemented access routes, and report component-scoped validation: an archived internal paired evaluation of question answering, a literature retrieval benchmark, functional interface tests and public-page acceptance checks. These results are bounded by corpus version, automated scoring and test scope; independent expert and user evaluations are reported separately only when completed. PVDP is designed for studies that need both reusable plant virus resources and an auditable path from input data to interpretation.

## 1. Introduction

Plant viruses affect diverse crops and wild hosts, and their study requires information spanning sequence variation, taxonomy, host range, transmission, symptoms, diagnosis and management. Public sequence archives provide growing volumes of nucleotide records, while taxonomic, host, disease and regulatory resources each organize a different slice of the problem. Because identifiers, naming conventions and update cycles differ, a researcher commonly moves among several services and manually reconciles which record and publication support a particular statement.

Existing plant virus resources provide important entry points. DPVweb organizes curated descriptive records; PV Dive offers machine-readable access to a plant virus resource; and PlantVirDisConDB curates disease and control associations. At the same time, resources designed for phages illustrate useful interface choices, including record-layer-specific counts, cross-record examples and integrated interactive analyses. The practical question addressed here is not merely whether more data or tools can be collected, but whether an analysis of a submitted record can be interpreted alongside curated knowledge without obscuring where each statement came from.

We developed PVDP to address that interpretation problem. Its design combines three elements: (i) an independently maintained catalogue whose layers retain distinct units and provenance; (ii) a browser workbench whose reports distinguish input-derived computations from retrieved context; and (iii) multiple access interfaces that expose the same curated entities to human readers and software clients. This paper presents the platform, its construction and usage model, the implemented access routes, and the evidence currently available for its components, together with explicit limits on the claims that can be made.

## 2. Platform overview

PVDP is organized into five connected layers: sequence and structure resources; virus and taxonomic knowledge; disease, host, transmission and control records; identification and comparative analysis tools; and supporting downloads, help, submission and task-management services. A virus-centred profile acts as the common narrative endpoint, linking relevant records and analysis entry points. Public browsing and documented analysis entry points are accessible without account registration; optional accounts support task management.

The workbench does not present PVDP as the author of every algorithm it exposes. Established analysis engines and external data resources are integrated through documented interfaces, while the project contribution lies in the record model, cross-resource organization, report presentation, provenance conventions and access services. This distinction determines how the platform is evaluated: reused components are tested for integration and scope, whereas claims about project-specific data management and evidence presentation require separate evidence.

## 3. Layered data construction and provenance

The catalogue is built independently of the web front end from multiple public sources. Record levels serve different purposes: archival collections preserve source entries; reference collections reduce redundancy; and species-representative collections provide a compact entry point. Counts are therefore reported by layer and unit rather than collapsed into a single total. Each layer carries source and version metadata, and identifiers are reconciled across nomenclature systems with conflicts and unresolved mappings retained for review.

Three conventions are central. First, a missing record means that a source did not provide evidence at the required layer, not that the biological association does not exist. Second, a taxon label, an accession and a literature link are distinct objects and are not treated as interchangeable counts. Third, fixed publication snapshots are separated from the continuously updated service. The versioned release pipeline records file digests, inventory fields and known exceptions; a snapshot is treated as release-ready only after those checks pass. Where a candidate edition fails consistency checks, it remains quarantined rather than being described as a validated release.

## 4. Analysis of submitted data and evidence-aware reporting

Users submit nucleotide or related records through browser workflows and select an analysis path. Depending on the task, reports can include identification, consensus, classification, annotation, comparative sequence analysis, phylogenetic display, structure-related results and downloadable result files. Interactive tables and figures keep the field definitions and result formats visible so that outputs can be inspected before download.

The reporting model makes a deliberate distinction between a result computed from the submitted record and contextual information retrieved from PVDP. Computed fields are accompanied by the tool or parameter context available in the interface. Catalogue associations and literature statements are shown as existing records with their own sources and dates. Links to original publications are provided where available; such a link indicates provenance for the linked record, not an automatic claim that the paper validates every field on the page or the user's sample. Output-format documentation describes file contents, units and interpretation limits.

## 5. Knowledge retrieval, question answering and programmatic access

PVDP complements the catalogue with searchable literature and a retrieval-augmented question-answering interface. Answers are grounded in retrieved passages and presented with citations or evidence links; when the retrieved material is insufficient, the interface is designed to expose that limitation rather than convert absence of evidence into a negative finding. An AI assistant and Agent workspace provide conversational entry points, while REST API, a local Model Context Protocol service and documented agent skills expose resources to programmatic clients.

These routes are access mechanisms rather than independent scientific contributions. They are evaluated for functional behavior, consistency of underlying resources, documentation clarity and known limits of model-mediated interpretation. In particular, conversational fluency is not evidence of accuracy, and endpoint availability is not a substitute for assessment of output content.

## 6. Evaluation

### 6.1 Component and internal evaluation

An archived paired evaluation compared two configurations of the knowledge question-answering module on 594 historical questions. Full-credit automatic scores increased from 432/594 to 474/594 (+7.07 percentage points; McNemar p = 1.73 x 10^-5), with 68 improved and 26 regressed items; citation-anchor match did not increase. Questions and grading were machine-assisted within the same model family, so this result describes the archived configuration comparison and is not an independent expert accuracy estimate. A separate retrieval evaluation reported 558 top-ten hits among 596 archived queries, without treating that measure as comparable across differently versioned corpora. A 155-case Agent suite exercised functional routing and platform lookups; it is a smoke test rather than a standalone reasoning benchmark.

Engineering evaluations cover render consistency for interactive components, selected browser workflows, API/MCP surface checks and documentation checks. Public acceptance checks on 20 December 2026 confirmed 43 public routes returned HTTP 200 in an unauthenticated browser with no visible Chinese text in page bodies; the two frozen literature examples retain a language-switch control label recorded separately from page content. These checks establish reachability and interface state, not correctness of scientific conclusions.

### 6.2 Independent evaluation

Independent expert, user and human–agent evaluations are prospective components of the study. Results are reported only after genuine recruitment, documented protocols and complete returns. No performance superiority or time-saving claim is made without those data. The platform's scientific value is therefore stated at the level supported by the implemented functions and the results that have actually been completed.

## 7. Maintenance, reproducibility and limitations

PVDP separates source dates, data-edition identifiers, service changes and manuscript snapshots. Public pages and scripts distinguish the live service from a fixed analysis version, and release records are preserved so that results can be traced to a defined input state. Cross-interface agreement can demonstrate that interfaces expose the same stored value, but it does not validate the underlying source value.

Limitations include uneven coverage across virus groups and knowledge domains, dependence on third-party resources and algorithms, missing or heterogeneous source metadata, and the evolving state of literature. The AI interfaces inherit both retrieval limitations and model-generation uncertainty; users are directed to primary sources and explicit coverage fields. Some candidate database snapshots remain on hold pending identifier-level reconciliation and mapping/audit alignment, so quantitative claims are restricted to released, audited editions.

## 8. Availability

PVDP is available at https://plantvirusdb.top/ with documentation at https://plantvirusdb.top/help/ and a completed public example at https://plantvirusdb.top/examples/. Source code is maintained at https://github.com/zhangwenda0518/plant_virus_db_pipeline. Component licences, third-party terms and data-provenance statements are listed in the repository and website. A final submission will cite the fixed software release and database-edition DOI after their validation and archival records are complete.

## Selected verified anchors for the reference list

- DPVweb: https://doi.org/10.1093/nar/gkj023
- PV Dive: https://doi.org/10.1093/nar/gkag1085
- PlantVirDisConDB: https://doi.org/10.1093/nar/gkag1094
- PhageScope 2.0: https://doi.org/10.1093/nar/gkag1226
- PhaBOX2: https://doi.org/10.1093/nar/gkag382
- 2026 NAR Web Server Issue editorial: https://doi.org/10.1093/nar/gkag669
