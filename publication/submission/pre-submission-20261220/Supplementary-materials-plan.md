# Supplementary Materials plan (internal)

The supplement should point to released evidence and should not include private pilot keys, participant returns, credentials or unreviewed internal drafts.

| Section | Contents | Evidence status |
|---|---|---|
| S1. Data sources and reuse | Source-by-source scope, access route, version/date, licence or reuse conditions, and whether the source enters a frozen layer or is a runtime/auxiliary dependency | Existing inventories and third-party licence files; final legal/editorial check pending |
| S2. Database layers and release audit | Layer definitions, record units, schemas, provenance fields, inventory checks, known exceptions and release gate outcome | Final fixed edition still on hold; only audited status can be published |
| S3. Output formats and example interpretation | Field dictionary, file formats, download contents, example report screenshots, distinction between computed fields and retrieved context | Public page verified; scientific interpretation review pending |
| S4. Component evaluation | 594-question paired QA comparison, 596-query retrieval evaluation, 155-case Agent functional test, engineering/browser checks, test versions and known limits | Internal evidence exists; table text must quote archived reports exactly |
| S5. Access interfaces | REST endpoints, OpenAPI, MCP tools/resources/prompts, Skills package layout, Agent privacy and data-flow notes | Documentation and archives exist; final interface surface must match released version |
| S6. Reproducibility and maintenance | Software/data versions, checksums, deployment requirements, update history and fixed-snapshot instructions | Software release and Zenodo DOI still pending |

## Required supplementary tables

1. Source inventory with role in the pipeline and reuse condition.
2. Layer inventory with unit, date, count and audit status; never combine different layers without labels.
3. Evaluation summary with sample size, scorer, corpus/version and scope.
4. Interface capability matrix for REST, MCP, Agent, Skills and web pages, stating what was actually exercised.
