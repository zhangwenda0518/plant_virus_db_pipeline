#!/usr/bin/env bash
set -uo pipefail
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
export HF_ENDPOINT=https://hf-mirror.com
PY=/root/miniconda3/bin/python
echo "[1] pip install structRFM BPfold ViennaRNA"
$PY -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple structRFM BPfold 2>&1 | tail -2
$PY -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple viennarna 2>&1 | tail -1 || echo "viennarna pip miss, try apt later"
which RNAfold || apt-get install -y viennarna 2>&1 | tail -1
echo "[2] checkpoint download"
$PY - <<'PYS'
import os
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from huggingface_hub import snapshot_download
p = snapshot_download("heqin-zhu/structRFM")
print("checkpoint at:", p)
PYS
echo "[3] repo scripts (MUSES usage probe)"
cd /root/autodl-tmp
curl -sL --max-time 120 -o srfm.zip https://codeload.github.com/heqin-zhu/structRFM/zip/refs/heads/main
$PY -c "import zipfile; zipfile.ZipFile('/root/autodl-tmp/srfm.zip').extractall('/root/autodl-tmp/')"
ls structRFM-main/scripts/ 2>/dev/null | head -10
grep -rn "MUSES\|muses" structRFM-main/src --include="*.py" -l | head -5
echo INSTALL_DONE
