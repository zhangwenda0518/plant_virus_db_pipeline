#!/usr/bin/env bash
# run_bench.sh - one-shot rerun of the whole Agent-B validation suite.
#
#   bash run_bench.sh              # everything (local gold + server benchmarks)
#   bash run_bench.sh local        # gold standards only, no server calls
#   bash run_bench.sh server       # server benchmarks only + download + analysis
#   bash run_bench.sh verify       # Agent-A artifact verification only
#
# Local half  : gold panel -> reference ORF caller -> Agent A orf_finder -> metrics
#               -> per-CDS verdict table -> ORF_RECOVERY.md -> FUNC_PRECISION.md
# Server half : ~/orfann/B-valid/b_valid_run.sh b1|b2 -> download -> TOOLS_COMPARE.md
#               + CONTAMINATION.md
#
# Every stage is guarded: if an input is missing the stage prints 未执行 plus the
# command that would produce it, and the run continues. Nothing is fabricated.

set -uo pipefail
cd "$(dirname "$0")" || exit 2

SSH_OPTS="-o BatchMode=yes -o ConnectTimeout=20"
SRV="success"
REMOTE_BASE="orfann/B-valid"

note() { printf '\n=== %s ===\n' "$*"; }
skip() { printf '[未执行] %s\n           rerun: %s\n' "$1" "$2"; }

# ------------------------------------------------------------------ local half
local_gold() {
  note "GOLD V1 panel"
  python -I 01_orf_gold.py || { skip "gold panel" "python -I 01_orf_gold.py"; return; }
  python -I gold_orf.py --fasta gold_genomes.fna --out orfs_pred_t11.tsv \
      --min-aa 100 --table 11 || skip "reference ORF caller" "python -I gold_orf.py ..."
  python -I 02_orf_metrics.py --pred orfs_pred_t11.tsv --label ref_maximal_100 \
      || skip "reference metrics" "python -I 02_orf_metrics.py ..."

  note "GOLD V1 engine (Agent A orf_finder.py)"
  if [ -f ../orf_finder.py ]; then
    for spec in "ATG:orfs_A_atg:A_ATG_100:100" \
                "ATG,GTG,TTG:orfs_A_default:A_ATG+GTG+TTG_100:100" \
                "ATG:orfs_A_atg300:A_ATG_300:300" \
                "ATG,GTG,TTG:orfs_A_default300:A_ATG+GTG+TTG_300:300"; do
      IFS=: read -r starts stem label minaa <<<"$spec"
      python -I ../orf_finder.py --fasta gold_genomes.fna \
          --out-faa "$stem.faa" --out-tsv "$stem.tsv" \
          --min-aa "$minaa" --table 11 --starts "$starts" \
          && python -I 02_orf_metrics.py --pred "$stem.tsv" --faa "$stem.faa" \
                 --label "$label" --min-aa "$minaa" \
          || skip "$label" "python -I ../orf_finder.py --fasta gold_genomes.fna --starts $starts --min-aa $minaa --out-tsv $stem.tsv --out-faa $stem.faa"
    done
    python -I ../orf_finder.py --fasta gold_genomes.fna --out-faa orfs_A_nostart.faa \
        --out-tsv orfs_A_nostart.tsv --min-aa 100 --table 11 --no-require-start \
        && python -I 02_orf_metrics.py --pred orfs_A_nostart.tsv --faa orfs_A_nostart.faa \
               --label A_nostart_100 \
        || skip "A_nostart_100" "python -I ../orf_finder.py ... --no-require-start"
    python -I 08_orf_report.py
  else
    skip "engine comparison" "wait for 24.orf_annotation/orf_finder.py, then rerun this script"
    python -I 08_orf_report.py 2>/dev/null || true
  fi

  note "GOLD V2 function-transfer audit"
  python -I 04_func_precision_prep.py || skip "V2 worksheet" "python -I 04_func_precision_prep.py"
  if [ -f func_verdicts.tsv ]; then
    python -I 05_func_precision.py
  else
    skip "V2 scoring" "review function_precision_worksheet.txt, write func_verdicts.tsv, then python -I 05_func_precision.py"
  fi
}

# ----------------------------------------------------------------- server half
server_bench() {
  note "server benchmarks (B1 + B2)"
  if ! ssh $SSH_OPTS "$SRV" true 2>/dev/null; then
    skip "server benchmarks" "ssh $SSH_OPTS $SRV 'bash ~/$REMOTE_BASE/b_valid_run.sh all'"
    return
  fi
  scp -q b_valid_run.sh b1_ids.txt "$SRV:$REMOTE_BASE/" || true
  ssh $SSH_OPTS "$SRV" "mv ~/$REMOTE_BASE/b1_ids.txt ~/$REMOTE_BASE/in/ 2>/dev/null; \
      sed -i 's/\r\$//' ~/$REMOTE_BASE/b_valid_run.sh; chmod +x ~/$REMOTE_BASE/b_valid_run.sh"
  ssh $SSH_OPTS "$SRV" "cd ~/$REMOTE_BASE && setsid nohup nice -n 10 bash b_valid_run.sh all \
      > log/driver.log 2>&1 & echo launched"

  echo "[wait] polling the driver until it prints 'done' (HMM stages take ~30-60 min)"
  for i in $(seq 1 180); do
    if ssh $SSH_OPTS "$SRV" "grep -q '^\\[.*\\] done\$' ~/$REMOTE_BASE/log/driver.log" 2>/dev/null; then
      echo "[wait] driver finished"
      break
    fi
    sleep 60
  done

  mkdir -p bench_raw
  for f in b1_diamond_fast.tsv b1_diamond_default.tsv b1_diamond_sensitive.tsv \
           b1_diamond_verysensitive.tsv b1_diamond_refprot.tsv \
           b1_pfam.domtbl b1_vog.domtbl b1_rvdb_fam.domtbl \
           b2_vs_rvdb.tsv b2_vs_refprot.tsv b2_vs_sprot.tsv \
           rvdb_names.tsv rvdb_names_b2.tsv timing.tsv b2_manifest.tsv; do
    scp -q "$SRV:$REMOTE_BASE/out/$f" bench_raw/ 2>/dev/null || true
  done
  scp -q "$SRV:$REMOTE_BASE/in/b2_manifest.tsv" bench_raw/ 2>/dev/null || true
  scp -q "$SRV:orfann/A-refset/our_cds_accessions.txt" bench_raw/ 2>/dev/null || true

  python -I 06_bench_b1.py || skip "B1 analysis" "python -I 06_bench_b1.py"
  python -I 07_bench_b2.py || skip "B2 analysis" "python -I 07_bench_b2.py"
}

# --------------------------------------------------------------- A artifacts
verify_a() {
  note "Agent A artifact verification"
  if ! ssh $SSH_OPTS "$SRV" true 2>/dev/null; then
    skip "artifact verification" "ssh $SSH_OPTS $SRV 'bash -s' < verify_artifacts.sh"
    return
  fi
  if [ -f verify_artifacts.sh ]; then
    bash verify_artifacts.sh | tee A_ARTIFACTS_VERIFY.txt
  else
    skip "artifact verification" "create verify_artifacts.sh"
  fi
}

case "${1:-all}" in
  local)   local_gold ;;
  server)  server_bench ;;
  verify)  verify_a ;;
  all)     local_gold; server_bench; verify_a ;;
  *) echo "usage: $0 [local|server|verify|all]" >&2; exit 2 ;;
esac
echo
echo "[run_bench] done — see ORF_RECOVERY.md, FUNC_PRECISION.md, TOOLS_COMPARE.md, CONTAMINATION.md, BENCHMARKS.md"
