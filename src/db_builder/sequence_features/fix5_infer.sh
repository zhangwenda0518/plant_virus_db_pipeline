#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
cd /root/autodl-tmp
echo "[E3] inference (console script)"
/root/miniconda3/bin/vmap -id plant_glyco -i /root/autodl-tmp/targets.fasta -o /root/autodl-tmp/vmap_out 2>&1 | tail -12
echo DONE
ls -la /root/autodl-tmp/vmap_out/plant_glyco_vmap_out/ 2>/dev/null
