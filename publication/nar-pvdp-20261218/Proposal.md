# PVDP: interpreting plant virus analyses alongside database records and published evidence

IMPLAD Plant Virus Database Team | Institute of Medicinal Plant Development, Chinese Academy of Medical Sciences

## Why is this server needed?

A researcher interpreting a plant virus analysis may find several names for the same virus, several records under one name and a paper cited for only one of the reported associations. A single record count cannot resolve these differences. The Plant Virus Database Platform (PVDP) brings interactive analysis, virus profiles and source-linked literature together so that researchers can distinguish their results from existing annotations and published observations.

## What can researchers do?

Researchers can submit their own sequence records for comparative analysis. The server presents a tree alongside tracks for individual entries. In the catalogue, a shared naming layer maps aliases to profile identifiers and groups annotations by source. Researchers can inspect the corresponding profile, follow a reported association to its source and check whether the paper supports the specific statement being considered. Missing information is not evidence of absence.

## What did the team develop?

We developed a database construction framework independently of the web interface. It distinguishes archival entries, a parent inventory, non-redundant records and representative records. A shared naming layer connects profiles to the underlying collections. Selected entities retain identifiers and retirement histories. This record management and its presentation are distinct from the public archives, taxonomies and published analysis algorithms that PVDP uses.

DPVweb, PV Dive and PlantVirDisConDB provide important precedents for plant virus information services. Our focus is how researchers interpret their own results in the context of records with different scopes and sources. The browser, REST API, local MCP connector and agent skills provide complementary access to the same service.

## What has been evaluated?

In an archived comparison of 594 machine-generated questions, automated full-credit scores rose from 432 to 474. Sixty-eight questions gained full credit and 26 lost it. Expected citation matches did not increase (569 versus 566). A public worked example shows the paired counts and their limitations. This test evaluates question answering, not the accuracy of the entire platform. Separately, the API, local MCP connector and skill client returned identical platform status data.

## Availability and maintenance

Public records and the worked example can be viewed without registration. Account-dependent features are distinct from public access. Monthly reference updates and weekly literature refreshes are scheduled separately. Dated inventories are distinguished from the live service. The current candidate inventory remains under review.

https://39.106.101.94/ | https://39.106.101.94/help/#examples | https://39.106.101.94/help/qa-study.html

Keywords: plant virology; comparative genomics; data provenance; literature retrieval.

Related resources: DPVweb, doi:10.1093/nar/gkj023; PV Dive, doi:10.1093/nar/gkag1085; PlantVirDisConDB, doi:10.1093/nar/gkag1094.
