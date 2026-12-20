# PVDP 在线 Agent 覆盖核对

来源：生产目录 /api/v1/、/api/v1/openapi.json、analysis_tools.json、站点导航和托管 MCP 的工具注册表。检查的是元数据和接口契约，不是模型回答准确率。

接口清单日期：2026-12-19。API 路径、自定义端点与数据目录存在重叠，不相加。

## 目录与字段

模块 27；表 72；文档 34；自定义端点 58；OpenAPI 路径 222。

| 模块 | 表 | 文档 | 目录字段数（跨表不去重） |
|---|---:|---:|---:|
| reference | 8 | 0 | 142 |
| taxonomy | 10 | 0 | 153 |
| hosts | 3 | 1 | 15 |
| primers | 3 | 0 | 31 |
| gallery | 1 | 0 | 23 |
| symptoms | 1 | 0 | 12 |
| features | 2 | 0 | 20 |
| eve | 4 | 3 | 19 |
| genes | 7 | 6 | 47 |
| associations | 1 | 1 | 9 |
| network | 1 | 1 | 5 |
| vectors | 2 | 0 | 25 |
| pamir | 3 | 2 | 49 |
| literature | 2 | 3 | 75 |
| structures | 6 | 2 | 49 |
| proteomes | 2 | 0 | 11 |
| coverage | 1 | 0 | 72 |
| evidence | 1 | 0 | 37 |
| context | 2 | 0 | 40 |
| regulatory | 4 | 0 | 18 |
| protein_annotation | 6 | 0 | 48 |
| orf_annotation | 2 | 0 | 32 |
| qpd | 0 | 2 | 0 |
| viruses | 0 | 1 | 0 |
| stats | 0 | 6 | 0 |
| geo | 0 | 1 | 0 |
| phylo | 0 | 5 | 0 |

## 分析工作台：输出字典覆盖

仅表示已加载文件清单和说明，不表示已提交任务或已验证每种输出。

| ID | 工具 | 文件定义数 | 已声明列的文件数 |
|---|---|---:|---:|
| end_to_end | 植物病毒全流程分析（推荐） | 11 | 11 |
| taxablast | 序列分类（TaxaBLAST） | 5 | 0 |
| identify | 病毒鉴定（Identify） | 5 | 0 |
| orfann | ORF 与蛋白注释（ORFANN） | 9 | 0 |
| primers | 检测引物 | 2 | 0 |
| evolution | 病毒进化（TreeTime） | 13 | 1 |
| sdt | 序列分界工具（SDT） | 8 | 0 |
| phylo | 系统发育与同线性 | 3 | 0 |
| consensus | 共识基因组（序列工具） | 5 | 0 |
| walrus | 病毒遗传学（WALRUS） | 5 | 0 |

## 导航差异

公开分析导航中以下主入口没有同路径的工作台输出定义（不含二级子页和管理入口）。它们不应套用其他工具的文件说明。

- Virus-Submission：/ncbisub/
- Virus Structure：/virus-structure/
- Virus-Docking：/docking/
- Virus-miRNA：/pamirdb/

## 统计口径

stats/dashboard 的 full 与 ref 为两套记录统计，topFamilies 只覆盖前 20 项。目录行数、记录数、物种数、TaxID 数不可替换。

## 数据字典核对

以下已逐个比对目录的列数，未检查每行数据；空字段说明表示字典未声明，不推断含义。

| dataset | 类型 | 列数 | 主键 |
|---|---|---:|---|
| reference.sequences | table | 28 | Accession |
| reference.refseqs | table | 35 | Accession |
| reference.clusters | table | 26 | Accession |
| reference.complete | table | 27 | Accession |
| reference.names | table | 4 | Lookup_Key |
| reference.species-canonical | table | 5 | Accession |
| reference.species-crosswalk | table | 12 | ictv_name |
| reference.segments | table | 5 | Accession |
| taxonomy.vmr | table | 29 | — |
| taxonomy.species | table | 17 | Species |
| taxonomy.plant-taxa | table | 4 | — |
| taxonomy.plant-crosswalk | table | 8 | Species_ICTV |
| taxonomy.segmentation | table | 13 | Taxon_ID |
| taxonomy.genus-master | table | 14 | Genus |
| taxonomy.genus-molecule | table | 14 | Genus |
| taxonomy.family-molecule | table | 14 | Family |
| taxonomy.genus-length | table | 27 | Genus |
| taxonomy.begomovirus-components | table | 13 | Species |
| hosts.range | table | 8 | Species |
| hosts.range-summary | table | 4 | Family |
| hosts.frequency | table | 3 | Host |
| hosts.tree | document | 0 | — |
| primers.catalog | table | 26 | Pair_ID |
| primers.top-species | table | 3 | Species |
| primers.stats | table | 2 | Metric |
| gallery.photos | table | 23 | code |
| symptoms.table | table | 12 | — |
| features.proteins | table | 7 | entity_id |
| features.library | table | 13 | protein_id |
| eve.audit.host-families | table | 8 | host_family |
| eve.audit.matrix | table | 3 | — |
| eve.audit.virus-taxa | table | 6 | viral_family |
| eve.audit.unmapped-genomes | table | 2 | genome |
| eve.landscape | document | 0 | — |
| eve.phylo | document | 0 | — |
| eve.dynamics | document | 0 | — |
| genes.master | table | 7 | GeneID |
| genes.srna | table | 8 | GeneID |
| genes.ups | table | 5 | GeneID |
| genes.nlr | table | 7 | GeneID |
| genes.mirna | table | 4 | GeneID |
| genes.vsirna | table | 8 | PVsiRNA_ID |
| genes.mirna-targets | table | 8 | — |
| genes.classified | document | 0 | — |
| genes.refplant | document | 0 | — |
| genes.nlr-validated | document | 0 | — |
| genes.uniprot-refs | document | 0 | — |
| genes.ups-references | document | 0 | — |
| genes.manifest | document | 0 | — |
| associations.pairs | table | 9 | — |
| associations.stats | document | 0 | — |
| network.triplets | table | 5 | — |
| network.graph | document | 0 | — |
| vectors.triplets | table | 17 | — |
| vectors.wur | table | 8 | — |
| pamir.mirnas | table | 5 | mirna_id |
| pamir.predictions | table | 40 | — |
| pamir.virus-hosts | table | 4 | virus_id |
| pamir.stats | document | 0 | — |
| pamir.viral-mirnas | document | 0 | — |
| literature.papers | table | 15 | pmid |
| literature.curated | table | 60 | pmid |
| literature.years | document | 0 | — |
| literature.stats | document | 0 | — |
| literature.trends | document | 0 | — |
| structures.rvpsd.species | table | 5 | name |
| structures.rvpsd.proteins | table | 7 | acc |
| structures.vad.species | table | 6 | key |
| structures.uniprot.proteins | table | 10 | accession |
| structures.uniprot.reps | table | 6 | rep_id |
| structures.uniprot.coverage | table | 15 | organism |
| structures.uniprot-stats | document | 0 | — |
| structures.fullatom-map | document | 0 | — |
| proteomes.coverage | table | 8 | rep_id |
| proteomes.reps | table | 3 | protein_id |
| coverage.matrix | table | 72 | ictv_name |
| evidence.records | table | 37 | id |
| context.events | table | 28 | event_id |
| context.sources | table | 12 | source_id |
| regulatory.status | table | 10 | status_id |
| regulatory.jurisdictions | table | 6 | jurisdiction_id |
| regulatory.country-reported | table | 2 | — |
| regulatory.summary | table | 0 | — |
| protein_annotation.cds | table | 19 | key |
| protein_annotation.families | table | 11 | family_id |
| protein_annotation.heatmap | table | 3 | — |
| protein_annotation.synonyms | table | 4 | — |
| protein_annotation.conflicts | table | 7 | key |
| protein_annotation.sign2func | table | 4 | signature |
| orf_annotation.demo_orfs | table | 19 | orf_id |
| orf_annotation.lite_ref | table | 13 | ref_id |
| qpd.taxa | document | 0 | — |
| qpd.countries | document | 0 | — |
| viruses.directory | document | 0 | — |
| stats.platform | document | 0 | — |
| stats.dashboard | document | 0 | — |
| stats.charts | document | 0 | — |
| stats.site | document | 0 | — |
| stats.visitors | document | 0 | — |
| stats.ingest | document | 0 | — |
| geo.world | document | 0 | — |
| phylo.taxonomy | document | 0 | — |
| phylo.molecular | document | 0 | — |
| phylo.families | document | 0 | — |
| phylo.genus-map | document | 0 | — |
| phylo.ictv-manifest | document | 0 | — |

## 托管 MCP 已注册工具（65）

aggregate_dataset, api_catalog, arxiv_get_papers, arxiv_search, cancel_analysis, classify_contigs, cohort_report, crossref_get_work, dataset_query, design_primers, docking_catalog, europepmc_search, export_task_result, fetch_document, get_analysis_events, get_analysis_result, get_analysis_status, get_control_measures, get_molecular_phylogeny, get_record, get_sequence, get_similarity_result, get_structures, global_search, knowledge_query, list_analyses, list_analysis_tools, local_browser_tool, ols_ontologies, ols_terms, openalex_citations, openalex_get_author, openalex_get_work, openalex_references, openalex_search_authors, openalex_search_works, openalex_venue_info, plan_local_analysis, pubmed_fetch, pubmed_search, pvdp_dashboard, pvdp_dictionary, pvdp_output_guide, reply_analysis, resolve_virus_name, search_diseases, search_primers, seqkit_file_info, seqkit_report, seqkit_stats, seqkit_validate, sequence_stats, serratus_query, serratus_sequence, similarity_search, sra_candidates, sra_query, sra_summary, sra_taxon_search, sra_triples, submit_analysis, submit_task, suggest_names, virus_profile, wait_for_analysis

## 自定义端点

- GET /api/v1
- GET /api/v1/health
- GET /api/v1/openapi.json
- GET /api/v1/openapi.yaml
- GET /api/v1/reference/sequence
- GET /api/v1/reference/sequence/{accession}
- GET /api/v1/search
- GET /api/v1/{module}/{name}/aggregate
- GET /api/v1/suggest
- GET /api/v1/compounds
- GET /api/v1/compounds/{name}
- GET /api/v1/chem/stats
- GET /api/v1/chem/compounds
- GET /api/v1/chem/compounds/{id}
- GET|POST /api/v1/chem/similar
- GET /api/v1/chem/targets
- GET /api/v1/chem/targets/{id}
- GET /api/v1/chem/inducers
- GET /api/v1/chem/inducers/{id}
- GET /api/v1/chem/literature
- GET /api/v1/chem/general-antiviral-stats
- GET /api/v1/chem/general-antivirals
- GET /api/v1/chem/general-antivirals/{id}
- GET /api/v1/chem/pvdcdb-stats
- GET /api/v1/chem/pvdcdb-molecules
- GET /api/v1/chem/pvdcdb-molecules/{id}
- GET /api/v1/chem/compound-targets
- GET /api/v1/diseases
- GET /api/v1/diseases/stats
- GET /api/v1/diseases/{id}
- GET /api/v1/pvdcdb/stats
- GET /api/v1/pvdcdb/symptoms
- GET /api/v1/pvdcdb/diseases
- GET /api/v1/pvdcdb/diseases/{id}
- GET /api/v1/plantpad
- GET /api/v1/plantpad/stats
- GET /api/v1/plantpad/{id}
- GET /api/v1/plantpad/modules/{key}
- GET /api/v1/plantpad/{id}/images
- GET /api/v1/control/stats
- GET /api/v1/control/records
- GET /api/v1/control/categories
- GET /api/v1/litmin/stats
- GET /api/v1/litmin/vector
- GET /api/v1/litmin/host
- GET /api/v1/litmin/impact
- GET /api/v1/litmin/resistance
- GET /api/v1/mirna/stats
- GET /api/v1/mirna/edges
- GET /api/v1/mirna/chain
- GET /api/v1/mirna/antiviral
- GET /api/v1/pamir/genomes/{accession}
- GET /api/v1/structures/rvpsd/species/{name}
- GET /api/v1/structures/vad/species/{key}
- GET /api/v1/phylo/molecular/{family}
- GET /api/v1/literature/years/{year}
- GET /api/v1/differential/lexicon
- GET /api/v1/differential/search
