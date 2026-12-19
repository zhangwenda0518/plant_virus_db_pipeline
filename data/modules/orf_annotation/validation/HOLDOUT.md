# HOLDOUT — what this annotation stack does on a virus it has never seen

**Question.** Every number the module published so far was measured on viruses that are *inside* the reference set: B1's 500 CDS hit DIAMOND 99.8 % and named correctly 88.2 % of the time, but half of those queries were themselves in the database. A user who submits a genuinely new virus gets none of that luck. This benchmark measures the difference.

**What is held out.** Nothing was held out of the *annotation* — the annotation is the thing under test. What is held out is the *evidence*: each experiment removes the part of the reference set that would have made the answer easy, physically rebuilds the DIAMOND database, and re-asks the question.

**Three experiments.**

1. *Leave-one-genus-out* on 1549 proteins from 8 genera in 8 families, at four reference-set states (plus the two HMMER-enabled merges of the same queries), scored for coverage and for function-level correctness — the novelty curve.

2. *Whole-genome hold-out* — 6 complete genomes, the deployed pathway (`orf_finder` → lite BLASTP and server DIAMOND → `annotate_engine`) — the user scenario.

3. *Novel-protein reality check* — 70 proteins that nothing names plus 159 disordered proteins — the false-naming rate.

**Provenance.** Local: Windows Git Bash, Python 3.10. Server: `ssh success`, DIAMOND 2.2.5, HMMER 3.4, reference set `~/orfann/A-refset/refprot.faa` (712,070 representatives, post-E). All heavy work ran under `nice -n 10` with 16 threads. Every table below is rendered by `h6_report.py` from `holdout/results/`.

## Experiment 1 — leave-one-genus-out: function transfer onto proteins whose genus is gone

Eight genera, one per family, capped at 200 CDS each (seeded sample, `h1_panels.py`). For every genus the *same* query set is searched against four reference-set states, and each state is named by the deployed `annotate_engine.py`, so the only variable is what the reference set is allowed to know.

| rung | what the reference set contains |
|---|---|
| `L0_full` | refprot as shipped — the query's own protein is in it (the leakage ceiling every GenBank-derived DB has) |
| `L_self` | self-hits removed (pident ≥ 99, cov ≥ 0.9) — **the known-virus baseline**, the same operation as TOOLS_COMPARE.md's *refprot, keep-out applied* row |
| `L_p90` | every ≥ 90 %-identical relative removed — a new species in a known genus |
| `L_p30` | every ≥ 30 %-identical relative removed — **the genus is new to us** (the ‘new virus’ case) |

The removals are physically applied: the reference FASTA is rewritten without those proteins and DIAMOND re-indexes it (`mkfilter.py` + `diamond makedb`), so no ranking trick can leak a removed protein back in.

A *relative* is a reference protein aligned over >= 50 % of the shorter of the two sequences (>= 90 % for the first two rungs) at the rung's identity, and at least 50 residues long.  Coverage against the **shorter** sequence is deliberate: an earlier version also demanded >= 50 % of the query, and that left every short reference protein lying entirely inside a long polyprotein in the database -- a 259 aa protein 100 % identical to a 9 % stretch of a 2,866 aa orthotospovirus polyprotein survived the *novel* filter and was then named at 100 % identity.  Removing those fragments is what *this virus is not in the database* has to mean; the numbers below are from that tightened rule.

### Per-genus results (all four rungs)

| genus | rung | n | % hit | % named | % gene-call gate | median best-hit %id | class precision % | class coverage % | name agreement % (alias) |
|---|---|---|---|---|---|---|---|---|---|
| Potyvirus | `L0_full` | 200 | 99.5 | 99.5 | 99.5 | 100.0 | 96.9 | 96.4 | 98.0 |
| Potyvirus | `L_self` | 200 | 97.5 | 97.5 | 97.5 | 80.3 | 94.6 | 90.6 | 94.4 |
| Potyvirus | `L_p90` | 200 | 97.0 | 97.0 | 97.0 | 73.1 | 95.1 | 90.1 | 93.3 |
| Potyvirus | `L_p30` | 200 | 80.5 | 80.5 | 27.5 | 26.5 | 84.9 | 61.5 | 75.2 |
| Potyvirus | `L0_full+hmm` | 200 | 99.5 | 99.5 | 99.5 | 100.0 | 96.9 | 96.4 | 98.0 |
| Potyvirus | `L_p30+hmm` | 200 | 80.5 | 99.0 | 99.0 | 26.5 | 87.6 | 77.6 | 76.8 |
| Begomovirus | `L0_full` | 200 | 100.0 | 100.0 | 100.0 | 96.2 | 97.3 | 77.0 | 88.0 |
| Begomovirus | `L_self` | 200 | 100.0 | 100.0 | 100.0 | 92.2 | 97.2 | 73.8 | 86.5 |
| Begomovirus | `L_p90` | 200 | 100.0 | 100.0 | 100.0 | 87.2 | 94.6 | 74.9 | 86.5 |
| Begomovirus | `L_p30` | 200 | 86.0 | 86.0 | 66.5 | 70.6 | 92.6 | 60.4 | 80.8 |
| Begomovirus | `L0_full+hmm` | 200 | 100.0 | 100.0 | 100.0 | 96.2 | 97.3 | 77.0 | 88.0 |
| Begomovirus | `L_p30+hmm` | 200 | 86.0 | 100.0 | 100.0 | 70.6 | 85.8 | 67.9 | 77.0 |
| Orthotospovirus | `L0_full` | 200 | 100.0 | 100.0 | 100.0 | 98.8 | 95.9 | 88.7 | 81.0 |
| Orthotospovirus | `L_self` | 200 | 99.5 | 99.5 | 98.0 | 88.4 | 94.1 | 83.5 | 58.3 |
| Orthotospovirus | `L_p90` | 200 | 99.5 | 99.5 | 97.0 | 77.3 | 94.0 | 82.7 | 65.3 |
| Orthotospovirus | `L_p30` | 200 | 56.0 | 56.0 | 3.0 | 25.2 | 68.1 | 36.8 | 50.9 |
| Orthotospovirus | `L0_full+hmm` | 200 | 100.0 | 100.0 | 100.0 | 98.8 | 95.9 | 88.7 | 81.0 |
| Orthotospovirus | `L_p30+hmm` | 200 | 56.0 | 99.5 | 99.5 | 25.2 | 78.7 | 75.2 | 58.3 |
| Carlavirus | `L0_full` | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 98.1 | 93.4 | 97.5 |
| Carlavirus | `L_self` | 200 | 100.0 | 100.0 | 100.0 | 74.0 | 90.1 | 86.8 | 91.0 |
| Carlavirus | `L_p90` | 200 | 100.0 | 100.0 | 100.0 | 70.5 | 91.8 | 86.8 | 91.0 |
| Carlavirus | `L_p30` | 200 | 54.5 | 54.5 | 10.5 | 27.5 | 80.4 | 46.7 | 85.3 |
| Carlavirus | `L0_full+hmm` | 200 | 100.0 | 100.0 | 100.0 | 100.0 | 98.1 | 93.4 | 97.5 |
| Carlavirus | `L_p30+hmm` | 200 | 54.5 | 100.0 | 100.0 | 27.5 | 88.1 | 84.4 | 76.5 |
| Polerovirus | `L0_full` | 200 | 100.0 | 99.5 | 100.0 | 100.0 | 84.5 | 69.0 | 72.4 |
| Polerovirus | `L_self` | 200 | 99.5 | 99.5 | 94.5 | 87.5 | 73.0 | 52.9 | 53.8 |
| Polerovirus | `L_p90` | 200 | 99.5 | 99.5 | 92.5 | 80.8 | 75.0 | 55.2 | 55.3 |
| Polerovirus | `L_p30` | 200 | 68.5 | 67.5 | 12.5 | 34.0 | 74.5 | 43.7 | 40.0 |
| Polerovirus | `L0_full+hmm` | 200 | 100.0 | 99.5 | 100.0 | 100.0 | 84.5 | 69.0 | 72.4 |
| Polerovirus | `L_p30+hmm` | 200 | 68.5 | 99.5 | 99.5 | 34.0 | 84.1 | 79.3 | 47.2 |
| Ampelovirus | `L0_full` | 200 | 100.0 | 97.5 | 100.0 | 100.0 | 96.2 | 91.0 | 92.3 |
| Ampelovirus | `L_self` | 200 | 93.0 | 91.0 | 79.5 | 82.2 | 88.2 | 81.1 | 76.4 |
| Ampelovirus | `L_p90` | 200 | 91.5 | 89.5 | 76.0 | 68.4 | 86.7 | 76.6 | 74.3 |
| Ampelovirus | `L_p30` | 200 | 63.0 | 61.5 | 7.5 | 26.8 | 62.5 | 36.0 | 75.6 |
| Ampelovirus | `L0_full+hmm` | 200 | 100.0 | 98.0 | 100.0 | 100.0 | 96.2 | 91.0 | 91.8 |
| Ampelovirus | `L_p30+hmm` | 200 | 63.0 | 89.0 | 89.5 | 26.8 | 70.4 | 51.4 | 65.7 |
| Fijivirus | `L0_full` | 149 | 100.0 | 99.3 | 100.0 | 99.7 | 100.0 | 46.2 | 73.0 |
| Fijivirus | `L_self` | 149 | 87.9 | 75.8 | 68.5 | 41.1 | 100.0 | 76.9 | 33.6 |
| Fijivirus | `L_p90` | 149 | 75.8 | 67.8 | 45.0 | 26.3 | 100.0 | 76.9 | 22.8 |
| Fijivirus | `L_p30` | 149 | 54.4 | 54.4 | 1.3 | 23.8 | 100.0 | 76.9 | 17.3 |
| Fijivirus | `L0_full+hmm` | 149 | 100.0 | 99.3 | 100.0 | 99.7 | 100.0 | 46.2 | 73.0 |
| Fijivirus | `L_p30+hmm` | 149 | 54.4 | 98.0 | 98.0 | 23.8 | 100.0 | 76.9 | 13.7 |
| Badnavirus | `L0_full` | 200 | 100.0 | 98.0 | 100.0 | 100.0 | 98.3 | 80.6 | 69.9 |
| Badnavirus | `L_self` | 200 | 96.5 | 94.5 | 88.0 | 76.7 | 88.2 | 62.5 | 48.7 |
| Badnavirus | `L_p90` | 200 | 96.5 | 94.5 | 87.0 | 73.9 | 89.8 | 73.6 | 52.4 |
| Badnavirus | `L_p30` | 200 | 37.5 | 37.5 | 0.0 | 25.1 | 63.6 | 19.4 | 21.3 |
| Badnavirus | `L0_full+hmm` | 200 | 100.0 | 99.0 | 100.0 | 100.0 | 98.3 | 80.6 | 69.7 |
| Badnavirus | `L_p30+hmm` | 200 | 37.5 | 96.5 | 97.5 | 25.1 | 78.6 | 45.8 | 20.7 |

### Macro average over the eight genera

| rung | genera | % any hit | % named | % informative hit at ≥30 % id / ≥50 % cov | % informative hit at ≥40 % id / ≥60 % cov | % gene-call gate | class precision | class coverage | name agreement of named | name agreement of all | class assigned where gold has none |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `L0_full` | 8 | 99.9 | 99.2 | 99.2 | 99.2 | 99.9 | 95.9 | 80.3 | 84.0 | 83.4 | 2.9 |
| `L_self` | 8 | 96.7 | 94.7 | 89.9 | 86.5 | 90.8 | 90.7 | 76.0 | 67.8 | 65.2 | 6.7 |
| `L_p90` | 8 | 95.0 | 93.5 | 86.9 | 82.0 | 86.8 | 90.9 | 77.1 | 67.6 | 64.9 | 7.0 |
| `L_p30` | 8 | 62.5 | 62.2 | 14.0 | 13.5 | 16.1 | 78.3 | 47.7 | 55.8 | 37.0 | 6.0 |
| `L0_full+hmm` | 8 | 99.9 | 99.4 | 99.4 | 99.4 | 99.9 | 95.9 | 80.3 | 83.9 | 83.4 | 2.9 |
| `L_p30+hmm` | 8 | 62.5 | 97.7 | 14.1 | 13.5 | 97.9 | 84.2 | 69.8 | 54.5 | 53.3 | 7.2 |

**The novelty gap** (known-virus baseline `L_self` → novel `L_p30`, macro over 8 genera):

| metric | known virus (`L_self`) | new genus (`L_p30`) | change |
|---|---|---|---|
| proteins with any hit | 96.7 | 62.5 | -34.2 pts |
| proteins that get a name | 94.7 | 62.2 | -32.5 pts |
| named hits that also clear ≥30 % id / ≥50 % cov | 89.9 | 14.0 | -75.9 pts |
| named hits that also clear ≥40 % id / ≥60 % cov | 86.5 | 13.5 | -73.0 pts |
| proteins that clear the gene-call gate | 90.8 | 16.1 | -74.7 pts |
| class coverage (right class / class-bearing gold) | 76.0 | 47.7 | -28.3 pts |
| class precision (right / committed) | 90.7 | 78.3 | -12.4 pts |
| name agreement, all proteins | 65.2 | 37.0 | -28.2 pts |

### Finding: on novel proteins the `is_gene_call` gate stops discriminating

| rung | proteins | gate fired on the DIAMOND clause | gate fired on the HMMER clause | gate fired at all |
|---|---|---|---|---|
| `L_self` | 1549 | 1417 (91.5 %) | 0 (0.0 %) | 1417 (91.5 %) |
| `L_p90` | 1549 | 1366 (88.2 %) | 0 (0.0 %) | 1366 (88.2 %) |
| `L_p30` | 1549 | 257 (16.6 %) | 0 (0.0 %) | 257 (16.6 %) |
| `L_p30+hmm` | 1549 | 257 (16.6 %) | 1510 (97.5 %) | 1516 (97.9 %) |

The gate is an OR of three clauses. With homology weakened, the domain clause takes over: at `L_p30` the DIAMOND clause survives on a sixth of the proteins while the HMMER clause fires on almost all of them, so `is_gene_call = 1` no longer means 'a gene was identified'. For a new virus the useful selector is the DIAMOND clause (`call_reason` starting with `diamond(`), not `is_gene_call`.

## Experiment 2 — whole-genome hold-out, end to end

The real user scenario: one genome in, ORFs predicted, proteins annotated, compared with the GenBank annotation of the same genome.

### First finding: this pool cannot supply a genome that is absent from the reference

36 complete genomes with ≥ 3 annotated CDS were scored against the 712 k reference (`results/exp2_maxid.tsv`). **35 of 36 have at least one protein at 100 % identity and no genome has a maximum identity below 90 %** — so ‘a complete genome that is not in refprot’ does not exist in this pool. That is structural, not an accident: `refprot` is built from the RefSeq viral release + RVDB + Swiss-Prot, and the genome pool is drawn from the same public sequence space.

Novelty is therefore created by reference-set surgery — the same operation a genuinely new virus would experience — instead of pretending a held-out genome is out of the reference when it is not.

For each genome the removal set is computed from the genome's own **annotated** proteins — a fixed, non-circular definition of 'this virus' — and then the genome's **predicted** ORFs are searched against the reduced reference. The offline lite reference is treated the same way: `lite_filt` drops the entries that are ≥ 30 %-identical relatives of the six genomes (1,128 of the 15,000).

| accession | family | proteins | max %id to refprot | proteins ≥ 90 % | proteins ≥ 99 % | proteins found in the lite ref |
|---|---|---|---|---|---|---|
| AF448058.2 | Geminiviridae | 8 | 100.0 | 8 | 1 | 2 |
| BK068692.1 | Solemoviridae | 5 | 100.0 | 5 | 5 | 3 |
| LC491285.1 | Betaflexiviridae | 5 | 100.0 | 5 | 2 | 2 |
| MH898525.1 | Betaflexiviridae | 3 | 100.0 | 3 | 3 | 1 |
| MK135436.1 | Betaflexiviridae | 3 | 100.0 | 3 | 1 | 1 |
| MN022371.1 | Betaflexiviridae | 4 | 97.3 | 4 | 0 | 2 |
| MN831440.1 | Solemoviridae | 3 | 100.0 | 3 | 3 | 2 |
| MT302547.1 | Rhabdoviridae | 5 | 100.0 | 5 | 1 | 5 |
| MZ217773.1 | Geminiviridae | 6 | 100.0 | 6 | 2 | 1 |
| NC_001469.1 | Tombusviridae | 5 | 100.0 | 4 | 2 | 5 |
| NC_003535.1 | Tombusviridae | 6 | 100.0 | 6 | 4 | 6 |
| NC_003756.1 | Tombusviridae | 4 | 100.0 | 4 | 4 | 3 |
| NC_005974.1 | Rhabdoviridae | 7 | 100.0 | 7 | 7 | 7 |
| NC_013022.2 | Geminiviridae | 6 | 100.0 | 5 | 1 | 1 |
| NC_016440.1 | Betaflexiviridae | 6 | 100.0 | 6 | 3 | 3 |
| NC_024810.1 | Geminiviridae | 6 | 100.0 | 6 | 5 | 1 |
| NC_026819.1 | Caulimoviridae | 6 | 100.0 | 6 | 5 | 4 |
| NC_028244.1 | Rhabdoviridae | 10 | 100.0 | 10 | 10 | 7 |
| NC_032405.1 | Tombusviridae | 6 | 100.0 | 6 | 6 | 5 |
| NC_034247.1 | Solemoviridae | 7 | 100.0 | 7 | 7 | 5 |
| NC_038986.1 | Caulimoviridae | 3 | 100.0 | 3 | 3 | 1 |
| NC_038995.1 | Caulimoviridae | 3 | 100.0 | 3 | 3 | 1 |
| NC_040549.1 | Tombusviridae | 8 | 100.0 | 8 | 8 | 6 |
| NC_040712.1 | Caulimoviridae | 4 | 100.0 | 4 | 4 | 3 |
| NC_040807.1 | Caulimoviridae | 5 | 100.0 | 5 | 5 | 4 |
| NC_055489.1 | Geminiviridae | 6 | 100.0 | 6 | 6 | 0 |
| NC_055577.1 | Solemoviridae | 5 | 100.0 | 5 | 5 | 5 |
| NC_076633.1 | Betaflexiviridae | 6 | 100.0 | 6 | 6 | 2 |
| NC_116528.1 | Solemoviridae | 7 | 100.0 | 7 | 7 | 4 |
| OK624603.1 | Caulimoviridae | 3 | 100.0 | 3 | 3 | 2 |
| OQ256237.1 | Rhabdoviridae | 7 | 100.0 | 7 | 7 | 5 |
| OR193176.1 | Tombusviridae | 5 | 100.0 | 5 | 5 | 2 |
| OR227650.1 | Rhabdoviridae | 6 | 100.0 | 6 | 2 | 5 |
| PP683457.1 | Solemoviridae | 6 | 100.0 | 6 | 4 | 4 |
| PP711309.1 | Rhabdoviridae | 6 | 100.0 | 6 | 6 | 5 |
| U77963.1 | Geminiviridae | 7 | 100.0 | 7 | 4 | 4 |

### The six genomes (one per family, least-represented first)

| accession | family | species | annotated CDS | max %id | proteins ≥ 90 % | proteins ≥ 99 % |
|---|---|---|---|---|---|---|
| MN022371.1 | Betaflexiviridae | Actinidia seed-borne latent like virus | 4 | 97.3 | 4 | 0 |
| NC_038986.1 | Caulimoviridae | Dioscorea bacilliform RT virus 1 | 3 | 100.0 | 3 | 3 |
| NC_013022.2 | Geminiviridae | Ipomoea yellow vein virus | 6 | 100.0 | 5 | 1 |
| MT302547.1 | Rhabdoviridae | Citrus-associated rhabdovirus | 5 | 100.0 | 5 | 1 |
| MN831440.1 | Solemoviridae | Ginkgo biloba sobemo-like virus | 3 | 100.0 | 3 | 3 |
| NC_001469.1 | Tombusviridae | Cucumber necrosis virus | 5 | 100.0 | 4 | 2 |

### Per-method result (6 genomes, pooled)

| path | ORFs | % ORFs annotated | % ORFs gene-call | gold CDS recovered | % gold CDS gene-called (any evidence) | % gold CDS gene-called by the DIAMOND clause only | class comparisons | class precision | ORFs named outside any gene | % of ORFs |
|---|---|---|---|---|---|---|---|---|---|---|
| server DIAMOND vs refprot as shipped | 690 | 91.9 | 95.8 | 96.2 | 96.2 | 96.2 | 13/16 | 81.2 | 2 | 0.3 |
| server DIAMOND vs refprot − ≥90 % relatives | 690 | 91.9 | 94.2 | 96.2 | 96.2 | 88.5 | 13/16 | 81.2 | 2 | 0.3 |
| server DIAMOND vs refprot − ≥30 % relatives | 690 | 90.0 | 91.9 | 96.2 | 92.3 | 3.8 | 12/15 | 80.0 | 2 | 0.3 |
| offline BLASTP vs lite ref as shipped | 690 | 95.8 | 95.8 | 96.2 | 96.2 | 96.2 | 13/15 | 86.7 | 0 | 0.0 |
| offline BLASTP vs lite ref − ≥30 % relatives | 690 | 43.5 | 43.5 | 96.2 | 15.4 | 15.4 | 2/2 | 100.0 | 0 | 0.0 |

Definition notes: *recovered* = a predicted ORF covers ≥ 90 % of the gold CDS on the same strand; *gene-called* = that ORF also clears `is_gene_call`; *named outside any gene* = the ORF carries a semantic class but less than half of its own nucleotides fall inside an annotated CDS (a genuine false call, as opposed to the nested-fragment ORFs that the 94.7 % ORF false-positive rate is made of).  The lite path has no `is_gene_call` column of its own -- `lite_annotate.py` already gates on E ≤ 1e-3, ≥ 30 % identity and ≥ 60 % query coverage -- so its gene-call column equals its annotated column by construction.

One annotated CDS is never recovered: NP_040953.2 in NC_001469.1 (replicase, 2457 nt) is covered by at most 62 % by any predicted ORF. It is the readthrough product of an overlapping CDS in the same genome, so it contains an in-frame stop and a stop-free caller cannot represent it -- the same class of CDS that `ORF_RECOVERY.md` already accounted for (3 of 195), not a regression here.

### Per genome: % of the genome's annotated CDS that receive an evidence-gated gene call

| accession | ORFs | gold CDS | refprot as shipped | − ≥90 % relatives | − ≥30 % relatives | lite ref as shipped | lite ref − ≥30 % relatives |
|---|---|---|---|---|---|---|---|
| NC_038986.1 | 81 | 3 | 100.0 | 100.0 | 100.0 | 100.0 | 33.3 |
| NC_013022.2 | 35 | 6 | 100.0 | 100.0 | 100.0 | 100.0 | 16.7 |
| NC_001469.1 | 81 | 5 | 80.0 | 80.0 | 80.0 | 80.0 | 40.0 |
| MN022371.1 | 168 | 4 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 |
| MT302547.1 | 230 | 5 | 100.0 | 100.0 | 80.0 | 100.0 | 0.0 |
| MN831440.1 | 95 | 3 | 100.0 | 100.0 | 100.0 | 100.0 | 0.0 |

## Experiment 3 — the novel-protein reality check (anti-hallucination)

Population A: the 70 cross-species E0 families in `analysis/hyp_protein/cross63.faa`. `cross70_verdict.tsv` records an independent verdict for every one of them and `real_informative = no` for all 70 — nothing in Swiss-Prot, virus-NR or RVDB names them.

Population B: every CDS in `cds_annot.tsv` with pLDDT < 50 (159 rows, the disordered tail of the pool), reported twice: over the whole set and over the subset whose own gold label is uninformative.

| variant | set | n | named | class assigned | gene-call gate | name came from a hit at ≥50 % id and ≥0.6 cov | FALSE NAMING (class with no strong support) | gold informative | gold right |
|---|---|---|---|---|---|---|---|---|---|
| deployed_diamond_hmmer | cross63 | 70 | 7 | 3 | 70 | 2 | 1 | 0 | 0 |
| deployed_diamond_hmmer | plddt_lt50 | 159 | 13 | 6 | 159 | 2 | 4 | 24 | 1 |
| diamond_only | cross63 | 70 | 4 | 3 | 70 | 2 | 1 | 0 | 0 |
| diamond_only | plddt_lt50 | 159 | 8 | 5 | 159 | 2 | 3 | 24 | 0 |

| identity of the hit that supplied the name (class-assigned rows) | rows |
|---|---|
| 50<=pid<90 | 8 |
| 30<=pid<50 | 2 |
| pid<30 | 7 |

The support test is applied to the hit that **supplied the name** (`naming_ref`), not to the best hit. That matters: `annotate_engine` walks up to 25 hits and skips every uninformative one, including the query's own `hypothetical protein` entry, so a protein nothing names can still receive a class from a lower-ranked relative. Judging the best hit would have reported 100 % identity for every row and hidden the mechanism entirely.

Two columns deserve a word. *gene-call gate* reads 70/70 for the cross-species set: the gate fires on almost every one of them because these proteins **are** in the reference (they come from our own CDS pool) -- `is_gene_call = 1` here means 'this sequence exists in the database', not 'a function was identified', which is exactly the misreading the module must not invite. And *gold right* is 0 of 24 class-bearing gold labels in the pLDDT set: the pipeline names only a handful of the 159, so this is a coverage failure, not a precision failure -- it cannot be wrong about a protein it does not name.

### The names the pipeline invents for the cross-species E0 set

| variant | qid | assigned | naming-hit %id | cov | naming hit's own description |
|---|---|---|---|---|---|
| diamond_only | X__0029 | coat protein | 56.4 | 0.95 | hypothetical protein |
| diamond_only | X__0032 | coat protein | 54.5 | 1.00 | hypothetical protein |
| diamond_only | X__0062 | coat protein | 27.5 | 0.46 | hypothetical protein 4 |
| deployed_diamond_hmmer | X__0029 | coat protein | 56.4 | 0.95 | hypothetical protein |
| deployed_diamond_hmmer | X__0032 | coat protein | 54.5 | 1.00 | hypothetical protein |
| deployed_diamond_hmmer | X__0062 | coat protein | 27.5 | 0.46 | hypothetical protein 4 |

## Published reference point (quoted, not re-run)

From `validation/TOOLS_COMPARE.md` (benchmark B1, 500 CDS, seed 20261031) -- the numbers this benchmark had to test:

| B1 row | % hit | % named | name precision (alias) |
|---|---|---|---|
| DIAMOND --very-sensitive, 447 plant-virus queries | 99.8 | 87.5 | 88.2 |
| refprot, no keep-out | 99.8 | 72.7 | 83.4 |
| refprot, keep-out applied | 93.7 | 55.7 | 77.9 |
| de-leaked (own protein removed), --very-sensitive | 84.1 | 70.5 | 77.4 |

Those rows are read from the published document; they are quoted for context and were not recomputed. Two definitional differences matter when comparing them with Experiment 1: B1 scored the *raw best-hit product string*, this benchmark scores the `canonical_function` that `annotate_engine.py` finally emits, and B1 applied an accession blacklist while Experiment 1 removes proteins by similarity. `TOOLS_COMPARE.md`'s 20-row manual check found the alias test has no false positives and a large false-negative rate (9 of 10 'nomatch' rows were in fact the same gene), so every name-agreement column here is a lower bound.

## What this benchmark does *not* measure

* **Spliced / readthrough CDS.** A stop-free ORF caller cannot represent them; GOLD V1 already showed they are the whole of the missing 5.3 %.

* **RNA editing, ribosomal frameshift, re-initiation.** Out of scope here (`editing_check.py` probes them; `NOTES_D.md` documents the organelle layer).

* **A genome genuinely absent from `refprot`.** Experiment 2 shows none exists in this pool; the novel state is created by removing relatives. The `verify` stage bounds how complete that removal is: after the p30 filter no surviving hit reaches 30 % identity.

* **HMMER as a standalone namer on novel proteins.** It is measured only through the deployed merge (`+hmm` rows); B1 covers the standalone HMM paths.

## What the tool can and cannot do for a new virus

**On a virus whose genus is absent from the reference set** the stack still finds a homolog for 62.5% of its proteins (vs 96.7% when the genus is present), gives 62.2% of them a name (vs 94.7%), and clears the >=40%-identity / >=60%-coverage gene-call gate for 16.1% (vs 90.8%). Precision is *not* what collapses: among the proteins it still commits to, the right semantic class comes back 78.3% of the time (vs 90.7%), so the failure mode on a new virus is **silence, not invention** -- the share of class-bearing proteins that receive the correct class falls from 76.0% to 47.7%. Whole-genome end-to-end says the same thing in the form a user feels it: 96.2% of GenBank CDS are recovered as ORFs whatever the reference contains, but the share that also gets an evidence-gated gene call falls from 96.2% (reference as shipped) to 88.5% (a new species in a known genus) to 3.8% (a new genus); through the offline lite reference the same number is 96.2% as shipped and 15.4% once its relatives are stripped out. Those are the DIAMOND clause alone; counting the whole evidence gate instead, the new-genus genome figure is 92.3% -- but that gate also fires on 97.9% of novel proteins, so it measures the domain models rather than the genes. The anti-hallucination probe is the reassuring number: of 70 proteins that nothing in Swiss-Prot, virus-NR or RVDB names, 3 receive a semantic class at all, and in 1 of those cases the name rests on a hit below 50% identity. **What it cannot do**: name a protein whose family-level relative is missing; say how much of a call to trust -- a remote-homology transfer and a 99%-identity transfer both leave the row with `function_source = homology`; or recognise that a genuinely novel protein is novel, which is why the honest instruction for a new virus is to read `diamond_pid` and `is_gene_call` per row instead of the annotated fraction. **With the domain layer switched on** the picture changes shape rather than improving: 97.7% of the novel proteins then receive a label (vs 62.2% from homology alone) and correct-class coverage rises from 47.7% to 69.8%, but the labels are domain-level and the gate fires on 97.9% of the proteins, so `is_gene_call` stops separating 'a gene was found' from 'some Pfam model matched'.


### The one number to quote

Known virus -> new genus, macro over 8 genera, same queries, same code:

|  | known virus (`L_self`) | new genus (`L_p30`) | delta |
|---|---|---|---|
| gene-call rate | 90.8 % | 16.1 % | -74.7 pts |
| correct-class coverage | 76.0 % | 47.7 % | -28.3 pts |
| class precision when it commits | 90.7 % | 78.3 % | -12.4 pts |

---

## Reproduce

```bash
cd 24.orf_annotation/validation/holdout
python -I h0_common.py --selftest     # class map
bash run_holdout.sh                   # everything
bash run_holdout.sh local             # metrics only, from results/raw
bash run_holdout.sh report            # rebuild this file
```

Remote tree (all under `$HOME`): `orfann/H-holdout/{in,work,out,log}`; the reference set is only ever read. Delete `orfann/H-holdout/work` to reclaim the 18 GB of filtered FASTA.

| file | role |
|---|---|
| `h0_common.py` | paths, the semantic class maps, B1-compatible name matching, TSV/FASTA IO |
| `h1_panels.py` | builds every panel (seeded: 200 CDS/genus, 36 Exp2 candidates, 70+159 Exp3) |
| `mkfilter.py` | server: decide near relatives and rewrite refprot.faa at a removal level |
| `run_server.sh` | server: DIAMOND ladder, makedb, HMMER pool, p30 verification |
| `h2_server.sh` | local driver: push / start / wait / pull |
| `h3_exp1.py` | Exp1 metrics through the deployed annotate_engine.py |
| `h4_exp2.py` | Exp2 prepare (ORFs, lite ref) and per-genome scoring |
| `h5_exp3.py` | Exp3 false-naming probe on cross63 + pLDDT<50 |
| `h6_report.py` | renders this document from results/ |
| `run_holdout.sh` | one-shot orchestrator |