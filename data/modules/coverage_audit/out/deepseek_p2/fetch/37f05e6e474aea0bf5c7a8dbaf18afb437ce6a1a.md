<!-- source: https://pmc.ncbi.nlm.nih.gov/articles/PMC11427506/pdf/705_2024_Article_6132.pdf#1#3#1
     engine: deepseek
     fetched: 2026-11-18T05:53:50+00:00 -->

Archives of Virology (2024) 169:210
https://doi.org/10.1007/s00705-024-06132-1

BRIEF REPORT

Genomic characterization of novel viruses associated with Olea europaea L. in South Africa

David A. Read\(^1\) • Gerhard Pietersen\(^2\) • Bernard Slippers\(^1\) • Emma Steenkamp\(^1\)

Received: 7 June 2024 / Accepted: 30 August 2024 / Published online: 27 September 2024  
© The Author(s) 2024

Abstract  
South Africa has a small but growing olive industry. Until now, no virological research has been carried out on this crop locally. Seventeen samples were collected from various olive cultivars from a single producer in the Stellenbosch growing area of South Africa. RNAseq was performed on total RNA, and the compositions of the metavirones were determined. Olive leaf yellowing-associated virus was detected for the first time in South Africa, as well as four novel viruses from the family Closteroviridae and one each from the families Tymoviridae and Solemoviridae.

The cultivation of olive (Olea europaea L.) for both table olives and oil has been an integral part of culture and agriculture in the Mediterranean basin for millennia, with orchards from Spain, Italy, and Greece spanning ca. 4.5 million hectares. Comparatively, South Africa’s industry has a far shorter history and comprises only ca. 2,400 hectares used for olive cultivation. The origins of the South African industry can be traced back to the early years of the 20th century, through the efforts of Ferdinando Costa, an agriculturalist from Genoa. Planting material was propagated from scion material imported from Italy, with native O. europaea subsp. cuspidata (wild olive) being used as rootstock material [28].

Sixteen viruses from various families have been reported in olive [1, 2]. These include olive latent virus 1, olive mild mosaic virus, tobacco necrosis virus D (Tombusviridae), cucumber mosaic virus, olive latent virus 2 (Bromoviridae), arabis mosaic virus, cherry leaf roll virus, olive latent ringspot virus, strawberry latent ringspot virus (Secoviridae), tobacco mosaic virus (Virgaviridae), olive latent virus 3 (OLV-3) (Tymoviridae), olive virus T (Betaflexiviridae), olive leaf yellowing associated virus (OLYaV) (Closteroviridae), olive yellow motting and decline associated virus, and olive semilatent virus (unassigned) [1]. Another study reported that olive plants can also be infected by Olea europaea geminiovirus (Geminiviridae) [2]. Nevertheless, when compared with other woody Mediterranean fruit crops such as grapevine and citrus, the viruses of olives are still poorly understood. Even in Spain, the largest producer of olive products, information regarding viruses infecting the crop has been described as scarce [3]. In South Africa, no previous studies have been performed on the viruses of olive.

During January 2022, samples were collected from 17 individual olive trees in commercial orchards in Stellenbosch, South Africa. Total RNA was isolated from detached petioles, using the method of White et al. [4]. RNA quality control was performed using NanoDrop (Thermo Scientific, Wilmington, DE, USA) spectrophotometry. RNAtag-seq libraries were prepared as described before [5] and sequenced using an Illumina NextSeq 2000 sequencer (Illumina, San Diego, CA, USA) at the University of Leeds NGS facility, Leeds, United Kingdom.

Sequence reads were demultiplexed into individual datasets using the Je suite [6] and trimmed for quality (quality limit=0.05) and adapter content (Illumina universal and RNAtag-seq adapters: 5’AGATCGGAAGAG and 5’TACACGACGCTCTTCCGATCTNNNNNNT, respectively; see Supplementary Table S1 for the number of reads associated with each dataset, and NCBI SRA BioProject number PRJNA852409 for the trimmed sequence reads).

Communicated by Ioannis E. Tzanetakis

✔ David A. Read  
david.read@fabi.up.ac.za

1 Department of Biochemistry, Genetics and Microbiology, Forestry and Agricultural Biotechnology Institute (FABI), University of Pretoria, Pretoria, South Africa  
2 Patho Solutions, Olifantskop Road, Wellington 7655, South Africa  

Springer

210 Page 2 of 7 D. A. Read et al.

Each dataset is representative of the individual plant that was sampled. Reads were assembled using SPAdes 3.14.0 [7], using the meta option [8]. Virus and virus-like contigs were identified using BLASTn and BLASTx [9] searches against the NCBI's virus refseq database and the viral fraction of its nonredundant database, respectively. Only contigs showing similarity to plant-associated viruses were retained for further analysis. Phylogenetic analysis was performed using the amino acid (aa) sequences of the heat shock protein 70 homolog (HSP70) for closteroviruses and the RNA-dependent RNA polymerase gene for both tymoviruses and solemoviruses. These genes have been used in previous studies for comparison of related viruses [10–12]. Together with selected references from NCBI GenBank, the three aa datasets were aligned using Clustal Omega [13]. The alignments were then subjected to maximum-likelihood phylogenetic analysis in MEGA X [14], using the best-fit substitution models. The latter included the Le Gascuel (LG) substitution model [15] with empirical base frequencies (F), a proportion of invariant sites (I), and gamma distribution to account for among-site rate variation (G) for the closteroviruses, and for the solemoviruses, the Whelan and Goldman (WAG) [16] model with G, I, and F, and for the tymoviruses, the rtREV [17] model with G, I, and F. Branch support was estimated using 1000 bootstrap replicates and the same model parameters. The positions of open reading frames were predicted using NCBI open reading frame (ORF) finder [18]. Average amino acid identity (AAI) values were determined using the Envenomics AAI tool [19].

The presence of each virus was confirmed using a two-step RT-PCR assay with M-MuLV reverse transcriptase and OneTaq 2X Master Mix (New England Biolabs, Ipswich, MA, USA) according to the manufacturer's instructions. All resulting amplicons were sequenced in both directions by the Sanger method at the DNA Sanger sequencing facility, University of Pretoria, Pretoria, South Africa. The 5'- and 3'-terminal nucleotides of all detected viruses except for OLYaV were determined using a 5' RACE System for Rapid Amplification of cDNA Ends, version 2.0 (Invitrogen, Carlsbad, CA, USA) and a 3' RACE System for Rapid Amplification of cDNA Ends (Invitrogen, Carlsbad, CA, USA), respectively. A single representative sample for each novel virus was selected for both 5' and 3' RACE, and amplicons were sequenced in one direction using either the GSP2 or GSP primer (see Supplementary Table S2 for details regarding the RT-PCR and RACE primer sequences and the representative samples used for RACE). Genome sequences that included RACE data were considered complete and were used as exemplar genomes for comparisons. Contigs for each respective virus were aligned with the exemplar, and sequences extending beyond the confirmed 5' and 3' termini of the exemplar were considered to be assembly artefacts and were trimmed. Except where noted otherwise, the contigs of all variants appeared to be complete. The variant representing the exemplar for each virus is underlined under each of the subheadings below.

Six putatively novel viruses were detected in olive tissues in this study (Supplementary Table S3, Fig. 1). Of these, four apparently belonged to three genera in the family Closteroviridae (Velarivirus, Ampelovirus, and Olivavirus) and one each belonged to the family Tymoviridae (genus Marafivirus) and the family Solemoviridae (genus Sobemovirus). The HSP70 gene product of putative closteroviruses showed >25% amino acid sequence divergence when compared with the cognate gene product of the most closely related known virus. This suggests that, except for OLYaV, the closteroviruses found in this study are new [20]. The NCBI GenBank numbers for each of the viral genomes described in this study, together with their average coverage values, are listed in Supplementary Table S4.

# Velarivirus

A novel velarivirus, tentatively named "olive virus V" (OIVV), was associated with metavirones derived from four cultivars, namely Coratina, Mission, Frantoio, and Kalamata, representing 14 metavirones (22–0038, 22–0039, 22–0040, 22–0041, 22–0042, 22–0043, 22–0044, 22–0046, 22–0047, 22–0049, 22–0051, 22–0052, 22–0053, and 22–0054. This virus has a genome length between 17,035 and 17,036 nt with a modal length of 17,035 nt. The OIVV genome sequence obtained from sample 22–0054 appears to be incomplete, with a length of 16,173 nt. Putative gene products share between 22–63% AAI with cordyline virus 1, grapevine leafroll-associated virus 7 (GLRaV-7), and agapanthus velarivirus (AgVV) (Supplementary Table S3), and this was supported by the closterovirus HSP70 phylogeny (Fig. 2; Supplementary Fig. S1). The population of OIVV in the samples appears to be highly homogenous, with >99.7% nucleotide sequence identity for all variants. The genome organisation appears to be most like that of GLRaV-7 [21]. The predicted products, denoted as p10, p26, and p23, did not share significant sequence similarity with any currently known proteins in the databases. Generally, the capacity of velariviruses to induce disease symptoms has been difficult to quantify. For example, cordyline viruses have been associated with both disease and seemingly latent infections [22]. On the other hand, little cherry virus 1 has been consistently associated with little cherry disease, although this appears to be in synergism with another closterovirus, little cherry virus 2 [23].

Genomic characterization of novel viruses associated with Olea europaea L. in South Africa Page 3 of 7  210

0    5    10    15    20    25 kb

\[\begin{array}{cccccc}
\text{S'UTR} & \text{ORF1b} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{GPm} & \text{p24} & \text{p39} \text{ \$UTR} & \text{Olive virus A (OIVA)} \\
& \text{ORF1a} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{GPm} & \text{p29} & \text{p17} & \text{21,087nt} \\
\text{S'UTR} & \text{ORF1b} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{GPm} & \text{p24} & \text{2'UTR} & \text{Olive virus V (OIVV)} \\
& \text{ORF1a} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{P8} & \text{p10} & \text{Olive virus O (OIVO)} \\
\text{S'UTR} & \text{ORF1a} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{P28} & \text{p10} & \text{Olive virus P (OIVP)} \\
& \text{ORF1a} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{P28} & \text{p17} & \text{3'UTR} & \text{16,591nt} \\
\end{array}\]

\[\begin{array}{cccccc}
\text{S'UTR} & \text{ORF1a} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{P8} & \text{p10} & \text{Olive virus M (OIVM)} \\
& \text{ORF1b} & \text{RdRp} & \text{HSP70h} & \text{CP} & \text{P28} & \text{p17} & \text{4'UTR} & \text{5'kb} \\
\end{array}\]

Fig. 1 Genome organisation of novel olive-associated viruses. PRO, protease; MTR, methyltransferase; HEL, helicase; RdRP, RNA-dependent RNA polymerase; HSP70h, heat shock protein 70 homo-

**Ampelo-like virus**

Four metavirones derived from samples 22–0040, 22–0046, 22–0047, and 22–0052 contained a novel virus with features similar to those of members of the genus Ampelo-virus (Supplementary Table S3). This virus has been provisionally named "olive virus A" (OIVA). The genome lengths vary between 21,057 (two variants) and 21,087 nt (two variants). The highest amino acid sequence similarity was found with grapevine leafroll associated virus 1, pistachio ampelovirus A (PAVA), citrus associated ampelovirus, and citrus associated ampelovirus 2, with 23–57% identity. This is supported by the phylogeny of the HSP70 gene (Fig. 2, Supplementary Fig. S1). Average nucleotide identity (ANI) values varied between 92 and 99.8% between OIVA genomes. The phylogeny (Fig. 2; Supplementary Fig. S1) shows that OIVA groups most closely with PAVA. Variants of citrus tristez Virus have long been considered to have the largest unsegmented plant RNA genomes, at 19,302 nt. The genome of OIVA exceeds this by at least 1,755nt.

In addition to its exceptional genome length, OIVA is also remarkable in terms of sequence divergence and the presence of at least four putative genes with no known homologs. These characteristics seem to point to a highly divergent lineage within the family Closteroviridae. However, the homology of the genes from the replicase through to the capsid proteins to other extant ampeloviruses suggests that OIVA belongs to the genus Ampelovirus. When considering the genes beyond those of the capsid proteins, closteroviruses show a staggering variation in number, function, and origin, with little to no similarity to known proteins [24].

210 Page 4 of 7

Fig. 2 Abridged maximum likelihood trees illustrating the phylogenetic relationships between the novel (indicated by circles) (a) closteroviruses (heat shock protein 70 homolog), (b) sobemovirus (RNA-dependent RNA polymerase (RdRP), ORF2a) and (c) marafivirus (RdRP) with selected references from GenBank. The number of variants representing each virus from this study is shown in brackets

(a)

\[\begin{array}{cc}
 & \text{MT809205 Olive leaf yellowing-associated virus} \\
\text{100} & \text{Olive leaf yellowing-associated virus (14)} \\
\text{97} & \text{Olive virus D (5)} \\
\text{66} & \text{NO 035453 Actinidia virus 1} \\
\text{68} & \text{JX513891 Grapevine leafroll-associated virus 2} \\
\text{100} & \text{U16304 Citrus tristeza virus} \\
\text{96} & \text{NO 018519 Blueberry virus A} \\
\text{100} & \text{K8248496A Area palm velarivirus 1} \\
