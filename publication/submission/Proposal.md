# PVDB: a web server for interactive analysis of plant virus data in the context of published research

IMPLAD Plant Virus Database Team | Institute of Medicinal Plant Development, Chinese Academy of Medical Sciences

## What problem does the server address?

Plant virologists often use separate resources to analyse their data, look up virus records and locate the publications behind a reported association. A record may contain several annotations, but the paper cited for one observation may not support the others. PVDB brings these tasks into one web server so researchers can interpret their results alongside published findings.

## What can a user do?

Researchers can analyse their own data in the browser. The comparative view places a tree alongside tracks for individual entries and links between them. The catalogue provides the context for interpreting the entries, while the Relations interface connects reported associations to their sources.

For example, a researcher preparing a manuscript can inspect a vector association and its transmission label, then consult the cited study to see which statement it supports. Where a DOI is available, a link leads to the original publication. This lets the researcher cite the study directly rather than relying on a database summary alone.

## What did we develop?

We developed the database construction framework separately from the web interface. It distinguishes an archive, a parent inventory, a non-redundant collection and representative records. The distinction matters: the number of records is not a species count. We also maintain identifiers and retirement histories for a subset of entities. These are contributions of the project, distinct from the underlying public archives and existing analysis algorithms.

DPVweb established curated access to plant virus records. PV Dive offers machine-readable access, and PlantVirDisConDB links records across sources. Our focus is the distinction between computed results, catalogue annotations and literature evidence when researchers interpret their own data. Scripts can use the REST API. A Model Context Protocol (MCP) server exposes programmatic access to AI assistants, and three agent skills document how to interpret and cite records.

## What evidence supports the proposal?

On 594 historical questions, an automated evaluator awarded full credit to 432 answers under the earlier configuration and 474 under the later one. Sixty-eight questions gained and 26 lost full credit. Citation-anchor hits did not increase. This comparison tests the question-answering component, not independent user performance. In a separate check, the local MCP client reproduced all 25 summary values from its source API.

## How is PVDB maintained?

PVDB schedules incremental updates to the reference collection on the first day of each month and refreshes the literature index weekly. We distinguish the evolving service from dated inventories used for reporting. The 17 December 2026 candidate inventory and the API statistics generated on 12 December differed on two counts. These observations do not establish a discrepancy within a single release.

## Access and related resources

https://39.106.101.94/ | https://39.106.101.94/help/ | https://39.106.101.94/relations/

DPVweb: 10.1093/nar/gkj023 | PV Dive: 10.1093/nar/gkag1085 | PlantVirDisConDB: 10.1093/nar/gkag1094
