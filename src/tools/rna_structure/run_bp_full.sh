#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
/root/miniconda3/bin/python /root/autodl-tmp/bp_full.py > /root/autodl-tmp/bp_full.log 2>&1 &
echo "bp_full launched pid=$!"
