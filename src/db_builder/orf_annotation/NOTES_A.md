# NOTES_A -- reference set + ORF/annotation engine

Nightly build 2026-10-31, Agent A. Module `src/db_builder/orf_annotation`.
All heavy work ran on `success` under `nice -n 10` (reniced to 15), ≤48 threads.

## 1. Deliverables

| # | deliverable | local | server |
|---|---|---|---|
| 1 | curated reference set | `refdata/*.tsv` (stats, ids, keep-out) | `~/orfann/A-refset/refprot.faa`, `.dmnd`, `.faa.outlist` |
| 2 | ORF finder | `orf_finder.py` | `~/orfann/A-orf/` (pipeline copy) |
| 2 | annotation engine | `annotate_engine.py` | `~/orfann/A-orf/annotate_engine.py` |
| 2 | orchestrator | `run_pipeline.sh` | `~/orfann/A-orf/` job dirs |
| 2 | refset build | `server/build_refset.sh` | `~/orfann/A-refset/build_refset.sh` |
| 3 | tests | `tests/verify_coords.py`, `tests/demo3/` | `~/orfann/A-orf/demo3/` (evidence tables) |

## 2. DB inventory (verified on the server this run)

| DB / source | path | size | state | used for |
|---|---|---|---|---|
| Pfam-A 35 | `~/database/pfam-v35/Pfam-A.hmm` | 1.5 GB | pressed (h3f/i/m/p) | hmmscan |
| VOG + VFAM | `~/hyp_annot_20261029/work/db/vog_all.hmm` | 4.6 GB, 53,723 models | pressed | hmmscan |
| RVDB v31 protein families | `~/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm` | 2.6 GB, 13,758 models | pressed | hmmscan |
| RVDB v31 external-accession proteins | `.../U-RVDBv31.0-prot.EX.acc.fasta` | 298 MB, 771,606 seq | plain | reference set source |
| RVDB v31 DIAMOND (pre-existing) | `.../U-RVDBv31.0-prot.EX.acc.dmnd` | 311 MB | present | not used (own `refprot.dmnd` built) |
| RVDB v31 protein names | `.../U-RVDBv31.0-prot.info.tab` | 55.7 MB | present | rep descriptions |
| Swiss-Prot viruses | `~/database/uniport_db/swiss_port/Viruses.fa` | 10.2 MB, 17,478 seq | plain | reference set source |
| UniRef50 | `~/database/uniport_db/uniref50/uniref50.dmnd` | 17 GB | present | **not used** |
| UniRef50 sub-db | `.../uniref50/sub_db/uniref50.sub.plants.fasta.gz` | 943 MB | plants only | **not used** |
| RefSeq viral proteins | `~/orfann/A-refset/src/refseq/viral.1.protein.faa` | 229 MB, 722,738 seq | downloaded this run | reference set source |

Two inventory findings that change the plan:

1. **No UniRef50-virus subset exists.** `~/database/uniport_db/uniref50/` contains
   the full UniRef50 DIAMOND DB and a *plant* subset only
   (`uniref50.sub.plants.fasta.gz`, 943 MB). There is no viral fraction, so
   UniRef50 was not merged. Building a viral UniRef50 subset would mean a
   17 GB DB scan; out of scope for this night.
2. **RefSeq viral protein release is a single part.** The FTP directory
   currently lists only `viral.1.protein.faa.gz` (107 MB → 722,738 proteins);
   `viral.2`…`viral.6` return 404. No multi-part merge was needed.

## 3. Reference set (DELIVERABLE 1)

Build: `mmseqs easy-cluster --min-seq-id 0.90 -c 0.9 --cov-mode 1`, 48 threads,
input = RefSeq viral + Swiss-Prot viruses + RVDB v31 EX.acc + our 29,053 CDS.

| metric | value |
|---|---|
| input sequences | 1,540,875 |
| clusters = representatives | **715,214** |
| dedup rate | **53.58%** |
| `refprot.faa` | 257,829,112 B |
| `refprot.dmnd` | 269,272,648 B |
| `refprot.faa.outlist` | 9,359,419 B (715,214 ids) |

Provenance of the representatives (from `refprot.source.tsv`):

| source | reps |
|---|---|
| RefSeq viral | 283,734 |
| RVDB v31 | 423,856 |
| Swiss-Prot | 1,639 |
| our CDS | 5,985 |

Our-CDS redundancy (DIAMOND `--id 100 --query-cover 100`, plus a looser run):

| metric | value |
|---|---|
| our proteins 100 % identical to a refset rep | 17,878 / 29,053 = 61.5 % |
| … to a **non-our-CDS** rep | 11,789 / 29,053 = 40.6 % |
| breakdown of the 17,878 exact hits by rep source | our_cds 6,089 · RVDB 9,036 · RefSeq 2,741 · Swiss-Prot 12 |
| our proteins with a ≥99.9 % id hit | 17,995 (61.9 %) |
| our proteins with a 90–99.9 % id hit | 10,400 (35.8 %) |
| our proteins with a 70–90 % id hit | 602 (2.1 %) |
| our proteins with a 30–70 % id hit | 2 |
| our proteins with no hit (≥30 % id, ≥70 % qcov) | 54 (0.19 %) |

Interpretation: 97.8 % of our CDS have a ≥90 %-identity relative in the
reference set — expected, since RefSeq viral contains the same GenBank
submissions. Only 40.6 % are *exactly* present under a non-our rep because a
90 %-identity cluster keeps one representative, so an identical sibling often
maps to a near-identical (not identical) rep. Agent B must use
`our_cds_accessions.txt` (29,027 unique `[protein_id=]` values; 29,053 records,
26 repeated protein_ids) to separate self-hits from genuine cross-kingdom hits.

The keep-out list was written to `~/orfann/A-refset/our_cds_accessions.txt`
and copied to `refdata/our_cds_accessions.txt`. A machine-readable manifest
(`~/orfann/A-refset/READY.txt`) records the counts and the file inventory for
the other agents.

## 4. ORF finder (`orf_finder.py`)

- six frames, start→stop model, every qualifying start reported (nested ORFs
  preserved), partial ORFs flagged, linear-time frame scan.
- genetic code 11 default; tables 1 and 4 available (table 4: TGA=W).
- initiation codons per table; default `ATG,GTG,TTG`.
- IDs `genome_<frame><strand>_<start>_<end>`, 1-based inclusive on the forward
  genome, stop codon excluded, reversed-strand coordinates mapped correctly.
- outputs: protein FASTA (header repeats coords/strand/frame/aa_len) + all-ORF
  TSV (`orf_id genome strand frame start end nt_len aa_len start_codon
  stop_codon complete`).
- options: `--min-aa` (100), `--table`, `--starts`, `--no-require-start`,
  `--no-partial`, `--forward-only`, `--keep-short`.

Verification (ground truth = GenBank CDS in `analysis/hyp_protein/pv_cds_meta.tsv`;
criterion = ORF covers ≥90 % of the CDS nucleotides on the same strand):

| test | CDS | recovered | protein identical |
|---|---|---|---|
| NC_116488.1 (Janusivirus portis, 2 CDS) | 2 | 2 (100 %) | 2/2 |
| demo3 at `--min-aa 50` | 17 | 17 (100 %) | 13/17 |
| demo3 at default `--min-aa 100` | 17 | 13 (76.5 %) | 13/13 |

All four default-cutoff misses are CDS shorter than 100 aa (geminivirus
AC4/AC5-like ORFs, 45–83 aa); they are recovered as soon as the cutoff is 50 aa.
The four non-identical proteins at 50 aa are: one nested in-frame CDS inside a
longer ORF (NP_077092), one nested different-frame small ORF (NP_077088,
0.93 span overlap), and two `join(...)` CDS in the potyvirus (P3N-PIPO /
P1-PISPO-like readthrough products) that a plain ORF model cannot represent —
they are still span-recovered inside the polyprotein ORF.

### Independent validation (Agent B, `validation/ORF_RECOVERY.md`)

Agent B benchmarked this finder on a deterministic 60-genome / 195-CDS panel
(20 families, 3 genomes each) against an independent maximal-stop-free caller:

| configuration | ORFs | ORFs/genome | CDS sensitivity (all) | sens (CDS >=100 aa) | sens (clean) |
|---|---|---|---|---|---|
| this finder, ATG only, 100 aa | 3,310 | 55.2 | 91.8 % | 94.7 % | 100 % |
| this finder, ATG+GTG+TTG, 100 aa | 8,711 | 145.2 | 91.8 % | 94.7 % | 100 % |
| this finder, no start required | 129,511 | 2158 | 92.3 % | 94.7 % | 100 % |
| maximal stop-free reference | 472 | 7.9 | 92.3 % | 94.7 % | 100 % |

Boundaries for the ATG-anchored run: start exact 96.6 % (stop-adjusted), end
98.3 %, mean Jaccard 0.980. The residual 10/187 misses on CDS >=100 aa are
mechanistic, not tuning failures: 6 CDS shorter than 100 aa, 7 spliced
`join(...)` CDS, 3 CDS with an internal in-frame stop (readthrough annotations).

Two consequences worth recording:

- **ATG-only is the better default for report output.** GTG/TTG multiply the ORF
  count 2.6x with no sensitivity gain and drop the exact-start rate from 96.6 %
  to 70.6 %. The CLI default stays `ATG,GTG,TTG` (as specified for this module),
  but `--starts ATG` is what `run_pipeline.sh` should be given for production
  annotation runs.
- **Precision, not recall, is the open problem.** Reporting every qualifying
  start is the right *candidate* policy but a poor *report* policy (B measured
  94.7 % of emitted ORFs are not CDS at 100 aa). Two selection handles exist:
  `--collapse-nested` (keep the longest ORF per stop region; demo3 drops from 334
  to 20 ORFs with identical 13/17 CDS recovery) and the evidence requirement in
  `annotate_engine.py`, which only emits a canonical name when a reference hit or
  domain vote supports it.

## 5. Annotation engine (`annotate_engine.py`)

Evidence: DIAMOND blastp vs `refprot.dmnd` (E ≤ 1e-5, 25 targets) + hmmscan vs
Pfam/VOG/RVDB (full-seq E ≤ 1e-5, `--domE 1e-5`). The ORFs are the small query
set and the big pressed profile DBs are the target — the server lesson from the
earlier run (never feed a multi-model DB as `hmmsearch` query).

Merge cascade — identical priority to `build_canonical.py`:

```
cluster consensus > species sibling > homology > domain > prediction
```

A de-novo ORF has no verbatim product, no CDS cluster and no species siblings,
so the effective order is **homology > domain > none**. Everything else is
imported from `build_canonical.py` by path (`--bc-path`), not re-implemented:

- `Classifier` (all alias/keyword/positional rules),
- `DomainLayer` (Pfam accession map + Pfam-name keywords + B3 vote via
  `majority`),
- `is_uninformative` / `ARTIFACT_RE` (tetrahydromethanopterin, GPCR, calpain,
  dynein, enolase-phosphatase, abasic site, proline-rich guards),
- `cleanup_title` (strips `sp|acc|ENTRY`, `OS=`…`SV=`, `[organism]`),
- `majority`, `is_specific`, `related_classes` (available; conflicts are not
  emitted for single ORFs).

Additions specific to ORFs:

- RVDB FASTA headers carry no description, so names come from
  `refprot.desc.tsv` (built from `U-RVDBv31.0-prot.info.tab`).
- `tier` is derived from the reference protein's provenance:
  `E3_swissprot_homology`, `E4_rvdb_homology`, `E4_nr_virus_homology`,
  `E4_our_cds_homology`, `E6_domain`, `E0_unannotated`.
- `diamond_ref/pid/eval` always describe the best hit; `naming_ref` names the
  hit whose description actually produced the canonical name (they can differ).
- output columns: `orf_id genome strand start end length verbatim
  canonical_function function_source function_confidence domains diamond_ref
  diamond_pid diamond_eval tier diamond_desc naming_ref`.

Modes: `--run` (DIAMOND + hmmscan + merge; server) and merge-only (consume
pre-computed tables; local). `sign2func.tsv` (194,893 signatures) names
VOG/VFAM/FAM model hits; Pfam names come from the domtblout itself.

## 6. demo3 end-to-end

Genomes (all complete, CDS present in the module's own CDS table):

| genome | species | family | length | CDS |
|---|---|---|---|---|
| NC_001841.1 | Sweet potato feathery mottle virus | Potyviridae | 10,820 | 3 |
| NC_001983.1 | Mungbean yellow mosaic virus | Geminiviridae | 2,723 | 8 |
| JN032736.1 | Dahlia common mosaic virus | Caulimoviridae | 7,949 | 6 |

Command (run 2, clean):

```bash
bash run_pipeline.sh --fasta tests/demo3/genomes.fna \
    --outdir tests/demo3/run2 --job demo3 --threads 32
```

Results (`tests/demo3/run2/orfs_annotated.tsv`):

| metric | value |
|---|---|
| ORFs ≥100 aa | 334 (2,513 ORFs of any length; 522 at ≥50 aa) |
| annotated by homology | 315 (94.3 %) — 310 RVDB, 5 RefSeq |
| annotated by domain only | 0 |
| unannotated (`E0`) | 19 |
| confidence | high 315, none 19 |
| naming identity range | 90.9–100 % (median 96.5 %) |
| predicted ORFs overlapping a GenBank CDS ≥50 % | 177/334 (53.0 %) |
| GenBank CDS with an annotated ORF | 13/17 (all 4 missing CDS are <100 aa) |

Canonical calls recovered per genome:

- NC_001841.1: `polyprotein` (236 ORFs, nested fragments included),
  `P1N-PISPO` (5), 15 unannotated.
- NC_001983.1: `coat protein` (9), `replication-associated protein (Rep)` (7),
  `replication enhancer protein (REn)` (3), `C4 protein` (1).
- JN032736.1: `inclusion body protein` (15), `coat protein` (13),
  `polyprotein` (13), `movement protein` (10), `aphid transmission factor
  protein` (2), `DNA-binding protein` (1), 4 unannotated.

Caveat that must be stated with these numbers: the three demo genomes are
themselves members of the reference set (their CDS are in RefSeq and in our own
29,053), so every naming hit is a self/near-self hit at 90.9–100 % identity.
demo3 validates the plumbing (ORF coordinates → evidence → canonical names), not
generalisation. Generalisation is Agent B's job, and it must exclude
`our_cds_accessions.txt`.

Runtime (shared server, 32 threads, load ~160):

| step | wall time |
|---|---|
| ORF prediction (24 kb) | ~1 s |
| DIAMOND 334 × 715 k | ~10 s |
| hmmscan Pfam (20 k models) | ~3 min |
| hmmscan VOG/VFAM (53,723 models, 4.6 GB) | ~10 min |
| hmmscan RVDB (13,758 models, 2.6 GB) | ~7 min |
| merge | ~15 s |
| full run 2 (evidence cached, merge only) | ~1 min |

## 7. Resume / reproduce

```bash
# refset (idempotent, any stage)
ssh success 'cd ~/orfann/A-refset && bash build_refset.sh'

# one genome set, full path (ATG-only is Agent B's recommended report policy)
bash run_pipeline.sh --fasta genomes.fna --outdir out --job myrun --threads 32     --starts ATG

# candidate-rich mode (default 3 start codons) and collapsed report mode
python -I orf_finder.py --fasta g.fna --out-faa g.faa --out-tsv g.tsv
python -I orf_finder.py --fasta g.fna --out-faa g.faa --out-tsv g.tsv --collapse-nested

# reuse existing evidence, only re-merge locally
bash run_pipeline.sh --orf-faa out/orfs.faa --orf-tsv out/orfs.tsv \
    --outdir out --merge-only

# ORF coordinates only (no server)
python -I orf_finder.py --fasta g.fna --out-faa g.faa --out-tsv g.tsv --min-aa 50

# coordinate check against GenBank CDS
python -I tests/verify_coords.py --orfs g.tsv --meta ../analysis/hyp_protein/pv_cds_meta.tsv \
    --cds-faa ../analysis/hyp_protein/pv_all_cds.faa --orf-faa g.faa \
    --accessions NC_001841.1 --out verify.tsv
```

Server directory state left behind: `~/orfann/A-refset/` 1.2 GB (refprot +
cluster.tsv + source/desc maps; `clu90_all_seqs.fasta` and the 555 MB merged
input were deleted), `~/orfann/A-orf/` 54 MB (engine + build_canonical +
sign2func cache + demo3 evidence tables). Cluster scratch and per-job ORF
uploads were removed.

## 8. Failures and lessons (all fixed)

1. **HMMER 3.4 has no `--quiet`.** `hmmscan --quiet` aborts with
   `No such option "--quiet"`; use `-o /dev/null` instead. The pipeline correctly
   reported the remote `rc=1` and skipped the merge rather than emitting a
   half-annotated table.
2. **Never edit a running bash script.** The first demo run was still polling
   when `run_pipeline.sh` was rewritten; bash reads scripts lazily, so it
   resumed at a stale byte offset and died with
   `syntax error near unexpected token ')'` on a line that is valid
   (`bash -n` passes). Evidence tables were already downloaded, so the merge was
   re-run by hand; run 2 is a clean, unmodified end-to-end execution.
3. **Dependency staging needs checksums, not existence.** `annotate_engine.py`
   was patched locally but the server kept the old copy (`remote dep ok`).
   Replaced `test -s` with md5 comparison for the three engine dependencies.
4. **Renice by process tree, not by command pattern.** The remote engine runs
   with `--workdir .`, so its command line does not contain the job name;
   `pgrep -f 'annotate_engine.*<job>'` never matched. The runner now writes
   `runner.pid` and the pipeline re-nices that pid and all descendants
   recursively (`nice -n 15`), touching nothing outside our tree.
5. **VOG hmmscan is the slow step** (4.6 GB, 53,723 models; ~10 min for 334
   ORFs). For full-genome batches either split `vog_all.hmm` into VOG and VFAM
   halves, or prefilter ORFs with Pfam first.
6. Degradation path tested explicitly with `REMOTE=nonexistent.invalid`: the ORF
   step completes, four `[SKIP]` lines are printed, `SKIPPED.txt` is written and
   the script exits 0.

## E-fix pass (2026-11-01)

Three defects found by validation were closed after this note was written; the
authoritative record with every measured number is `FIXES_E.md`.

- reference set: 715,214 -> **712,070** representatives (3,144 bacterial
  `NZ_CP011102.1` reps removed), `refprot.dmnd` rebuilt, new md5 in
  `~/orfann/A-refset/READY.txt` and `stats.tsv`;
- `annotate_engine.py`: two appended columns `is_gene_call` / `call_reason`
  (evidence-gated gene call);
- `analysis/protein_annotation/cds_annot.tsv`: confidence recalibrated
  (234 high->medium, 28 medium->high, no label changed), written atomically.

Sections 3 and 6 above describe the pre-fix build; where they disagree with
`FIXES_E.md`, the fix pass is current.
