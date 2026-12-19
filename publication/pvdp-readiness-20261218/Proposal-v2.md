# PVDP: a web server for interpreting plant virus analyses with versioned records and published evidence

Plant Virus Database Platform · Institute of Medicinal Plant Development, Chinese Academy of Medical Sciences

## The question

When a plant virologist sees an association in a report, does it describe the submitted record or a previous observation about a related virus? A match to a reference record does not establish that every annotation applies to the new input. PVDP brings calculations and published context into the same report so readers can check what each statement describes.

## From a user record to an interpretable report

Researchers submit sequence records in a browser. The server compares them with a reference collection and returns a summary, per-record results and downloadable tables. Separate sections show calculations on the input and annotations retrieved from the database. Where a source is cited, readers can check the original claim. An empty section may reflect a gap in that edition.

## What we developed

We developed a catalogue that reconciles names across GenBank, ICTV and Virus–Host DB and distinguishes archival entries, reference records and species representatives. It preserves the counting unit and the source of each collection. Established software performs individual calculations. PVDP presents those results alongside database annotations and source references. A literature assistant retrieves relevant passages. REST, MCP and agent skills offer additional ways to access the platform.

## What the public example shows

The example uses a known reference record and the 7 December 2026 data edition. Two source fields in the downloadable report point to the same address. Link counts alone therefore cannot tell a reader how many independent observations support a claim. This example illustrates traceability, not performance on unseen records.

## Evaluation and access

In a separate sample of 200 references, all 193 comparable DOI pairs agreed with Europe PMC. Of 139 comparable Crossref online years, 16 differed from the catalogue year; 14 of those catalogue years matched the print year. Across 594 machine-generated questions, the number of answers awarded full credit by an automated grader rose from 432 to 474, but expected citation matches fell from 569 to 566. The example and help pages are open without sign-in. Reference updates are scheduled monthly and literature updates weekly.

Website: https://39.106.101.94/ · Example: https://39.106.101.94/examples/

Keywords: plant viruses; data provenance; web server; literature evidence

Internal review only. Confirm named authors and affiliations, related papers and PMIDs, prior submissions or updates, and the production access policy before sending.
