PlantVirusDB end_to_end analysis - uncertain output directory
============================================================

This directory always exists so downstream consumers can rely on it.

Files:
  reasons.json
    JSON object mapping each uncertain query id to:
      {"reason": "too_short" | "below_containment_threshold",
       "best_containment": number,
       "best_accession": string}
    It is {} when every input sequence was classified.

  unclassified.fasta
    FASTA of the uncertain input sequences (normalised uppercase; U -> T), wrapped at
    70 nt. Present only when at least one sequence is uncertain.

Reason codes:
  too_short                     sequence length < params.min_len
  below_containment_threshold   best k-mer containment < params.min_containment

Uncertain means the automated similarity/length criteria were not met; it is not a
negative diagnosis. See ../README.txt and ../blocks.json for the best-hit suggestions.
