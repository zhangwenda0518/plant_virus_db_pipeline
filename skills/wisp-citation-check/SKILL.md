---
name: wisp-citation-check
description: 核对 DOI、题名、期刊、年份及撤稿标记。Verify bibliography metadata before formatting citations.
keywords: 核对引用,核验引用,引用核查,参考文献,文献真伪,doi核验,doi 查询,撤稿,引用格式,crossref,verify citation,check references,bibliography,zotero
---
Use only public identifiers, never upload an unpublished manuscript to a remote provider. For each DOI, compare crossref_get_work with openalex_get_work. When only a public title is given, look for candidate works before resolving identifiers. Never silently substitute a similar paper. Compare title, journal, authors and year, noting online vs print dates. Use the retracted flag as a source-specific signal; missing or false is not independent clearance. Show verified fields, mismatches, unresolved references and canonical DOI links. Never invent missing details or claim to have modified a Zotero library.
