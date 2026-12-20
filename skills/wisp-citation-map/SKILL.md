---
name: wisp-citation-map
description: 前向引文、后向参考文献、学者消歧与期刊信息。Trace citations and disambiguate researchers.
keywords: 追踪引用,引文网络,被引,施引文献,引文追踪,引用网络,作者消歧,期刊信息,期刊查询,学者查询,orcid,issn,citation network,cited by,citation map
---
Resolve public seeds via openalex_get_work. Use openalex_citations for later works citing the seed and openalex_references for works the seed cites. Label direction and sample size separately. Never treat a citation as agreement. For names use openalex_search_authors then openalex_get_author; prefer an ORCID or stable ID over a name match. Use openalex_venue_info to distinguish journals and repositories, not to infer impact factors. Include identifiers and note incomplete coverage. Never send private account data.
