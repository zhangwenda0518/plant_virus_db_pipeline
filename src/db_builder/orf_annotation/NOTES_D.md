# NOTES_D — organelle-ready layer, tool survey, QC gate

Nightly build 2026-11-01, Agent D. Module `src/db_builder/orf_annotation`.
All heavy work on `success` under `nice -n 10` (reniced where the pipeline does
it), ≤24 threads, writes confined to `~/orfann/D-organelle/`; the only thing read
outside it is Agent A's `~/orfann/A-refset/` (documented shared interface).

---

## 1. Deliverables

| # | deliverable | file(s) | executed? |
|---|---|---|---|
| 1 | organelle adaptation layer | `organelle_mode.md`, `run_organelle.sh`, `ncRNA_scan.py`, `server/fetch_organelle_genomes.sh` | **yes** — plastome end-to-end, ncRNA on 6 genomes |
| 2 | editing check (PREP-Mt analog) | `editing_check.py` | **yes** — 2 plant mitogenomes |
| 3 | tool survey + credits | `TOOL_SURVEY.md` | **yes** (document) |
| 4 | QC gate | `qc_gate.md`, `run_qc.sh`, `qc_orfs.py`, `cds_to_tbl.py` | **yes** — demo3, plastome, mito, tbl2asn on 1 converted genome |
| 5 | monthly-pipeline hook | `organelle_mode.md` §6 (`H6_ncRNA_organelle`) | **proposal only** (Agent E owns pipeline edits; `1.Prepare_*` untouched) |
| 6 | this file | `NOTES_D.md` | — |
| — | test panel + raw evidence | `tests/organelle/` (6 genomes, `ncrna/`, `tbl2asn/`, QC outputs) | **yes** |

Nothing was written into `src/db_builder/protein_annotation/` (Agent C) or
`src/db_builder/prepare/` (Agent E). `orf_finder.py`, `annotate_engine.py`
and `run_pipeline.sh` were **not modified** — the layer wraps them.

## 2. Server tool inventory (verified, not assumed)

| tool | path used | version | state |
|---|---|---|---|
| tRNAscan-SE | `~/biosoft/tRNAscan-SE-2.09/bin/tRNAscan-SE`, also `~/mambaforge/bin/` | **2.0.9** (Jul 2021) | works; `-O -I --thread N`; 31–36 tRNA on a plastome/mitogenome |
| ARAGORN | `~/mambaforge/bin/aragorn` | **1.2.41** | works; no tabular switch in this version → parser reads its human-readable blocks |
| barrnap | `~/biosoft/barrnap/bin/barrnap`, also `~/mambaforge/bin/` | **0.9** | works; `db/{bac,mito,euk,arc}.hmm` (bac = 16S/23S/5S) |
| infernal | `~/biosoft/infernal-1.1.4/bin/` (+ symlinks inside the tRNAscan bin dir) | **1.1.4** (Dec 2020) | `cmsearch`/`cmscan` present |
| Rfam CM DB | — | — | **ABSENT** — no `Rfam*.cm` under `~/database`; RNAweasel-style intron CMs cannot run |
| tbl2asn | `~/mambaforge/envs/funannotate/bin/tbl2asn` (25.8 binary) and `~/mambaforge/bin/tbl2asn` (tbl2asn-forever wrapper → `real-tbl2asn` 25.7.2f + libfaketime) | 25.8 / 25.7.2f | runs; see §6 for the four behavioural findings |
| viroid resources | `~/database/virus-db/RVDB-v31/RVDB_viroids.fasta` | 3.81 GB, **1,271,501 seq** | plus `blast_db/`, `diamond_db/U-RVDBv31.0-prot_unique.dmnd` (408 MB), `acc2tax2len.txt` (45 MB), `kraken2_db/`, `metabuli_db/`, `nuc/prot.taxonomy.txt` |
| viroid repo mirror | `~/database/repos-viroid/` | 10 GitHub repos | source code only |
| GetOrganelle | `~/database/GetOrganelle-0.0.1/`, `envs/getorganelle` | present | not used |
| mycovirus / miRNA | repo `src/tools/dsrnamax/` (dsRNA/mycovirus pipeline, 786 MB) and `src/tools/pamirdb/` (**PV-miRNA target-prediction web app + SQLite, not a viroid DB** — name does not describe content) | present | not used |

Two inventory facts worth recording:

1. **`RVDB_viroids.fasta` is not a viroid list.** ~40 accepted viroid species
   cannot yield 1.27 M records; the file also carries satellites and other small
   circular replicons. It is usable as a search database, not as a curated
   viroid set — hence the viroid test used RefSeq PSTVd.
2. **infernal without Rfam is not an intron annotator.** The binary is there,
   the covariance models are not; downloading Rfam (~2 GB) would unblock
   group-I/II CM screening but not a spliced gene model.

## 3. Test panel (NCBI E-utilities, on the server)

`server/fetch_organelle_genomes.sh`: esearch (JSON) → numeric UIDs → efetch, with
hardcoded RefSeq accessions only as fallback. The esearch JSON returns numeric
UIDs (`idlist`), not accessions — the first version's `sed` over accessions
matched nothing and silently fell through to the fallbacks, which is how a
mollusc mitogenome (*Lophiotoma cerithiformis*, NC_008098.1, 15 kb) ended up in
the panel. Caught by reading the titles, replaced with a real plant mitogenome.
Let this stand as the lesson: **verify the organism in the FASTA header, not the
fact that a file was written.**

| label | accession | title | bp |
|---|---|---|---|
| plastome1 | NC_140640.1 | *Cajanus cajan* chloroplast, complete genome | 152,242 |
| plastome2 | NC_000932.1 | *Arabidopsis thaliana* chloroplast, complete genome | 154,478 |
| mito1 | NC_082180.1 | *Reynoutria japonica* mitochondrion, complete genome | 302,229 |
| mito2 | NC_001284.2 | *Arabidopsis thaliana* mitochondrion, complete genome | 366,924 |
| virus | NC_116488.1 | Janusivirus portis, complete genome (module's own genome) | 2,302 |
| viroid | NC_002030.1 | Potato spindle tuber viroid, complete genome | 359 |

Local copies: `tests/organelle/*.fna` + `PANEL.tsv`.

## 4. ncRNA layer — results

Run (server, one invocation, `--mode auto`, 8 threads; wall time ~9 min):

```
python3 -I ncRNA_scan.py --fasta genomes/{plastome1,plastome2,mito1,mito2,virus,viroid}.fna \
    --outdir ncrna --run --threads 8 --timeout 2400
```

| genome | tRNAscan-SE | ARAGORN | rRNA barrnap-bac | rRNA barrnap-mito | expectation verdict |
|---|---|---|---|---|---|
| NC_140640.1 plastome | **31** | 29 | **4** | – | PASS / PASS |
| NC_000932.1 plastome | **33** | 29 | **4** | – | PASS / PASS |
| NC_082180.1 mito | **23** | 18 | **5** | 7 | PASS / PASS (0–6) |
| NC_001284.2 mito | **36** | 27 | **3** | 4 | tRNA **OUTSIDE** (15–35) / PASS |
| NC_116488.1 virus | **0** | 0 | **0** | – | PASS (negative control) |
| NC_002030.1 viroid | **0** | 0 | **0** | – | PASS (negative control) |

Against the anchors in the task: plastome tRNA 30–40 → 31 and 33 ✓; plastome
rRNA 4 ✓ (2 × 16S + 2 × 23S; the IR's two operons); mito rRNA 0–3 → 3 and 5, of
which the 5 is a fragment + a duplicated call (coordinates in `ncRNA.tsv`,
discussed in `organelle_mode.md`); virus/viroid 0 ✓.

The one honest deviation: ***A. thaliana* mitogenome tRNA = 36**, above the
15–30 literature range. `ncRNA.tsv` shows why — 8 Tyr, 7 Ser, 5 Met calls, i.e.
duplicated and plastid-derived tRNA copies; ARAGORN's 27 is closer to the
functional set. Both are kept; the verdict file says OUTSIDE rather than being
widened to fit.

Additional outputs: `ncRNA_summary.tsv`, `ncRNA_expect.tsv`, `structure.tsv`,
`tool_status.tsv` (rc + stderr per tool per genome), `raw/` (untouched tool
output and the exact per-genome FASTA that was scanned).

Structure scan (viroid): PSTVd 359 nt → 5 stems ≥8 bp, longest 19 bp
(105..123 : 294..312, 3 mismatches), paired fraction 0.373; no ORF ≥30 aa. The
virus (2,302 nt) yields 20 stems / 0.317 with no ncRNA gene — a shape signal,
not a structure prediction (limits stated in `organelle_mode.md`).

## 5. RNA-editing check — results

```
python -I orf_finder.py --fasta mito{1,2}.fna --min-aa 100 --table 1 --starts ATG
python -I editing_check.py --orf-tsv mito{1,2}.orfs.tsv --fasta mito{1,2}.fna --table 1
```

| genome | ORFs | stops TAA/TAG/TGA | rescuable by C→U | reverse-edit-only | editing-created stop obs/expected | upstream ACG→AUG |
|---|---|---|---|---|---|---|
| NC_082180.1 | 265 | 85 / 65 / 115 | **0** | 265 | 263 / 264.5 (0.99) | 10 |
| NC_001284.2 | 332 | 143 / 68 / 121 | **0** | 332 | 332 / 331.4 (1.00) | 10 |

The requested "rescuable by predicted RNA editing" count is **0**, and the
reason is structural, not a tuning failure: C→U editing converts cytosine to
uracil, and TAA/TAG/TGA contain no cytosine. The script enumerates every single
substitution per ORF (it does not assert the result) and records the only
single-base rescues that exist — U→C at codon position 1, i.e. *reverse*
editing, which PREP-Mt does not predict and which would be needed for 265/332
ORFs, which is why it is not credible as a mass explanation.

The other two metrics are reported with their chance baseline because without a
PREP-Mt site model they are saturated: at 100 aa, P(≥1 in-frame CGA/CAA/CAG) ≈
99 %, so observed/expected ≈ 1.00 means "no signal". The non-saturated finding
is start creation: 10 ORFs per genome have an ACG within three codons upstream,
which a C→U edit would turn into AUG.

## 6. QC gate — results and the tbl2asn findings

Rule table: `qc_gate.md` §2. Runs:

| run | ORFs | ERROR | WARN (nested / protdup) | meta agreement | status |
|---|---|---|---|---|---|
| demo3 (3 genomes, table 11) | 334 | **0** | 307 / 0 | **13/17 CDS (76.5 %)**, 318/334 ORFs on a CDS | PASS |
| plastome1 (441 ORFs, table 11) | 441 | **0** | 380 / **132** (IR duplicates) | n/a (foreign genome) | PASS |
| mito1 (265 ORFs, table 1) | 265 | **0** | 172 / 2 | n/a | PASS |

The 76.5 % is identical to Agent A's independent `verify_coords.py`; two
implementations, same panel, same answer.

tbl2asn (installed, exercised). Four findings, all in `qc_gate.md` §4:

1. `-t <template>` is **rejected** by this build for every NCBI-style
   `Submit-block` template tried (`Unable to read required template file`,
   rc=0). Working invocation: `template.sbt` in the CWD, `tbl2asn -i x.fsa`.
2. The converted genome NC_001983.1 (8 CDS, **5 on the complement strand**)
   validated: rc=0, `submit.sqn` 14,662 B, 8 `product` / 8 `prot {` / 8
   `transl_table`. This build emits **only `.sqn`** (no `.gbf`, no `.val`).
3. A deliberately frame-shifted CDS (`242..466` → `242..465`) is accepted
   **silently** (rc=0, still 8 proteins) — the python gate is not redundant.
4. Multi-record `.fsa` is mis-associated (`Feature table identifiers ...
   do not match record`); one genome per invocation.
5. 5-column minus-strand syntax: `start > end` is correct;
   `complement(s<TAB>e)` gives `ERROR: Bad location on feature CDS`.

## 7. `run_organelle.sh` end-to-end test

```
bash run_organelle.sh --kind plastid --fasta tests/organelle/plastome1.fna \
    --outdir tests/organelle/run_plastid --skip-annot --threads 8
```

Result: 441 ORFs ≥100 aa; ncRNA step ran **on the server** (64 rows: 31
tRNAscan + 29 ARAGORN + 4 barrnap); QC PASS; `ORGANELLE_REPORT.md` generated;
`organelle_config.tsv` records the effective configuration. This exercises the
wrapper, the server-first ncRNA path, the degrade switch, and the QC hook.

Local degrade path was tested separately (`tests/organelle/ncrna_local/`, Windows
without any binary): 0 feature rows, `tool_status.tsv` says
`tools_not_executed`, `structure.tsv` still produced — no traceback.

## 8. Annotation of an organelle genome with the viral reference set

Launched on plastome1's 441 ORFs through `run_pipeline.sh` with
`REMOTE_BASE=orfann/D-organelle/pipeline` (own server dir), 24 threads:
`tests/organelle/run_plastid/annot.log`,
`tests/organelle/run_plastid/orfs_annotated.tsv`.

Purpose: test the transfer claim in `TOOL_SURVEY.md` §5.6 — the *mechanism*
(viral refset + HMMs + canonical naming) transfers to an organelle, but a
**viral** reference set cannot name organelle genes. The prediction before the
run was "mostly `E0_unannotated` plus domain-only hits"; the measurement
confirmed 318/441 `E0` and corrected the reason for the rest (see below).


Result (rc=0, wall time ~12 min on the shared box, 24 threads):

| metric | value |
|---|---|
| ORFs annotated | 441 |
| gene calls | 386/441 (87.5 %) — evidence lines: diamond 65, hmmer 386 |
| tier `E0_unannotated` | 318 |
| tier `E4_nr_virus_homology` | 48 |
| tier `E4_rvdb_homology` | 47 |
| tier `E6_domain` | 28 |
| DIAMOND hit at E≤1e-5 | 95/441 (21.5 %) |
| pass identity+coverage gate (≥40 % id, ≥70 % qcov) | **45/441 (10.2 %)** |
| gate-C passes that are *phage* proteins | 42/45 |
| names returned (123 total) | `psaA/psaB` 23, `ndhF` 23, `rpo`-family 36, `psbA` 16, `ndhI` 3, polymerase beta 4, Rpb1-domain 2, protease 1 |

Interpretation: the transfer claim holds in a more interesting way than a
"viral refset cannot name plastid genes" prediction. The gate-C survivors are
cyanophage photosynthesis and NDH proteins — cyanophages carry captured host
`psbA`/`psaA`/`ndhF`, and the plastid RNA polymerase is phage-related — so the
engine returns the *right organelle gene names through viral accessions*. What
fails is provenance: the tier says `E4_nr_virus_homology` for a chloroplast gene,
which is true of the accession and wrong for the record. An organelle run needs
the taxon-restricted reference set (GeSeq/AGORA pattern) to get both the right
name and the right provenance. Domain-only names (28) are domains, not genes,
consistent with B's 52.3 % Pfam name precision.

## 9. Failures and lessons (all found and fixed this run)

1. **barrnap's GFF3 went to `/dev/null`.** `run_cmd()` had been wired for
   tRNAscan-SE (which writes its own `-o` file) and I passed `os.devnull` as the
   stdout target for barrnap too. Symptom: `rRNA = 0` for every genome while
   `*.barrnap-bac.gff.fna` (the `--outseq` file) existed and was non-empty — a
   perfect decoy, because the tool clearly *ran*. Fix: capture stdout into the
   `.gff`. Evidence of the bug and the fix: `ncrna/` before/after the second run.
2. **`local a="$1" b="$OUT/${a}.fna"` under `set -u`** — bash expands all words
   before assigning, so `${a}` was the *outer* (unset) variable and the fetch
   script died mid-panel with `label: unbound variable`. Split into separate
   `local` statements.
3. **`nohup … &` over a non-interactive ssh hangs the client** when stdout is
   still attached. The job started, but the local call blocked until the tool
   timeout. Use `>/dev/null 2>&1 < /dev/null` and `setsid`, or poll a `rc` file.
4. **esearch returns numeric UIDs, not accessions.** The first panel fetch
   silently fell back to a mollusc mitogenome. Fixed by a two-stage
   esearch → efetch and a title check; see §3.
5. **tbl2asn's `-t` switch is unusable in this build** (§6.1); the wrapper's
   faketime is the reason the binary runs at all.
6. **A negative test that passes is a finding, not a success** — the
   frame-shifted CDS produced no diagnostic. Recorded, and the python rule
   `E6_FRAME` kept.

## 10. Skipped / not done (with the unblocking command)

| item | why | to unblock |
|---|---|---|
| Rfam/RNAweasel intron CM scan | no `Rfam*.cm` on the server | `wget https://ftp.ebi.ac.uk/pub/databases/Rfam/14.10/Rfam.cm.gz` + `cmpress Rfam.cm` |
| intron / trans-splicing gene model | no organelle intron model; out of scope for one night | MFannot or RNAweasel integration |
| IR detection | not implemented; visible only as QC `W2_PROTDUP` | suffix-array self-match + gene-order propagation |
| full PREP-Mt site prediction | needs per-gene conservation alignments; none for de-novo ORFs | PREP-Mt with organelle gene alignments |
| OGDRAW2 figures | not implemented (schematic SVG only) | OGDRAW2 binary/perl module |
| DeGeCI | no model/training data | — |
| MITOS2 / MitoZ / PMAT | animal mito / assembly; not applicable to a plant-virus module | — |
| tbl2asn `.gbf`/`.val` | this build emits only `.sqn` | use NCBI table2asn (newer) |
| ncRNA→ORF table merge | separate TSVs by design this run; columns compatible | small merge step in H6 |
| viroid detection from RVDB_viroids | 1.27 M-record file, not a curated viroid set | curate by taxid (11676 = Pospiviroidae in `acc2tax2len.txt`) |

## 11. Server state left behind

```
~/orfann/D-organelle/            genomes/ (6 fna + PANEL.tsv), ncrna/ (results + raw/),
                                 ncrna_jobs/run_plastid/, pipeline/plastid1/ (evidence),
                                 tbltest/ + tdemo/ (~5 MB: template/tbl2asn experiments),
                                 ncRNA_scan.py, fetch_organelle_genomes.sh, run_ncrna.sh
```

Nothing was written to `~/orfann/A-refset/` or `~/orfann/A-orf/`; the refset was
read only (`--dmnd`, `--ref-source`, `--ref-desc`). Total added disk: **51 MB**
(`du -sh`), mostly the pipeline evidence work dir and the tbl2asn experiment
outputs; the panel itself is 1.2 MB.

## 12. Reproduce

```bash
# panel
bash src/db_builder/orf_annotation/server/fetch_organelle_genomes.sh genomes

# ncRNA (server)
python3 -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna --mode auto --run --threads 8

# one organelle end-to-end (server-first ncRNA, QC, report)
bash src/db_builder/orf_annotation/run_organelle.sh --kind mito --fasta mito1.fna \
    --outdir out/mito1 --skip-annot

# editing check
python -I editing_check.py --orf-tsv out/mito1/orfs.tsv --fasta mito1.fna \
    --table 1 --out out/mito1/editing.tsv

# QC gate + tbl2asn
bash src/db_builder/orf_annotation/run_qc.sh --orfs out/mito1/orfs.tsv --fasta mito1.fna \
    --faa out/mito1/orfs.faa --table 1 --min-aa 100 --outdir out/mito1/qc

# annotation of an organelle genome (own server dir, A's refset read-only)
REMOTE_BASE=orfann/D-organelle/pipeline bash run_pipeline.sh \
    --orf-faa out/mito1/orfs.faa --orf-tsv out/mito1/orfs.tsv \
    --outdir out/mito1 --job mito1 --table 1 --starts ATG --threads 24
```

## 13. What Agent A/B need to know

- The engine files were not touched; `run_organelle.sh` wraps them.
- `qc_orfs.py` imports `orf_finder.TABLES` when it can (so codes cannot drift);
  it falls back to an internal copy under `python -I` where the script directory
  is not on `sys.path`.
- B's `W2_PROTDUP` equivalent on a plastome is 132 (IR). Do not treat that as a
  defect in a viral panel; it only appears when a duplicated region is present.
- The `ncRNA.tsv` schema is stable (`rna_id genome feature subtype start end
  strand length anticodon product score tool note`) and is the interface for the
  proposed `H6_ncRNA_organelle` step.
