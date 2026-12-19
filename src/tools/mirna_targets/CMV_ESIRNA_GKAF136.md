# CMV esiRNA example (NAR 2025, gkaf136)

Source: Knoblich et al., *Nucleic Acids Research* 53(5):gkaf136 (2025), DOI [10.1093/nar/gkaf136](https://doi.org/10.1093/nar/gkaf136), Tables 1–2 (CC BY 4.0). These are **virus-derived functional siRNAs (esiRNAs)**, not host miRNAs.

## Audit summary

- Records: **46** (RNA2 26, RNA3 20; AGO1 20, AGO2 26)
- esiRNA candidates: **34**; non-candidates: 12
- edsRNA components: **6** (siR359, siR1172, siR1489, siR380, siR1020, siR2041)
- Symptom-free data: 16 records; mean 44.31%; 100% in 2 records
- Coordinate validation: 46/46 guide strands and 46/46 passenger strands map exactly; reference windows carry a constant -1-nt offset vs the paper's numbering (consistent with one extra 5′ nucleotide in the paper's T7 transcript) and passenger strands are shifted +2 nt (2-nt 3′ overhang)
- Local plant miRNA library: 80,783 records / 29,057 unique sequences; **exact matches: 0** (0 full-length, 0 21-nt window); nearest Hamming distance 4–8 (all 21-nt windows, both strands)
- PAmiRDB CMV genomic edges cross-checked: 146; exact 21-nt site overlaps: 0; 7-mer seed overlaps: 38

## Table

| siRNA | RNA | Position | Guide (5'→3') | Passenger (5'→3') | AGO | Cleavage % | Symptom-free % | Candidate | edsRNA |
|---|---|---|---|---|---|---|---|---|---|
| siR149 | RNA2 | 149 | UCGACACCGUAACUGCCGUUC | ACGGCAGUUACGGUGUCGACA | AGO1 | 63.0 | ND | yes |  |
| siR186 | RNA2 | 186 | UUGCUCAGAUCGCAAACGUUC | ACGUUUGCGAUCUGAGCAACG | AGO1 | 37.0 | ND | yes |  |
| siR359 | RNA2 | 359 | UCAGAUUUUUCAAGGUAAUCU | AUUACCUUGAAAAAUCUGAUG | AGO1 | 90.0 | 93.0 | yes | yes |
| siR1172 | RNA2 | 1172 | UUACGUUUCUUAAUUGCUGUA | CAGCAAUUAAGAAACGUAAUG | AGO1 | 96.0 | 100.0 | yes | yes |
| siR1489 | RNA2 | 1489 | UACUCUUCUUAUGAUACGUUA | ACGUAUCAUAAGAAGAGUAUA | AGO1 | 96.0 | 93.0 | yes | yes |
| siR1613 | RNA2 | 1613 | UUGACAUCAAAUCCUGCCAUC | UGGCAGGAUUUGAUGUCAAGA | AGO1 | 94.0 | ND | yes |  |
| siR1844 | RNA2 | 1844 | GUAUUGCCAAAAUAAGUGAGU | UCACUUAUUUUGGCAAUACCA | AGO1 | 7.0 | 0.0 | no |  |
| siR1982 | RNA2 | 1982 | UUGAAAAGAGUUGUGAAUUUA | AAUUCACAACUCUUUUCAACA | AGO1 | 84.0 | ND | yes |  |
| siR2441 | RNA2 | 2441 | UUGCACCUACGUUCAAUUCCA | GAAUUGAACGUAGGUGCAAUG | AGO1 | 75.0 | ND | yes |  |
| siR2562 | RNA2 | 2562 | UUUGAACGCGCUCUCUCGCUG | GCGAGAGAGCGCGUUCAAAUC | AGO1 | 72.0 | ND | yes |  |
| siR2727 | RNA2 | 2727 | UUACCGGCGAACCAAUCUGUA | CAGAUUGGUUCGCCGGUAACG | AGO1 | 72.0 | ND | yes |  |
| siR2740 | RNA2 | 2740 | UUCCGCCCAUUCGUUACCGGC | CGGUAACGAAUGGGCGGAAGG | AGO1 | 13.0 | ND | no |  |
| siR380 | RNA2 | 380 | AAAGCGACAAGGAGCUCAUCA | AUGAGCUCCUUGUCGCUUUUG | AGO2 | 89.0 | 60.0 | yes | yes |
| siR407 | RNA2 | 407 | AUACGCAUGGGUUUGACCAUC | UGGUCAAACCCAUGCGUAUCG | AGO2 | 82.0 | ND | yes |  |
| siR449 | RNA2 | 449 | AUAAAAGAACAUUUAUUAAAC | UUAAUAAAUGUUCUUUUAUUU | AGO2 | 82.0 | ND | yes |  |
| siR540 | RNA2 | 540 | AAUAGCCGCGACCAGGUCUUC | AGACCUGGUCGCGGCUAUUUA | AGO2 | 60.0 | ND | yes |  |
| siR557 | RNA2 | 557 | AAAUCAGAUUUAGUGUAAAUA | UUUACACUAAAUCUGAUUUCU | AGO2 | 64.0 | ND | yes |  |
| siR1020 | RNA2 | 1020 | AUAGUCUGCACUUUCGACGAA | CGUCGAAAGUGCAGACUAUUC | AGO2 | 93.0 | 100.0 | yes | yes |
| siR1054 | RNA2 | 1054 | ACUGUCGAAGUCUAACAUGAU | CAUGUUAGACUUCGACAGUCU | AGO2 | 89.0 | ND | yes |  |
| siR1248 | RNA2 | 1248 | AAUGAAGAAUCUCUCAGCCAC | GGCUGAGAGAUUCUUCAUUUC | AGO2 | 90.0 | ND | yes |  |
| siR2041 | RNA2 | 2041 | AGAGUAAGAACUUCGAACAAA | UGUUCGAAGUUCUUACUCUCU | AGO2 | 87.0 | 60.0 | yes | yes |
| siR2634 | RNA2 | 2634 | ACAUGGCGGCAUGACCCUGUC | CAGGGUCAUGCCGCCAUGUGA | AGO2 | 0.0 | 7.0 | no |  |
| siR2748 | RNA2 | 2748 | AAAGCACCUUCCGCCCAUUCG | AAUGGGCGGAAGGUGCUUUCU | AGO2 | 0.0 | ND | no |  |
| siR2801 | RNA2 | 2801 | ACUCAGCUCCCGCCACAGAAA | UCUGUGGCGGGAGCUGAGUUG | AGO2 | 0.0 | ND | no |  |
| siR2863 | RNA2 | 2863 | AUGGACAACCCGUUCACCACA | UGGUGAACGGGUUGUCCAUCC | AGO2 | 0.0 | ND | no |  |
| siR2955 | RNA2 | 2955 | AAACCUAGGAGAUGGUUUCAA | GAAACCAUCUCCUAGGUUUCU | AGO2 | 0.0 | ND | no |  |
| siR151 | RNA3 | 151 | UUAAAGUCCUACUGGUACCUU | GGUACCAGUAGGACUUUAACU | AGO1 | 31.0 | ND | yes |  |
| siR239 | RNA3 | 239 | UCACACUCAGUAGCCAUUUUC | AAAUGGCUACUGAGUGUGACC | AGO1 | 75.0 | 33.0 | yes |  |
| siR507 | RNA3 | 507 | UAACGAAACGCAUUGCCCAUC | UGGGCAAUGCGUUUCGUUACA | AGO1 | 70.0 | 33.0 | yes |  |
| siR985 | RNA3 | 985 | UUAUAUACUAAUACGCACCAA | GGUGCGUAUUAGUAUAUAAGU | AGO1 | 87.0 | 20.0 | yes |  |
| siR988 | RNA3 | 988 | UACUUAUAUACUAAUACGCAC | GCGUAUUAGUAUAUAAGUAUU | AGO1 | 79.0 | ND | yes |  |
| siR1098 | RNA3 | 1098 | UUACUAAAACCAGAUGUGUUC | ACACAUCUGGUUUUAGUAAGC | AGO1 | 41.0 | ND | yes |  |
| siR2061 | RNA3 | 2061 | UUCUCCACGACUGACCAUUUU | AAUGGUCAGUCGUGGAGAAAU | AGO1 | 16.0 | 17.0 | no |  |
| siR2174 | RNA3 | 2174 | UACCCUGAAACUAGCACGUUG | ACGUGCUAGUUUCAGGGUACG | AGO1 | 16.0 | ND | no |  |
| siR35 | RNA3 | 35 | ACACACACACGCACACACACA | UGUGUGUGCGUGUGUGUGUGU | AGO2 | 44.0 | ND | yes |  |
| siR358 | RNA3 | 358 | AUUCACCAACAUCAUAUCCAG | GGAUAUGAUGUUGGUGAAUUA | AGO2 | 67.0 | ND | yes |  |
| siR478 | RNA3 | 478 | AUAACUCCUUGUCGCCCAGAU | CUGGGCGACAAGGAGUUAUCU | AGO2 | 63.0 | ND | yes |  |
| siR496 | RNA3 | 496 | AUUGCCCAUCUAUGGGAGAUA | UCUCCCAUAGAUGGGCAAUGC | AGO2 | 77.0 | ND | yes |  |
| siR592 | RNA3 | 592 | AACACCGCUUACGAUUCCCAA | GGGAAUCGUAAGCGGUGUUUU | AGO2 | 86.0 | ND | yes |  |
| siR593 | RNA3 | 593 | AAACACCGCUUACGAUUCCCA | GGAAUCGUAAGCGGUGUUUUG | AGO2 | 90.0 | 33.0 | yes |  |
| siR733 | RNA3 | 733 | AAGGCAGUACUAGAGUCUUCC | AAGACUCUAGUACUGCCUUUC | AGO2 | 78.0 | ND | yes |  |
| siR1019 | RNA3 | 1019 | AUAGAUAUAGUAUUAUGUACA | UACAUAAUACUAUAUCUAUAG | AGO2 | 88.0 | 53.0 | yes |  |
| siR1132 | RNA3 | 1132 | AAGAGGAAUUGAACCUCAAAA | UUGAGGUUCAAUUCCUCUUAC | AGO2 | 20.0 | 0.0 | no |  |
| siR1394 | RNA3 | 1394 | AACGUCUUAUUAAGUCGCGAA | CGCGACUUAAUAAGACGUUAG | AGO2 | 24.0 | ND | no |  |
| siR1569 | RNA3 | 1569 | AACAAGCUUCUUAUCAUAUUC | AUAUGAUAAGAAGCUUGUUUC | AGO2 | 74.0 | 7.0 | yes |  |
| siR2099 | RNA3 | 2099 | AAGGCGCCUCAGAGAUUUGUA | CAAAUCUCUGAGGCGCCUUUG | AGO2 | 15.0 | ND | no |  |

## Interpretation

- The local plant miRNA library contains **no exact guide or passenger sequence**, whether counted as full-length library records or as 21-nt windows on either strand. These esiRNAs are therefore curated as a separate antiviral-sRNA layer rather than added to the miRNA library.
- Coordinates were re-derived from the paper's naming convention and verified against NC_002035.1 (RNA2) and NC_001440.1 (RNA3); all 46 guide strands map exactly, with a constant -1-nt offset between the paper's numbering and the NCBI accessions. Passenger strands map to the same windows shifted +2 nt, consistent with 2-nt 3′ overhangs.
- The cross-reference with PAmiRDB predictions is sequence-level only: the prediction file uses other CMV isolates, so no coordinate transfer to strain Fny is implied.
- Cleavage percentages are in vitro slicer-assay values from the paper; symptom-free percentages are plant-protection readouts. Both are experimental data, but from the paper's assay conditions, not from this database.

## Exports

- `data/cmv_esirna_gkaf136_guides.fa` — 46 guide strands (RNA alphabet) with paper/reference coordinates, AGO arm and edsRNA flags in the headers.
- `data/cmv_esirna_gkaf136_targets.bed` — 21-nt target windows on NC_002035.1 / NC_001440.1 (0-based BED coordinates), score = slicer cleavage %.

## Engine check before the fix (2026-11-16)

A direct `run_consensus_prediction()` call on siR149 vs the positive-strand NC_002035.1 sequence returned no hit. `align_mirna_to_target()` recovered only a gapped, score-63 alignment at 230–248 instead of the perfect 21-nt site at 128–148. Passing the reverse of the reference (`ref[::-1]`, the 3′→5′ orientation the DP expects) recovers the exact 21/21 site at reversed coordinates 2902–2923 with score 105. This was not limited to the example: a scan of the 11,006 pre-fix stored alignments classified 10,988 as same-sense (parallel) and 18 as antiparallel by substring test, with the remainder empty/no-match. The energy layer also folded `aln_b` as if it were 5′→3′; the perfect siR149 duplex received MFE −12.6, versus −40.2 when the target string is reversed, so the energy ≤ −20 gate rejected a perfect 21-mer. Those pre-fix predictions were replaced by the rerun below.

## Post-fix rerun (2026-11-17)

- `alignment.py` now accepts the target in 5′→3′, reverses it internally for the DP, maps `target_start`/`target_end` back to the original strand, and reverses `aln_b` before ViennaRNA folding.
- `src/tools/pamirdb/scripts/test_alignment_orientation.py`: perfect 21-mer score 105, MFE −40.2, `passes_filters=True`; poly-A negative control rejected. The test passes locally and on 246.
- 246 full rerun: 5,370,752 host-filtered pairs, **218,466 predictions** (MEDIUM 153,170; LOW+ 65,296), 178 minutes with 64 workers.
- New alignment audit: **218,453 / 218,466 antiparallel**, 13 no-match (all 13 reference windows contain IUPAC ambiguity codes), **0 same-sense**.
- Old vs new pair set: 1,083 retained at the same site, 2,015 moved, 7,908 lost, 215,368 new-only.
- Annotation: within_cds 100,895; overlap_cds 1,345; within_ncr 1,663; overlap_ncr 127; intergenic 31,646; no_annotation 82,790.
- Core high-confidence view: **14,314 edges** (MEDIUM + 7/7 WC seed + ≤1 mismatch + identity ≥80% + MFE ≤−25 + gaps ≤4 + cover ≥90). The page loads this 7.7 MB subset; the full 218,466-edge set remains available through `/api/v1/mirna/edges`.
- Rebuilt `data/site/mirna_target_index.json` (full, 94 MB), `mirna_target_index_core.json` (7.7 MB), `mirna_host_chain.json` (6,153 host×virus pairs, 4,017 loops), and verified `/mirna/` and `/api/v1/mirna/*`.
- The full compact index is 94 MB. It is under GitHub's 100 MB hard limit but above the recommended 50 MB; use LFS or deploy-time compression before committing if size matters.
