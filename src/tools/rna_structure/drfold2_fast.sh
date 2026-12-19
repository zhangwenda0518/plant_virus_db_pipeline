#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
cd /root/autodl-tmp/DRfold2
echo "[1] kill old run"
pkill -f '[D]Rfold_infer.py' 2>/dev/null; pkill -f '[t]est_modeldir.py' 2>/dev/null; sleep 2
echo "[2] patch dlexps -> single cfg"
python - <<'P'
import io,re
p="/root/autodl-tmp/DRfold2/DRfold_infer.py"
s=io.open(p,encoding="utf-8").read()
s=re.sub(r"dlexps = \[[^\]]*\]", "dlexps = ['cfg_95']", s)
io.open(p,"w",encoding="utf-8").write(s)
print("patched:", [l for l in s.splitlines() if l.startswith("dlexps")])
P
echo "[3] subset 5 models of cfg_95"
rm -rf model_hub/cfg_95_sub && mkdir -p model_hub/cfg_95_sub
ls model_hub/cfg_95 | head -5 | while read f; do cp -r "model_hub/cfg_95/$f" model_hub/cfg_95_sub/; done
ls model_hub/cfg_95_sub
echo "[4] point cfg_95 to subset via symlink swap"
mv model_hub/cfg_95 model_hub/cfg_95_full 2>/dev/null
ln -s cfg_95_sub model_hub/cfg_95
echo "[5] rerun PSTVd"
rm -rf /root/autodl-tmp/drfold_out && mkdir -p /root/autodl-tmp/drfold_out
( time /root/miniconda3/bin/python DRfold_infer.py /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa /root/autodl-tmp/drfold_out ) 2>&1 | tail -20
echo DRFOLD_DONE
ls -la /root/autodl-tmp/drfold_out/relax 2>/dev/null | head -5
find /root/autodl-tmp/drfold_out -maxdepth 2 -name '*.pdb' | grep -v rets_dir | head -5
