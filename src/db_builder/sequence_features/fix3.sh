#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
PY=/root/miniconda3/bin/python
echo "[B] torch"
if ! $PY -c "import torch" 2>/dev/null; then
  $PY -m pip install --no-cache-dir torch -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | tail -1
fi
$PY -c "import torch; print('torch', torch.__version__, '| cuda avail:', torch.cuda.is_available())"
echo "[C] vmap source"
cd /root/autodl-tmp
if [ ! -d vmap ]; then
  curl -sL --max-time 300 -o vmap.zip https://codeload.github.com/HMRI-ADAPT/vmap/zip/refs/heads/main && \
  $PY -c "import zipfile; zipfile.ZipFile('/root/autodl-tmp/vmap.zip').extractall('/root/autodl-tmp/')" && \
  mv vmap-main vmap
fi
ls vmap/pyproject.toml || { echo SRC_FAIL; exit 1; }
echo "[D] install vmap"
cd /root/autodl-tmp/vmap
$PY -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple . 2>&1 | tail -2
$PY -m pip show vmap ViralMap 2>/dev/null | head -4
echo "[E] inference"
cd /root/autodl-tmp
$PY -m vmap -h >/dev/null 2>&1 && VMAP="$PY -m vmap" || VMAP=$(which vmap || echo /root/miniconda3/bin/vmap)
$VMAP -id plant_glyco -i /root/autodl-tmp/targets.fasta -o /root/autodl-tmp/vmap_out 2>&1 | tail -6
echo DONE
ls -la /root/autodl-tmp/vmap_out/plant_glyco_vmap_out/ 2>/dev/null
