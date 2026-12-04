#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
cd /root/autodl-tmp
nohup /root/miniconda3/bin/python /root/autodl-tmp/srfm_embed_batch.py > /root/autodl-tmp/srfm_embed.log 2>&1 &
echo "launched pid=$!"
