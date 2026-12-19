# QC GATE — GenBank-submission-style validation of engine output

Agent D, nightly build 2026-11-01. Code: `qc_orfs.py` (rules), `run_qc.sh`
(driver), `cds_to_tbl.py` (5-column table converter). All numbers below are from
files in `tests/organelle/` and `tests/demo3/qc/`.

---

## 1. What the gate is for

Every organelle annotator ends in a GenBank submission: GeSeq/CPGAVAS2 emit
`tbl2asn`-ready tables, MFannot and MITOS2 emit EMBL/GenBank, and NCBI rejects a
record whose CDS has no start, no stop, an internal stop, a length that is not a
multiple of three, or a duplicate locus. The viral engine's output is a TSV of
candidate ORFs with no such guarantee, so the gate applies the same mechanical
rules and then cross-checks against the repository's own curated CDS.

## 2. Rules

| code | severity | rule | why NCBI cares |
|---|---|---|---|
| `E1_START` | ERROR | first codon is an initiation codon of the table (1: ATG; 11: TTG/CTG/ATT/ATC/ATA/ATG/GTG; 4 adds TTA) | a CDS without a valid start is a `protein_id` without an `ATG` |
| `E2_STOP` | ERROR | `complete=1` ORFs terminate in a stop codon of the same table | an unfinished CDS must be flagged `partial`, not silently submitted |
| `E3_INTERNAL_STOP` | ERROR | translation contains no `*` | an internal stop is the classic "pseudogene vs wrong model" rejection |
| `E4_LENGTH` | ERROR | `aa_len >= --min-aa` | a feature below the run's own cutoff contradicts the run's definition |
| `E5_DUP` | ERROR | no two ORFs with identical (strand, start, end) | duplicate features are rejected |
| `E6_FRAME` | ERROR | `nt_len % 3 == 0` and `aa_len == nt_len/3` | frame-shifted CDS |
| `E7_BOUNDS` | ERROR | `1 <= start <= end <= genome length` | coordinates outside the sequence |
| `E8_AMBIG` | ERROR | protein contains no `X` | ambiguous codon inside a CDS |
| `E9_TRANSL` | ERROR | protein FASTA == translation of the genome span | catches a stale/edited FASTA or a table mismatch |
| `W1_NESTED` | WARN | ORF not fully inside a same-strand, same-frame ORF | nested starts are a *candidate policy* artefact, not a defect |
| `W2_PROTDUP` | WARN | protein not identical to another ORF at different coordinates | inverted-repeat genes are real duplicates in a plastome |
| `W3_SHORT` | WARN | `aa_len >= 30` | NCBI's own short-CDS review trigger |

Plus the cross-check (`--meta`, e.g. `analysis/hyp_protein/pv_cds_meta.tsv`):

- **CDS recovered**: GenBank CDS whose nucleotides are ≥90 % covered by an ORF
  on the same strand (`qc_missing_cds.tsv` lists the rest with best coverage).
- **ORFs on a CDS**: ORFs whose own span is ≥50 % covered by one GenBank CDS.

`--strict` makes any ERROR flag exit non-zero. Warnings never fail the run —
that matters, because the plastome run has 380 nested and 132 protein-duplicate
warnings and both are correct biology (the IR duplicates genes).

## 3. Measured results

### 3.1 demo3 (the module's 3-genome regression set, 334 ORFs ≥100 aa, table 11)

`tests/demo3/qc/qc_summary.txt`:

```
QC gate: 334 ORF(s) from orfs.tsv (3 genome(s), table 11, min 100 aa)
ORFs with >=1 ERROR flag: 0 (0.0%)
ORFs with >=1 WARN flag : 307 (91.9%)

E1_START 0 | E2_STOP 0 | E3_INTERNAL_STOP 0 | E4_LENGTH 0 | E5_DUP 0
E6_FRAME 0 | E7_BOUNDS 0 | E8_AMBIG 0 | E9_TRANSL 0
W1_NESTED 307 | W2_PROTDUP 0 | W3_SHORT 0

Cross-check vs pv_cds_meta.tsv:
  GenBank CDS               : 17
  recovered by an ORF (>=90% nt, same strand): 13 (76.5%)
  ORFs landing on a CDS (>=50% of ORF nt): 318/334 (95.2%)
STATUS: PASS
```

The 76.5 % (13/17) is the same number Agent A's independent
`tests/verify_coords.py` reports at `--min-aa 100`; the four misses are the
sub-100-aa geminivirus ORFs. Two independent implementations agreeing on the
same panel is the useful result.

### 3.2 Plastome (NC_140640.1, 441 ORFs ≥100 aa, table 11)

`tests/organelle/run_plastid/qc/qc_summary.txt`: 0 ERROR, 380 `W1_NESTED`,
**132 `W2_PROTDUP`**. The protein duplicates are the inverted repeat: the same
gene appears twice at different coordinates. A gate that failed on warnings
would reject every plastome.

### 3.3 Plant mitogenome (NC_082180.1, 265 ORFs ≥100 aa, table 1)

`tests/organelle/mito1.qc/qc_summary.txt`: 0 ERROR, 172 `W1_NESTED`,
2 `W2_PROTDUP`, STATUS PASS. The error count being zero here is expected and
not evidence of correctness — the finder is stop-to-stop, so E2/E3/E6 are true
by construction. What the gate actually buys on an organelle run is the
`W1_NESTED` count (172 of 265 ORFs are 5'-truncated copies of another ORF) and
the length/coverage cross-check, i.e. the selection problem B identified.

## 4. tbl2asn: what worked, what did not

`tbl2asn` **is installed** (`~/mambaforge/envs/funannotate/bin/tbl2asn`, 25.8;
plus the `tbl2asn-forever` wrapper `~/mambaforge/bin/tbl2asn` with
`real-tbl2asn` 25.7.2f and libfaketime). It was exercised on the server. Three
findings, all reproducible from `tests/organelle/tbl2asn/`:

### 4.1 `-t <template>` is rejected by this build

Every NCBI-style `Submit-block ::= { ... }` template tried (minimal contact-only,
contact+affil, contact+affil+citation, `db` block, 2019 and 2026 dates, relative
and absolute paths) returns:

```
[real-tbl2asn] Unable to read required template file
```

with exit status 0 and no output files. **What works instead**: place
`template.sbt` in the working directory and call `tbl2asn -i <name>.fsa`
without `-t`. That is the invocation `run_qc.sh` uses.

### 4.2 Validation succeeded on a converted genome

NC_001983.1 (*Mungbean yellow mosaic virus*, 2,723 bp, 8 CDS of which **5 are on
the complement strand**) converted with `cds_to_tbl.py` from the repository's own
`pv_cds_meta.tsv`:

```
$ tbl2asn -i submit.fsa          # cwd contains submit.tbl + template.sbt
rc = 0
submit.sqn   14,662 bytes
grep -c "product"      submit.sqn -> 8
grep -c "prot {"       submit.sqn -> 8     # eight translated proteins
grep -c "transl_table" submit.sqn -> 8
```

So the 5-column table (forward and `start > end` complement features) was
accepted and all 8 CDS were translated into a `nuc-prot` Seq-entry. This build
emits **only `.sqn`** — no `.gbf`, no `.val` — which is recorded rather than
worked around; the `.sqn` is the submission artefact.

### 4.3 The python gate is not redundant

Two measured gaps in this tbl2asn build:

1. **A frame-shifted CDS is accepted silently.** Changing one CDS from
   `242..466` (225 nt) to `242..465` (224 nt, not divisible by 3) still gives
   `rc=0`, the same 8 `prot {` blocks and no diagnostic line. `qc_orfs.py`
   flags exactly this as `E6_FRAME`.
2. **Multi-record FASTA is mis-associated.** A 3-genome `.fsa` with a matching
   3-block `.tbl` produces
   `Feature table identifiers lcl|NC_001983.1 do not match record` for records 2
   and 3 and "File contains unexpected extra data" — one genome per invocation
   is required. `run_qc.sh` therefore converts the whole ORF table but the
   tbl2asn step should be run per genome.

### 4.4 5-column minus-strand syntax (verified)

`complement(77<TAB>991)<TAB>CDS` is rejected:
`ERROR: Bad location on feature CDS (start -1, stop -1)`.
`991<TAB>77<TAB>CDS` (start > end) is accepted. `cds_to_tbl.py --minus-strand
swap` is the default for that reason; `--minus-strand complement` exists only to
reproduce the failing test.

## 5. Usage

```bash
# full gate, with the pv_cds_meta cross-check and tbl2asn when available
bash run_qc.sh --orfs out/orfs.tsv --fasta genomes.fna --faa out/orfs.faa \
    --meta ../analysis/hyp_protein/pv_cds_meta.tsv \
    --annotated out/orfs_annotated.tsv --table 11 --min-aa 100 \
    --outdir out/qc --strict

# python gate only (no NCBI binary on the host)
bash run_qc.sh --orfs ... --fasta ... --outdir out/qc --no-tbl2asn

# on the build server, pick the binary explicitly
TBL2ASN=$HOME/mambaforge/bin/tbl2asn bash run_qc.sh ...
```

Outputs: `qc_report.tsv` (one row per ORF, flag codes), `qc_summary.txt`,
`qc_missing_cds.tsv`, `tbl2asn/submit.{tbl,fsa,sqn}` + `tbl2asn.log`.

## 6. Limits

- Rules are mechanical; they do not judge whether an ORF is a *gene*. The
  selection problem (94.7 % of emitted ORFs are not annotated CDS at 100 aa,
  `validation/BENCHMARKS.md`) is not solved here and is not meant to be.
- `E9_TRANSL` only runs when `--faa` is supplied and the FASTA headers are the
  ORF ids.
- The cross-check needs `pv_cds_meta.tsv`; for foreign genomes it is skipped
  explicitly (`Cross-check ... not requested`), never silently scored 0.
- tbl2asn's `.sqn` was produced with a faked 2019 clock (the wrapper's purpose);
  dates must be corrected before an actual submission.
