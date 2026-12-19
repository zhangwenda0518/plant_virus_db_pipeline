#!/usr/bin/env bash
# run_qc.sh -- GenBank-submission-style QC driver (module src/db_builder/orf_annotation,
# Agent D).
#
#   qc_orfs.py   rule gate (start/stop/internal stop/length/duplicate/nested/
#                translation + cross-check against pv_cds_meta)
#   cds_to_tbl.py  ORF TSV -> 5-column .tbl + .fsa
#   tbl2asn      NCBI validator, when the binary is present; on this build the
#                working invocation is `tbl2asn -i <name>.fsa` with
#                `template.sbt` in the current directory (the -t switch is
#                rejected -- see NOTES_D.md).  Result and log are recorded; if
#                the binary is absent the step is reported as not installed and
#                the pure-python gate is the deliverable.
#
# Usage
#   bash run_qc.sh --orfs out/orfs.tsv --fasta g.fna --faa out/orfs.faa \
#       --table 11 --min-aa 100 --outdir out/qc
#   bash run_qc.sh --orfs out/orfs.tsv --fasta g.fna \
#       --meta ../analysis/hyp_protein/pv_cds_meta.tsv --annotated out/orfs_annotated.tsv \
#       --outdir out/qc --strict
#   bash run_qc.sh ... --no-tbl2asn        # skip the NCBI validator
#
# Environment: PYTHON (default python), TBL2ASN (path override).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-python}"

ORFS=""; FASTA=""; FAA=""; META=""; ANNOT=""
TABLE=11; MIN_AA=100; OUTDIR=""; TEMPLATE=""
STRICT=0; DO_TBL2ASN=1

while [ $# -gt 0 ]; do
  case "$1" in
    --orfs) ORFS="$2"; shift 2 ;;
    --fasta) FASTA="$2"; shift 2 ;;
    --faa) FAA="$2"; shift 2 ;;
    --meta) META="$2"; shift 2 ;;
    --annotated) ANNOT="$2"; shift 2 ;;
    --table) TABLE="$2"; shift 2 ;;
    --min-aa) MIN_AA="$2"; shift 2 ;;
    --outdir) OUTDIR="$2"; shift 2 ;;
    --template) TEMPLATE="$2"; shift 2 ;;
    --strict) STRICT=1; shift ;;
    --no-tbl2asn) DO_TBL2ASN=0; shift ;;
    -h|--help) sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$ORFS" ] && [ -n "$FASTA" ] && [ -n "$OUTDIR" ] || {
  echo "error: --orfs --fasta --outdir are required" >&2; exit 2; }
mkdir -p "$OUTDIR"
log() { printf '[qc] %s\n' "$*"; }

# --------------------------------------------------------------------------
# 1. rule gate
# --------------------------------------------------------------------------
QC_ARGS=(--orfs "$ORFS" --fasta "$FASTA" --table "$TABLE" --min-aa "$MIN_AA"
         --outdir "$OUTDIR")
[ -n "$FAA" ] && QC_ARGS+=(--faa "$FAA")
[ -n "$META" ] && QC_ARGS+=(--meta "$META")
[ "$STRICT" -eq 1 ] && QC_ARGS+=(--strict)
log "1/2 rule gate (qc_orfs.py)"
"$PYTHON" -I "$HERE/qc_orfs.py" "${QC_ARGS[@]}" > "$OUTDIR/qc.stdout.txt"
RC=$?
cat "$OUTDIR/qc.stdout.txt"

# --------------------------------------------------------------------------
# 2. tbl2asn
# --------------------------------------------------------------------------
if [ "$DO_TBL2ASN" -eq 0 ]; then
  log "2/2 tbl2asn skipped (--no-tbl2asn)"
  exit $RC
fi

SRC="${ANNOT:-$ORFS}"
W="$OUTDIR/tbl2asn"
mkdir -p "$W"
"$PYTHON" -I "$HERE/cds_to_tbl.py" --from orfs --orfs "$SRC" \
    --fasta "$FASTA" --table "$TABLE" --min-aa "$MIN_AA" \
    --out-tbl "$W/submit.tbl" --out-fsa "$W/submit.fsa" > "$W/convert.log" 2>&1
CV=$?
cat "$W/convert.log"

TB="${TBL2ASN:-}"
if [ -z "$TB" ]; then
  for cand in "$(command -v tbl2asn 2>/dev/null)" \
              "$HOME/mambaforge/bin/tbl2asn" \
              "$HOME/mambaforge/envs/funannotate/bin/tbl2asn"; do
    [ -n "$cand" ] && [ -x "$cand" ] && { TB="$cand"; break; }
  done
fi

if [ "$CV" -ne 0 ] || [ ! -s "$W/submit.tbl" ]; then
  log "2/2 tbl2asn skipped: conversion produced no table"
  echo "tbl2asn: SKIPPED (no .tbl produced)" >> "$OUTDIR/qc_summary.txt"
  exit $RC
fi

if [ -z "$TB" ]; then
  log "2/2 tbl2asn NOT INSTALLED on this host"
  {
    echo ""
    echo "tbl2asn: not installed on this host; the pure-python gate above is the"
    echo "QC deliverable. To validate the .tbl on the build server:"
    echo "  scp $W/submit.tbl $W/submit.fsa success:~/qcv/ && ssh success \\"
    echo "    'cd ~/qcv && $HOME/mambaforge/bin/tbl2asn -i submit.fsa'"
  } >> "$OUTDIR/qc_summary.txt"
  exit $RC
fi

if [ -n "$TEMPLATE" ] && [ -s "$TEMPLATE" ]; then
  cp "$TEMPLATE" "$W/template.sbt"
elif [ ! -s "$W/template.sbt" ]; then
  cat > "$W/template.sbt" <<'EOS'
Submit-block ::= {
  {
    contact {
      contact-id {
        name {
          "Doe" ,
          "Jane"
        } ,
        email "jane@example.org" ,
        phone "" ,
        fax "" ,
        lab "" ,
        institute "" ,
        department "" ,
        street "1 Main St" ,
        city "Town" ,
        postal-code "12345" ,
        country "USA"
      } ,
      affil {
        street "1 Main St" ,
        city "Town" ,
        postal-code "12345" ,
        country "USA"
      }
    } ,
    cit {
      authors {
        names std {
          {
            name "Doe,J."
          }
        }
      } ,
      title "Direct Submission" ,
      date std {
        year 2019 ,
        month 1 ,
        day 1
      }
    }
  } ,
  db {
    dbname "orfann_qc" ,
    dbtype other
  }
}
EOS
fi

log "2/2 tbl2asn: $TB"
( cd "$W" && "$TB" -i submit.fsa > tbl2asn.log 2>&1; echo $? > tbl2asn.rc )
TRC=$(cat "$W/tbl2asn.rc" 2>/dev/null || echo 1)
PROD=$(cd "$W" && ls submit.gbf submit.sqn submit.val 2>/dev/null | tr '\n' ' ')
{
  echo ""
  echo "tbl2asn: $TB (rc=$TRC)"
  echo "  outputs: ${PROD:-none}"
  if grep -qiE "error|fatal|unable" "$W/tbl2asn.log" 2>/dev/null; then
    echo "  messages:"
    grep -iE "error|fatal|unable" "$W/tbl2asn.log" | head -10 | sed 's/^/    /'
  fi
  if [ "$TRC" != "0" ]; then
    echo "  STATUS: tbl2asn FAILED (see $W/tbl2asn.log)"
  elif [ -z "$PROD" ]; then
    echo "  STATUS: tbl2asn produced no .gbf/.sqn/.val (see log)"
  else
    echo "  STATUS: tbl2asn accepted the table (outputs listed above)"
  fi
} >> "$OUTDIR/qc_summary.txt"
log "    outputs: ${PROD:-none} (rc=$TRC)"
exit $RC
