# PVDP: an integrated web platform for plant virus data exploration, analysis and evidence-based interpretation

## What can a researcher conclude from a plant virus analysis?

Sequence similarity, database annotation and a statement in a publication answer different questions. Analyses of a submitted record may identify related sequences or genome features, whereas virus profiles and literature describe observations made in other samples and studies. Presenting these results together without labels invites over-interpretation, especially when nomenclature, accession versions and collection dates differ.

## What does PVDP do with user data?

The Plant Virus Database Platform (PVDP) provides a browser workbench for user-supplied plant virus sequence and related data. The workbench exposes identification, annotation, consensus, comparative, phylogenetic and structural analyses through interactive reports and downloadable files. Results are presented with field definitions, available source links and access labels. Users can review which findings were computed from their input and which statements were retrieved from curated records or literature.

## What did we develop?

We built an independent record-management and release framework that distinguishes archival entries, non-redundant reference collections and species-representative records. Virus-centred profiles connect sequence, taxonomy, host and transmission information, disease and management records, and literature links while preserving source-specific units and dates. The web interface, AI assistant, REST API, Model Context Protocol service and agent skills provide complementary routes to the same curated resources. Reused third-party algorithms and databases are identified separately from project contributions.

## What can the editor inspect?

A completed public example starts from a documented input and leads to an interactive report with downloadable outputs and field guidance. The report separates submitted-data findings from catalogue context and states where a field is unavailable. This example demonstrates provenance and interpretation; it is not an independent accuracy benchmark. Component evaluation records are reported separately from prospective expert and user studies.

## Access and reuse

Public browsing, documentation and analysis entry points are available without registration; an optional account supports task management. The platform runs at a stable HTTPS address, uses explicit version and date fields, and documents the provenance and reuse conditions of original and third-party material. Source code and component releases are maintained in a public repository.

Web server | https://plantvirusdb.top/ | Analysis workbench | https://plantvirusdb.top/analyze/
Completed example | https://plantvirusdb.top/examples/ | Result report | https://plantvirusdb.top/examples/output/end_to_end/report.html
Output guide | https://plantvirusdb.top/help/output-formats.html | Repository | https://github.com/zhangwenda0518/plant_virus_db_pipeline
