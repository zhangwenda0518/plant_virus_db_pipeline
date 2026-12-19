PlantVirusDB end_to_end analysis output - README
================================================
Engine version : 1.0.0
Data version   : 2026-12-07
Parameters     : min_len=200, min_containment=0.3, max_sequences=20, kmer_k=21, tree_top_n=5

Files in this directory
------------------------
summary.tsv
  One row per input sequence. Columns (tab-separated):
  query_id, length, status, reason, confidence, best_accession, species_ictv,
  species_ncbi, family, genus, kmer_containment, aligned_identity_pct, n_orfs,
  n_hosts, n_vectors, n_diseases, n_regulatory_rows, n_primers, n_evidence_records, title.
  status is 'classified' or 'uncertain'; reason is empty for classified rows and
  'too_short' / 'below_containment_threshold' for uncertain rows. For uncertain rows the
  species columns and lookup counts describe the best-hit suggestion only and must not be
  read as a classification. aligned_identity_pct is computed for the primary sequence's
  best hit (empty when unavailable/skipped).

blocks.json
  Full machine-readable result (UTF-8 JSON, keys sorted): schema, generated, data_version,
  engine_version, title, params, primary_query_id, summary, sequences, blocks, sources.
  blocks contains: classification, identity, annotation, host_vector, symptoms,
  quarantine, primers, phylogeny, evidence. Blocks describe the primary (first) input
  sequence; `sequences` carries a mini classification for every input sequence.

closest_hits.tsv
  Top k-mer screening hits for the primary sequence (up to 20). Columns:
  query_id, rank, accession, species_ictv, species_ncbi, family, genus, containment,
  jaccard, aligned_identity_pct, length.

orfs.tsv
  Six-frame ORF predictions (ATG start, standard genetic code, minimum 100 nt), top 50
  longest ORFs per sequence. Columns:
  query_id, orf_id, strand, start, end, length_nt, length_aa, protein_preview.
  start/end are 1-based inclusive coordinates on the input sequence (both strands).

tree.newick
  Exploratory neighbour-joining tree built from k-mer Jaccard distances (1 - Jaccard,
  clipped to [0,1]) among the primary query and its top `tree_top_n` reference hits.
  Tips are named query_<id> and ref_<accession> (colon is reserved in Newick and is
  replaced by underscore in the sanitised tip names). Branch lengths are substitutions
  per k-mer position proxy from Jaccard distance; negative NJ limbs are clamped to 0.

manifest.json
  Input sha256/lengths, params, dataset versions, method notes, and size/sha256 for every
  other output file.

uncertain/reasons.json
  JSON object mapping each uncertain query id to {reason, best_containment, best_accession}.
  Always present ({} when every sequence is classified).
uncertain/unclassified.fasta
  FASTA of sequences that were uncertain (present only when at least one is uncertain).
uncertain/README.txt
  Notes on the uncertain output directory.

Methods and boundaries
----------------------
- Screening: scaled MinHash (FracMinHash) canonical k-mer sketch against the reference
  panel (preferring Plant_Virus_Ref.nr.fasta). A 32-bit mixed hash of each canonical
  k-mer is retained if below a fixed 1/16 threshold (about 300 hashes per 5 kb);
  containment = |query sketch INTERSECT ref sketch| / |query sketch|, jaccard =
  |INTERSECT| / |UNION|. This is a fast similarity heuristic, not a diagnostic test.
- Classification: sequence length < min_len -> uncertain/too_short; otherwise best
  containment < min_containment -> uncertain/below_containment_threshold; else
  classified. confidence: high if containment >= 0.8 or aligned identity >= 95%,
  medium if containment >= 0.5, else low. A best hit is a similarity suggestion, not a
  diagnosis.
- aligned_identity_pct (optional): local pairwise alignment identity = identities /
  (identities + mismatches + gap columns) * 100 over the best local alignment, computed
  with Biopython (PairwiseAligner local mode) only for the primary sequence's best hit
  and only when both sequences are <= 20 kb.
- Annotation: six-frame ORF prediction (ATG start only; TAA/TAG/TGA stops; standard
  genetic code; minimum 100 nt). No homology/domain annotation is performed; the protein
  preview is the first 20 translated residues of the predicted frame.
- Phylogeny: neighbour-joining on k-mer Jaccard distance (exploratory; no substitution
  model, alignment or bootstrap).
- Host/vector, disease/symptoms, quarantine, primer and evidence blocks are deterministic
  lookups in the local datasets listed in manifest.json / blocks.sources. Missing rows
  mean 'not curated/matched in this local layer', not a biological or legal negative.
- Quarantine: status varies by jurisdiction and edition; consult the official source_url.
- Evidence records: source-linked candidates; check review_status; empty does not mean
  absence.
