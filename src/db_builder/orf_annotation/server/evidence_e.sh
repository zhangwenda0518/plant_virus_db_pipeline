#!/usr/bin/env bash
# evidence_e.sh -- Agent E fix pass: regenerate the evidence tables that the
# refset repair invalidated, plus the evidence the gene-call gate needs on
# Agent B's gold ORF panel.
#
# Everything runs under nice -n 10 with a small thread count (shared box), and
# every step is skipped when its output already exists, so the script can be
# restarted.  Outputs land in ~/orfann/E-fix/evid/ only.
#
#   1. b2 non-viral panel  vs rebuilt refprot.dmnd   (contamination probe)
#   2. demo3 ORFs          vs rebuilt refprot.dmnd   (engine smoke test)
#   3. gold panel ORFs     vs rebuilt refprot.dmnd   (gene-call gate: DIAMOND)
#   4. gold panel ORFs     hmmscan Pfam-A            (gene-call gate: Pfam)
#   5. gold panel ORFs     hmmscan VOG/VFAM          (gene-call gate: VOG)
#   6. gold panel ORFs     hmmscan RVDB-FAM          (gene-call gate: RVDB)
set -uo pipefail

BASE=${BASE:-$HOME/orfann/E-fix}
OUT=$BASE/evid
LOG=$BASE/log
IN=$BASE/in
REF=${REF:-$HOME/orfann/A-refset/refprot.dmnd}
B2=${B2:-$HOME/orfann/B-valid/in/b2_panel.faa}
DIAMOND=${DIAMOND:-$HOME/biosoft/binary/diamond}
HMMSCAN=${HMMSCAN:-$HOME/mambaforge/bin/hmmscan}
PFAM=${PFAM:-$HOME/database/pfam-v35/Pfam-A.hmm}
VOG=${VOG:-$HOME/hyp_annot_20261029/work/db/vog_all.hmm}
RVDB=${RVDB:-$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm}
THREADS=${THREADS:-12}
EV=${EV:-1e-5}
mkdir -p "$OUT" "$LOG"

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
have() { [ -s "$1" ]; }

# B's field order for the b2 probe (validation/b_valid_run.sh)
B2_FMT="6 qseqid sseqid pident length evalue bitscore qlen slen stitle"
# annotate_engine.py's DIAMOND_FIELDS
ENG_FMT="6 qseqid sseqid pident length qcovhsp scovhsp evalue bitscore stitle"

run_diamond() {   # $1=query $2=out $3=fmt
  if have "$2"; then log "skip (exists): $2"; return 0; fi
  log "diamond blastp $(basename "$1") -> $(basename "$2")"
  nice -n 10 "$DIAMOND" blastp --query "$1" --db "$REF" --out "$2.part" \
      --outfmt $3 --evalue "$EV" --max-target-seqs 25 \
      --threads "$THREADS" --quiet >> "$LOG/evid.log" 2>&1 \
    && mv -f "$2.part" "$2" && log "  ok $(wc -l < "$2") rows" \
    || { log "  FAILED (see $LOG/evid.log)"; return 1; }
}

run_hmmscan() {   # $1=query $2=db $3=out
  if have "$3"; then log "skip (exists): $3"; return 0; fi
  log "hmmscan $(basename "$2") -> $(basename "$3")"
  nice -n 10 "$HMMSCAN" --cpu "$THREADS" -E "$EV" --domE "$EV" \
      --domtblout "$3.part" --noali -o /dev/null "$2" "$1" \
      >> "$LOG/evid.log" 2>&1 \
    && mv -f "$3.part" "$3" && log "  ok $(wc -l < "$3") rows" \
    || { log "  FAILED (see $LOG/evid.log)"; return 1; }
}

# ---- 1. contamination probe ------------------------------------------------
[ -s "$B2" ] && run_diamond "$B2" "$OUT/b2_vs_refprot_postE.tsv" "$B2_FMT"

# ---- 2. demo3 --------------------------------------------------------------
[ -s "$IN/demo3_orfs.faa" ] && \
  run_diamond "$IN/demo3_orfs.faa" "$OUT/demo3.diamond.postE.tsv" "$ENG_FMT"

# ---- 3-6. gold panel -------------------------------------------------------
GOLD=$IN/gold_orfs_atg.faa
if [ -s "$GOLD" ]; then
  run_diamond "$GOLD" "$OUT/gold.diamond.tsv" "$ENG_FMT"
  run_hmmscan "$GOLD" "$PFAM" "$OUT/gold.pfam.domtbl"
  run_hmmscan "$GOLD" "$VOG"  "$OUT/gold.vog.domtbl"
  run_hmmscan "$GOLD" "$RVDB" "$OUT/gold.rvdb.domtbl"
else
  log "missing $GOLD -- gold panel steps skipped"
fi

log "DONE"
ls -la "$OUT" | tail -12
