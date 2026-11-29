#!/usr/bin/env bash
set -uo pipefail
export HF_HOME=/root/autodl-tmp/hf_cache
PY=/root/autodl-tmp/env311/bin/python
echo "[A] conda env py311 (retry)"
if [ ! -x "$PY" ]; then
  /root/autodl-tmp/mc/bin/conda create -y -p /root/autodl-tmp/env311 python=3.11 2>&1 | tail -2
fi
"$PY" --version || { echo ENV_FAIL; exit 1; }
PIP="$PY -m pip"
echo "[B] torch"
if ! "$PY" -c "import torch" 2>/dev/null; then
  $PY -m pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cu121 2>&1 | tail -1
fi
"$PY" -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
echo "[C] vmap source (zip, avoid git http2)"
if [ ! -d /root/autodl-tmp/vmap ]; then
  curl -sL --max-time 300 -o vmap.zip https://codeload.github.com/HMRI-ADAPT/vmap/zip/refs/heads/main
  python3 -c "import zipfile; zipfile.ZipFile('/root/autodl-tmp/vmap.zip').extractall('/root/autodl-tmp/')" 2>/dev/null || \
    "$PY" -c "import zipfile; zipfile.ZipFile('/root/autodl-tmp/vmap.zip').extractall('/root/autodl-tmp/')"
  mv /root/autodl-tmp/vmap-main /root/autodl-tmp/vmap
fi
ls /root/autodl-tmp/vmap/pyproject.toml || { echo SRC_FAIL; exit 1; }
echo "[D] install vmap deps"
cd /root/autodl-tmp/vmap
$PY -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple . 2>&1 | tail -2
"$PY" -m vmap -h >/dev/null 2>&1 && echo "vmap module ok" || /root/autodl-tmp/env311/bin/vmap -h >/dev/null 2>&1 && echo "vmap CLI ok"
echo "[E] inference"
cd /root/autodl-tmp
/root/autodl-tmp/env311/bin/vmap -id plant_glyco -i /root/autodl-tmp/targets.fasta -o /root/autodl-tmp/vmap_out 2>&1 | tail -8
echo DONE
ls -la /root/autodl-tmp/vmap_out/plant_glyco_vmap_out/ 2>/dev/null
