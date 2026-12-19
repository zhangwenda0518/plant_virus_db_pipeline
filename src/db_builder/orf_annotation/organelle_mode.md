# ORGANELLE MODE — the adaptation layer for `src/db_builder/orf_annotation`

Agent D, nightly build 2026-11-01. This file is the specification of the
organelle-ready layer: what the engine already supported, what this layer adds,
the exact commands, and the measured evidence. Everything here is executed code
in this directory (`run_organelle.sh`, `ncRNA_scan.py`, `editing_check.py`,
`run_qc.sh`, `qc_orfs.py`, `cds_to_tbl.py`, `server/fetch_organelle_genomes.sh`).

---

## 1. Why a layer instead of a rewrite

The engine already speaks the organelle annotators' language at the two
positions that matter:

| organelle need | where it already exists | evidence |
|---|---|---|
| plastid genetic code (table 11) | `orf_finder.py --table 11` (default) | `NOTES_A.md` §4, B's GOLD V1 panel |
| standard code for plant mito (table 1) | `--table 1` | this run, mito1/mito2 ORF tables |
| mold/protozoan mito (table 4) | `--table 4` (TGA = W) | `tests` in `orf_finder.py` |
| length cutoff | `--min-aa` (default 100, 50 recovers short CDS) | demo3: 13/17 → 17/17 at 50 aa |
| report selection | `--collapse-nested`, `--starts ATG` | B: 334 → 20 ORFs, same 13/17 recovery |
| reference-protein evidence | DIAMOND vs `refprot.dmnd` | B TOOLS_COMPARE |
| profile-HMM evidence | hmmscan Pfam/VOG/RVDB | B TOOLS_COMPARE |
| canonical naming | `build_canonical.py` cascade | `NOTES_A.md` §5 |

What was missing was the ncRNA layer, the plant-mitochondrial editing check and
a submission-style QC gate. Those are this layer; the engine is untouched.

## 2. Presets (`run_organelle.sh`)

```
bash run_organelle.sh --kind {plastid|mito|virus|viroid} --fasta in.fna --outdir out [--threads N]
```

| preset | table | starts | min-aa | ncRNA mode | editing check | note |
|---|---|---|---|---|---|---|
| `plastid` | 11 | ATG | 100 | plastid | – | tRNAscan-SE `-O -I`; ARAGORN `-gc11`; barrnap `bac` |
| `mito` | 1 | ATG | 100 | mito | **yes** | tRNAscan `-O -I`; ARAGORN `-gc1`; barrnap `bac` + `mito` |
| `virus` | 11 | ATG | 100 | virus | – | tRNAscan `-G` (general, most sensitive); negative control |
| `viroid` | 11 | ATG | 30 | viroid | – | structure scan; permissive 30-aa cutoff (measured: 0 ORFs) |

Steps: (1) ORF prediction → (2) ncRNA server-first → (3) annotation via
`run_pipeline.sh` → (4) editing check for mito → (5) QC gate → `ORGANELLE_REPORT.md`.
The effective configuration is written to `organelle_config.tsv` next to the
results, not just printed.

Degradation is explicit: if the server is unreachable (or `--local-ncrna` is
given) the ncRNA step runs locally, writes `tool_missing` rows and the structure
scan, and the run continues. `--skip-ncrna`, `--skip-annot`, `--skip-qc` are
independent switches.

### Executed example (plastome, annotation skipped)

```
$ bash run_organelle.sh --kind plastid --fasta tests/organelle/plastome1.fna \
      --outdir tests/organelle/run_plastid --skip-annot --threads 8
[00:34:41] 1/5 ORF prediction
orf_finder: genomes=1 orfs_total=5125 short(<100aa)=4684 wrote=441
[00:34:50] 2/5 ncRNA scan (server-first, mode=plastid)
[00:36:02]     ncRNA rows: 64
[00:36:02] 5/5 QC gate
STATUS: PASS
```

`tests/organelle/run_plastid/ORGANELLE_REPORT.md` is the generated report
(441 ORFs, 64 ncRNA features, QC PASS).

## 3. `ncRNA_scan.py`

```
python -I ncRNA_scan.py --fasta genomes/*.fna --outdir ncrna --mode auto --run --threads 8
python -I ncRNA_scan.py --fasta ... --outdir ncrna --parse-only     # re-parse raw/
```

- **Modes**: `plastid`, `mito`, `virus`, `viroid`, `auto` (per record, from the
  FASTA title: `chloroplast|plastid` → plastid, `mitochondrion` → mito,
  `viroid` → viroid, else virus).
- **Tools**: tRNAscan-SE (`-O -I` organellar CMs, `-G` general for the viral
  negative control, `--thread N`), ARAGORN (`-t -e -rn`, `-gc11`/`-gc1`, tmRNA
  on by default), barrnap (`--kingdom bac`, plus `mito` for mito mode).
- **Unified output** `ncRNA.tsv`: `rna_id genome feature subtype start end
  strand length anticodon product score tool note`. Deterministic ids
  (`<genome>_<tool>_<feature>_<start>_<end>`), so two tools calling the same
  gene stay distinguishable instead of being silently merged.
- **Summary** `ncRNA_summary.tsv` (genome × tool × feature counts),
  `ncRNA_expect.tsv` (observed vs literature range, PASS/OUTSIDE),
  `structure.tsv` (stem scan), `tool_status.tsv` (rc + stderr per tool).
- **Local degrade**: missing binaries produce `tool_missing` rows, never a
  traceback; `structure.tsv` still runs for genomes ≤ `--structure-max`
  (default 5,000 bp).

### Verified server tool inventory (this run)

| tool | path | version | state |
|---|---|---|---|
| tRNAscan-SE | `~/biosoft/tRNAscan-SE-2.09/bin/tRNAscan-SE` (also `~/mambaforge/bin/`) | **2.0.9** (Jul 2021) | works; `-O -I --thread` verified on a 367 kb mitogenome |
| ARAGORN | `~/mambaforge/bin/aragorn` | **1.2.41** | works; human-readable output parsed by regex (no tab mode in 1.2.41) |
| barrnap | `~/biosoft/barrnap/bin/barrnap` (also `~/mambaforge/bin/`) | **0.9** | works; `db/{bac,mito,euk,arc}.hmm`, bac has 16S/23S/5S |
| infernal | `~/biosoft/infernal-1.1.4/bin/` (+ symlinks in the tRNAscan bin dir) | **1.1.4** (Dec 2020) | `cmscan`/`cmsearch` present |
| Rfam CM database | — | — | **ABSENT**: no `Rfam*.cm` under `~/database` → RNAweasel-style intron scan blocked |
| tbl2asn | `~/mambaforge/envs/funannotate/bin/tbl2asn` (binary 25.8) and `~/mambaforge/bin/tbl2asn` (tbl2asn-forever wrapper + `real-tbl2asn` 25.7.2f + libfaketime) | 25.8 / 25.7.2f | runs; emits only `.sqn` in this build (see `qc_gate.md`) |
| viroid resource | `~/database/virus-db/RVDB-v31/RVDB_viroids.fasta` | 3.81 GB, **1,271,501 seq** | plus `RVDB_viroids.blast_db/`, `diamond_db/U-RVDBv31.0-prot_unique.dmnd` (408 MB), `acc2tax2len.txt`, `kraken2_db/`, `metabuli_db/` |
| viroid repo mirror | `~/database/repos-viroid/` | 10 GitHub repos | source code, not a sequence database |
| GetOrganelle | `~/database/GetOrganelle-0.0.1/` + `envs/getorganelle` | present | not used (assembly toolkit) |
| mycovirus / miRNA | repo `src/tools/dsrnamax/` (dsRNA/mycovirus pipeline, 786 MB); `src/tools/pamirdb/` is a **PV-miRNA target-prediction web app**, not a viroid database | present | not used this run |

Note on the RVDB "viroids" file: 1,271,501 records for a class with ~40
accepted viroid species means the file also carries satellite RNAs and other
small circular replicons — it is a **search database**, not a curated viroid
list. The measured viroid test therefore used a RefSeq viroid (PSTVd
NC_002030.1), not that file.

### Measured panel (server, 6 genomes, one run)

| genome | label | bp | tRNAscan-SE | ARAGORN | rRNA bac | rRNA mito | verdict vs literature |
|---|---|---|---|---|---|---|---|
| NC_140640.1 *Cajanus cajan* plastid | plastome1 | 152,242 | 31 | 29 | 4 | – | PASS (25–45 tRNA, 3–6 rRNA) |
| NC_000932.1 *A. thaliana* chloroplast | plastome2 | 154,478 | 33 | 29 | 4 | – | PASS |
| NC_082180.1 *Reynoutria japonica* mito | mito1 | 302,229 | 23 | 18 | 5 | 7 | PASS (15–35 tRNA) |
| NC_001284.2 *A. thaliana* mito | mito2 | 366,924 | 36 | 27 | 3 | 4 | tRNA **OUTSIDE** (36 > 35): duplicated/plastid-derived copies |
| NC_116488.1 Janusivirus portis | virus | 2,302 | 0 | 0 | 0 | – | PASS (negative control) |
| NC_002030.1 PSTVd | viroid | 359 | 0 | 0 | 0 | – | PASS (negative control) |

The two callers agree within ~10 % on plastomes (31/29, 33/29) and diverge on
mitogenomes (23/18, 36/27) — the organelle literature's known difficulty with
tRNA-derived repeats. Both are reported; neither is silently preferred.

rRNA anchor, stated against the stricter literature range (0–3 calls for a plant
mitogenome): *A. thaliana* returns 3 with the bacterial model (one 23S, one full
16S, one 444-bp 16S fragment at 361,348–361,792), and *Reynoutria* returns 5
(two 23S and three 16S: full-length 665–2175 and 208,213–209,325, plus a 444-bp
16S fragment at 209,666–210,110 immediately downstream of the second). So
*Reynoutria*'s 5 is OUTSIDE the canonical 2–3 under the strict anchor; the extra
calls are a fragment and a repeated locus, not new genes, and the coordinates in
`ncRNA.tsv` are the evidence. The script's own automated tolerance (0–6) is deliberately loose
so only gross failures get flagged.

### Structure scan (the viroid's only "annotation")

PSTVd (359 nt) has no protein ORF ≥30 aa and no ncRNA gene. What it has is a
rod-like fold. `structure.tsv` (k-mer seeded inverted-repeat scan, G-U wobble
allowed, ≤25 % mismatch per stem):

| genome | stems ≥8 bp | longest stem | paired fraction |
|---|---|---|---|
| NC_002030.1 PSTVd | 5 | 19 bp (105..123 : 294..312, 3 mismatches) | 0.373 |
| NC_116488.1 virus | 20 | 28 bp | 0.317 (baseline for an unstructured 2.3-kb RNA) |

The published PSTVd rod has ~70 % of its residues base-paired; this heuristic recovers 37 % and
is used as a **presence/shape signal**, not as a structure prediction. The
limit is stated rather than tuned away.

## 4. `editing_check.py` (PREP-Mt analog)

```
python -I editing_check.py --orf-tsv mito.orfs.tsv --fasta mito.fna --table 1 --out mito.editing.tsv
```

Reports per ORF: terminal stop, single-substitution rescues in both directions,
in-frame codons that a C→U edit would turn into stops, and upstream ACG→AUG
start creation. Summary in `<out>.summary.tsv`.

Measured (both plant mitogenomes): **0 ORFs rescuable by C→U** — structural, not
empirical: TAA/TAG/TGA contain no cytosine. The only single-base rescues are
U→C (reverse editing, not predicted by PREP-Mt). Details and the chance-baseline
correction are in `TOOL_SURVEY.md` §4.3.

## 5. QC gate

```
bash run_qc.sh --orfs out/orfs.tsv --fasta g.fna --faa out/orfs.faa \
    --meta ../analysis/hyp_protein/pv_cds_meta.tsv --outdir out/qc
```

Nine ERROR rules and three WARN rules, then the `pv_cds_meta` cross-check.
Full rule table and the tbl2asn findings: `qc_gate.md`.

## 6. Proposed monthly-pipeline hook (docs only — Agent E owns pipeline edits)

Nothing under `src/db_builder/prepare/` was modified. The proposal, in
the style of the existing `H*` steps:

```
H6_ncRNA_organelle
  purpose : add an ncRNA + organelle-feature layer for genomes that are not
            viral (plastome/mitogenome/viroid) or that need GenBank-ready
            features; viral genomes get the same call as a negative control.
  inputs  : <run>/genomes.fna                      (same FASTA the ORF step reads)
            <run>/orf/orfs_annotated.tsv           (H5 output, existing)
  outputs : <run>/ncrna/ncRNA.tsv                  unified tRNA/rRNA/tmRNA
            <run>/ncrna/ncRNA_summary.tsv
            <run>/ncrna/structure.tsv              small-RNA structure scan
            <run>/qc/qc_summary.txt                rule gate
            <run>/qc/tbl2asn/submit.{tbl,fsa,sqn}  submission artefacts
  command : bash src/db_builder/orf_annotation/run_organelle.sh --kind auto \
              --fasta <run>/genomes.fna --outdir <run>/organelle --skip-annot
            (H5 already produced the annotation; H6 adds the ncRNA/QC layer)
  skip    : server unreachable -> ncRNA degrades to local (tool_missing rows +
            structure scan); tbl2asn absent -> python gate only; both exit 0
  guards  : writes only under <run>/organelle/; nice -n 10, <=24 threads;
            no writes to reference databases
  gate    : fail the step only if qc_summary.txt reports STATUS: FAIL,
            i.e. an ERROR-severity rule fired (not on WARN: nested ORFs and IR
            duplicates are expected)
```

Rationale for the guard: the plastome run produces 380 nested-ORF and 132
protein-duplicate warnings — both are expected biology for a plastome (IR
duplication). A step that failed on warnings would fail on every plastome.

## 7. Limits of this layer

1. ncRNA calls are not merged into the ORF table yet (separate TSV, compatible
   columns; merge is the next small step).
2. No intron/trans-splicing model; Rfam CMs are absent on the server, so even
   the CM-based intron scan cannot run (§2 inventory).
3. No IR detection; the IR shows up only as protein duplicates in QC.
4. Editing check is codon-arithmetic, not site prediction (no PREP-Mt model).
5. Presets assume single-record or multi-record FASTA with informative titles;
   `--mode` can be forced when titles are uninformative.
6. tbl2asn in single-input mode needs one genome per file (multi-record `.fsa`
   is rejected: "Feature table identifiers ... do not match record").
