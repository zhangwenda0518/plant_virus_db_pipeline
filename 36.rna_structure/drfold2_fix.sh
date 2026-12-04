#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
cd /root/autodl-tmp/DRfold2
pkill -f '[w]get https://zhanggroup' 2>/dev/null
sleep 1
echo "[1] weights (resume)"
for i in 1 2 3; do
  wget -c -q --timeout=60 --tries=3 https://zhanggroup.org/DRfold2/res/model_hub.tar.gz
  SZ=$(stat -c%s model_hub.tar.gz 2>/dev/null || echo 0)
  echo "attempt $i size=$SZ"
  if tar -tzf model_hub.tar.gz >/dev/null 2>&1; then echo "ARCHIVE_OK"; break; fi
  sleep 5
done
rm -rf model_hub && tar -xzf model_hub.tar.gz && echo "EXTRACT_OK" && du -sh model_hub
echo "[2] Arena via zip"
if [ ! -d Arena ]; then
  curl -sL --max-time 180 -o arena.zip https://codeload.github.com/pylelab/Arena/zip/refs/heads/main || \
  curl -sL --max-time 180 -o arena.zip https://codeload.github.com/pylelab/Arena/zip/refs/heads/master
  /root/miniconda3/bin/python -c "import zipfile;zipfile.ZipFile('arena.zip').extractall('.')"
  mv Arena-main Arena 2>/dev/null || mv Arena-master Arena 2>/dev/null
fi
ls Arena | head -3
cd Arena && make Arena 2>&1 | tail -5
cd ..
echo "[3] test predict PSTVd"
mkdir -p /root/autodl-tmp/drfold_out
time /root/miniconda3/bin/python DRfold_infer.py /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa /root/autodl-tmp/drfold_out 2>&1 | tail -20
echo DONE
ls -la /root/autodl-tmp/drfold_out | head -6
