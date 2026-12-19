# Figures and tables · internal manuscript set

The proposed main panel uses file and reference metadata from the [completed public example](https://39.106.101.94/examples/). Its labels describe how to read one report. The date and question-answering figures are separate supporting evaluations. File names are provisional, not manuscript numbering. These are not enclosures for the one-page application.

## Main figure candidate. Interpreting an archived PVDP report

**Legend.** (a) A calculation concerns the submitted record, an annotation describes an entry in the selected collection, and a published observation must be interpreted in the context of its original source. (b) In one author-prepared example, seven non-empty fields named `source_url` contain six distinct URL strings. Circles indicate field order in the saved JSON and squares identify addresses in order of first appearance. Two fields point to the same address (E). We compared strings exactly, without resolving redirects or equating URLs with publications. These counts do not measure support for any individual biological claim. (c) The data edition, fixed build stamp and software version describe different aspects of the example. The example manifest lists one input and eight outputs. Its eight output entries agree in size and SHA-256 with those in the output manifest. This checks the consistency of the file lists, not the performance of the analysis or whether external sources remain available.

**Alt text.** A table distinguishes input-specific calculations, catalogue annotations and published observations. Seven source-link fields map to six addresses because fields five and six share address E. The example uses data dated 7 December 2026, a fixed 17 December 2026 build stamp and software version 1.0.0. Both file lists report matching hashes for eight shared outputs.

**Files.** [Vector PDF](PVDP-example-trace.pdf) · [Editable SVG](PVDP-example-trace.svg) · [PNG](PVDP-example-trace.png) · [Source pattern](example-trace.json) · [Offline check](example_trace.py) · [Rendering code](trace_figure.py). The records contain an anonymized address-equality pattern, not the addresses or biological inputs. The local comparison uses the source file at its recorded digest. Only the two manifests were fetched for this comparison; the individual outputs were not re-downloaded.

## Figure 1. How bibliographic date conventions affect record comparison

**Legend.** (A) We selected 200 unique PMIDs from a local copy of the PVDP literature tracker by deterministic hash order, without replacement. Bars show all 200 sampled records. Right-hand counts give matches among records with both values available. Europe PMC MED records were matched by PMID. Crossref publication fields were compared only after checking DOI agreement. Unavailable values include records without comparable identifiers or source dates. (B) Of the 139 records with a comparable online year, 16 differed from the catalogue year. Fourteen catalogue years matched the print year, and two records lacked a print year. Each square represents one of these 16 records. L094 illustrates differing online and print years for an article with concordant DOIs. External fields were retrieved on 18 December 2026. Shared upstream sources limit independence; no manual correction was applied.

**Alt text.** Four bars show 193/193 DOI matches, 199/200 index-year matches, 123/139 online-year matches and 51/66 online–print matches. Fourteen of the 16 differing online years match the print year; two lack a print year.

**Data.** [Table 1](Table1-bibliography.tsv), [input](literature-evidence/literature-sample.tsv), [row-level classifications](literature-evidence/literature-results.tsv), [protocol](Literature-protocol.md) and [retrieval receipt](literature-evidence/literature-receipt.json). The source catalogue timestamp is 2026-10-16 14:24:16, zone unspecified. DOI and year comparisons are field-level observations, not error rates for PVDP as a whole. [L094 in Europe PMC](https://europepmc.org/article/MED/36243973) · [L094 in Crossref](https://api.crossref.org/works/10.1093/nar/gkac872).

## Figure 2. Automated full credit and expected citation matching are distinct endpoints

**Legend.** The earlier and later archived configurations were scored on the same 594 machine‐generated questions. (A) Full credit (two of two points) increased from 432/594 to 474/594 (+7.07 percentage points). Matches to the expected citation anchor changed from 569/594 to 566/594 (−0.51 percentage points). (B) Bars count transitions in each direction. Sixty-eight questions gained full credit and 26 lost it; eight gained and 11 lost an expected citation match. Two-sided exact McNemar tests give nominal P = 1.73 × 10⁻⁵ and P = 0.648, respectively. Items can share source material. The results reflect automated grades, not blinded expert judgments, and an anchor match need not imply that a citation supports a particular statement.

**Alt text.** Of 594 paired answers, 68 gained and 26 lost full credit. Eight gained and 11 lost a match to the expected citation. The two measures did not improve together.

**Data.** [Table 2](Table2-paired.tsv) and the [public paired comparison](https://39.106.101.94/help/qa-study.html). Aggregate arithmetic was compared with the two published local result files. No new model calls, independent raters or participant responses were used.

## File formats

Each figure is available as vector PDF, SVG with editable text, and a 360 dpi PNG. Rebuild them in a new directory with Python and Matplotlib using the included figures.py. For the paper, pair the main service figure with a user-facing legend that distinguishes calculations from database annotations, names the data edition and explains an unresolved or missing field. No author-provided record or image should be used as a performance benchmark.
