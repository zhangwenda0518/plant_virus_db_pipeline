# Bibliographic identity and date check · internal analysis plan

Written before the external lookups. This is a document-metadata case, not an evaluation of biological predictions, a validation of all PVDP databases, or a human study. No user input or content is used. The question is: **If a catalogue year differs from a publication year, does that necessarily identify a different paper?**

## Population and sampling

Use the local PVDP Literature Tracker file `7.literature_tracker/data/papers.json`, with its own update timestamp and SHA-256. Use the entire local tracker file, including records without a topical label. The file is not the public portal, the curated positive subset, the RAG corpus, or RC2. Do not select by topic, source organism, citation success or year. Select 200 unique, syntactically valid PMIDs by ascending SHA-256 of the exact UTF-8 string `pvdp-literature-metadata-v1:` followed by the normalized PMID. Break ties by PMID. Reject duplicate valid IDs in the source rather than silently discarding them. Do not replace failed external lookups. This reproducible convenience sample does not certify the entire database.

## Before looking at external fields

Normalize DOIs by trimming, removing a leading DOI label or DOI resolver address, and lowercasing. Reject whitespace, control characters and spreadsheet formula markers outside the identifier. Record a missing or malformed DOI as unavailable, never as an identity mismatch. A year is a four-digit calendar year. Keep each missing field explicit. The only transmitted values are public article identifiers, in bibliographic requests to Europe PMC and Crossref. No manuscript, user submission, biological material, titles, abstracts, account data, private links, or participant information is transmitted. Keep only citation metadata needed for the comparison.

## Endpoints and limits

1. Match each PMID to its MED record in Europe PMC. Among pairs with both DOIs, compare the normalized local DOI with the indexed DOI. Report comparable, agreeing, discordant and unavailable counts. Independently, summarize agreement with indexed publication year among comparable years.
2. Where the DOIs match, look up the same DOI in Crossref. Require a matching returned DOI. Report coverage for registration metadata and publication dates independently. Do not treat missing fields or failed requests as negative findings.
3. Compare the local year with the Crossref online and print years. When both are present and differ, report how many match the online year, the print year, or neither. Also count the total number of local vs online year differences and whether a print year accounts for each. Do not substitute deposited, created, issued or indexed dates for print or online dates.
4. Retain a row-level table with the public identifiers and year fields, retrieval outcome, provider names, date and counts. Show disagreements as review items, not corrections. The two external services may share upstream metadata with PVDP; concordance is not independent scientific validation. No claim of superiority, no significance test and no correction of source data. Results are limited to the dated sample. Save aggregated observations and separate provenance timestamps so that a later portal refresh cannot silently change the example.
