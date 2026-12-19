# TOOL_SURVEY — what an organelle annotator does, what `src/db_builder/orf_annotation` does, and what the difference costs

Agent D, nightly build 2026-11-01. Every number in this file is read from a
file in this repository (Agent B's `validation/*.md`, Agent A's
`NOTES_A.md`, or this agent's `tests/organelle/`). Claims about the external
tools come from the tool papers/web resources listed at the end and are marked
**per survey** where they are taken from the user's tool list rather than
measured here.

The question this file answers is not "is our engine better". It is: when the
viral ORF engine is pointed at a plastome, a plant mitogenome or a viroid,
**which of the organelle annotators' parts transfer, which do not, and what is
the evidence**.

---

## 1. Method: what "transfer" means here

An organelle annotator is four layers stacked on one genome:

```
L1  ORF / gene model        six frames, genetic code, start/stop, introns
L2  evidence                reference proteins, profile HMMs, tRNA/rRNA CMs
L3  naming / reconciliation   canonical gene names, conflicts, locus tags
L4  output / validation     GenBank, tbl2asn/Sequin, figures, QC
```

`src/db_builder/orf_annotation` implements L1 (ORF finder), L2 (DIAMOND vs a curated
reference protein set + hmmscan vs Pfam/VOG/RVDB) and L3 (the
`build_canonical.py` cascade: per-ORF verbatim / canonical / source /
confidence / tier provenance; the conflict audit exists in that module but is
only emitted for multi-record clusters, not for single ORFs). It did **not**
implement L2-ncRNA or L4 before this agent's layer.

Transfer was tested, not assumed. Each organelle tool was mapped onto the
layer it occupies, and every "we replicate this" claim is tied to a measured
number from Agent B's benchmark panel or from the panel run in
`tests/organelle/`.

---

## 2. The comparison table

Status key: **replicated** (same layer, measured), **partial** (layer present,
organelle-specific part missing), **not applicable** (viral engine does not
need it), **not done** (would be needed for organelle-grade output).

| tool | reference | layer | what it does (per survey) | in `src/db_builder/orf_annotation` | status |
|---|---|---|---|---|---|
| **GeSeq** | Tillich 2017, NAR 45:W6 (gkx391) | L1+L2+L4 | reference-set + BLASTx/blastn, HMM (Pfam/HMMER), tRNAscan-SE, ARAGORN, rRNA, IR, OGDRAW, tbl2asn | L1 ORF finder + L2 DIAMOND vs curated refset + hmmscan Pfam/VOG/RVDB + L3 canonical naming + **new** tRNAscan/ARAGORN/barrnap layer + QC gate | **replicated** for the blastx/HMM layer and the ncRNA layer; **not done**: IR detection, OGDRAW figures |
| **CPGAVAS2** | Shi 2019, NAR 47:W65 (gkz345) — *this is the NAR 2019 vol 47 Web-Server-issue W65 paper, not a W1/W65 typo* | L1+L2 | plastome annotator: small exons, IR, RNA editing, batch analysis | ORF caller + reference/HMM evidence + canonical names | **partial**: small-exon logic (min-aa 50 recovers the 4 sub-100-aa demo CDS), no IR model, no editing model |
| **Chloe** | chloe.plastid.org (web resource, no NAR paper in the survey) | L1+L2 | pHMM-first plastome annotation (protein HMMs before homology) | hmmscan Pfam/VOG/RVDB is the same pHMM layer, but run *after* DIAMOND and only as support (B: name precision 52.3 % / 62.6 % — domains, not gene names) | **partial**: we have pHMMs but not pHMM-first gene-model building; no intron model |
| **MFannot** | Valach 2014 NAR 42:13764; 2023 critique Valach, Front Plant Sci (per survey) | L1+L2 | organelle annotation with introns, trans-splicing, RNA editing | same evidence layers; **no intron/trans-splicing model** | **partial** |
| **MITOS2** | Donath 2019, NAR 47:10543 | L1 | metazoan mito gene boundaries, tRNA/rRNA, genetic codes | genetic codes 1/4/11 + ORF boundaries | **not applicable** (metazoan mito; plants use code 1 and a different tRNA set) |
| **DeGeCI** | Bioinformatics Advances (per survey) | L2 | deep-learning gene calling for organellar genomes | none | **not done** (no model, no training data on this box) |
| **AGORA** | Jung 2018, Bioinformatics 34:2661 (bty196) | L1+L2 | amino-acid + nucleotide reference based organelle annotation | exactly the reference-protein + HMM pattern (our refset is viral, not organellar) | **replicated in mechanism**, **not done** for organellar references |
| **PGA** | Qu 2019, Plant Methods 15:50 | L1+L2 | batch plastome annotation, IR, introns | ORF + evidence | **partial** |
| **MitoZ** | Meng 2019, NAR 47:e63 | L1+L2 | animal mito assembly + annotation | none | **not applicable** |
| **PMAT** | per survey (plant mitogenome toolkit) | L1 | plant mito assembly/annotation | none | **not applicable** (assembly tool) |
| **tRNAscan-SE 2.0** | Chan 2021, NAR 49:9077 | L2-ncRNA | tRNA with organellar covariance models (`-O`) | **integrated this run** (`ncRNA_scan.py`) | **replicated** (measured below) |
| **ARAGORN** | Laslett 2004, NAR 32:11 | L2-ncRNA | tRNA + tmRNA, genetic-code aware | **integrated this run** | **replicated** |
| **barrnap** | Seemann 2018 (GitHub 0.9) | L2-ncRNA | rRNA via HMM (`bac`/`mito` models) | **integrated this run** | **replicated** |
| **RNAweasel** | Lang/Burger web tool (per survey) | L2-introns | group I/II intron identification via Rfam CMs | infernal 1.1.4 is installed, **no Rfam CM database on the server** | **not done** (blocker measured: no `Rfam.cm` under `~/database`) |
| **PREP-Mt** | Mower 2005, BMC Bioinformatics 6:96 | L1-editing | predicts C→U editing sites; tests gene models | `editing_check.py` (lightweight analog, offline) | **partial** — see §4.3, including a negative result about stop codons |
| **tbl2asn / Sequin** | NCBI tbl2asn 25.x | L4 | GenBank submission validation | `run_qc.sh` + `qc_orfs.py` + `cds_to_tbl.py`; tbl2asn exercised on the server | **partial** (table conversion + rule gate; tbl2asn this build emits only `.sqn`) |
| **OGDRAW2** | Greiner 2019, NAR 47:W59 | L4 | publication-quality circular genome figures | schematic SVG only | **not done** |

---

## 3. What transfers, and the measured evidence

**(a) reference-protein homology (the GeSeq BLASTx layer) → DIAMOND.**
Agent B's 500-CDS panel with GenBank gold labels (`validation/TOOLS_COMPARE.md`):
DIAMOND `--very-sensitive` 92.0 % hit / 80.8 % named / **86.6 % name precision**
in 18.3 s. That is the best gene-level naming path measured; Pfam-A hmmscan
names 82.2 % of hits but only 52.3 % correctly, because a Pfam name is a domain,
not a gene. *Transfer verdict: keep DIAMOND as the naming layer, keep HMMs as
support.* This is the same division of labour GeSeq/Chloe use (BLAST for names,
HMMs for structure), with the numbers to justify it.

**(b) profile-HMM evidence (the Chloe/GeSeq HMM layer) → hmmscan.**
VOG+VFAM 90.4 % hit, 87.6 % named, 62.6 % precise; RVDB-FAM 86.3 % precise but
74 % of its hits have no product string at all. *Transfer verdict: HMMs support
and fill gaps; they must not be the primary namer* — measured, not assumed.

**(c) canonical naming + conflict audit is where we add beyond the organelle
tools.** None of GeSeq/CPGAVAS2/Chloe publish a per-ORF conflict table; our
engine emits `verbatim / canonical / function_source / function_confidence /
tier / naming_ref` and keeps the verbatim string. B measured that 24 of 50
sampled calls are locus labels (ORF2, P6, beta V1) rather than molecular roles
— a failure mode an organelle annotator hides because its reference set is
taxon-restricted and curated, and a viral annotator cannot.

**(d) validation chapters.** The organelle tools validate on curated organelle
reference sets. B's equivalents are `ORF_RECOVERY.md` (94.7 % of ≥100-aa CDS,
100 % of the clean subset, Jaccard 0.980 at ATG) and `FUNC_PRECISION.md`
(92.5 % precise when it commits, 6 % wrong, 20 % unverifiable). These are the
numbers an organelle tool would report as its "validation chapter", and they
are measured on a 60-genome / 195-CDS panel rather than on the references the
engine was built from.

**(e) ncRNA layer (tRNAscan-SE / ARAGORN / barrnap) — new this run.**
`ncRNA_scan.py` was run on the build server over six genomes. Result (all
numbers from `tests/organelle/ncrna/ncRNA_summary.tsv` and
`ncRNA_expect.tsv`):

| genome | length | tRNAscan-SE | ARAGORN | rRNA barrnap-bac | rRNA barrnap-mito | protein ORFs ≥100 aa |
|---|---|---|---|---|---|---|
| NC_140640.1 *Cajanus cajan* plastid | 152,242 bp | **31** | 29 | **4** | – | 441 |
| NC_000932.1 *Arabidopsis thaliana* chloroplast | 154,478 bp | **33** | 29 | **4** | – | 449 |
| NC_082180.1 *Reynoutria japonica* mito | 302,229 bp | **23** | 18 | **5** | 7 | 265 |
| NC_001284.2 *Arabidopsis thaliana* mito | 366,924 bp | **36** | 27 | **3** | 4 | 332 |
| NC_116488.1 Janusivirus portis (virus) | 2,302 bp | **0** | 0 | **0** | – | 11 |
| NC_002030.1 Potato spindle tuber viroid | 359 bp | **0** | 0 | **0** | – | 0 (≥30 aa) |

Anchors: a plastome carries 37 tRNA genes and two rRNA operons, so 31–33 tRNA
and 4 rRNA (2×16S + 2×23S) are the expected shape, and both plastomes match.
A plant mitogenome carries 15–30 tRNA genes and imports the rest, so 23 is
inside the range; **36 for *A. thaliana* mito is outside it and is reported as
OUTSIDE, not smoothed over**: tRNAscan-SE's organellar CM calls duplicated and
plastid-derived copies (8 Tyr, 7 Ser, 5 Met), while ARAGORN calls 27. The
virus and the viroid return 0/0 — the negative controls behave.

**(f) QC gate.** `run_qc.sh` on the demo3 run (334 ORFs, 3 genomes):
0 ERROR flags across all nine ERROR rules; 307 nested ORFs (expected: the
finder reports every qualifying start); 132 protein-duplicates on the plastome
run — the inverted repeat, i.e. real biology, not a defect. The
`pv_cds_meta` cross-check recovers **13/17 CDS (76.5 %)**, identical to Agent
A's independent `verify_coords.py` result.

---

## 4. What does not transfer, and what it would cost

### 4.1 Introns and trans-splicing (Chloe, PGA, MFannot)

Plant mitochondrial genes are split: `nad1`, `nad2`, `nad5`, `cob`, `cox2` carry
group I/II introns, and `rps12` is *trans*-spliced from two transcripts. A
stop-to-stop ORF caller cannot represent any of them. This is measurable in our
own numbers: the ORF finder emits **265 ORFs ≥100 aa** on a 302 kb mitogenome,
where the real gene count is ~55–60; part of that excess is nested starts, part
is intron-split genes read as separate ORFs. Agent B measured the same
mechanism on viruses: 7 of the 10 remaining misses on ≥100-aa CDS are spliced
`join(...)` CDS.

Cost to fix: an intron model (splice-site HMMs + a set of organelle intron
alignments), or delegation to RNAweasel/MFannot. Neither exists on the server
today: **infernal 1.1.4 is installed but there is no `Rfam.cm`** (checked;
nothing matching `Rfam*.cm` under `~/database`), so even the CM-based intron
scan is blocked. Downloading Rfam (~2 GB) would unblock RNAweasel-style group
I/II detection; it does not by itself give a spliced gene model.

### 4.2 Inverted repeat detection (CPGAVAS2, GeSeq)

Plastomes have a large IR (here: two rRNA operons, 4 rRNA calls = 2 operons).
GeSeq/CPGAVAS2 use the IR to (i) duplicate annotations and (ii) sanity-check
gene order. Our engine does not detect the IR; the QC gate sees the symptom as
`W2_PROTDUP = 132` on the plastome run. No IR detection was implemented: it is
cheap to add (suffix-array self-match) but it only pays off together with
gene-order propagation, which is a different feature.

### 4.3 RNA editing (PREP-Mt)

`editing_check.py` implements the decidable part and reports the rest. The
measured results on the two mitogenomes (`tests/organelle/mito*.editing.summary.tsv`):

| genome | ORFs | stops TAA/TAG/TGA | rescuable by C→U | reverse-edit-only | ORFs with editing-created stop (obs/expected) | upstream ACG→AUG |
|---|---|---|---|---|---|---|
| NC_082180.1 | 265 | 85 / 65 / 115 | **0** | 265 | 263 / 264.5 (ratio 0.99) | 10 |
| NC_001284.2 | 332 | 143 / 68 / 121 | **0** | 332 | 332 / 331.4 (ratio 1.00) | 10 |

The important result is a **negative one, and it is structural**: C→U editing
cannot remove a stop codon. TAA, TAG and TGA contain no cytosine, and C→U only
converts C to U; the check enumerates all single substitutions per ORF rather
than asserting it, and returns 0 for both genomes. The only single-base stop
"rescues" that exist are U→C at codon position 1 (TAA→CAA Gln, TAG→CAG Gln,
TGA→CGA Arg), i.e. *reverse* editing, which PREP-Mt does not predict and which
is rare in plant mitochondria — 265/332 ORFs would need it, which is exactly
why it is not credible.

Consequence: the "rescue the internal stop by editing" model that a viral
annotator might borrow is not the mechanism. What editing does in plant
mitochondria is change amino acids and create start codons — and the second
effect is measurable: **10 ORFs in each genome have an ACG codon within three
codons upstream of their start**, which a C→U edit would turn into AUG and
extend the ORF 5'.

The editing-created-stop column is reported as an upper bound with its chance
baseline: at 100 aa, any ORF has a ~99 % chance of containing at least one
in-frame CGA/CAA/CAG, so observed/expected ≈ 1.00 means the metric carries no
signal without a PREP-Mt site model. That is stated instead of hidden.

### 4.4 Publication-quality figures (OGDRAW)

The module emits a schematic SVG. OGDRAW2 produces the circular, publication-
grade map with gene names, introns and a legend. Not implemented; no evidence
that a viral module needs it.

### 4.5 Animal-mitochondrial machinery (MITOS2, MitoZ) and assembly (PMAT)

Out of scope: metazoan mito genetic codes/tRNA sets, and assembly. `--table 4`
is available in the finder but no metazoan mito test was run.

### 4.6 Deep-learning gene calling (DeGeCI)

No model, no training data, no GPU allocated in this run. Not attempted.

---

## 5. Organelle-specific gaps the viral engine still has

Ordered by what a reviewer of a plastome/mitogenome submission would reject
first:

1. **No gene model for split genes** (§4.1). Highest impact; measured as
   ORF over-prediction (265 ORFs vs ~55–60 genes on 302 kb).
2. **No ncRNA-to-gene reconciliation.** The ncRNA calls exist now, but they are
   not merged into the ORF table: an organelle record must show `trnX`/`rrnX`
   features alongside CDS. Next step is a small merge step (the TSV columns are
   already compatible).
3. **No codon-usage / GC skew diagnostics** that organelle reviewers expect
   (they are also the input PREP-Mt uses).
4. **No IR model** (§4.2), which is also what makes plastome gene-order
   propagation possible.
5. **No editing-aware translation output.** `editing_check.py` reports editable
   codons; it does not emit an edited CDS/protein.
6. **Naming vocabulary — measured, and more interesting than expected.**
   The 441 plastome ORFs were pushed through the full engine (DIAMOND vs
   `refprot.dmnd` + hmmscan Pfam/VOG/RVDB + canonical merge):
   95/441 (21.5 %) get a DIAMOND hit at E≤1e-5, **45/441 (10.2 %) survive the
   identity+coverage gate** (≥40 % id, ≥70 % qcov), and **123/441 (27.9 %) carry
   a canonical name** (48 `E4_nr_virus_homology`, 47 `E4_rvdb_homology`,
   28 domain-only). The gate-C survivors are almost all (42/45) *cyanophage*
   photosynthesis/NDH proteins — genuine homology, because cyanophages carry
   captured host `psbA`/`psaA`/`ndhF` genes, and the plastid RNA polymerase is
   itself phage-related. So the names returned are largely the correct organelle
   genes (`psaA/psaB` 23, `ndhF` 23, `psbA` 16, `rpo` 36) arriving **through
   viral accessions**. The mechanism transfers; the accession and the tier label
   (`E4_nr_virus_homology`) do not — an organelle submission still needs a
   taxon-restricted organelle reference set, which is exactly the GeSeq/AGORA
   design. The 28 domain-only names are not gene names (B: Pfam name precision
   52.3 %).
7. **tbl2asn output is partial.** This build produces `.sqn` but no `.gbf`/`.val`
   (see `qc_gate.md`), and `-t <template>` is rejected; the working invocation
   is `tbl2asn -i submit.fsa` with `template.sbt` in the working directory.
   Multi-record `.fsa` is not accepted either ("Feature table identifiers ...
   do not match record") — one genome per invocation.

---

## 6. Citations

Original papers for the tools in the survey (author-year-volume-page as given
in the survey; entries marked *per survey* were not verified against the
publisher in this run):

1. Tillich M, Lehwark P, Pellizzer T, Ulbricht-Jones ES, Fischer A, Bock R,
   Greiner S. **GeSeq — versatile and accurate annotation of organelle
   genomes.** *Nucleic Acids Res.* 2017;45(W1):W6–W11. doi:10.1093/nar/gkx391
2. Shi L, Chen H, Jiang M, Wang L, Wu X, Huang L, Liu C. **CPGAVAS2, an
   integrated plastome sequence annotator and analyzer.** *Nucleic Acids Res.*
   2019;**47**(W1):W65–W73. doi:10.1093/nar/gkz345 — the paper the survey links;
   volume 47, Web Server issue, pages W65–W73.
3. Greiner S, Lehwark P, Bock R. **OrganellarGenomeDRAW (OGDRAW) version
   1.3.1.** *Nucleic Acids Res.* 2019;47(W1):W59–W64. (OGDRAW2)
4. Chloe — chloroplast genome annotator, https://chloe.plastid.org (web
   resource; no paper in the survey).
5. Valach M, Burger G, Gray MW, Lang BF. **Widespread occurrence of organelle
   genome-encoded 5S rRNAs including permuted molecules.** *Nucleic Acids Res.*
   2014;42(22):13764–13777. (MFannot)
6. Valach M et al. **Front. Plant Sci.** 2023 — critique of organelle
   annotation practice (*per survey*; cited as the MFannot critique).
7. Donath A, Jühling F, Al Arab M, Bernhart SH, Reinhardt F, Stadler PF,
   Middendorf M, Bernt M. **Improved annotation of protein-coding genes
   boundaries in metazoan mitochondrial genomes.** *Nucleic Acids Res.*
   2019;47(20):10543–10552. (MITOS2)
8. DeGeCI — deep-learning organelle gene caller, *Bioinformatics Advances*
   (*per survey*).
9. Jung J, Kim JI, Yi G. **AGORA: organellar genome annotation from the amino
   acid and nucleotide references.** *Bioinformatics.* 2018;34(15):2661–2663.
   doi:10.1093/bioinformatics/bty196
10. Qu XJ, Moore MJ, Li DZ, Yi TS. **PGA: a software package for rapid,
    accurate, and flexible batch annotation of plastomes.** *Plant Methods.*
    2019;15:50.
11. Meng G, Li Y, Yang C, Liu S. **MitoZ: a toolkit for animal mitochondrial
    genome assembly, annotation and visualization.** *Nucleic Acids Res.*
    2019;47(11):e63.
12. PMAT — plant mitogenome assembly/annotation toolkit (*per survey*).
13. Mower JP. **PREP-Mt: predictive RNA editor for plant mitochondrial genes.**
    *BMC Bioinformatics.* 2005;6:96.
14. Chan PP, Lin BY, Mak AJ, Lowe TM. **tRNAscan-SE 2.0: improved detection and
    functional classification of transfer RNA genes.** *Nucleic Acids Res.*
    2021;49(16):9077–9096.
15. Laslett D, Canback B. **ARAGORN, a program to detect tRNA genes and tmRNA
    genes in nucleotide sequences.** *Nucleic Acids Res.* 2004;32(1):11–16.
16. Seemann T. **barrnap 0.9: rapid ribosomal RNA prediction.** GitHub
    tseemann/barrnap, 2018.
17. RNAweasel — group I/II intron identification (Lang/Burger lab web tool,
    *per survey*).
18. NCBI **tbl2asn** (v25.x), GenBank submission validator;
    https://www.ncbi.nlm.nih.gov/genbank/tbl2asn2/

Internal evidence files (this repository):

- `src/db_builder/orf_annotation/NOTES_A.md` — refset, ORF finder, engine, demo3
- `src/db_builder/orf_annotation/validation/ORF_RECOVERY.md`, `FUNC_PRECISION.md`,
  `TOOLS_COMPARE.md`, `CONTAMINATION.md`, `BENCHMARKS.md` — Agent B
- `src/db_builder/orf_annotation/tests/organelle/` — this agent's panel, raw tool output
  and result tables
- `src/db_builder/orf_annotation/qc_gate.md` — QC rules and the tbl2asn findings

---

## 7. Reproduce

```bash
# 1. panel + ncRNA (server-first)
bash src/db_builder/orf_annotation/server/fetch_organelle_genomes.sh genomes
python3 -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna \
    --mode auto --run --threads 8

# 2. protein ORFs for the same panel
for g in plastome1 plastome2; do
  python -I orf_finder.py --fasta tests/organelle/$g.fna \
      --out-faa tests/organelle/$g.orfs.faa --out-tsv tests/organelle/$g.orfs.tsv \
      --min-aa 100 --table 11 --starts ATG
done

# 3. editing check (plant mito)
python -I editing_check.py --orf-tsv tests/organelle/mito1.orfs.tsv \
    --fasta tests/organelle/mito1.fna --table 1 --out tests/organelle/mito1.editing.tsv

# 4. QC gate
bash run_qc.sh --orfs tests/organelle/run_plastid/orfs.tsv \
    --fasta tests/organelle/plastome1.fna --table 11 --min-aa 100 \
    --outdir tests/organelle/run_plastid/qc
```
