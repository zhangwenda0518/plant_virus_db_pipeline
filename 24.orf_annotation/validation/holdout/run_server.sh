#!/usr/bin/env bash
# run_server.sh -- heavy half of the HOLD-OUT benchmark (24.orf_annotation).
#
# Everything that needs DIAMOND / HMMER / the 712 k-protein reference set runs
# here, on the shared build host, under `nice -n 10` with at most THREADS
# workers.  Nothing is written outside $BASE (= ~/orfann/H-holdout) and the
# reference set is only ever read.
#
# Stages
#   exp1     per genus: removal scan vs refprot.dmnd -> filtered FASTA at three
#            novelty levels -> makedb -> DIAMOND scoring at 4 levels
#   exp3     the "no known relative" pool (cross63 + pLDDT<50) vs full refprot
#   exp2sel  shortlist genomes vs full refprot (max protein identity per genome,
#            used locally to choose the 6 genuinely novel genomes)
#   exp2     per chosen genome: removal scan of its gold proteins -> filtered
#            FASTA at 2 levels -> makedb -> DIAMOND scoring of its predicted ORFs
#   hmmer    Pfam-A / VOG+VFAM / RVDB-FAM domains for the pooled query sets
#            (domain evidence is reference-set independent, so one run per pool
#            serves every novelty level)
#   verify   assert the p30 databases really contain no >=30 %-id relative of
#            the queries they were filtered for
#   all      exp1 + exp3 + exp2sel + hmmer(exp1,exp3)
#
# Idempotent: every output is skipped when it already exists and is non-empty.
set -uo pipefail

BASE="${BASE:-$HOME/orfann/H-holdout}"
REF="${REF:-$HOME/orfann/A-refset}"
DIAMOND="${DIAMOND:-$HOME/biosoft/binary/diamond}"
HMMSCAN="${HMMSCAN:-$HOME/mambaforge/bin/hmmscan}"
HMMSEARCH="${HMMSEARCH:-$HOME/mambaforge/bin/hmmsearch}"
PFAM="${PFAM:-$HOME/database/pfam-v35/Pfam-A.hmm}"
VOG="${VOG:-$HOME/hyp_annot_20261029/work/db/vog_all.hmm}"
RVDB="${RVDB:-$HOME/database/virus-db/RVDB-v31/U-RVDBv31.0-prot.hmm}"
THREADS="${THREADS:-16}"

IN="$BASE/in"; W="$BASE/work"; O="$BASE/out"; LG="$BASE/log"
REFPROT="$REF/refprot.faa"
REFDMND="$REF/refprot.dmnd"
PY="${PY:-python3}"

# DIAMOND output formats.  SCORE_FMT is exactly annotate_engine.DIAMOND_FIELDS,
# so its output can be fed to annotate_engine.py unchanged.
SCORE_FMT="6 qseqid sseqid pident length qcovhsp scovhsp evalue bitscore stitle"
SCAN_FMT="6 qseqid sseqid pident length qlen slen evalue bitscore"

mkdir -p "$W" "$O" "$LG"
log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*" >&2; }

need() { [ -s "$1" ]; }

# ---------------------------------------------------------------------------
score() {   # score <query.faa> <db.dmnd> <out.tsv>
  need "$3" && { log "skip $(basename "$3")"; return 0; }
  log "DIAMOND score $(basename "$1") vs $(basename "$2")"
  nice -n 10 "$DIAMOND" blastp --query "$1" --db "$2" --out "$3" \
      --outfmt $SCORE_FMT --evalue 1e-5 --max-target-seqs 25 \
      --threads "$THREADS" --very-sensitive --quiet 2>>"$LG/diamond.err"
}

scan() {    # scan <query.faa> <out.tsv>   (removal scan, wide net)
  need "$2" && { log "skip $(basename "$2")"; return 0; }
  log "DIAMOND removal scan $(basename "$1")"
  nice -n 10 "$DIAMOND" blastp --query "$1" --db "$REFDMND" --out "$2" \
      --outfmt $SCAN_FMT --evalue 1e-5 --max-target-seqs 10000 \
      --threads "$THREADS" --very-sensitive --quiet 2>>"$LG/diamond.err"
}

mkdb() {    # mkdb <filtered.faa> <dmnd>
  need "$2" && { log "skip $(basename "$2")"; return 0; }
  log "makedb $(basename "$2")"
  # NB: diamond 2.2.5 makedb rejects -q ("Option is not permitted for this
  # workflow"), so the flag is deliberately absent.
  nice -n 10 "$DIAMOND" makedb --in "$1" -d "${2%.dmnd}" --threads "$THREADS" \
      2>>"$LG/diamond.err"
  if [ ! -s "$2" ]; then
    log "FATAL: makedb did not produce $2"; tail -3 "$LG/diamond.err" >&2
    exit 1
  fi
}

filter_db() {   # filter_db <removal.tsv> <level> <tag> ; echoes the dmnd path
  local rmv="$1" lvl="$2" tag="$3"
  local faa="$W/$tag.filt_$lvl.faa" dmnd="$W/$tag.filt_$lvl.dmnd"
  if ! need "$faa"; then
    log "filter refprot -> $tag/$lvl"
    "$PY" "$BASE/mkfilter.py" --refprot "$REFPROT" --removal "$rmv" \
        --level "$lvl" --tag "$tag" --out "$faa" \
        --drop "$W/$tag.drop_$lvl.txt" \
        >>"$O/filter_sizes.tsv" 2>>"$LG/mkfilter.log"
  fi
  mkdb "$faa" "$dmnd"
  printf '%s' "$dmnd"
}

hmms() {    # hmms <query.faa> <tag>
  local q="$1" tag="$2"
  need "$O/$tag.pfam.domtbl" || {
    log "hmmscan Pfam $tag"
    nice -n 10 "$HMMSCAN" --cpu "$THREADS" -E 1e-5 --domE 1e-5 \
        --domtblout "$O/$tag.pfam.domtbl" --noali -o /dev/null \
        "$PFAM" "$q" 2>>"$LG/hmmer.err"
  }
  need "$O/$tag.vog.domtbl" || {
    log "hmmsearch VOG+VFAM $tag"
    nice -n 10 "$HMMSEARCH" --cpu "$THREADS" -E 1e-5 --domE 1e-5 \
        --domtblout "$O/$tag.vog.domtbl" --noali -o /dev/null \
        "$VOG" "$q" 2>>"$LG/hmmer.err"
  }
  need "$O/$tag.rvdb.domtbl" || {
    log "hmmsearch RVDB-FAM $tag"
    nice -n 10 "$HMMSEARCH" --cpu "$THREADS" -E 1e-5 --domE 1e-5 \
        --domtblout "$O/$tag.rvdb.domtbl" --noali -o /dev/null \
        "$RVDB" "$q" 2>>"$LG/hmmer.err"
  }
}

# ---------------------------------------------------------------------------
stage_exp1() {
  local list="$IN/gen1_list.txt"
  [ -s "$list" ] || { log "missing $list"; return 1; }
  [ -s "$O/filter_sizes.tsv" ] || printf 'tag\tlevel\tkept\tdropped\tndrop_ids\n' > "$O/filter_sizes.tsv"
  while read -r G; do
    [ -z "$G" ] && continue
    local q="$IN/genus_$G.faa"
    [ -s "$q" ] || { log "missing panel $q"; continue; }
    scan "$q" "$W/$G.removal.tsv"
    # full reference: no filtering at all
    score "$q" "$REFDMND" "$O/$G.L0_full.diamond.tsv"
    local lvl d
    for lvl in self p90 p30; do
      d="$(filter_db "$W/$G.removal.tsv" "$lvl" "$G")"
      [ -s "$d" ] || { log "FATAL: no database for $G/$lvl ($d)"; exit 1; }
      score "$q" "$d" "$O/$G.L_$lvl.diamond.tsv"
    done
  done < "$list"
}

stage_exp3() {
  local q="$IN/exp3_pool.faa"
  [ -s "$q" ] || { log "missing $q"; return 1; }
  score "$q" "$REFDMND" "$O/exp3.L0_full.diamond.tsv"
}

stage_exp2sel() {
  local q="$IN/exp2_shortlist.faa"
  [ -s "$q" ] || { log "missing $q"; return 1; }
  score "$q" "$REFDMND" "$O/exp2sel.L0_full.diamond.tsv"
}

stage_exp2() {
  local list="$IN/exp2_list.txt"
  [ -s "$list" ] || { log "missing $list"; return 1; }
  while read -r ACC; do
    [ -z "$ACC" ] && continue
    local orf="$IN/orfs_$ACC.faa" gold="$IN/gold_$ACC.faa"
    [ -s "$orf" ] || { log "missing ORF file $orf"; continue; }
    scan "$gold" "$W/E2_$ACC.removal.tsv"
    score "$orf" "$REFDMND" "$O/E2_$ACC.L0_full.diamond.tsv"
    local lvl d
    for lvl in p90 p30; do
      d="$(filter_db "$W/E2_$ACC.removal.tsv" "$lvl" "E2_$ACC")"
      [ -s "$d" ] || { log "FATAL: no database for $ACC/$lvl ($d)"; exit 1; }
      score "$orf" "$d" "$O/E2_$ACC.L_$lvl.diamond.tsv"
    done
  done < "$list"
}

stage_hmmer() {
  if [ -s "$IN/exp1_pool.faa" ]; then hmms "$IN/exp1_pool.faa" "exp1"; fi
  if [ -s "$IN/exp3_pool.faa" ]; then hmms "$IN/exp3_pool.faa" "exp3"; fi
  if [ -s "$IN/exp2_orfs_pool.faa" ]; then
    hmms "$IN/exp2_orfs_pool.faa" "exp2"
  fi
}

stage_verify() {
  # After the filter, no surviving hit may still satisfy the level's own
  # removal criterion.  In the scoring output aln/min(qlen,slen) == max(qcov,
  # scov) because both coverage columns are fractions of the same alignment
  # length, so the criterion is re-testable without qlen/slen.
  local out="$O/verify_levels.tsv"
  printf 'tag\tlevel\tmax_pident_surviving_relative\tn_violations\n' > "$out"
  local f tag lvl
  for f in "$O"/*.L_self.diamond.tsv "$O"/*.L_p90.diamond.tsv \
           "$O"/*.L_p30.diamond.tsv; do
    [ -s "$f" ] || continue
    tag="$(basename "$f" | sed -e 's/\.L_.*$//')"
    case "$(basename "$f")" in
      *.L_p90.*) lvl=p90 ;;
      *.L_p30.*) lvl=p30 ;;
      *)         lvl=self ;;
    esac
    "$PY" - "$f" "$out" "$tag" "$lvl" <<'PY'
import sys
path, out, tag, lvl = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
pid_min, min_cov = {"self": (99.0, 0.9), "p90": (90.0, 0.9),
                    "p30": (30.0, 0.5)}[lvl]
worst = 0.0
viol = 0
with open(path, encoding="utf-8", errors="replace") as fh:
    for line in fh:
        p = line.rstrip("\n").split("\t")
        if len(p) < 6:
            continue
        try:
            pid = float(p[2]); aln = int(p[3])
            qcov = float(p[4]); scov = float(p[5])
        except ValueError:
            continue
        if aln < 50 or max(qcov, scov) < 100.0 * min_cov:
            continue
        if pid >= pid_min:
            viol += 1
        if pid > worst:
            worst = pid
with open(out, "a", encoding="utf-8") as fh:
    fh.write("%s\t%s\t%.1f\t%d\n" % (tag, lvl, worst, viol))
PY
  done
  cat "$out" >&2
  awk -F"\t" 'NR>1 && $4>0 {bad=1} END{exit bad?1:0}' "$out" || \
      log "WARNING: a filtered database still holds a qualifying relative"
}

case "${1:-all}" in
  exp1)    stage_exp1 ;;
  exp3)    stage_exp3 ;;
  exp2sel) stage_exp2sel ;;
  exp2)    stage_exp2 ;;
  hmmer)   stage_hmmer ;;
  verify)  stage_verify ;;
  all)     stage_exp1; stage_exp3; stage_exp2sel; stage_hmmer ;;
  *) echo "usage: $0 {exp1|exp3|exp2sel|exp2|hmmer|verify|all}" >&2; exit 1 ;;
esac
log "stage ${1:-all} finished"
