<!-- source: https://pmc.ncbi.nlm.nih.gov/articles/PMC12596537/#2
     engine: deepseek
     fetched: 2026-11-18T05:50:09+00:00 -->

The complementary-strand DNA (cDNA) synthesis reaction was carried out using the two-step SuperScript IV reverse transcription (RT) system (Invitrogen). First-strand synthesis was primed with random primers and a universal virus-specific primer, PVBV-3C (Table 1), corresponding to the terminal 14 ribonucleotides at the 3′-terminal end of viral RNA genome segments. The reverse transcription-polymerase chain reaction (RT-PCR) amplification was carried out using the primer pair, PVBV-RNA3_433F/1111R (Table 1), designed to amplify a 679-base pair (bp) fragment of the nucleocapsid (NP) gene. Reactions were carried out in a final volume of 25.0 µl, containing REDTaq® ReadyMix™ (Sigma-Aldrich, St. Louis, MO), 0.4 µM of each primer, 2.0 µl cDNA template, and molecular biology grade water. Cycling conditions were initial denaturation: 95 °C for 2 min followed by denaturation at 95 °C for 30 s, annealing at 59 °C for 30 s, and extension at 72 °C for 50 s, and a final extension of 72 °C for 10 min. The appropriate expected sized of the PCR product was confirmed by electrophoresis on a 1 % agarose gel in Tris-acetate-EDTA (TAE) buffer, pH 8.0 containing 1X GelRed (Biotium, Fremont, CA), and photographed using the Molecular Imager Gel Doc System (BioRad, Hercules, CA). Amplicons of the expected size were ligated into the pGEM®-T Easy plasmid vector (Promega Corp., Madison, WI) and transformed into chemically-competent Escherichia coli strain DH5α cells. Individual colonies containing plasmids bearing the expected size insert were identified by colony PCR amplification (Bergkessel and Guthrie, 2013). Plasmids containing the cloned inserts were subjected to bidirectional DNA (Sanger) sequencing (Eaton Bioscience; https://www.etonbio.com/sequencing/dna_sequencing_services.php).

#### Table 1.

Primer name | Purpose | Primer sequence* | Amplicon size (bp)⁎⁎ | Tm ( °C)⁎⁎⁎ | Reference 
---|---|---|---|---|---
PVBV-3C | cDNA synthesis | CTCAGCAGTAGTGTACTCCC | – | – | Zheng et al. 2016@ 
RNA3_433F | RNA3 fragment | AYTCTCCWGTCTTCTCTTCATCA | 679 | 59 | This study 
RNA3_1111R | GTCCGTAGCATTGACTGTGA 
PVBV-R2–1F | RNA2 segment | AGTAGTGATCTCCCCAAAACAACC | 2114 | 58 | This study 
PVBV-R2–2114R | AGTAGTGTGCTCCCCTAAACAACAAC 
PVBV-R3–1F | RNA3 segment | AGTAGTGATCTCCCAAATCAACATC | 1367 | 56 | This study 
PVBV-R3–1367R | AGTAGTGTACTCCCAAATCAAACAAC 
PVBV-R4–1F | RNA4 segment | AGTAGTGATCTCCCTTTAACAAC | 1494 | 56 | This study 
PVBV-R4–1497R | AGTAGTGTACTCCCTTTATCAACTATTC 
PVBV-R5–1F | RNA5 segment | AGTAGTGATCTCCCATCAACAGC | 1094 | 57 | This study 
PVBV-R5–997R | AGTAGTGTACTCCCATCACAACTAAAC 

⁎

Underlined nucleotides are not of viral origin.

⁎⁎

bp: base pairs.

⁎⁎⁎

Tm: annealing temperature.

@

PVBV-3C: complementary to 3′ terminal end of PVBV genomic RNAs.

### 2.5. Illumina RNA sequencing

The purified total RNA samples were submitted to Novogene Corp., Sacramento, CA, or to the Arizona Genetics Core, Tucson, AZ for high-throughput sequencing (HTS) with the Illumina® HiSeq 2500 or NovaSeq 6000 platform. Following ribosomal RNA depletion, the cDNA libraries were prepared using their standard protocol and sequenced to obtain 150-bp pair-end reads. The quality of raw reads was analyzed using FastQC, available at https://www.bioinformatics.babraham.ac.uk/projects/fastqc/, and reads were trimmed using BBDuk (Department of Energy, Joint Genome Institute, Berkeley, CA). The total number of reads pre- and post-trimming were determined using an in-house script and de novo assembled with rnaviralSPAdes software, implemented in SPAdes ver 3.15.4 (Prjibelski et al., 2020). Virus-specific de novo assembled contigs were binned (Johansen et al., 2022) and initial emaravirus identification was carried out using BLASTn (Altschul et al., 1990) to query the non-redundant NCBI virus Refseq database, available at https://ftp.ncbi.nlm.nih.gov/refseq/release/viral/. Contigs were assembled on the High-Performance Computing (HPC) cluster in the Research Data Center (RDC) at The University of Arizona.

### 2.6. Amplification and sequencing of full-length palo verde broom virus genome RNA segments

For PVBV isolates that yielded an incomplete sequence for one or more RNA segments, when available, the respective genome segments were RT-PCR amplified, cloned, and sequenced from total RNA used for the corresponding RNAseq analysis. When the RNA had been depleted, total RNA was isolated from leaf samples collected from the same tree, and used as the source for RT-PCR amplification. The first-strand cDNA was synthesized, as described above, followed by incubation with ribonuclease H (RNAse H; New England Biolabs), according to the manufacturer’s instructions. The RT-PCR amplification was carried out using primers (Table 1) designed to anneal to the 5′- and 3′- terminal ends of each RNA genome segment and LongAmp® Hot Start Taq 2X Master Mix (New England Biolabs), according to manufacturer’s instructions. Amplicons of the expected size ∼2.1-kbp (RNA2), ∼1.3-kbp (RNA3), ∼1.5-kbp (RNA4), and ∼1.0 (RNA5) DNA fragment were analyzed on a 1 % agarose gel by electrophoresis in 1X TAE buffer, pH 8.0. The band corresponding to each amplicon was excised from the gel using a sterile razor blade (VWR, Radnor, PA) and gel-purified using Wizard® SV Gel and PCR Clean-Up System (Promega Corp., Madison, WI). The purified amplicons were ligated into the pCR™4-Topo® TA plasmid vector (Invitrogen) and transformed into chemically-competent strain DH5α E. coli cells. Plasmid DNA was isolated using Qiagen Plasmid Purification System (Germantown, MD). The plasmids containing cloned inserts were submitted for whole plasmid DNA sequencing using the Oxford Nanopore Technologies nanopore platform (Plasmidsaurus, Louisville, KY; https://plasmidsaurus.com/).

### 2.7. Annotation of palo verde broom virus genomes

Emaravirus coding regions, or predicted open reading frames (ORFs), were identified using Open Reading Frame Finder (ORFfinder) [https://www.ncbi.nlm.nih.gov/orffinder/]. The five genomic segments, ORFs RNA1-RNA5, for the isolates determined here (n = 19) sequences available in the GenBank database (n = 5; Table 2) were concatenated and analyzed, per below. For isolates found to have two RNA1, RNA2, or RNA5 genome segments (Table 2), all of the predicted ORFs for each isolate were concatenated and aligned to identify the genome segment that shared the greatest homology with and the five apparently cognate RNA genome segments. Sequences of the individual RNA segments and concatenated RNA segments (complete genome) were aligned using Muscle (Edgar, 2004) implemented in Geneious Prime (GraphPad Software LLC, Boston, MA).

#### Table 2.

GenBank accession⁎⁎ | Isolate | Host (common name) | Duplicate copy(ies) | RNA1 | RNA2 | RNA3 | RNA4 | RNA5 
---|---|---|---|---|---|---|---|---
MF766024 | P3 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
MF766025 | P4 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
MF766026 | P5 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
MF766027 | P8 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
MF766028 | P9 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943489 | 19.73–11 (BPV1) | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943491 | 19.134–3 (BPV4) | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943492 | 21.101–2 | Parkinsonia aculeata (Mexican palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943493 | 21.101–4 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943494 | 21.101–6A | Parkinsonia florida (blue palo verde) | Yes (RNA2) | 1 | 2A | 3 | 4 | 5 
PV943494 | 21.101–6B | 1 | 2B | 3 | 4 | 5 
PV943495 | 21.131–1A | Parkinsonia florida (blue palo verde) | Yes (RNA1) | 1A | 2 | 3 | 4 | 5 
PV943496 | 21.131–1B | 1B | 2 | 3 | 4 | 5 
PV943499 | 23.27–1A | Parkinsonia aculeata (Mexican palo verde) | Yes (genome) | 1A | 2A | 3A | 4A | 5A 
PV943500 | 23.27–1B | 1B | 2B | 3B | 4B | 5B 
PV943501 | 23.27–2A | Parkinsonia florida (blue palo verde) | Yes (RNA1) | 1A | 2 | 3 | 4 | 5 
PV943502 | 23.27–2B | 1B | 2 | 3 | 4 | 5 
PV943503 | 23.27–4A | Parkinsonia florida (blue palo verde) | Yes (genome) | 1A | 2A | 3A | 4A | 5A 
PV943504 | 23.27–4B | 1B | 2B | 3B | 4B | 5B 
PV943505 | 23.27–5 | Parkinsonia praecox (Sonoran palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943507 | 23.27–11 | Parkinsonia microphylla (foothills palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943508 | 23.27–13 | Parkinsonia microphylla (foothills palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943509 | 23.27–22 | Parkinsonia florida (blue palo verde) | No | 1 | 2 | 3 | 4 | 5 
PV943510 | 23.27–42 | Parkinsonia aculeata (Mexican palo verde) | No | 1 | 2 | 3 | 4 | 5 

⁎

For isolates that have duplicate copies of an RNA segment, the individual sequences were concatenated to the remaining ORFs thus creating two scenarios for the full-length genomes (cf. segments in bold font).

⁎⁎

The GenBank accession numbers listed in Table 2 are for RNA1. The accession numbers for RNA2-RNA5 of isolates P3-P9 are, RNA2: MF766029–33; RNA3: MF766034–38; RNA4: MF766039–43; RNA5: OM250026–30. For the accession numbers of RNA2-RNA5 for other isolates, check Table S1B.

### 2.8. Pairwise distance analysis and similarity plots

The sequence demarcation tool (SDT) v1.2 (Muhire et al., 2014) was used to calculate the PVBV nucleotide and amino acid pairwise distances and color-coded heatmaps for the individual and concatenated RNA1–5 genome segments, respectively.

The similarity plots were based on genetic divergence estimates of individual and concatenated RNA1–5 segments using SimPlot (Lole et al., 1999) and Kimura 2-parameter model with sliding window size of 200-bp, a step size of 20-bp, and GapStrip.

### 2.9. Phylogenetic and network analysis

A Bayesian phylogenetic tree was reconstructed for the individual and concatenated RNA genome segments using MrBayes v3.2.7a (Ronquist et al., 2012). The best-fitting evolutionary model was identified as the General Time Reversible (GTR) model with invariable sites and among-sites rate variation with gamma distribution (GTR+I + G) in PAUP (Wilgenbusch and Swofford, 2003). The Bayesian analysis consisted of two replicates with two chains each for 100 million generations, run on the UA HPC cluster, Research Data Center, The University of Arizona. The tree was drawn with FigTree v1.4.4 (https://github.com/rambaut/figtree/releases), and final editing was carried out using Adobe® Illustrator 2019.

The SplitsTree4 program version 4.14.6 (Huson and Bryant, 2006) was used to evaluate the tree structure for individual and concatenated PVBV RNA1–5 genome segments, in relation to reference emaraviruses, using a non-evolutionary approach that implements the neighbor-net algorithm (Bryant and Moulton, 2004). The evolutionary distances were inferred using Uncorrected_P and the network was drawn using the EqualAngle option. The reticulated network tree option was selected instead of a single bifurcated network tree to reveal contrasting phylogenetic signals and predicted recombination events. The resultant predicted events were substantiated using the pairwise homoplasy index (PHI; Φw) test statistic (Bruen et al., 2006).

### 2.10. Predicted intraspecific recombination

Analysis of PVBV RNA1–5 genome segments for predicted recombination was carried out using seven algorithms, RDP, GENECONV, BootScan, MaxChi, Chimaera, SiScan, and 3Seq methods, implemented in RDP 4.0 (Martin et al., 2015). The default settings were used, except for the general recombination detection options, in which ‘sequences’ were set to linear and the P-value threshold was set at P < 0.05 with a Bonferroni correction. The predicted recombination events were considered robust e.g. statistically significant (P < 0.05), when one or more event, defined by the breakpoints, was predicted by at least five of the seven algorithms.

### 2.11. Genetic structure and selection

The population genetic analysis was carried out for the PVBV RNA1–5 segments using DnaSP v.6.10 (Rozas et al., 2017) to estimate the following parameters: number of haplotypes (h), haplotype diversity (Hd), number of segregating sites (S), total number of mutations (ƞ), average number of nucleotide differences (K), nucleotide diversity (π), synonymous sites (dS), non-synonymous sites (dN), and ratio of non-synonymous sites to synonymous sites (dN/dS).

