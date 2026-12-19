# PVDP dataset reference

Generated from the PVDP catalog (version 1.0) on 2026-12-07. Regenerate with `python scripts/gen_reference.py --base <url>` after registry changes.

Conventions:

- **pagination**: page (1-based), page_size (default 50, max 1000); meta.total gives full count
- **filtering**: exact match via ?column=value (canonical column names from each dataset listing)
- **search**: ?q= fuzzy search over the dataset search columns
- **sorting**: ?sort=column&order=asc|desc
- **fields**: ?fields=col1,col2 subsets columns; ?exclude=col1 drops columns
- **cors**: enabled for all origins on GET
- **rate_limit**: nginx: 120 req/min per IP (HTTP 429 beyond)

Dataset ids are `module.name`; use them with `dataset_query()` or `GET /api/v1/<module>/<name>`.

## reference — Reference sequences (GenBank, curated ref, clusters)

8 dataset(s), 0 document endpoint(s).

### `reference.sequences`

- endpoint: `/api/v1/reference/sequences`
- detail: `/api/v1/reference/sequences/{accession}`
- description: All plant-virus GenBank sequence records with taxonomy, host and metadata (main table; 213,112 in the 2026-11-12 frozen snapshot).
- rows: 213112
- primary key: `Accession`
- filters (`?column=value`): `Family`, `Species_NCBI`, `Species_ICTV`, `Host`, `Molecule_type`, `Sequence_Type`, `Segment`, `Nuc_Completeness`, `NCBI_Status`, `Segment_std`
- search (`?q=`): `Accession`, `Species_NCBI`, `GenBank_Title`, `Host`
- columns: `Accession`, `Taxid`, `Species_NCBI`, `Species_ICTV`, `Family`, `Segment`, `Topology`, `Molecule_type`, `Molecule_Type2`, `Sequence_Type`, `Length`, `Nuc_Completeness`, `Nuc_Completeness_Old`, `GenBank_Title`, `Geo_Location`, `USA`, `Host`, `Isolation_Source`, `Collection_Date`, `Release_Date`, `NCBI_Status`, `Segment_std`, `Category`

### `reference.refseqs`

- endpoint: `/api/v1/reference/refseqs`
- detail: `/api/v1/reference/refseqs/{accession}`
- description: 8,787 curated reference-sequence records cross-referenced with ICTV VMR MSL41.
- rows: 8787
- primary key: `Accession`
- filters (`?column=value`): `Species_NCBI`, `Species_ICTV`, `Category`, `Sequence_Type`, `VMR_Species`, `VMR_Family`, `VMR_Genus`, `Segment_std`, `Nuc_Completeness`
- search (`?q=`): `Accession`, `Species_NCBI`, `Virus name(s)`
- columns: `Accession`, `Taxid`, `Species_NCBI`, `Species_ICTV`, `Segment`, `Sequence_Type`, `Category`, `Topology`, `Molecule_type`, `Molecule_Type2`, `Length`, `Nuc_Completeness`, `Nuc_Completeness_Old`, `GenBank_Title`, `Geo_Location`, `USA`, `Host`, `Isolation_Source`, `Collection_Date`, `Release_Date`, `NCBI_Status`, `Virus name(s)`, `VMR_Species`, `VMR_Family`, `VMR_Genus`, `Virus GENBANK accession`, `Genome coverage`, `Segment_std`, `Species_Canonical`, `Species_Canonical_Source`, `Sequence_MD5`, `Duplicate_Group`, `Duplicate_Of`, `Host_Scope`, `Plant_Scope`, `Accession_Versioned`

### `reference.clusters`

- endpoint: `/api/v1/reference/clusters`
- detail: `/api/v1/reference/clusters/{accession}`
- description: 8,465 species-level clustering representative sequences (vsearch 99%).
- rows: 8465
- primary key: `Accession`
- filters (`?column=value`): `Species_NCBI`, `VMR_Family`, `VMR_Genus`
- search (`?q=`): `Accession`, `Species_NCBI`
- columns: `Accession`, `Taxid`, `Species_NCBI`, `Species_ICTV`, `Segment`, `Sequence_Type`, `Category`, `Topology`, `Molecule_type`, `Molecule_Type2`, `Length`, `Nuc_Completeness`, `GenBank_Title`, `Geo_Location`, `USA`, `Host`, `Isolation_Source`, `Collection_Date`, `Release_Date`, `NCBI_Status`, `Virus name(s)`, `VMR_Species`, `VMR_Family`, `VMR_Genus`, `Virus GENBANK accession`, `Genome coverage`

### `reference.complete`

- endpoint: `/api/v1/reference/complete`
- detail: `/api/v1/reference/complete/{accession}`
- description: 5,773 complete reference genomes.
- primary key: `Accession`
- filters (`?column=value`): `Species_NCBI`, `VMR_Family`, `VMR_Genus`
- search (`?q=`): `Accession`, `Species_NCBI`
- columns: `Species_NCBI`, `VMR_Family`, `VMR_Genus`, `Accession`, `Species_NCBI`

### `reference.names`

- endpoint: `/api/v1/reference/names`
- detail: `/api/v1/reference/names/{lookup_key}`
- description: 49,304 virus name mappings: lookup key, ICTV name, common name, abbreviation.
- rows: 49569
- primary key: `Lookup_Key`
- search (`?q=`): `Lookup_Key`, `ICTV_Name`, `Common_Name`, `Abbreviation`
- columns: `Lookup_Key`, `ICTV_Name`, `Common_Name`, `Abbreviation`

### `reference.species-canonical`

- endpoint: `/api/v1/reference/species-canonical`
- detail: `/api/v1/reference/species-canonical/{accession}`
- description: Accession to canonical species assignment with the rule that decided it.
- rows: 8484
- primary key: `Accession`
- filters (`?column=value`): `canonical`, `by`
- search (`?q=`): `Accession`, `canonical`
- columns: `Accession`, `canonical`, `by`, `old_key`, `taxid`

### `reference.species-crosswalk`

- endpoint: `/api/v1/reference/species-crosswalk`
- detail: `/api/v1/reference/species-crosswalk/{ictv_name}`
- description: ICTV species crosswalk across modules: primer/vector/photo/symptom DB membership and counts.
- primary key: `ictv_name`
- filters (`?column=value`): `origin`, `in_primer_taxonomy`, `in_vector_db`, `in_photo_db`, `in_symptom_db`
- search (`?q=`): `ictv_name`, `ncbi_names`
- columns: `origin`, `in_primer_taxonomy`, `in_vector_db`, `in_photo_db`, `in_symptom_db`, `ictv_name`, `ncbi_names`

### `reference.segments`

- endpoint: `/api/v1/reference/segments`
- detail: `/api/v1/reference/segments/{accession}`
- description: Accession to standardized segment naming with style and source.
- rows: 8484
- primary key: `Accession`
- filters (`?column=value`): `Segment_Std2`, `Style`, `Source`
- search (`?q=`): `Accession`
- columns: `Accession`, `Segment_Std2`, `Style`, `Source`, `Note`

## taxonomy — ICTV taxonomy (VMR MSL41)

10 dataset(s), 0 document endpoint(s).

### `taxonomy.vmr`

- endpoint: `/api/v1/taxonomy/vmr`
- description: ICTV Virus Metadata Resource MSL41: 19,271 isolates with full realm-to-species lineage and hosts.
- rows: 19271
- filters (`?column=value`): `Realm`, `Kingdom`, `Phylum`, `Class`, `Order`, `Family`, `Subfamily`, `Genus`, `Species`, `Exemplar or additional isolate`, `Host source`
- search (`?q=`): `Species`, `Virus name(s)`, `Isolate ID`
- columns: `Isolate ID`, `Species Sort`, `Isolate Sort`, `Realm`, `Subrealm`, `Kingdom`, `Subkingdom`, `Phylum`, `Subphylum`, `Class`, `Subclass`, `Order`, `Suborder`, `Family`, `Subfamily`, `Genus`, `Subgenus`, `Species`, `ICTV_ID`, `Exemplar or additional isolate`, `Virus name(s)`, `Virus name abbreviation(s)`, `Virus isolate designation`, `Virus GENBANK accession`, `Genome coverage`, `Genome`, `Host source`, `Accessions Link`

### `taxonomy.species`

- endpoint: `/api/v1/taxonomy/species`
- detail: `/api/v1/taxonomy/species/{species}`
- description: 17,554 ICTV MSL41 virus species (all host kingdoms; 2,782 list plants in VMR Host source) with full lineage and genome type.
- rows: 17554
- primary key: `Species`
- filters (`?column=value`): `Realm`, `Phylum`, `Class`, `Order`, `Family`, `Subfamily`, `Genus`, `Genome`
- search (`?q=`): `Species`, `ICTV_ID`
- columns: `Realm`, `Subrealm`, `Kingdom`, `Subkingdom`, `Phylum`, `Subphylum`, `Class`, `Subclass`, `Order`, `Suborder`, `Family`, `Subfamily`, `Genus`, `Subgenus`, `Species`, `ICTV_ID`, `Genome`

### `taxonomy.plant-taxa`

- endpoint: `/api/v1/taxonomy/plant-taxa`
- description: 2,837 plant taxa (42 families / 200 genera / 2,637 species, ICTV MSL41 strict plant-host baseline).
- filters (`?column=value`): `rank`, `family`, `genus`
- search (`?q=`): `species`, `family`, `genus`
- columns: `rank`, `family`, `genus`, `species`, `family`, `genus`

### `taxonomy.plant-crosswalk`

- endpoint: `/api/v1/taxonomy/plant-crosswalk`
- detail: `/api/v1/taxonomy/plant-crosswalk/{species_ictv}`
- description: ICTV↔NCBI crosswalk for the 42 plant-virus families: 3,632 species with ICTV_ID, genome type, VMR host source, NCBI taxids/names and full/ref record coverage (2,637 strict-baseline + 995 family-associated species).
- primary key: `Species_ICTV`
- filters (`?column=value`): `Family`, `Genus`, `Genome`, `VMR_Host_source`, `In_strict_baseline`
- search (`?q=`): `Species_ICTV`, `NCBI_Names`, `ICTV_ID`
- columns: `Family`, `Genus`, `Genome`, `VMR_Host_source`, `In_strict_baseline`, `Species_ICTV`, `NCBI_Names`, `ICTV_ID`

### `taxonomy.segmentation`

- endpoint: `/api/v1/taxonomy/segmentation`
- detail: `/api/v1/taxonomy/segmentation/{taxon_id}`
- description: Genome segmentation comparison for 46 plant-virus families and 212 genera: local authoritative status vs suvtk VMR-exemplar segmented fractions (258 rows). Local status wins; suvtk is supporting evidence only. suvtk fractions are per exemplar accession count and may underestimate.
- rows: 258
- primary key: `Taxon_ID`
- filters (`?column=value`): `Rank`, `Family`, `Our_Status`, `Compare`, `suvtk_Status`
- search (`?q=`): `Taxon`, `Family`, `Note`
- columns: `Taxon_ID`, `Rank`, `Taxon`, `Family`, `Our_Status`, `suvtk_Total`, `suvtk_Segmented`, `suvtk_Fraction`, `suvtk_MajoritySegment`, `suvtk_Status`, `Compare`, `Note`, `suvtk_Fraction_Num`

### `taxonomy.genus-master`

- endpoint: `/api/v1/taxonomy/genus-master`
- detail: `/api/v1/taxonomy/genus-master/{genus}`
- description: Genus-level master table (212 plant-virus genera): genome segmentation, topology (linear/circular), Baltimore class, dominant molecule type, segmentation confidence and suvtk comparison.
- rows: 212
- primary key: `Genus`
- filters (`?column=value`): `Family`, `Segmentation`, `Topology`, `Baltimore`, `Mol_Consensus`, `Seg_Confidence`, `suvtk_Compare`
- search (`?q=`): `Genus`, `Family`, `MolType`, `Seg_Note`, `Mol_Note`, `Seg_Basis`
- columns: `Genus`, `Family`, `Species`, `Seqs`, `Segmentation`, `Topology`, `Baltimore`, `MolType`, `Mol_Consensus`, `Seg_Note`, `Mol_Note`, `Seg_Confidence`, `Seg_Basis`, `suvtk_Compare`

### `taxonomy.genus-molecule`

- endpoint: `/api/v1/taxonomy/genus-molecule`
- detail: `/api/v1/taxonomy/genus-molecule/{genus}`
- description: Genus-level molecule-type/Baltimore detail for 212 plant-virus genera, including record counts, class-record counts, ambiguity and conflict flags.
- rows: 212
- primary key: `Genus`
- filters (`?column=value`): `Family`, `Final_Baltimore`, `DataConsensus`, `Final_Basis`
- search (`?q=`): `Genus`, `Family`, `Note`
- columns: `Genus`, `Family`, `Species`, `Seqs`, `MolType`, `BaltimoreCounts`, `ClassRecords`, `DataConsensus`, `Family_Baltimore`, `Final_Baltimore`, `Final_Basis`, `Ambiguous`, `Conflict`, `Note`

### `taxonomy.family-molecule`

- endpoint: `/api/v1/taxonomy/family-molecule`
- detail: `/api/v1/taxonomy/family-molecule/{family}`
- description: Family-level molecule type and Baltimore classification for 46 plant-virus families plus the unclassified bucket: raw molecule-type counts, ICTV genome description, suvtk prediction and conflict counts.
- rows: 47
- primary key: `Family`
- filters (`?column=value`): `Authoritative_Baltimore`, `DataConsensus`, `suvtk_pred`
- search (`?q=`): `Family`, `ICTV_Genome`, `Note`
- columns: `Family`, `Genera`, `Species`, `Seqs`, `MolType`, `BaltimoreCounts`, `ClassRecords`, `DataConsensus`, `ICTV_Genome`, `Authoritative_Baltimore`, `suvtk_pred`, `Ambiguous`, `Conflict`, `Note`

### `taxonomy.genus-length`

- endpoint: `/api/v1/taxonomy/genus-length`
- detail: `/api/v1/taxonomy/genus-length/{genus}`
- description: Genus-level genome length summary for 195 plant-virus genera with complete records: non-segmented whole-genome stats (avg/median/min/max) and segmented two-scope stats (avg segment length plus per-species summed genome length and segments/species). Segment cores are normalized (RNA1/S1/BBTV-R/DNA-U1 variants merged; satellites and functional labels dropped); non-segmented genera keep Seg_* blank with a noise count.
- primary key: `Genus`
- filters (`?column=value`): `Family`, `Segmentation`, `Topology`, `Baltimore`, `Seg_Note`
- search (`?q=`): `Genus`, `Family`, `MolType`
- columns: `Family`, `Segmentation`, `Topology`, `Baltimore`, `Seg_Note`, `Genus`, `Family`, `MolType`

### `taxonomy.begomovirus-components`

- endpoint: `/api/v1/taxonomy/begomovirus-components`
- detail: `/api/v1/taxonomy/begomovirus-components/{species}`
- description: Begomovirus species-level component evidence (466 species): VMR exemplar DNA-A/DNA-B, local segment records, record-level labels and evidence level. Documents the monopartite/bipartite caveat behind the genus-level Segmented call.
- rows: 466
- primary key: `Species`
- filters (`?column=value`): `Level`, `VMR_E_Components`, `Note`
- search (`?q=`): `Species`, `Evidence`
- columns: `Species`, `VMR_E_Components`, `Local_A`, `Local_B`, `Local_NoTag`, `Cat_Seg`, `Cat_NonSeg`, `Title_Bipartite`, `Title_Monopartite`, `VMR_Species_Matched_Rows`, `Evidence`, `Level`, `Note`

## hosts — Host range analysis

3 dataset(s), 1 document endpoint(s).

### `hosts.range`

- endpoint: `/api/v1/hosts/range`
- detail: `/api/v1/hosts/range/{species}`
- description: Host range per virus species: number of host plants and the full host list.
- rows: 4755
- primary key: `Species`
- filters (`?column=value`): `Family`, `Host_Range`
- search (`?q=`): `Species`, `Host_List`
- columns: `Species`, `Family`, `Num_Hosts`, `Host_List`, `Host_Range`, `Origin`, `Evidence_DOI`, `Lit_Edge_Count`

### `hosts.range-summary`

- endpoint: `/api/v1/hosts/range-summary`
- detail: `/api/v1/hosts/range-summary/{family}`
- description: Host-range aggregate per virus family (46 families).
- primary key: `Family`
- search (`?q=`): `Family`
- columns: `Family`

### `hosts.frequency`

- endpoint: `/api/v1/hosts/frequency`
- detail: `/api/v1/hosts/frequency/{host}`
- description: Host plant frequency across all virus records (200 hosts).
- rows: 200
- primary key: `Host`
- search (`?q=`): `Host`
- columns: `Host`, `Count`, `Percentage`

### `hosts.tree` (document)

- endpoint: `/api/v1/hosts/tree` (raw JSON, not paginated)
- description: Host-plant taxonomy tree (Cultivated/Wild, crop categories, families, host-virus counts).

## primers — PCR/qPCR primer catalog

3 dataset(s), 0 document endpoint(s).

### `primers.catalog`

- endpoint: `/api/v1/primers/catalog`
- detail: `/api/v1/primers/catalog/{pair_id}`
- description: 103,642 designed PCR/qPCR primer pairs with Tm, GC, degeneracy, tiling and method.
- primary key: `Pair_ID`
- filters (`?column=value`): `Species`, `Type`, `Segment`, `Family`, `Genus`, `Method`
- search (`?q=`): `Species`, `Pair_ID`, `Fwd_Seq`, `Rev_Seq`
- columns: `Species`, `Type`, `Segment`, `Family`, `Genus`, `Method`, `Species`, `Pair_ID`, `Fwd_Seq`, `Rev_Seq`

### `primers.top-species`

- endpoint: `/api/v1/primers/top-species`
- detail: `/api/v1/primers/top-species/{species}`
- description: Top 20 species by primer count.
- rows: 20
- primary key: `Species`
- search (`?q=`): `Species`, `Family`
- columns: `Species`, `Num_Primers`, `Family`

### `primers.stats`

- endpoint: `/api/v1/primers/stats`
- detail: `/api/v1/primers/stats/{metric}`
- description: Primer collection summary metrics.
- primary key: `Metric`
- search (`?q=`): `Metric`, `Value`
- columns: `Metric`, `Value`

## gallery — Symptom photo gallery

1 dataset(s), 0 document endpoint(s).

### `gallery.photos`

- endpoint: `/api/v1/gallery/photos`
- detail: `/api/v1/gallery/photos/{code}`
- description: 3,183 curated symptom photos (DPV/EPPO/Book/PDF/Open-i). List fields are JSON arrays; filter them with q=.
- primary key: `code`
- filters (`?column=value`): `source`
- search (`?q=`): `virus`, `virus_latin`, `virus_ictv`, `caption`, `hosts`, `hosts_latin`, `symptoms`, `symptoms_std`
- columns: `source`, `virus`, `virus_latin`, `virus_ictv`, `caption`, `hosts`, `hosts_latin`, `symptoms`, `symptoms_std`

## symptoms — symptoms

1 dataset(s), 0 document endpoint(s).

### `symptoms.table`

- endpoint: `/api/v1/symptoms/table`
- description: 3,818 virus-host symptom records with standardized symptom and tissue vocabularies.
- filters (`?column=value`): `source`, `family`
- search (`?q=`): `virus`, `host_cn`, `host_latin`, `symptoms`, `symptoms_std`, `parts_std`
- columns: `source`, `family`, `virus`, `host_cn`, `host_latin`, `symptoms`, `symptoms_std`, `parts_std`

## features — features

2 dataset(s), 0 document endpoint(s).

### `features.proteins`

- endpoint: `/api/v1/features/proteins`
- detail: `/api/v1/features/proteins/{entity_id}`
- description: Unified residue-level feature layer: protein entities with reference (UniProt reviewed) and prediction (ViralMap ESM-2, pending/ok) tracks - signal/TM/topology, glycosylation, cleavage, disulfide, disorder, coiled-coil. Prediction layer is computational, not experimental validation.
- primary key: `entity_id`
- search (`?q=`): `name`, `protein_name`, `organism`
- columns: `name`, `protein_name`, `organism`

### `features.library`

- endpoint: `/api/v1/features/library`
- detail: `/api/v1/features/library/{protein_id}`
- description: ViralMap library-level layer: 22,100 proteins (66% of CDS annotations) with 10-class residue-level feature counts (SP/TM/CY/EX/NG/FR/CH/DB/CC/DR) + profile. Prediction, not experimental validation.
- primary key: `protein_id`

## eve — Endogenous viral elements (EVE)

4 dataset(s), 3 document endpoint(s).

### `eve.audit.host-families`

- endpoint: `/api/v1/eve/audit.host-families`
- detail: `/api/v1/eve/audit.host-families/{host_family}`
- description: EVE loci/genomes per 284 host families with plant group and top virus families.
- rows: 284
- primary key: `host_family`
- filters (`?column=value`): `plant_group`, `order`
- search (`?q=`): `host_family`
- columns: `host_family`, `plant_group`, `order`, `loci`, `genomes`, `rna_loci`, `cauli_loci`, `top_virus_families`

### `eve.audit.matrix`

- endpoint: `/api/v1/eve/audit.matrix`
- description: Host-family x virus-family EVE loci matrix (390 non-zero cells).
- rows: 390
- filters (`?column=value`): `host_family`, `virus_family`
- search (`?q=`): `host_family`, `virus_family`
- columns: `host_family`, `virus_family`, `loci`

### `eve.audit.virus-taxa`

- endpoint: `/api/v1/eve/audit.virus-taxa`
- detail: `/api/v1/eve/audit.virus-taxa/{viral_family}`
- description: EVE loci/genomes per 25 viral families with genome type and top hosts.
- rows: 25
- primary key: `viral_family`
- filters (`?column=value`): `genome_type`
- search (`?q=`): `viral_family`, `top_hosts`
- columns: `viral_family`, `loci`, `genomes`, `genome_type`, `host_families`, `top_hosts`

### `eve.audit.unmapped-genomes`

- endpoint: `/api/v1/eve/audit.unmapped-genomes`
- detail: `/api/v1/eve/audit.unmapped-genomes/{genome}`
- description: Genomes without taxonomy mapping in the EVE audit.
- rows: 2
- primary key: `genome`
- search (`?q=`): `genome`
- columns: `genome`, `viral_supported_loci`

### `eve.landscape` (document)

- endpoint: `/api/v1/eve/landscape` (raw JSON, not paginated)
- description: EVE overview: 150,136 loci, taxa, host families, matrices.

### `eve.phylo` (document)

- endpoint: `/api/v1/eve/phylo` (raw JSON, not paginated)
- description: EVE RT phylogeny: Newick tree and nearest-reference analysis.

### `eve.dynamics` (document)

- endpoint: `/api/v1/eve/dynamics` (raw JSON, not paginated)
- description: EVE past/present quadrants, amplification and rarefaction.

## genes — Antiviral genes (NLR/sRNA/UPS/miRNA)

7 dataset(s), 6 document endpoint(s).

### `genes.master`

- endpoint: `/api/v1/genes/master`
- detail: `/api/v1/genes/master/{geneid}`
- description: 12,606 plant antiviral-related genes (master table: NLR, sRNA pathway, UPS, miRNA genes).
- rows: 12606
- primary key: `GeneID`
- filters (`?column=value`): `Family`, `GeneType`, `Species`
- search (`?q=`): `Symbol`, `FullName`, `Species`
- columns: `GeneID`, `Symbol`, `FullName`, `Species`, `Family`, `GeneType`, `OtherDesignations`

### `genes.srna`

- endpoint: `/api/v1/genes/srna`
- detail: `/api/v1/genes/srna/{geneid}`
- description: 11,781 RNA-silencing pathway genes (AGO/DCL/RDR/DRB/HEN1/SGS3/SE/Other).
- rows: 11781
- primary key: `GeneID`
- filters (`?column=value`): `Family`, `Species`, `Chromosome`
- search (`?q=`): `Symbol`, `FullName`, `OtherAliases`
- columns: `GeneID`, `Symbol`, `FullName`, `Species`, `Family`, `Chromosome`, `OtherAliases`, `OtherDesignations`

### `genes.ups`

- endpoint: `/api/v1/genes/ups`
- detail: `/api/v1/genes/ups/{geneid}`
- description: 3,996 ubiquitin-proteasome system genes.
- rows: 3996
- primary key: `GeneID`
- filters (`?column=value`): `Family`, `Species`
- search (`?q=`): `Symbol`, `FullName`
- columns: `GeneID`, `Symbol`, `FullName`, `Species`, `Family`

### `genes.nlr`

- endpoint: `/api/v1/genes/nlr`
- detail: `/api/v1/genes/nlr/{geneid}`
- description: NLR immune receptor genes with domain type and validation status.
- rows: 500
- primary key: `GeneID`
- filters (`?column=value`): `DomainType`, `Validated`, `Species`
- search (`?q=`): `Symbol`, `FullName`
- columns: `GeneID`, `Symbol`, `FullName`, `Species`, `Chromosome`, `DomainType`, `Validated`

### `genes.mirna`

- endpoint: `/api/v1/genes/mirna`
- detail: `/api/v1/genes/mirna/{geneid}`
- description: 337 miRNA genes.
- rows: 337
- primary key: `GeneID`
- filters (`?column=value`): `Species`
- search (`?q=`): `Symbol`, `FullName`
- columns: `GeneID`, `Symbol`, `FullName`, `Species`

### `genes.vsirna`

- endpoint: `/api/v1/genes/vsirna`
- detail: `/api/v1/genes/vsirna/{pvsirna_id}`
- description: 322,214 virus-derived siRNAs from PVsiRNAdb: plant, virus, tissue and sequence.
- rows: 322214
- primary key: `PVsiRNA_ID`
- filters (`?column=value`): `Plant_Common`, `Plant_Scientific`, `Virus_Abbr`, `Virus_Name`, `Tissue`
- search (`?q=`): `Virus_Name`, `Virus_Abbr`, `Plant_Scientific`, `Sequence`
- columns: `PVsiRNA_ID`, `Plant_Common`, `Plant_Scientific`, `Virus_Abbr`, `Virus_Name`, `PMID`, `Tissue`, `Sequence`

### `genes.mirna-targets`

- endpoint: `/api/v1/genes/mirna-targets`
- description: 128,925 plant miRNA-to-viral-target predictions with alignment and score.
- rows: 128925
- filters (`?column=value`): `Species`
- search (`?q=`): `miRNA_ID`, `Target_Gene`, `miRNA_Sequence`
- columns: `Species`, `miRNA_ID`, `miRNA_Sequence`, `Target_Gene`, `Target_Sequence`, `Score`, `Range`, `Alignment`

### `genes.classified` (document)

- endpoint: `/api/v1/genes/classified` (raw JSON, not paginated)
- description: All classified genes: nlr/srna/ups/mirna arrays.

### `genes.refplant` (document)

- endpoint: `/api/v1/genes/refplant` (raw JSON, not paginated)
- description: RefPlantNLR 415 genes with domains, exons and structure.

### `genes.nlr-validated` (document)

- endpoint: `/api/v1/genes/nlr-validated` (raw JSON, not paginated)
- description: 59 experimentally validated antiviral NLRs.

### `genes.uniprot-refs` (document)

- endpoint: `/api/v1/genes/uniprot-refs` (raw JSON, not paginated)
- description: UniProt NLR entries with PMID references.

### `genes.ups-references` (document)

- endpoint: `/api/v1/genes/ups-references` (raw JSON, not paginated)
- description: UPS family definitions and key references.

### `genes.manifest` (document)

- endpoint: `/api/v1/genes/manifest` (raw JSON, not paginated)
- description: Download manifest of all gene-module files.

## associations — Host-virus associations

1 dataset(s), 1 document endpoint(s).

### `associations.pairs`

- endpoint: `/api/v1/associations/pairs`
- description: 15,197 host-virus association pairs with full taxonomy on both sides (source: 208,477 GenBank records).
- rows: 15197
- filters (`?column=value`): `virus_family`, `virus_genus`, `virus_order`, `host_family`, `host_genus`, `host_order`, `host_group`
- search (`?q=`): `virus`, `host`
- columns: `virus`, `host`, `pairs`, `virus_order`, `virus_family`, `virus_genus`, `host_group`, `host_order`, `host_family`

### `associations.stats` (document)

- endpoint: `/api/v1/associations/stats` (raw JSON, not paginated)
- description: Full association document: meta/stats, vtax, htax, pairs. For queryable pairs use dataset associations.pairs.

## network — Interaction networks

1 dataset(s), 1 document endpoint(s).

### `network.triplets`

- endpoint: `/api/v1/network/triplets`
- description: 1,375 virus-vector-host transmission triplets with resolved transmission mode.
- rows: 1375
- filters (`?column=value`): `mode`
- search (`?q=`): `virus`, `vector`, `host`
- columns: `virus`, `vector`, `host`, `mode`, `taxids`

### `network.graph` (document)

- endpoint: `/api/v1/network/graph` (raw JSON, not paginated)
- description: Full network document: triplets, taxonomies, aliases, DOIs, links.

## vectors — Vector-virus-host database

2 dataset(s), 0 document endpoint(s).

### `vectors.triplets`

- endpoint: `/api/v1/vectors/triplets`
- description: 1,375 validated virus-vector-host records with DOI evidence and transmission mode.
- filters (`?column=value`): `Virus Family`, `Virus Genus`, `Vector Order`, `Vector Family`, `Vector Genus`, `Vector`, `Virus Transmission Mode`
- search (`?q=`): `Virus Name`, `Vector`, `Virus Host`
- columns: `Virus Family`, `Virus Genus`, `Vector Order`, `Vector Family`, `Vector Genus`, `Vector`, `Virus Transmission Mode`, `Virus Name`, `Vector`, `Virus Host`

### `vectors.wur`

- endpoint: `/api/v1/vectors/wur`
- description: 1,654 Rothamsted WUR virus-vector records: vector organism, transmission, references.
- filters (`?column=value`): `family`, `genus`, `transmission`, `modes`, `duplicated`
- search (`?q=`): `name`, `vector_org`, `modes`
- columns: `family`, `genus`, `transmission`, `modes`, `duplicated`, `name`, `vector_org`, `modes`

## pamir — Plant miRNA & viral targets (PAmiRDB)

3 dataset(s), 2 document endpoint(s).

### `pamir.mirnas`

- endpoint: `/api/v1/pamir/mirnas`
- detail: `/api/v1/pamir/mirnas/{mirna_id}`
- description: 80,783 plant mature miRNAs (full library; the /pamirdb/ demo subset is only 134).
- rows: 80783
- primary key: `mirna_id`
- filters (`?column=value`): `species_code`, `species_name`
- search (`?q=`): `mirna_id`
- columns: `mirna_id`, `sequence`, `species_code`, `species_name`, `length`

### `pamir.predictions`

- endpoint: `/api/v1/pamir/predictions`
- description: 218,466 miRNA-to-viral-genome predictions (v7, orientation-fixed 2026-11-17): algorithms, seed quality, alignment, gene annotation.
- filters (`?column=value`): `consensus_level`, `target_virus_family`, `targeting_status`, `targeting_category`, `num_algorithms`
- search (`?q=`): `mirna_id`, `target_virus_name`, `target_gene`
- columns: `consensus_level`, `target_virus_family`, `targeting_status`, `targeting_category`, `num_algorithms`, `mirna_id`, `target_virus_name`, `target_gene`

### `pamir.virus-hosts`

- endpoint: `/api/v1/pamir/virus-hosts`
- detail: `/api/v1/pamir/virus-hosts/{virus_id}`
- description: 22 virus-host curated pairs used by PAmiRDB.
- rows: 22
- primary key: `virus_id`
- search (`?q=`): `virus_name`, `host_species`, `host_common_name`
- columns: `virus_id`, `virus_name`, `host_species`, `host_common_name`

### `pamir.stats` (document)

- endpoint: `/api/v1/pamir/stats` (raw JSON, not paginated)
- description: miRNA library totals.

### `pamir.viral-mirnas` (document)

- endpoint: `/api/v1/pamir/viral-mirnas` (raw JSON, not paginated)
- description: Known viral miRNAs by virus.

## literature — Literature tracker

2 dataset(s), 3 document endpoint(s).

### `literature.papers`

- endpoint: `/api/v1/literature/papers`
- detail: `/api/v1/literature/papers/{pmid}`
- description: 33,325 tracked plant-virus papers (PubMed daily harvest). Full record: fields=abstract.
- rows: 33325
- primary key: `pmid`
- filters (`?column=value`): `year`, `relevant`, `ai_done`, `journal`
- search (`?q=`): `title`, `first_author`, `doi`
- columns: `pmid`, `title`, `abstract`, `journal`, `year`, `pub_date`, `first_author`, `authors`, `doi`, `categories`, `added_date`, `associated_species`, `relevant`, `_irrelevant_reason`, `ai_done`

### `literature.curated`

- endpoint: `/api/v1/literature/curated`
- detail: `/api/v1/literature/curated/{pmid}`
- description: 6,525 AI deep-read papers: extracted virus, taxonomy, host, vector, methods, results.
- rows: 6525
- primary key: `pmid`
- filters (`?column=value`): `year`, `journal`, `source`, `source_strategy`
- search (`?q=`): `title`, `virus_name`, `host_plant`, `first_author`
- columns: `pmid`, `doi`, `title`, `abstract`, `journal`, `year`, `pub_date`, `first_author`, `authors`, `categories`, `source`, `source_strategy`, `virus_name`, `taxonomy`, `symptoms`, `host_plant`, `location`, `sample_date`, `vector`, `transmission`, `overview`, `methods`, `results`, `discussion`, `ai_done`, `is_review`, `genome_type`, `genome_size`, `is_novel`, `detection_technique`, `target_molecule`, `sensitivity`, `field_deployable`, `resistance_gene`, `gene_family`, `resistance_mechanism`, `interaction_type`, `viral_factor`, `host_factor`, `defense_pathway`, `control_strategy`, `method_category`, `efficacy`, `vector_species`, `vector_type`, `transmission_mode`, `application_type`, `application_advantage`, `virus_groups`, `ecosystem`, `sequencing_approach`, `molecular_finding`, `phylogenetic_context`, `relevance_score`, `relevance_level`, `matched_topic`, `journal_quality`, `journal_jcr`, `added_date`, `keyword_hits`

### `literature.years` (document)

- endpoint: `/api/v1/literature/years` (raw JSON, not paginated)
- description: Per-year curated paper counts and files.

### `literature.stats` (document)

- endpoint: `/api/v1/literature/stats` (raw JSON, not paginated)
- description: Curated vs master corpus totals and by-year counts.

### `literature.trends` (document)

- endpoint: `/api/v1/literature/trends` (raw JSON, not paginated)
- description: Research-trend milestones extracted by AI.

## structures — Protein structures (RVPSD/VAD/UniProt)

6 dataset(s), 2 document endpoint(s).

### `structures.rvpsd.species`

- endpoint: `/api/v1/structures/rvpsd.species`
- detail: `/api/v1/structures/rvpsd.species/{name}`
- description: 4,252 virus species in the RVPSD model atlas (protein count per species). Detail: /api/v1/structures/rvpsd/species/{name}.
- rows: 4252
- primary key: `name`
- filters (`?column=value`): `family`
- search (`?q=`): `name`
- columns: `name`, `family`, `abbrev`, `count`, `n_proteins`

### `structures.rvpsd.proteins`

- endpoint: `/api/v1/structures/rvpsd.proteins`
- detail: `/api/v1/structures/rvpsd.proteins/{acc}`
- description: 53,240 predicted protein models with pLDDT and source (RVPSD/vpSAT/AFDB).
- rows: 53240
- primary key: `acc`
- filters (`?column=value`): `species`, `family`, `host`
- search (`?q=`): `acc`, `product`
- columns: `acc`, `species`, `family`, `product`, `plddt`, `host`, `fas`

### `structures.vad.species`

- endpoint: `/api/v1/structures/vad.species`
- detail: `/api/v1/structures/vad.species/{key}`
- description: 328 virus-associated domain (VAD) species with 2,033 proteins.
- rows: 328
- primary key: `key`
- filters (`?column=value`): `clade`, `host`
- search (`?q=`): `name`
- columns: `key`, `name`, `taxid`, `clade`, `host`, `n_proteins`

### `structures.uniprot.proteins`

- endpoint: `/api/v1/structures/uniprot.proteins`
- detail: `/api/v1/structures/uniprot.proteins/{accession}`
- description: 4,810 UniProt plant-virus proteins with all structure sources (PDB/AFDB/BFVD/RVPSD/SelfFold).
- rows: 4810
- primary key: `accession`
- search (`?q=`): `accession`, `entry`, `organism`
- columns: `accession`, `entry`, `organism`, `length`, `rvpsd_model`, `afdb`, `selffold`, `bfvd`, `sources`, `pdb_ids`

### `structures.uniprot.reps`

- endpoint: `/api/v1/structures/uniprot.reps`
- detail: `/api/v1/structures/uniprot.reps/{rep_id}`
- description: 11,017 representative protein clusters across 8,787 reference genomes.
- rows: 11017
- primary key: `rep_id`
- search (`?q=`): `rep_id`, `virus`, `protein_id`
- columns: `rep_id`, `virus`, `protein_id`, `length`, `sources`, `n_models`

### `structures.uniprot.coverage`

- endpoint: `/api/v1/structures/uniprot.coverage`
- detail: `/api/v1/structures/uniprot.coverage/{organism}`
- description: Per-organism structure coverage (413 organisms): PDB/AFDB/RVPSD/BFVD counts and percentages.
- primary key: `organism`
- search (`?q=`): `organism`
- columns: `organism`

### `structures.uniprot-stats` (document)

- endpoint: `/api/v1/structures/uniprot-stats` (raw JSON, not paginated)
- description: UniProt atlas build stats.

### `structures.fullatom-map` (document)

- endpoint: `/api/v1/structures/fullatom-map` (raw JSON, not paginated)
- description: Protein to full-atom model directory map (25,743 entries).

## proteomes — Genome/proteome clusters

2 dataset(s), 0 document endpoint(s).

### `proteomes.coverage`

- endpoint: `/api/v1/proteomes/coverage`
- detail: `/api/v1/proteomes/coverage/{rep_id}`
- description: 11,017 representative proteins with structure-source coverage flags.
- rows: 11017
- primary key: `rep_id`
- filters (`?column=value`): `covered`, `rvpsd`, `pdb`, `afdb`, `bfvd`
- search (`?q=`): `rep_id`, `protein_id`, `uniprot`
- columns: `rep_id`, `protein_id`, `uniprot`, `rvpsd`, `pdb`, `afdb`, `bfvd`, `covered`

### `proteomes.reps`

- endpoint: `/api/v1/proteomes/reps`
- detail: `/api/v1/proteomes/reps/{protein_id}`
- description: 50%-identity representative sequences with RVPSD hit flag.
- rows: 11017
- primary key: `protein_id`
- filters (`?column=value`): `rvpsd_hit`
- search (`?q=`): `rep_header`, `protein_id`
- columns: `rep_header`, `protein_id`, `rvpsd_hit`

## coverage — Per-species coverage matrix and gap triage

1 dataset(s), 0 document endpoint(s).

### `coverage.matrix`

- endpoint: `/api/v1/coverage/matrix`
- detail: `/api/v1/coverage/matrix/{ictv_name}`
- description: Per-species coverage matrix (5,098 species entries, of which 2,233 are official ICTV MSL41 species and the rest working/NCBI names; 4,966 flagged plant-scope) x 10 dimensions: presence flags, gap columns, priority score and candidate-evidence count.
- primary key: `ictv_name`
- filters (`?column=value`): `family`, `has_vector`, `has_photo`, `has_symptom`, `has_dpv`, `plant_scope`
- search (`?q=`): `ictv_name`, `family`, `genus`, `ncbi_names`
- columns: `family`, `has_vector`, `has_photo`, `has_symptom`, `has_dpv`, `plant_scope`, `ictv_name`, `family`, `genus`, `ncbi_names`

## evidence — Source-linked candidate evidence (beta)

1 dataset(s), 0 document endpoint(s).

### `evidence.records`

- endpoint: `/api/v1/evidence/records`
- detail: `/api/v1/evidence/records/{id}`
- description: Beta candidate-evidence records with supporting quotes, source links, automated checks, curation status and review flags. Not a validated fact table.
- primary key: `id`
- filters (`?column=value`): `status`, `dimension`, `fact_type`, `in_plant_scope`, `confidence`
- search (`?q=`): `species`, `value`, `quote`, `source_title`, `vector_taxon`, `transmission_mode`
- columns: `status`, `dimension`, `fact_type`, `in_plant_scope`, `confidence`, `species`, `value`, `quote`, `source_title`, `vector_taxon`, `transmission_mode`

## context — Outbreak context: official reports, alerts, signals, regulatory notices

2 dataset(s), 0 document endpoint(s).

### `context.events`

- endpoint: `/api/v1/context/events`
- detail: `/api/v1/context/events/{event_id}`
- description: Outbreak-context events from official reports, curated alerts, signals and regulatory notices. Source-specific, no risk score; absence of a report is not absence of disease.
- primary key: `event_id`
- filters (`?column=value`): `source_id`, `tier`, `status`, `event_type`, `country_iso3`, `official`, `virus_ictv_name`
- search (`?q=`): `title`, `summary`, `pest_name_raw`, `virus_ictv_name`, `country_raw`
- columns: `source_id`, `tier`, `status`, `event_type`, `country_iso3`, `official`, `virus_ictv_name`, `title`, `summary`, `pest_name_raw`, `virus_ictv_name`, `country_raw`

### `context.sources`

- endpoint: `/api/v1/context/sources`
- detail: `/api/v1/context/sources/{source_id}`
- description: Outbreak-context source registry with tier, access mode, last run, status and license note.
- primary key: `source_id`
- filters (`?column=value`): `tier`, `access`, `last_status`
- search (`?q=`): `name`, `source_id`, `update_note`, `license_note`
- columns: `tier`, `access`, `last_status`, `name`, `source_id`, `update_note`, `license_note`

## regulatory — Virus quarantine/regulatory status curated from official legal/program texts

4 dataset(s), 0 document endpoint(s).

### `regulatory.status`

- endpoint: `/api/v1/regulatory/status`
- detail: `/api/v1/regulatory/status/{status_id}`
- description: Plant-virus quarantine/regulatory status: core jurisdictions from official legal/program texts (EU 2019/2072 Annex II/IV, China 2007+2021+2024 lists, Japan, Korea, USA, Canada) plus 27 NPPO lists indexed from QPests and official national supplements (COL/ZAF/SAU/PAK/KEN).
- primary key: `status_id`
- filters (`?column=value`): `jurisdiction_id`, `status_group`, `status_raw`, `virus_ictv_name`, `match_status`
- search (`?q=`): `virus_name_raw`, `virus_ictv_name`, `section`, `eppo_code`, `status_raw`
- columns: `jurisdiction_id`, `status_group`, `status_raw`, `virus_ictv_name`, `match_status`, `virus_name_raw`, `virus_ictv_name`, `section`, `eppo_code`, `status_raw`

### `regulatory.jurisdictions`

- endpoint: `/api/v1/regulatory/jurisdictions`
- detail: `/api/v1/regulatory/jurisdictions/{jurisdiction_id}`
- description: Regulatory jurisdiction registry: authority, official source, coverage level and applies_to list.
- primary key: `jurisdiction_id`
- filters (`?column=value`): `coverage`, `region`
- search (`?q=`): `jurisdiction_name`, `authority`, `list_name`, `notes`
- columns: `coverage`, `region`, `jurisdiction_name`, `authority`, `list_name`, `notes`

### `regulatory.country-reported`

- endpoint: `/api/v1/regulatory/country-reported`
- description: Per-country top-40 plant viruses reported in our own GenBank metadata (not QPD distribution).

### `regulatory.summary`

- endpoint: `/api/v1/regulatory/summary`
- description: Regulatory registry aggregate: entries, viruses, match status, jurisdiction/status/freshness coverage.

## protein_annotation — Protein function/domain annotation (Protein Cards, families, heatmap)

6 dataset(s), 0 document endpoint(s).

### `protein_annotation.cds`

- endpoint: `/api/v1/protein_annotation/cds`
- detail: `/api/v1/protein_annotation/cds/{key}`
- description: Per-CDS protein function/domain annotation: verbatim vs canonical function, Pfam/CDD/VOG architecture, evidence tier, EC, pLDDT, fold class and family context.
- primary key: `key`
- filters (`?column=value`): `species`, `genus`, `family`, `in_42fam`, `evidence_tier`, `fold_class`, `ec`, `family_id`, `function_source`, `structure_orphan`, `conflict`
- search (`?q=`): `key`, `accession`, `protein_id`, `species`, `canonical_function`, `verbatim_function`, `domain_architecture`, `family_consensus`
- columns: `species`, `genus`, `family`, `in_42fam`, `evidence_tier`, `fold_class`, `ec`, `family_id`, `function_source`, `structure_orphan`, `conflict`, `key`, `accession`, `protein_id`, `species`, `canonical_function`, `verbatim_function`, `domain_architecture`, `family_consensus`

### `protein_annotation.families`

- endpoint: `/api/v1/protein_annotation/families`
- detail: `/api/v1/protein_annotation/families/{family_id}`
- description: Cluster-family aggregates: size, species/genera counts, consensus function, top domains and exemplar protein.
- primary key: `family_id`
- filters (`?column=value`): `families`
- search (`?q=`): `family_id`, `consensus_function`, `top_domains`, `exemplar_accession`, `exemplar_species`
- columns: `families`, `family_id`, `consensus_function`, `top_domains`, `exemplar_accession`, `exemplar_species`

### `protein_annotation.heatmap`

- endpoint: `/api/v1/protein_annotation/heatmap`
- description: Function-by-family counts backing the domain/function heatmap (family, canonical_function, n).
- filters (`?column=value`): `family`
- search (`?q=`): `family`, `canonical_function`
- columns: `family`, `family`, `canonical_function`

### `protein_annotation.synonyms`

- endpoint: `/api/v1/protein_annotation/synonyms`
- description: Verbatim-to-canonical function synonym mapping with record counts and sources.
- filters (`?column=value`): `canonical`
- search (`?q=`): `verbatim_normalized`, `canonical`, `sources`
- columns: `canonical`, `verbatim_normalized`, `canonical`, `sources`

### `protein_annotation.conflicts`

- endpoint: `/api/v1/protein_annotation/conflicts`
- detail: `/api/v1/protein_annotation/conflicts/{key}`
- description: Records where verbatim/consensus/syntax evidence disagree, with a review note (columns: key, accession, species, family, verbatim, canonical, why).
- primary key: `key`
- filters (`?column=value`): `species`, `family`
- search (`?q=`): `key`, `accession`, `species`, `verbatim`, `canonical`, `why`
- columns: `species`, `family`, `key`, `accession`, `species`, `verbatim`, `canonical`, `why`

### `protein_annotation.sign2func`

- endpoint: `/api/v1/protein_annotation/sign2func`
- detail: `/api/v1/protein_annotation/sign2func/{signature}`
- description: Domain signature to most frequent function mapping (signature, type, name, function_text).
- primary key: `signature`
- filters (`?column=value`): `type`
- search (`?q=`): `signature`, `name`, `function_text`
- columns: `type`, `signature`, `name`, `function_text`

## orf_annotation — ORF prediction & protein annotation (genome maps, ORF cards, benchmarks)

2 dataset(s), 0 document endpoint(s).

### `orf_annotation.demo_orfs`

- endpoint: `/api/v1/orf_annotation/demo_orfs`
- detail: `/api/v1/orf_annotation/demo_orfs/{orf_id}`
- description: Demo run (3 complete plant-virus genomes, 334 ORFs): predicted ORF coordinates, canonical function, evidence tier, DIAMOND identity/description and transferred Pfam/VOG/VFAM domain architecture. Produced by run_pipeline.sh.
- primary key: `orf_id`
- filters (`?column=value`): `genome`, `strand`, `tier`, `canonical_function`, `function_source`, `function_confidence`
- search (`?q=`): `orf_id`, `genome`, `canonical_function`, `verbatim`, `domains`, `diamond_desc`, `naming_ref`
- columns: `genome`, `strand`, `tier`, `canonical_function`, `function_source`, `function_confidence`, `orf_id`, `genome`, `canonical_function`, `verbatim`, `domains`, `diamond_desc`, `naming_ref`

### `orf_annotation.lite_ref`

- endpoint: `/api/v1/orf_annotation/lite_ref`
- detail: `/api/v1/orf_annotation/lite_ref/{ref_id}`
- description: Local annotation reference: 15,000 proteins subsampled from our 29,053 CDS (one row per reference protein with canonical function, species, family, sequence family, domain architecture and selection stage). Built by src/db_builder/orf_annotation/build_lite_ref.py for the offline web app.
- primary key: `ref_id`
- filters (`?column=value`): `family`, `in_42fam`, `canonical_function`, `selection`, `evidence_tier`
- search (`?q=`): `ref_id`, `key`, `accession`, `protein_id`, `species`, `canonical_function`, `domains`, `family_consensus`
- columns: `family`, `in_42fam`, `canonical_function`, `selection`, `evidence_tier`, `ref_id`, `key`, `accession`, `protein_id`, `species`, `canonical_function`, `domains`, `family_consensus`

## qpd — qpd

0 dataset(s), 2 document endpoint(s).

### `qpd.taxa` (document)

- endpoint: `/api/v1/qpd/taxa` (raw JSON, not paginated)
- description: QPD-derived Viruses/Viroids taxon index (808 records; provenance and local match flags).

### `qpd.countries` (document)

- endpoint: `/api/v1/qpd/countries` (raw JSON, not paginated)
- description: QPD country/region source index (231 records; file status and links).

## viruses — viruses

0 dataset(s), 1 document endpoint(s).

### `viruses.directory` (document)

- endpoint: `/api/v1/viruses/directory` (raw JSON, not paginated)
- description: Plant-scope virus directory: taxonomy, sequence/host/country counts, regulatory status and data assets.

## stats — Platform statistics

0 dataset(s), 6 document endpoint(s).

### `stats.platform` (document)

- endpoint: `/api/v1/stats/platform` (raw JSON, not paginated)
- description: 17 platform-level headline stats (monthly refresh).

### `stats.dashboard` (document)

- endpoint: `/api/v1/stats/dashboard` (raw JSON, not paginated)
- description: Reference DB KPIs and distributions (full vs ref).

### `stats.charts` (document)

- endpoint: `/api/v1/stats/charts` (raw JSON, not paginated)
- description: Lightweight chart aggregates for the portal.

### `stats.site` (document)

- endpoint: `/api/v1/stats/site` (raw JSON, not paginated)
- description: Legacy 7-item site stats.

### `stats.visitors` (document)

- endpoint: `/api/v1/stats/visitors` (raw JSON, not paginated)
- description: Visitor countries (privacy-light aggregate).

### `stats.ingest` (document)

- endpoint: `/api/v1/stats/ingest` (raw JSON, not paginated)
- description: NCBI monthly incremental ingest status.

## geo — Geographic data

0 dataset(s), 1 document endpoint(s).

### `geo.world` (document)

- endpoint: `/api/v1/geo/world` (raw JSON, not paginated)
- description: World GeoJSON used by the map views (1 MB).

## phylo — Phylogenetics

0 dataset(s), 5 document endpoint(s).

### `phylo.taxonomy` (document)

- endpoint: `/api/v1/phylo/taxonomy` (raw JSON, not paginated)
- description: ICTV taxonomy tree: 22,328 nodes, 17,554 species.

### `phylo.molecular` (document)

- endpoint: `/api/v1/phylo/molecular` (raw JSON, not paginated)
- description: 38 molecular trees across 25 families (Newick + stats).

### `phylo.families` (document)

- endpoint: `/api/v1/phylo/families` (raw JSON, not paginated)
- description: Per-family tree index with coverage stats.

### `phylo.genus-map` (document)

- endpoint: `/api/v1/phylo/genus-map` (raw JSON, not paginated)
- description: Leaf-label to genus mapping for all molecular trees.

### `phylo.ictv-manifest` (document)

- endpoint: `/api/v1/phylo/ictv-manifest` (raw JSON, not paginated)
- description: Local mirror manifest of ICTV alignments/trees.

## Handwritten endpoints

Not paginated datasets; call them directly (or via `fetch_document`).

- `GET /api/v1` — Endpoint catalog: every module, dataset, count and column list.
- `GET /api/v1/health` — Liveness probe.
- `GET /api/v1/openapi.json` — OpenAPI 3.0.3 specification (JSON), generated from the registry.
- `GET /api/v1/openapi.yaml` — OpenAPI 3.0.3 specification (YAML), same document as openapi.json.
- `GET /api/v1/reference/sequence` — Sequence residues for ?accessions=A,B,C (max 50). Params: format=json|fasta, source=auto|ref|full.
- `GET /api/v1/reference/sequence/{accession}` — Sequence residues for one accession (versioned or versionless). Params: format=json|fasta, source=auto|ref|full.
- `GET /api/v1/search` — Global cross-module search over 36,549 index records. Params: q (required), type, limit.
- `GET /api/v1/suggest` — Heuristic as-you-type completion over the global index: exact > prefix > word-start > substring > alias > fuzzy correction, ranked by popularity and type order. Params: q (required), type, limit (default 10, max 30).
- `GET /api/v1/compounds` — 1,670 antiviral compounds with virus/pair/paper counts. Params: q, sort, order, page, page_size.
- `GET /api/v1/compounds/{name}` — One antiviral compound with its full virus/evidence list.
- `GET /api/v1/chem/stats` — Chemistry layer stats: PubChem mapping, SMILES, activity rows, virus links.
- `GET /api/v1/chem/compounds` — Chemistry-enriched compounds (PubChem CID/SMILES/formula/MW/XLogP/TPSA + activities). Params: q, virus, has_smiles, has_activity, mapped, sort, order, page, page_size.
- `GET /api/v1/chem/compounds/{id}` — One compound by PVDB-C id or name with chemistry, viruses and explicit activity rows.
- `GET|POST /api/v1/chem/similar` — Tanimoto similarity search over Morgan r=2/2048 fingerprints. Params: smiles (required), top, threshold.
- `GET /api/v1/chem/targets` — Target entities PVDB-T (UniProt atlas + RVPSD models): kind/source/virus filters. Params: q, kind, source, virus, page, page_size.
- `GET /api/v1/chem/targets/{id}` — One target by PVDB-T id or UniProt accession.
- `GET /api/v1/chem/inducers` — Immunity inducers PVDB-I (cleaned from the in-house Excel): type/virus filters, mechanism tags, compound links. Params: q, type, virus, page, page_size.
- `GET /api/v1/chem/inducers/{id}` — One inducer by PVDB-I id.
- `GET /api/v1/chem/literature` — Compound x virus x activity harvest over the tracked corpus (33,325 papers). Params: q, compound, virus, year, has_activity, page, page_size.
- `GET /api/v1/chem/general-antiviral-stats` — Merged general antiviral layer stats: 24,925 compounds (PVDCDB general background 24,595 + avMpNp 209 + AVPCD 266; deduplicated), 24,863 with SMILES, 70,134 activity-row counts, source-presence and overlap/new counts.
- `GET /api/v1/chem/general-antivirals` — General antiviral compounds (not plant-virus-specific): PVDCDB background + avMpNp + AVPCD merged by InChIKey / PubChem CID / normalized name. Params: q (name/formula/id/CID/ChEMBL/source id), source=pvd|avmpnp|avpcd (comma-separated allowed), has_activity, has_structure, sort=name|mw|virus_count|activity_rows|active_rows|target_count, order, page, page_size.
- `GET /api/v1/chem/general-antivirals/{id}` — One general antiviral compound by compound id, source record id or exact name: list fields + SMILES, InChIKey, CAS, RDKit descriptors, NP class, targets/organisms and provenance refs (avMpNp plant/virus records, AVPCD plant/disease records).
- `GET /api/v1/chem/pvdcdb-stats` — Legacy PVDCDB full molecule-layer stats (24,982 molecules incl. 387 plant_virus_direct). The site now exposes the plant subset through /chem/compounds and the general subset through /chem/general-antivirals.
- `GET /api/v1/chem/pvdcdb-molecules` — Legacy PVDCDB molecule-layer endpoint (24,982 rows). Prefer /api/v1/chem/general-antivirals for the deduplicated general layer. Params: q, scope, type, has_activity, has_structure, sort, order, page, page_size.
- `GET /api/v1/chem/pvdcdb-molecules/{id}` — Legacy: one PVDCDB molecule by AVD-* public id, ChEMBL id, CID or exact name.
- `GET /api/v1/chem/compound-targets` — ChEMBL-imported compound-target relations (5,655 virus-organism rows; organism_scope=plant filters to plant-virus organisms). Params: organism_scope, compound, organism, standard_type, q, page, page_size.
- `GET /api/v1/diseases` — Disease entities PVDB-D. Data source priority at read time: curated_v5 > curated_v4 > curated_v3 > curated_v2 > curated > validated > scoped > raw (meta.data_source names the file). curated_v5 = v4 (378 diseases / 510 links: DPV/EPPO + PlantPAD 18 content modules) plus PVDCDB symptom blocks on 91 exact-name matches; curated_v4 remains the PlantPAD-only layer. Params: q, virus, source, confidence, 
- `GET /api/v1/diseases/stats` — Disease layer stats: curated/validated counts, evidence_counts (incl. plantpad), PVDCDB symptom-layer counts, the 150-link pre-gating audit (11.3% strict precision) and the 364-link manual curation audit (supported tier 88.9% true). meta.data_source names the file in use.
- `GET /api/v1/diseases/{id}` — One disease by PVDB-D id or exact name with every virus co-occurrence link (source, match, DOI/PMID, snippet, evidence_status=supported/candidate/rejected/plantpad/unverified, gate_reasons when audited). PlantPAD-derived/enriched entities carry a plantpad block (18 content modules, images, references); name-matched entities carry a pvdcdb block (AVD-D id, 15-class symptom assignments, name-rule ca
- `GET /api/v1/pvdcdb/stats` — PVDCDB symptom-layer stats: 4,831 diseases, 4,870 disease-symptom links, 15 observed classes (source declares 16; AVD-S00001 has no relations), assignment methods (all disease_name_rule_mapping), 1,757 unspecified links, 91 exact-name matches to PVDB-D, 1,812 image URLs.
- `GET /api/v1/pvdcdb/symptoms` — The 15 PVDCDB standardized symptom classes with bilingual labels, per-class link counts and equivalents in this platform 76-term symptom vocabulary. No prose description exists in PVDCDB.
- `GET /api/v1/pvdcdb/diseases` — PVDCDB disease records (4,831) with rule-assigned symptom classes, virus/host counts and image URLs. Params: q (name/symptom), symptom (e.g. symptom_mosaic), page, page_size (default 50, max 500). Assignments are inferred from disease names, not field observations.
- `GET /api/v1/pvdcdb/diseases/{id}` — One PVDCDB disease by AVD-D public id (e.g. AVD-D04430) with its symptom classes, image URLs and virus cross-references.
- `GET /api/v1/plantpad` — PlantPAD disease-module layer (46 records; 18 modules each). Returns identity, host, resolved pathogen group and per-module character counts. Params: q, host, taxon (virus|viroid|fungus|bacterium|unknown), module (only records where that module has text), page, page_size (default 50, max 200). Source: plantpad.samlab.cn public JSON API.
- `GET /api/v1/plantpad/stats` — PlantPAD layer stats: 46 records, module fill counts and total characters, 1,459 images (with phenotype labels/captions), 362 references, and the taxon split (PlantPAD labels every record virus; the builder resolves the pathogen group from the record text and reports disagreements).
- `GET /api/v1/plantpad/{id}` — One PlantPAD record by plantpad_id: all module bodies (HTML-stripped), inline + section references, phenotype tags, host, taxon resolution with evidence, source URL.
- `GET /api/v1/plantpad/modules/{key}` — Flat view of one PlantPAD module across all 46 records (18 keys: definition_types, structure_mode, mode_of_transmission, period_environmental, environmental_conditions, development_process, overwintering, symptoms, signs, resistance_level, infection_mechanism, genes_bacteria, apid_detection, type_of_disease, chemical_control, physical_measures, biological_control, agricultural_control). Params: ta
- `GET /api/v1/plantpad/{id}/images` — Symptom images of one PlantPAD record: URL (COS), size, dimensions, phenotype labels (colour/texture/morphology) and the generated caption. 1,459 images across 46 records.
- `GET /api/v1/control/stats` — Control & detection layer stats: the 12 PVDCDB categories (records, viruses, coverage_level, datasheet_records) plus datasheet counts, from control_index_v2.json (EPPO datasheet merge) or the base control_index.json when v2 is absent. meta.data_source names the file read. Layer covers management measures and detection methods, not drugs.
- `GET /api/v1/control/records` — Control & detection records PVDB-M. Params: category (12 keys), q (action_text/virus/method_label fuzzy), virus (exact), evidence (comma-separated official_status|sentence_quote|datasheet_quote|review_text|in_silico_design|keyword), page, page_size (default 50, max 500).
- `GET /api/v1/control/categories` — The 12 control/detection categories with records, viruses, coverage_level, coverage_rank and datasheet record counts.
- `GET /api/v1/litmin/stats` — Literature-mining layers overview (vector/host/impact/resistance): per-layer stats and manual-audit precision from data/site/literature_mining_audit.json.
- `GET /api/v1/litmin/vector` — Vector-transmission edges mined from 33,325 abstracts (transmission_stated vs detection_only; audited 90%). Params: q, virus, evidence=supported|candidate, page, page_size (max 500).
- `GET /api/v1/litmin/host` — Host-association edges (natural/experimental/detection tiers; tightened list-host rules, re-audit 30/30). Params: q, virus, evidence=supported|candidate, page, page_size.
- `GET /api/v1/litmin/impact` — Quantified yield-loss/economic-impact claims (percent/currency/qualitative; audited 92.5%). Params: q, virus, evidence, page, page_size.
- `GET /api/v1/litmin/resistance` — Host resistance/susceptibility/tolerance claims with cultivar/gene notes (Sw-5b, Tm-1, Ty2, Rx, N...; audited 90%). Params: q, virus, evidence, page, page_size.
- `GET /api/v1/mirna/stats` — miRNA target layer stats (PAmiRDB: custom Smith-Waterman alignment engine + heuristic recheck, NOT a multi-tool consensus): miRNAs, viruses, predicted edges, by_consensus (MEDIUM share), by_status, linked PVDB-T targets and host species. Reads data/site/mirna_target_index.json; meta.data_source names the file. Missing file returns 404 with "layer building, check src/tools/mirna_targets". Predictions, not
- `GET /api/v1/mirna/edges` — Predicted host-miRNA -> viral target edges from data/site/mirna_target_index.json (218,466 orientation-fixed predictions; passed through unchanged). Params: q (edge_id/miRNA/virus/gene/product/host), consensus (HIGH|MEDIUM|LOW), status, seed_perfect (true|false|1|0|yes|no), host (exact host_species), virus (substring of name/accession), gene (substring), tier (all|core|medium|low; core = 14,314-ed
- `GET /api/v1/mirna/chain` — Host-virus miRNA chain aggregates from data/site/mirna_host_chain.json: stats (host species, host-virus pairs, edges, strong edges, loops, top hosts, gene distribution) and paginated pairs (host_species, virus, n_mirna, n_edges, strong_edges, top_mirnas, genes_targeted). Params: host (exact), virus (substring), tier (all|core; core uses mirna_host_chain_core.json), page, page_size (default 50, max
- `GET /api/v1/mirna/antiviral` — CMV esiRNA worked example from NAR 2025 gkaf136 (Knoblich et al., Tables 1-2): 46 virus-derived functional siRNAs, not host miRNAs and not predictions. Includes guide/passenger sequences, AGO arm, slicer cleavage %, symptom-free plant %, edsRNA membership, CMV Fny reference coordinates, local plant-miRNA exact/nearest-match audit, and source metadata. Params: q, rna (RNA2|RNA3), ago (AGO1|AGO2), c
- `GET /api/v1/pamir/genomes/{accession}` — One viral genome with full gene annotation.
- `GET /api/v1/structures/rvpsd/species/{name}` — One species with its full protein-model list.
- `GET /api/v1/structures/vad/species/{key}` — One VAD species with its full protein list.
- `GET /api/v1/phylo/molecular/{family}` — All molecular trees for one virus family.
- `GET /api/v1/literature/years/{year}` — Curated papers for one year (e.g. 2024).
- `GET /api/v1/differential/lexicon` — Host + symptom differential dictionary: 51 symptom tags (bilingual aliases), host alias map and top 500 hosts.
- `GET /api/v1/differential/search` — Host + symptom -> candidate plant viruses. Params: host (Latin/common/Chinese), symptoms (comma-separated tags or Chinese), limit (default 50, max 200), include_review (0/1).

