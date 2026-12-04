#!/usr/bin/env bash
# run_holdout.sh -- one-shot reproduction of the HOLD-OUT benchmark
# (24.orf_annotation/validation/holdout).
#
#   bash run_holdout.sh              # everything, from scratch (server + local)
#   bash run_holdout.sh local        # panels + metrics only (needs results/raw)
#   bash run_holdout.sh server       # server stages only
#   bash run_holdout.sh exp1         # one experiment (exp1|exp2|exp3)
#   bash run_holdout.sh report       # rebuild HOLDOUT.md from results/
#
# Requirements
#   local : python 3.10+, (blastp + makeblastdb for the lite path)
#   server: ssh host `success`, DIAMOND 2.2.5, HMMER 3.4, the 712 k refprot,
#           Pfam-A 35, VOG+VFAM, RVDB-FAM, ~12 GB free in $HOME
#   Both  : never more than THREADS=16 workers per stage; all remote work is
#           `nice -n 10`; nothing outside ~/orfann/H-holdout is written.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
PY="${PY:-python}"
MODE="${1:-all}"

say() { printf '\n=== %s ===\n' "$*" >&2; }

stage_exp1() {
  say "exp1: panels"
  "$PY" -I h1_panels.py --only exp1
  say "exp1: server ladder"
  bash h2_server.sh run exp1
  say "exp1: metrics (DIAMOND only)"
  "$PY" -I h3_exp1.py
}

stage_exp3() {
  say "exp3: pool + server scan"
  "$PY" -I h1_panels.py --only exp3
  bash h2_server.sh run exp3
}

stage_exp3_metrics() {
  say "exp3: metrics"
  "$PY" -I h5_exp3.py
}

stage_exp2() {
  say "exp2: candidates (needs the exp2sel scan)"
  "$PY" -I h1_panels.py --only exp2
  bash h2_server.sh run exp2sel
  say "exp2: measure how close each candidate sits to refprot"
  "$PY" -I h4_exp2.py maxid
  say "exp2: select genomes by measured max identity"
  "$PY" -I h4_exp2.py prepare
  say "exp2: server, three reference-set states"
  bash h2_server.sh run exp2
  say "exp2: metrics"
  "$PY" -I h4_exp2.py score
}

stage_hmmer() {
  say "hmmer: pooled domain evidence (exp1 / exp3 / exp2)"
  bash h2_server.sh run hmmer
  say "exp1: metrics with domain evidence"
  "$PY" -I h3_exp1.py --domtbl
  say "exp2: metrics with domain evidence"
  "$PY" -I h4_exp2.py score
  say "exp3: metrics with domain evidence"
  "$PY" -I h5_exp3.py
}

case "$MODE" in
  all)
    "$PY" -I h0_common.py --selftest
    "$PY" -I h1_panels.py
    bash h2_server.sh push
    bash h2_server.sh run exp1
    bash h2_server.sh run exp3
    bash h2_server.sh run exp2sel
    bash h2_server.sh run verify
    "$PY" -I h3_exp1.py
    "$PY" -I h4_exp2.py prepare
    bash h2_server.sh push
    bash h2_server.sh run exp2
    bash h2_server.sh run hmmer
    "$PY" -I h3_exp1.py --domtbl
    "$PY" -I h4_exp2.py score
    "$PY" -I h5_exp3.py
    "$PY" -I h6_report.py
    ;;
  local)  "$PY" -I h1_panels.py; "$PY" -I h3_exp1.py --domtbl
          "$PY" -I h4_exp2.py score; "$PY" -I h5_exp3.py ;;
  server) bash h2_server.sh push; bash h2_server.sh run exp1
          bash h2_server.sh run exp3; bash h2_server.sh run exp2sel
          bash h2_server.sh run verify; bash h2_server.sh run exp2
          bash h2_server.sh run hmmer ;;
  exp1)   stage_exp1 ;;
  exp2)   stage_exp2 ;;
  exp3)   stage_exp3; stage_hmmer; stage_exp3_metrics ;;
  hmmer)  stage_hmmer ;;
  report) "$PY" -I h6_report.py ;;
  *) echo "usage: run_holdout.sh {all|local|server|exp1|exp2|exp3|hmmer|report}" >&2
     exit 1 ;;
esac
echo "done: $MODE" >&2
