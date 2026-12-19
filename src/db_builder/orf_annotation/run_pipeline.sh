#!/usr/bin/env bash
# run_pipeline.sh -- end-to-end ORF prediction + annotation for plant viruses
# (module src/db_builder/orf_annotation, Agent A).
#
#   local ORF find  ->  scp ORFs to the build server  ->  DIAMOND blastp vs the
#   curated reference set + hmmscan vs Pfam/VOG/RVDB  ->  scp evidence back
#   ->  local canonical merge.
#
# Heavy steps always run on the shared build server under `nice -n 10` (and are
# re-niced to 15 right after start) with at most --threads workers; nothing is
# written outside ~/orfann/A-orf/<job>/ (plus read-only use of A-refset/).
#
# If the server is unreachable the script prints explicit SKIP lines and exits
# 0 with <outdir>/SKIPPED.txt, so the ORF step still produces usable output.
#
# Usage:
#   bash run_pipeline.sh --fasta genomes.fna --outdir tests/demo3
#   bash run_pipeline.sh --orf-faa out/orfs.faa --orf-tsv out/orfs.tsv \
#        --outdir out --threads 32
#   bash run_pipeline.sh --fasta g.fna --outdir out --merge-only \
#        --diamond-tsv out/work/orfs.diamond.tsv ...
#
# Environment overrides: REMOTE (ssh host), REMOTE_BASE (dir under $HOME),
#   PYTHON (local interpreter), REMOTE_PYTHON, THREADS.
set -uo pipefail

# --------------------------------------------------------------------------
# defaults / paths
# --------------------------------------------------------------------------
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"

REMOTE="${REMOTE:-success}"
REMOTE_BASE="${REMOTE_BASE:-orfann/A-orf}"
REMOTE_REF="${REMOTE_REF:-orfann/A-refset}"
PYTHON="${PYTHON:-python}"
REMOTE_PYTHON="${REMOTE_PYTHON:-python3}"
THREADS="${THREADS:-32}"
SCP_OPTS=(-q -o BatchMode=yes -o ConnectTimeout=20)
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=20)

BC="$REPO/analysis/protein_annotation/build_canonical.py"
SIGN2FUNC="$REPO/analysis/protein_annotation/sign2func.tsv"
SEG="$HERE/segment_orfs.py"
ENGINE="$HERE/annotate_engine.py"
ORF_FINDER="$HERE/orf_finder.py"
REFDATA="$HERE/refdata"          # cached refprot.source.tsv / refprot.desc.tsv

FASTA=""
ORF_FAA=""
ORF_TSV=""
OUTDIR=""
JOB=""
MIN_AA=100
TABLE=11
STARTS="ATG,GTG,TTG"
EVALUE="1e-5"
MAX_TARGET=25
DIAMOND_ARGS=""
MERGE_ONLY=0
KEEP_WORK=0
D_TSV=""
P_DOM=""
V_DOM=""
R_DOM=""
POLL=20
TIMEOUT=7200

usage() {
  sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --fasta) FASTA="$2"; shift 2 ;;
    --orf-faa) ORF_FAA="$2"; shift 2 ;;
    --orf-tsv) ORF_TSV="$2"; shift 2 ;;
    --outdir) OUTDIR="$2"; shift 2 ;;
    --job) JOB="$2"; shift 2 ;;
    --min-aa) MIN_AA="$2"; shift 2 ;;
    --table) TABLE="$2"; shift 2 ;;
    --starts) STARTS="$2"; shift 2 ;;
    --threads) THREADS="$2"; shift 2 ;;
    --evalue) EVALUE="$2"; shift 2 ;;
    --max-target-seqs) MAX_TARGET="$2"; shift 2 ;;
    --diamond-args) DIAMOND_ARGS="$2"; shift 2 ;;
    --diamond-tsv) D_TSV="$2"; shift 2 ;;
    --pfam-domtbl) P_DOM="$2"; shift 2 ;;
    --vog-domtbl) V_DOM="$2"; shift 2 ;;
    --rvdb-domtbl) R_DOM="$2"; shift 2 ;;
    --merge-only) MERGE_ONLY=1; shift ;;
    --keep-work) KEEP_WORK=1; shift ;;
    -h|--help) usage 0 ;;
    *) echo "unknown argument: $1" >&2; usage 1 ;;
  esac
done

if [ -z "$OUTDIR" ]; then echo "error: --outdir is required" >&2; exit 1; fi
mkdir -p "$OUTDIR"
OUTDIR="$(cd "$OUTDIR" && pwd)"
WORK="$OUTDIR/work"
mkdir -p "$WORK"
[ -z "$JOB" ] && JOB="$(basename "$OUTDIR")"

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
skip() { printf '[SKIP] %s\n' "$*"; }

# --------------------------------------------------------------------------
# 1. ORF prediction (local)
# --------------------------------------------------------------------------
if [ "$MERGE_ONLY" -eq 0 ] && [ -z "$ORF_FAA" ]; then
  if [ -z "$FASTA" ]; then echo "error: --fasta or --orf-faa required" >&2; exit 1; fi
  ORF_FAA="$OUTDIR/orfs.faa"
  ORF_TSV="$OUTDIR/orfs.tsv"
  log "1/5 ORF prediction: $(basename "$FASTA") -> $ORF_FAA"
  "$PYTHON" -I "$ORF_FINDER" --fasta "$FASTA" \
      --out-faa "$ORF_FAA" --out-tsv "$ORF_TSV" \
      --min-aa "$MIN_AA" --table "$TABLE" --starts "$STARTS" 2>&1 | tail -3
else
  ORF_FAA="${ORF_FAA:-$OUTDIR/orfs.faa}"
  ORF_TSV="${ORF_TSV:-$OUTDIR/orfs.tsv}"
  log "1/5 ORF prediction: reusing $ORF_FAA"
fi
if [ ! -s "$ORF_FAA" ]; then echo "error: no ORFs in $ORF_FAA" >&2; exit 1; fi
N_ORF=$(grep -c '^>' "$ORF_FAA")
log "    ORFs: $N_ORF"

# --------------------------------------------------------------------------
# 2. server reachability + dependency staging
# --------------------------------------------------------------------------
if [ "$MERGE_ONLY" -eq 0 ]; then
  log "2/5 server check: $REMOTE"
  if ! ssh "${SSH_OPTS[@]}" "$REMOTE" true 2>/dev/null; then
    skip "server '$REMOTE' unreachable (ssh BatchMode failed)"
    skip "DIAMOND blastp vs refprot.dmnd NOT run"
    skip "hmmscan Pfam / VOG / RVDB NOT run"
    skip "annotation merge NOT run"
    {
      echo "server_unreachable"
      echo "orf_faa=$ORF_FAA"
      echo "orf_tsv=$ORF_TSV"
      echo "orfs=$N_ORF"
    } > "$OUTDIR/SKIPPED.txt"
    log "done (degraded): ORFs in $ORF_FAA; no annotation"
    exit 0
  fi

  RDIR="\$HOME/$REMOTE_BASE"
  RJOB="$RDIR/$JOB"
  log "    remote job dir: $REMOTE_BASE/$JOB"

  # engine + naming dependencies (uploaded once, reused afterwards)
  ssh "${SSH_OPTS[@]}" "$REMOTE" "mkdir -p \"$RDIR\" \"$RJOB\"" || {
    skip "cannot create remote dirs; aborting heavy steps"; exit 0; }

  for spec in "annotate_engine.py:$ENGINE" "build_canonical.py:$BC" \
              "segment_orfs.py:$SEG" \
              "sign2func.tsv:$SIGN2FUNC"; do
    rname="${spec%%:*}"; lpath="${spec#*:}"
    if [ ! -f "$lpath" ]; then
      skip "local dependency missing: $lpath"
      continue
    fi
    lsum=$(md5sum "$lpath" 2>/dev/null | cut -d' ' -f1)
    rsum=$(ssh "${SSH_OPTS[@]}" "$REMOTE" \
      "md5sum \"$RDIR/$rname\" 2>/dev/null | cut -d' ' -f1" 2>/dev/null || true)
    if [ -n "$lsum" ] && [ "$lsum" = "$rsum" ]; then
      log "    remote dep ok: $rname"
    else
      log "    uploading dep: $rname ($(du -h "$lpath" | cut -f1))"
      scp "${SCP_OPTS[@]}" "$lpath" "$REMOTE:$REMOTE_BASE/$rname" || {
        skip "upload failed for $rname"; }
    fi
  done

  log "    uploading ORFs"
  scp "${SCP_OPTS[@]}" "$ORF_FAA" "$ORF_TSV" "$REMOTE:$REMOTE_BASE/$JOB/" || {
    skip "scp of ORF files failed"; exit 0; }
  # segment_orfs 起点纠正要用 ATG 校验，把输入 FASTA 也传上去
  scp "${SCP_OPTS[@]}" "$FASTA" "$REMOTE:$REMOTE_BASE/$JOB/input_genomes.fna" || true

  # ------------------------------------------------------------------------
  # 3. heavy evidence on the server (nice 10 -> renice 15)
  # ------------------------------------------------------------------------
  log "3/5 evidence: DIAMOND + hmmscan on $REMOTE (threads=$THREADS, nice 10/15)"
  # A small remote runner is generated and shipped, so the ssh command line
  # stays free of nested quoting.
  RUNNER="$WORK/run_remote.sh"
  cat > "$RUNNER" <<EOF
#!/usr/bin/env bash
set -uo pipefail
cd "\$(dirname "\$0")"
rm -f rc engine.out
echo \$\$ > runner.pid
nice -n 10 $REMOTE_PYTHON -I "\$HOME/$REMOTE_BASE/annotate_engine.py" --run \\
  --orf-faa orfs.faa --orf-tsv orfs.tsv --workdir . --threads $THREADS \\
  --evalue $EVALUE --max-target-seqs $MAX_TARGET \\
  --dmnd "\$HOME/$REMOTE_REF/refprot.dmnd" \\
  --pfam-db "\$HOME/database/pfam-v35/Pfam-A.hmm" \\
  --vog-db "\$HOME/hyp_annot_20261029/work/db/vog_all.hmm" \\
  --rvdb-db "\$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm" \\
  --bin-dir "\$HOME/biosoft/binary" --hmmer-dir "\$HOME/mambaforge/bin" \\
  --bc-path "\$HOME/$REMOTE_BASE/build_canonical.py" \\
  --sign2func "\$HOME/$REMOTE_BASE/sign2func.tsv" \\
  --ref-source "\$HOME/$REMOTE_REF/refprot.source.tsv" \\
  --ref-desc "\$HOME/$REMOTE_REF/refprot.desc.tsv" \\
  --ref-len "\$HOME/$REMOTE_REF/refprot.len.tsv" \\
  --fasta input_genomes.fna \\
  --out orfs_annotated.tsv > engine.out 2>&1
echo \$? > rc
EOF
  scp "${SCP_OPTS[@]}" "$RUNNER" "$REMOTE:$REMOTE_BASE/$JOB/run_remote.sh" || {
    skip "could not upload remote runner"; exit 0; }
  ssh -n "${SSH_OPTS[@]}" "$REMOTE" \
    "cd \"$RDIR/$JOB\" && nohup bash run_remote.sh > run.log 2>&1 < /dev/null & echo started" \
    >/dev/null 2>&1 || true
  # we are nice; go one step nicer -- only our own process tree (runner pid
  # and its descendants), never anything else on the shared box
  sleep 2
  ssh -n "${SSH_OPTS[@]}" "$REMOTE" \
    "p=\$(cat \"\$HOME/$REMOTE_BASE/$JOB/runner.pid\" 2>/dev/null); \
     f() { [ -z \"\$1\" ] && return 0; renice -n 15 -p \"\$1\" >/dev/null 2>&1 || true; \
           for c in \$(pgrep -P \"\$1\"); do f \"\$c\"; done; }; f \"\$p\"" \
    >/dev/null 2>&1 || true

  log "    polling remote job (timeout ${TIMEOUT}s)"
  waited=0
  rc=""
  while [ "$waited" -lt "$TIMEOUT" ]; do
    rc=$(ssh "${SSH_OPTS[@]}" "$REMOTE" "cat \"$RJOB/rc\" 2>/dev/null" 2>/dev/null || true)
    [ -n "$rc" ] && break
    sleep "$POLL"
    waited=$((waited + POLL))
    if [ $((waited % 120)) -eq 0 ]; then
      log "    ... ${waited}s"
    fi
  done
  if [ -z "$rc" ]; then
    skip "remote job did not finish within ${TIMEOUT}s; leaving it to run"
    skip "re-run with --merge-only once $RJOB/rc appears"
    exit 0
  fi
  if [ "$rc" != "0" ]; then
    log "    remote engine failed (rc=$rc); last log lines:"
    ssh "${SSH_OPTS[@]}" "$REMOTE" "tail -20 \"$RJOB/engine.out\"" 2>/dev/null || true
    skip "annotation merge skipped because evidence generation failed"
    exit 1
  fi
  log "    remote engine rc=0"

  # ------------------------------------------------------------------------
  # 4. fetch evidence tables
  # ------------------------------------------------------------------------
  log "4/5 fetching evidence tables"
  for f in orfs.diamond.tsv orfs.pfam.domtbl orfs.vog.domtbl orfs.rvdb.domtbl; do
    scp "${SCP_OPTS[@]}" "$REMOTE:$REMOTE_BASE/$JOB/$f" "$WORK/" 2>/dev/null || \
      skip "missing evidence table: $f"
  done
  mkdir -p "$REFDATA"
  for f in refprot.source.tsv refprot.desc.tsv refprot.len.tsv; do
    if [ ! -s "$REFDATA/$f" ]; then
      log "    caching $f"
      scp "${SCP_OPTS[@]}" "$REMOTE:$REMOTE_REF/$f" "$REFDATA/" 2>/dev/null || \
        skip "cannot fetch $f (tiers/descriptions will be partial)"
    fi
  done
  if [ "$KEEP_WORK" -eq 0 ]; then
    ssh "${SSH_OPTS[@]}" "$REMOTE" \
      "cd \"$RJOB\" && rm -f orfs.faa orfs.tsv" >/dev/null 2>&1 || true
  fi
fi

# --------------------------------------------------------------------------
# 5. local canonical merge
# --------------------------------------------------------------------------
log "5/5 canonical merge (build_canonical.py cascade)"
DIA="${D_TSV:-$WORK/orfs.diamond.tsv}"
PFAMT="${P_DOM:-$WORK/orfs.pfam.domtbl}"
VOGT="${V_DOM:-$WORK/orfs.vog.domtbl}"
RVDBT="${R_DOM:-$WORK/orfs.rvdb.domtbl}"
if [ ! -s "$DIA" ]; then
  skip "no DIAMOND evidence ($DIA); merge skipped"
  {
    echo "no_diamond_evidence"
    echo "orf_faa=$ORF_FAA"
    echo "orf_tsv=$ORF_TSV"
  } > "$OUTDIR/SKIPPED.txt"
  exit 0
fi

MERGE_ARGS=(--orf-faa "$ORF_FAA" --orf-tsv "$ORF_TSV"
            --diamond-tsv "$DIA"
            --pfam-domtbl "$PFAMT"
            --vog-domtbl "$VOGT"
            --rvdb-domtbl "$RVDBT"
            --evalue "$EVALUE"
            --bc-path "$BC" --sign2func "$SIGN2FUNC"
            --out "$OUTDIR/orfs_annotated.tsv")
[ -s "$REFDATA/refprot.source.tsv" ] && \
  MERGE_ARGS+=(--ref-source "$REFDATA/refprot.source.tsv")
[ -s "$REFDATA/refprot.desc.tsv" ] && \
  MERGE_ARGS+=(--ref-desc "$REFDATA/refprot.desc.tsv")
[ -s "$REFDATA/refprot.len.tsv" ] && \
  MERGE_ARGS+=(--ref-len "$REFDATA/refprot.len.tsv")

"$PYTHON" -I "$ENGINE" "${MERGE_ARGS[@]}"
rc=$?
if [ $rc -ne 0 ]; then
  echo "error: merge failed (rc=$rc)" >&2
  exit $rc
fi
log "done: $OUTDIR/orfs_annotated.tsv"
