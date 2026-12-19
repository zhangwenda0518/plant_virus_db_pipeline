#!/usr/bin/env bash
# run_organelle.sh -- organelle-ready wrapper (module src/db_builder/orf_annotation, Agent D)
#
# Runs the viral ORF/annotation engine in one of four organelle presets and adds
# the layer an organelle annotation needs and the viral engine does not have:
# ncRNA (tRNA/rRNA), the plant-mitochondrial RNA-editing check, and the
# GenBank-style QC gate.
#
#   preset     table  starts      min-aa  ncRNA mode  editing check
#   plastid    11     ATG         100     plastid     -
#   mito       1      ATG         100     mito        yes
#   virus      11     ATG         100     virus       -
#   viroid     11     ATG         30      viroid      -   (structure scan instead)
#
# Presence/absence of ncRNA tools is decided on the server, never assumed:
# the ncRNA step is server-first (tRNAscan-SE 2.0.9 / ARAGORN 1.2.41 /
# barrnap 0.9 in the sender's PATH on `success`), and degrades to a local run
# that writes explicit tool_missing rows plus the structure scan.
#
# Usage
#   bash run_organelle.sh --kind plastid --fasta cp.fna --outdir out/cp
#   bash run_organelle.sh --kind mito --fasta mt.fna --outdir out/mt --threads 16
#   bash run_organelle.sh --kind viroid --fasta pstvd.fna --outdir out/vd \
#        --local-ncrna --skip-annot
#
# Environment: REMOTE (ssh host, default success), REMOTE_BASE
#   (default orfann/D-organelle), PYTHON, REMOTE_PYTHON, THREADS.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

REMOTE="${REMOTE:-success}"
REMOTE_BASE="${REMOTE_BASE:-orfann/D-organelle}"
PYTHON="${PYTHON:-python}"
REMOTE_PYTHON="${REMOTE_PYTHON:-python3}"
THREADS="${THREADS:-24}"
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=20)
SCP_OPTS=(-q -o BatchMode=yes -o ConnectTimeout=20)

KIND=""
FASTA=""
OUTDIR=""
SKIP_ANNOT=0
SKIP_NCRNA=0
SKIP_QC=0
LOCAL_NCRNA=0
EXTRA_PIPE=()

usage() { sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --kind) KIND="$2"; shift 2 ;;
    --fasta) FASTA="$2"; shift 2 ;;
    --outdir) OUTDIR="$2"; shift 2 ;;
    --threads) THREADS="$2"; shift 2 ;;
    --skip-annot) SKIP_ANNOT=1; shift ;;
    --skip-ncrna) SKIP_NCRNA=1; shift ;;
    --skip-qc) SKIP_QC=1; shift ;;
    --local-ncrna) LOCAL_NCRNA=1; shift ;;
    --pipeline-arg) EXTRA_PIPE+=("$2"); shift 2 ;;
    -h|--help) usage 0 ;;
    *) echo "unknown argument: $1" >&2; usage 1 ;;
  esac
done

[ -n "$KIND" ] || { echo "error: --kind is required" >&2; exit 1; }
[ -n "$FASTA" ] || { echo "error: --fasta is required" >&2; exit 1; }
[ -n "$OUTDIR" ] || { echo "error: --outdir is required" >&2; exit 1; }
[ -s "$FASTA" ] || { echo "error: $FASTA not found" >&2; exit 1; }

case "$KIND" in
  plastid) TABLE=11; STARTS=ATG; MIN_AA=100; NCRNA_MODE=plastid; EDIT=0 ;;
  mito)    TABLE=1;  STARTS=ATG; MIN_AA=100; NCRNA_MODE=mito;    EDIT=1 ;;
  virus)   TABLE=11; STARTS=ATG; MIN_AA=100; NCRNA_MODE=virus;   EDIT=0 ;;
  viroid)  TABLE=11; STARTS=ATG; MIN_AA=30;  NCRNA_MODE=viroid;  EDIT=0 ;;
  *) echo "error: --kind must be plastid|mito|virus|viroid" >&2; exit 1 ;;
esac

mkdir -p "$OUTDIR"
OUTDIR="$(cd "$OUTDIR" && pwd)"
JOB="$(basename "$OUTDIR")"
log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
skip() { printf '[SKIP] %s\n' "$*"; }

# --------------------------------------------------------------------------
# 0. effective configuration (written next to the results, not just printed)
# --------------------------------------------------------------------------
{
  printf 'kind\t%s\n' "$KIND"
  printf 'input\t%s\n' "$(cd "$(dirname "$FASTA")" && pwd)/$(basename "$FASTA")"
  printf 'genetic_code\t%s\n' "$TABLE"
  printf 'starts\t%s\n' "$STARTS"
  printf 'min_aa\t%s\n' "$MIN_AA"
  printf 'ncRNA_mode\t%s\n' "$NCRNA_MODE"
  printf 'editing_check\t%s\n' "$([ "$EDIT" -eq 1 ] && echo on || echo off)"
  printf 'threads\t%s\n' "$THREADS"
  printf 'remote\t%s\n' "$REMOTE"
} > "$OUTDIR/organelle_config.tsv"
log "kind=$KIND table=$TABLE starts=$STARTS min_aa=$MIN_AA"

# --------------------------------------------------------------------------
# 1. ORF prediction (local, same finder as the viral pipeline)
# --------------------------------------------------------------------------
log "1/5 ORF prediction"
"$PYTHON" -I "$HERE/orf_finder.py" --fasta "$FASTA" \
    --out-faa "$OUTDIR/orfs.faa" --out-tsv "$OUTDIR/orfs.tsv" \
    --min-aa "$MIN_AA" --table "$TABLE" --starts "$STARTS" 2>&1 | tail -2
N_ORF=$(grep -c '^>' "$OUTDIR/orfs.faa" 2>/dev/null | head -1)
[ -n "$N_ORF" ] || N_ORF=0
log "    ORFs >=${MIN_AA} aa: $N_ORF"

# --------------------------------------------------------------------------
# 2. ncRNA (server-first)
# --------------------------------------------------------------------------
if [ "$SKIP_NCRNA" -eq 1 ]; then
  skip "ncRNA scan disabled by --skip-ncrna"
else
  log "2/5 ncRNA scan (server-first, mode=$NCRNA_MODE)"
  REMOTE_OK=0
  if [ "$LOCAL_NCRNA" -eq 0 ] && ssh "${SSH_OPTS[@]}" "$REMOTE" true 2>/dev/null; then
    REMOTE_OK=1
  fi
  if [ "$REMOTE_OK" -eq 1 ]; then
    RDIR="\$HOME/$REMOTE_BASE"
    ssh "${SSH_OPTS[@]}" "$REMOTE" "mkdir -p \"$RDIR/ncrna_jobs/$JOB\"" >/dev/null 2>&1
    scp "${SCP_OPTS[@]}" "$HERE/ncRNA_scan.py" "$FASTA" \
        "$REMOTE:$REMOTE_BASE/ncrna_jobs/$JOB/" >/dev/null 2>&1 || {
      skip "could not upload ncRNA job; falling back to local"; REMOTE_OK=0; }
  fi
  if [ "$REMOTE_OK" -eq 1 ]; then
    log "    running on $REMOTE (nice -n 10, threads=$THREADS)"
    ssh -n "${SSH_OPTS[@]}" "$REMOTE" "cd \"\$HOME/$REMOTE_BASE/ncrna_jobs/$JOB\" && \
      export PATH=\"\$HOME/mambaforge/bin:\$HOME/biosoft/tRNAscan-SE-2.09/bin:\$HOME/biosoft/barrnap/bin:\$PATH\"; \
      nice -n 10 $REMOTE_PYTHON -I ncRNA_scan.py --fasta $(basename "$FASTA") \
        --outdir ncrna --mode $NCRNA_MODE --run --threads $THREADS \
        > ncrna.log 2>&1; echo \$? > ncrna.rc" >/dev/null 2>&1
    RC=$(ssh "${SSH_OPTS[@]}" "$REMOTE" "cat \"\$HOME/$REMOTE_BASE/ncrna_jobs/$JOB/ncrna.rc\" 2>/dev/null")
    if [ "${RC:-1}" = "0" ]; then
      mkdir -p "$OUTDIR/ncrna"
      scp "${SCP_OPTS[@]}" "$REMOTE:$REMOTE_BASE/ncrna_jobs/$JOB/ncrna/*.tsv" \
          "$OUTDIR/ncrna/" >/dev/null 2>&1 || skip "ncRNA result download incomplete"
      scp "${SCP_OPTS[@]}" "$REMOTE:$REMOTE_BASE/ncrna_jobs/$JOB/ncrna.log" \
          "$OUTDIR/ncrna/ncrna.log" >/dev/null 2>&1 || true
      log "    ncRNA rows: $(($(wc -l < "$OUTDIR/ncrna/ncRNA.tsv" 2>/dev/null || echo 1) - 1))"
    else
      skip "remote ncRNA scan rc=${RC:-unknown}; running locally (degraded)"
      "$PYTHON" -I "$HERE/ncRNA_scan.py" --fasta "$FASTA" --outdir "$OUTDIR/ncrna" \
          --mode "$NCRNA_MODE" --run --threads "$THREADS" 2>&1 | tail -3
    fi
  else
    skip "server '$REMOTE' unreachable or --local-ncrna; running locally (degraded)"
    "$PYTHON" -I "$HERE/ncRNA_scan.py" --fasta "$FASTA" --outdir "$OUTDIR/ncrna" \
        --mode "$NCRNA_MODE" --run --threads "$THREADS" 2>&1 | tail -3
  fi
fi

# --------------------------------------------------------------------------
# 3. protein annotation (the viral engine: DIAMOND + Pfam/VOG/RVDB)
# --------------------------------------------------------------------------
if [ "$SKIP_ANNOT" -eq 1 ]; then
  skip "annotation disabled by --skip-annot"
elif [ ! -s "$OUTDIR/orfs.faa" ]; then
  skip "no ORFs at >=${MIN_AA} aa; annotation skipped"
else
  log "3/5 annotation (run_pipeline.sh)"
  bash "$HERE/run_pipeline.sh" --orf-faa "$OUTDIR/orfs.faa" \
      --orf-tsv "$OUTDIR/orfs.tsv" --outdir "$OUTDIR" --job "$JOB" \
      --table "$TABLE" --starts "$STARTS" --min-aa "$MIN_AA" \
      --threads "$THREADS" "${EXTRA_PIPE[@]}" 2>&1 | tail -8
fi

# --------------------------------------------------------------------------
# 4. RNA-editing check (plant mitochondria only)
# --------------------------------------------------------------------------
if [ "$EDIT" -eq 1 ]; then
  log "4/5 RNA-editing check (PREP-Mt analog, offline)"
  "$PYTHON" -I "$HERE/editing_check.py" --orf-tsv "$OUTDIR/orfs.tsv" \
      --fasta "$FASTA" --table "$TABLE" --out "$OUTDIR/editing.tsv" 2>&1 | tail -3
else
  skip "RNA-editing check not applicable to $KIND"
fi

# --------------------------------------------------------------------------
# 5. QC gate
# --------------------------------------------------------------------------
if [ "$SKIP_QC" -eq 1 ]; then
  skip "QC gate disabled by --skip-qc"
else
  log "5/5 QC gate"
  bash "$HERE/run_qc.sh" --orfs "$OUTDIR/orfs.tsv" --fasta "$FASTA" \
      --table "$TABLE" --min-aa "$MIN_AA" --outdir "$OUTDIR/qc" 2>&1 | tail -12
fi

# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------
REP="$OUTDIR/ORGANELLE_REPORT.md"
{
  echo "# $KIND annotation - $JOB"
  echo
  echo "| item | value |"
  echo "|---|---|"
  echo "| input | $(head -1 "$FASTA" | tr -d '>') |"
  echo "| length | $(grep -v '^>' "$FASTA" | tr -d '\n' | wc -c) bp |"
  echo "| genetic code | $TABLE |"
  echo "| ORFs >= $MIN_AA aa | $N_ORF |"
  if [ -s "$OUTDIR/ncrna/ncRNA_summary.tsv" ]; then
    echo "| ncRNA features | $(($(wc -l < "$OUTDIR/ncrna/ncRNA.tsv") - 1)) |"
    awk -F'\t' 'NR>1 && $2!="stem_scan"{n[$2" "$3]+=$4}
                END{for(k in n) printf "| %s | %d |\n", k, n[k]}' \
        "$OUTDIR/ncrna/ncRNA_summary.tsv" | sort
  fi
  if [ -s "$OUTDIR/editing.summary.tsv" ]; then
    awk -F'\t' 'NR==2{printf "| rescuable by C->U | %s |\n", $7;
                printf "| ORFs with editing-created stop (obs/expected) | %s / %s |\n", $9, $10}' \
        "$OUTDIR/editing.summary.tsv"
  fi
  if [ -s "$OUTDIR/qc/qc_summary.txt" ]; then
    echo "| QC | $(head -1 "$OUTDIR/qc/qc_summary.txt") |"
  fi
  echo
  echo "Generated by run_organelle.sh; every number above is read from a file"
  echo "in this directory."
} > "$REP"
log "done: $REP"
