# PVDP | Pre-submission and manuscript working notes

**Internal only.** These notes do not constitute approval to submit. They keep anonymous web access, software archiving and the evaluation of people separate. The current application has not passed the end-to-end privacy and access review.

## One-page proposal: revisions to the existing draft

Keep the software name first. Give named authors and affiliations, not just the institution or team name. State the data supplied by the user, what the server does with it, the result and what decision it changes. The primary URL should lead to the public service. Add a working English link to the principal interactive result after it has been tested. Use 2–4 keywords. Remove paragraphs that use the QA benchmark as if it validated the full server.

For the team's own relevant method/application publications, include PubMed IDs where available. The DOIs for DPVweb, PV Dive and PlantVirDisConDB are comparative sources, not evidence of this team's publication history. If there are no prior publications, state this only after author confirmation. If a publication has no PMID, identify it completely and state that no PMID is available. Explicitly identify updates and resubmissions when applicable. Check the two-year interval and any prior rejection letter. No formal presubmission email has been sent.

### Suggested positioning (English)

PVDP addresses a recurrent problem in plant virology: a computational result, a catalogue annotation and a published observation may refer to related records without making the same claim. We developed the record-management framework independently of the web interface. A virus profile connects names and dated records to source-linked observations, so a reader can check what was computed, what was imported and what the cited study actually reported. This distinction, rather than the number of tools or the number of access channels, is the contribution to evaluate against existing resources.

### Draft text abstract (one paragraph; not a claim of independent validation)

Plant virus researchers often interpret a computational result alongside records that differ in naming, scope and publication date. The Plant Virus Database Platform (PVDP) combines web-based analysis with virus profiles and links to primary sources. Its catalogue distinguishes archival entries, non-redundant records and representative records, which do not count the same objects. Researchers can inspect results from their own data and compare relevant annotations with published observations. Separate reporting dates distinguish a changing online resource from a fixed inventory. In an internal comparison of 594 machine-generated questions, automated full-credit scores increased from 432 to 474, whereas the number of answers matching the expected citation changed from 569 to 566. The comparison illustrates why answer scores and citation matches should be reported separately. PVDP is available at https://39.106.101.94/.

Before sending, replace the ancillary QA example with a verified biological use-case result if the main claim concerns interactive analysis. Keep the archived QA comparison as a component-level evaluation. Verify the final URL and confirm the scope of unauthenticated analysis. Archive the data and code actually supporting the manuscript.

### Key Points (up to three)

- PVDP connects interactive analysis with plant virus profiles and source-linked records.
- The catalogue distinguishes records, representative entries and source-specific reporting dates.
- A paired evaluation separates automated answer scores from citation matches.

## Reviewer-facing evidence map

| Claim | Evidence to present | What not to substitute |
|---|---|---|
| Useful server | A complete representative result and a biological interpretation supported by independent source material | Portal screenshots, a catalogue audit, or the number of tools |
| Added value | The same question compared with relevant web applications, including what a reader can and cannot establish | A ranking by number of datasets |
| Independent prediction accuracy | Independent validation where relevant, with dataset composition, denominators and suitable measures | Training performance, software unit tests or user satisfaction |
| Improved user judgement | Completed independent evaluation of the precise task, if this claim is made | A plan, empty forms or a model grading itself |
| Interoperability | A documented comparison of named fields and versions | Agreement among clients treated as independent scientific corroboration |

## Artwork plan and proposed alternative text

**Main result figure:** use an actual representative computation and its interpretation, not the landing page. Capture only author-approved example material. Acknowledge third-party rights and remove personal identifiers. The first concept diagram can be a smaller introductory panel if needed. Use the paired QA figure as a secondary or supplementary result unless it addresses the central question. Include a separate original graphical abstract, not a duplicate of either figure.

**Current Fig1-evidence**

Alt text: Three rows distinguish a result computed from user data, a versioned database record and a claim in a linked publication. The access channels at the bottom are different routes to the service, not independent validation.

**Current Fig2-paired**

Alt text: Among 594 paired questions, full credit rises from 432 to 474, with 68 gains and 26 losses. Citation matches fall from 569 to 566, with eight gains and eleven losses. The two outcomes are distinct.

**Graphical abstract concept**

Alt text: A plant virus profile links a user result to a dated catalogue record and the publication behind a reported observation. The diagram asks readers to distinguish calculated results from statements supported by the source.

## Cover letter and disclosure checklist

Name sites performing similar computations and provide their actual working URLs in the cover letter; describe scope overlap and a verifiable difference for each. The resource-comparison page and the two phage papers are useful context, not substitutes for this computation-level comparison. Include six independent referee suggestions with names, institutions and email addresses in the submission system, after checking conflicts. Do not recruit the independent study participants as a shortcut to this list.

**AI disclosure draft for author verification, to appear in both cover letter and Methods or Acknowledgements if applicable:**

AI-assisted tools were used in preparing draft text, translation, code for aggregate reporting and preliminary figure layouts. These activities are distinct from evaluating the question-answering component of PVDP. The authors are responsible for verifying the final text, code, figures and reported results.

Record the actual tools and scope of use and obtain author review. Do not assert checks that have not been completed. Report the ethics review, waiver or reason approval was not required and the actual consent process if human evaluations are included.

## Data availability before the full manuscript

Prepare a version-specific permanent archive of the code and its documentation, and archives of the inputs, metadata, benchmark definitions, analysis scripts, settings and numerical source data needed to support the claims, to the extent legally and ethically permissible. Include the repository URL, manuscript release or commit, licence, archived version DOI and the access arrangements for restricted items. Link third-party sources without redistributing items under uncertain permissions. Do not include participant identifiers, answer keys, credentials or unrelated development history. A draft GitHub release or a general statement that data are available on request is not a substitute.

References: [Web Server Issue](https://academic.oup.com/nar/pages/Submission_Webserver) · [Author guidelines](https://academic.oup.com/nar/pages/author-guidelines) · [Data Deposition and Standardization](https://academic.oup.com/nar/pages/data_deposition_and_standardization).
