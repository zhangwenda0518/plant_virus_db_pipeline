# PVDP bibliographic comparison · 2026.12.18-rc1

**A local release candidate, not a GitHub release or a DOI archive.** This component compares citation identifiers and publication years. It does not include the PVDP server, full catalogue, scientific tools, research tasks, credentials, private study materials or participant data. Its version does not date the live portal.

## Open the worked example

Open **literature-check.html** in a modern desktop browser. A self-contained bilingual page shows the archived comparison and can compare a local TSV without any remote lookup. Try **Review different years**, inspect **L094**, or select **Format & sample files**. The eight-column file contains one reference row to illustrate the format; remove or replace that row before using your own data. Imported tables do not become part of the archive. The page reads the site language preference when available, never stores loaded data, and includes no tracking or data-submission code. External source links for the archived sample open current records when selected. A browser's download folder and history are outside the page's control.

## Verify without a network

Extract the whole ZIP and run the following in its root directory. Python 3.10+ is sufficient. These checks do not require a model, platform account or live bibliographic service.

~~~text
python -B verify.py
python -B test_literature.py
python -B build_viewer.py --output rebuilt.html
~~~

The first command verifies the protocol and TSV digests, data schema, sample order, per-row classifications and summaries by two implementations. The second also compares all 200 browser-derived records to the Python results if Node.js is installed; otherwise it skips the Node.js case. The third reconstructs the HTML, refusing to replace a different file. In the original workspace the selected records were also checked against the exact parent catalogue file. The full parent catalogue is not redistributed: **the ZIP alone does not establish that the parent population was complete.**

**Optional local browser checks:** check_viewer.py requires Playwright, Chrome, Edge and the matching Playwright Firefox build. Test pages are intercepted in the test browser and have no access to live services. Results from the recorded run are in viewer-checks.json. The quick test uses Chrome only. Keep a separate output name for a subsequent run.

## Method, sample and dates

The local tracker snapshot contains 33,325 unique, eligible PMIDs and is stamped 2026-10-16 14:24:16 (time zone unspecified). A predetermined hash order selected 200 records without replacement. The protocol and source digest are in Literature-protocol.md and literature-evidence/literature-receipt.json. Europe PMC and Crossref metadata were obtained on 18 December 2026 UTC. Seven of the sampled DOI comparisons were unavailable, and no replacement records were selected. Missing fields are blank, never negative observations. In the complete archived TSV, timestamps are recorded at the study level, not as per-article request times.

The eight short-template fields are PMID, local DOI and year, MED DOI and year, Crossref DOI and the online and print years, in that order. In the full input, row is a stable sample label; med_status and crossref_status distinguish successful from unavailable or skipped retrieval. Output adds identity, med_year_relation, online_relation and year_interpretation. The last field distinguishes both, print_only, online_only, neither, neither_same_dates and incomplete. It requires all three dates. Two dates may be present when the local year is missing; comparisons use the available denominator. No automatic corrections are made.

The recorded numbers describe one deterministic sample. Article identifiers and dates do not establish the truth of the articles' contents or demonstrate improvements on scientific tasks. Inspect source metadata and applicable third-party terms before redistribution. [Europe PMC](https://europepmc.org/RestfulWebService) · [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/).

## Optional collection from an exact catalogue

The code for the original metadata study is included for inspection. The sample action uses an original local catalogue and a new destination. The collect action is **not part of offline verification**; it requires the requests package and submits public PMIDs and DOIs to the documented bibliographic providers. Never use private identifiers; use a new snapshot directory. Live records, index coverage and response times may differ from the archived sample. The score action is offline and will not overwrite frozen outputs. The bundled viewer and figure are labelled for this fixed sample only.

## Rights and attribution

The repository MIT notice applies to original software distributed under that notice. It does not grant rights to third-party metadata, articles, photographs, research outputs or service names. Confirm the component's rights, authorship, version, contact and public source location with the maintainers before any external release. Versioned filenames and SHA256SUMS.txt identify bytes, not editorial approval. The full platform still requires a separately reviewed source release and permanent archive.
