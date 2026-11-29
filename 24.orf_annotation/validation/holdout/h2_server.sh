#!/usr/bin/env bash
# h2_server.sh -- sync the hold-out inputs to the build host, drive one stage of
# run_server.sh there, and bring the outputs back.
#
#   bash h2_server.sh push             # upload panels + stage scripts
#   bash h2_server.sh run  exp1        # start remotely and wait for the marker
#   bash h2_server.sh start exp1       # start remotely, return immediately
#   bash h2_server.sh wait  exp1       # block until log/stage_exp1.done exists
#   bash h2_server.sh tail  exp1       # last lines of the remote stage log
#   bash h2_server.sh pull             # download results/raw/
#
# Remote tree: ~/orfann/H-holdout/{in,work,out,log} (all paths relative to the
# home directory so scp never needs shell expansion).  Only that tree is
# written; refprot is read-only.  All heavy work runs under `nice -n 10` with
# THREADS workers (default 16; the shared host's ceiling for us is 32).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
P="$HERE/panels"
R="$HERE/results"
mkdir -p "$R"

REMOTE="${REMOTE:-success}"
R_BASE="${R_BASE:-orfann/H-holdout}"      # relative to the remote $HOME
THREADS="${THREADS:-16}"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE")
SCP=(scp -q -o BatchMode=yes -o ConnectTimeout=20)

say() { printf '[h2] %s\n' "$*" >&2; }

push() {
  "${SSH[@]}" "mkdir -p $R_BASE/in $R_BASE/work $R_BASE/out $R_BASE/log"
  local files=()
  for f in "$P"/genus_*.faa "$P"/genus_*.meta.tsv \
           "$P"/exp1_pool.faa "$P"/exp1_manifest.json \
           "$P"/exp3_pool.faa "$P"/exp3_pool.meta.tsv \
           "$P"/exp2_shortlist.faa "$P"/exp2_shortlist.meta.tsv; do
    [ -s "$f" ] && files+=("$f")
  done
  [ -s "$P/exp2_list.txt" ] && files+=("$P/exp2_list.txt")
  [ -s "$P/exp2_orfs_pool.faa" ] && files+=("$P/exp2_orfs_pool.faa")
  for f in "$P"/orfs_*.faa "$P"/gold_*.faa; do
    [ -s "$f" ] && files+=("$f")
  done
  [ ${#files[@]} -gt 0 ] && "${SCP[@]}" "${files[@]}" "$REMOTE:$R_BASE/in/"
  "${SCP[@]}" "$HERE/run_server.sh" "$HERE/mkfilter.py" "$REMOTE:$R_BASE/"
  "${SSH[@]}" "cd $R_BASE && ls in/genus_*.faa 2>/dev/null | sed -e 's#.*/genus_##' -e 's#\.faa\$##' > in/gen1_list.txt && wc -l < in/gen1_list.txt"
  say "pushed $((${#files[@]})) files"
}

start() {
  local st="${1:?stage required}"
  say "starting remote stage '$st' (THREADS=$THREADS)"
  "${SSH[@]}" "cd $R_BASE && rm -f log/stage_$st.done && \
      THREADS=$THREADS nohup bash -c 'bash run_server.sh $st > log/stage_$st.log 2>&1; \
      echo \$? > log/stage_$st.done' > /dev/null 2>&1 < /dev/null & echo started"
}

wait_stage() {
  local st="${1:?stage required}"
  local i=0 rc=""
  while [ $i -lt "${WAIT_MAX:-720}" ]; do
    if "${SSH[@]}" "test -f $R_BASE/log/stage_$st.done" 2>/dev/null; then
      rc="$("${SSH[@]}" "cat $R_BASE/log/stage_$st.done" 2>/dev/null)"
      say "stage '$st' finished rc=${rc:-?}"
      return "$(printf '%d' "${rc:-0}")"
    fi
    sleep 20; i=$((i+1))
    [ $((i % 15)) -eq 0 ] && say "still running ($((i*20))s)"
  done
  say "TIMEOUT waiting for stage '$st'"
  return 2
}

tail_log() {
  "${SSH[@]}" "tail -20 $R_BASE/log/stage_${1:?stage required}.log" 2>&1
}

pull() {
  say "downloading results"
  mkdir -p "$R/raw"
  local pat
  for pat in '*.diamond.tsv' '*.domtbl' 'filter_sizes.tsv' 'verify_p30.tsv'; do
    "${SCP[@]}" "$REMOTE:$R_BASE/out/$pat" "$R/raw/" 2>/dev/null
  done
  "${SSH[@]}" "cd $R_BASE && wc -l work/*.drop_*.txt 2>/dev/null" \
      > "$R/raw/drop_sizes.txt" 2>/dev/null
  "${SSH[@]}" "cd $R_BASE && ls -la out work 2>/dev/null" \
      > "$R/raw/remote_listing.txt" 2>/dev/null
  ls -la "$R/raw" >&2
}

ACT="${1:-}"
ST="${2:-}"
case "$ACT" in
  push)  push ;;
  run)   start "$ST"; wait_stage "$ST"; pull ;;
  start) start "$ST" ;;
  wait)  wait_stage "$ST" ;;
  tail)  tail_log "$ST" ;;
  pull)  pull ;;
  *) echo "usage: h2_server.sh {push|run|start|wait|tail|pull} [stage]" >&2; exit 1 ;;
esac
