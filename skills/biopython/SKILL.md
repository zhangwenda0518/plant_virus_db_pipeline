---
name: biopython
description: Biopython 1.88 guidance for sequence I/O (FASTA/GenBank/FASTQ), alignments, phylogenetics, structures, motifs, BLAST and NCBI Entrez. Use for runnable Python code and format or algorithm questions; PVDP tools stay first for database records.
version: "1.5-pvdp.1"
keywords: seqio, bio.seqio, entrez, bio.entrez, efetch, esearch, bio.blast, ncbi blast, ncbiwww, pairwisealigner, bio.align, alignio, bio.phylo, newick, phyloxml, bio.pdb, mmcif, bio.sequtils, gc_fraction, molecular_weight, bio.motifs, 读取fasta, 解析genbank, biopython脚本
---
# Biopython (PVDP runtime edition, derived from upstream 1.5, targets Biopython 1.88)

## Scope first
- This PVDP runtime has no Python or Bash executor. When this skill is selected, write complete runnable code for the user to run locally; say it was not executed here, never claim you ran it, and never invent its output.
- If the user wants real PVDP data or a platform analysis (records, sequences, FASTA export, primers, phylogeny, structures), call PVDP tools first (get_sequence, dataset_query, seqkit_*, sequence_stats, design_primers, submit_analysis, ...) and report their actual results. Use Biopython for user-requested Python scripts, custom upstream files, or format/algorithm explanations that PVDP tools do not cover.
- Setup: Python >= 3.10 plus NumPy, `pip install "biopython==1.88"`. Validate a script on a small input first.

## Sequences and file I/O (Bio.Seq, Bio.SeqIO, Bio.SeqUtils)
```python
from Bio import SeqIO
from Bio.Seq import Seq
from Bio.SeqUtils import gc_fraction, molecular_weight

for rec in SeqIO.parse("in.fasta", "fasta"):   # lazy iterator: consume it while the handle is open
    print(rec.id, len(rec.seq), f"{gc_fraction(rec.seq):.2%}")
rec = SeqIO.read("one.gb", "genbank")           # requires exactly one record
SeqIO.convert("in.gb", "genbank", "out.fasta", "fasta")
s = Seq("ATGGCCTAA")
s.reverse_complement(); s.transcribe(); s.translate(table=1, to_stop=True)
molecular_weight(s, seq_type="DNA")
```
- Formats: fasta, genbank, fastq, embl, clustal, phylip. The format string must match the file, otherwise parsing fails or misreads records (often ValueError: EOF).
- Translate a validated complete CDS with `cds=True` and the right `table=`; for partial or unknown frames state the frame and code you assumed.

## Alignments (Bio.Align, Bio.AlignIO)
```python
from Bio import Align, AlignIO
al = Align.PairwiseAligner(); al.mode = "global"   # or "local"; set match/mismatch/gap scores explicitly
al.score("ACCGGT", "ACGGT"); print(al.align("ACCGGT", "ACGGT")[0])
msa = AlignIO.read("aligned.fasta", "fasta")         # every row must already be aligned (equal length)
```
- Since Biopython 1.86 the default PairwiseAligner gap score is -1 (was 0); set `al.gap_score = 0` only to reproduce old tie-heavy output. Report mode and scores.

## Phylogenetics (Bio.Phylo)
```python
from Bio import Phylo, AlignIO
from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor
tree = Phylo.read("tree.nwk", "newick")             # also "nexus", "phyloxml"
print(tree.distance("A", "B")); Phylo.draw_ascii(tree)
msa = AlignIO.read("aligned.fasta", "fasta")
dm = DistanceCalculator("identity").get_distance(msa)   # identity, blastn, trans, blosum62, pam250
Phylo.write(DistanceTreeConstructor().nj(dm), "nj.nwk", "newick")
```
- These are scoring-matrix distances, not substitution-model likelihoods. NJ is unrooted (rooting needs justification); UPGMA assumes clock-like distances. NJ on identity is exploratory only; for publication trees use PVDP evolution tools or a proper model-based program, and report alignment trimming, model and support values.

## NCBI Entrez and BLAST (Bio.Entrez, Bio.Blast)
```python
import os
from Bio import Entrez, SeqIO
Entrez.email = "you@example.org"      # required by NCBI; never hardcode secrets
Entrez.tool = "pvdp-script"
Entrez.api_key = os.environ.get("NCBI_API_KEY") or None   # optional: 10 req/s instead of 3
h = Entrez.esearch(db="nucleotide", term="Potyvirus[Organism] AND complete genome[Title]", retmax=5)
res = Entrez.read(h); h.close(); print(res["Count"], res["IdList"])
h = Entrez.efetch(db="nucleotide", id="NC_001445", rettype="gb", retmode="text")
rec = SeqIO.read(h, "genbank"); h.close()

from Bio.Blast import NCBIWWW, NCBIXML
h = NCBIWWW.qblast("blastn", "nt", str(rec.seq), format_type="XML2_S")   # slow: cache the result
br = NCBIXML.read(h)
for aln in br.alignments[:5]:
    print(aln.title, aln.hsps[0].expect, aln.hsps[0].identities)
```
- For large jobs batch with Entrez history (`usehistory="y"`, WebEnv/query_key) or run local BLAST; cache downloads; handle HTTP 400 (bad accession) and retry transient 429/5xx with backoff. Do not send private or unpublished sequences to NCBI without user consent.

## Structures and other modules (Bio.PDB, Bio.motifs, Bio.Restriction)
```python
from Bio.PDB import PDBParser, MMCIFParser
st = PDBParser(QUIET=True).get_structure("s", "model.pdb")   # model -> chain -> residue -> atom
d = st[0]["A"][10]["CA"] - st[0]["A"][20]["CA"]               # distance in angstrom
mm = MMCIFParser(QUIET=True).get_structure("m", "model.cif")
```
- QUIET only silences warnings; inspect them for missing atoms or disorder. DSSP secondary structure needs the external executable.
- Motifs: `Bio.motifs.read(handle, "jaspar")` or `motifs.parse(...)`; restriction sites: Bio.Restriction; population-genetics file parsing: Bio.PopGen (statistics need external programs).

## Version pitfalls and reproducibility
- Removed in 1.86: Bio.HMM, Bio.MarkovModel, Bio.Application; use hmmlearn and subprocess instead.
- Record versions, input accession or checksum, genetic code table and all scoring parameters. The full upstream notes (sequence_io, alignment, databases, blast, phylogenetics, structure, advanced, review) are stored beside this skill for maintainers; this runtime cannot open them.
