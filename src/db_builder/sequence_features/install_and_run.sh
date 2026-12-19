#!/usr/bin/env bash
# AutoDL 裸容器一键：Miniconda(py311) + torch + ViralMap + 推理
set -uo pipefail
export HF_HOME=/root/autodl-tmp/hf_cache
mkdir -p "$HF_HOME" /root/autodl-tmp/vmap_out
cd /root/autodl-tmp

echo "[1/5] miniconda"
if [ ! -x mc/bin/conda ]; then
  wget -q https://mirrors.tuna.tsinghua.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-x86_64.sh -O mc.sh || \
  wget -q https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -O mc.sh
  bash mc.sh -b -p /root/autodl-tmp/mc
fi
MC=/root/autodl-tmp/mc/bin
"$MC/conda" create -y -p /root/autodl-tmp/env311 python=3.11 >/dev/null 2>&1
PIP=/root/autodl-tmp/env311/bin/python -m pip
PIP="/root/autodl-tmp/env311/bin/python -m pip"
echo "[2/5] torch cu121"
"$PIP" install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cu121 2>&1 | tail -2 || \
  "$PIP" install --no-cache-dir torch -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | tail -2
"$PIP" install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple transformers 2>&1 | tail -1
echo "[3/5] clone + install ViralMap"
[ -d vmap ] || git clone --depth 1 https://github.com/HMRI-ADAPT/vmap.git
cd vmap && "$PIP" install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple . 2>&1 | tail -2
echo "[4/5] check CLI"
/root/autodl-tmp/env311/bin/vmap -h >/dev/null 2>&1 && echo "vmap CLI ok"
echo "[5/5] inference"
/root/autodl-tmp/env311/bin/vmap -id plant_glyco -i /root/autodl-tmp/targets.fasta -o /root/autodl-tmp/vmap_out
echo "DONE"
ls -la /root/autodl-tmp/vmap_out/plant_glyco_vmap_out/ 2>/dev/null
