#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
export HF_HOME=/root/autodl-tmp/hf_cache
cd /root/autodl-tmp
echo "[1] fetch repo"
if [ ! -d DRfold2 ]; then
  curl -sL --max-time 180 -o drfold2.zip https://codeload.github.com/leeyang/DRfold2/zip/refs/heads/main || \
  curl -sL --max-time 180 -o drfold2.zip https://codeload.github.com/leeyang/DRfold2/zip/refs/heads/master
  /root/miniconda3/bin/python -c "import zipfile;zipfile.ZipFile('drfold2.zip').extractall('.')"
  mv DRfold2-main DRfold2 2>/dev/null || mv DRfold2-master DRfold2 2>/dev/null
fi
ls DRfold2 | head
cd DRfold2
echo "[2] install"
cat install.sh | head -20
bash install.sh 2>&1 | tail -15
echo "[3] test predict on PSTVd"
mkdir -p /root/autodl-tmp/drfold_out
/root/miniconda3/bin/python DRfold_infer.py /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa /root/autodl-tmp/drfold_out 2>&1 | tail -25
echo DONE
ls -la /root/autodl-tmp/drfold_out | head
