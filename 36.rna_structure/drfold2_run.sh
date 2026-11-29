#!/usr/bin/env bash
set -u
export PATH=/root/miniconda3/bin:$PATH
cd /root/autodl-tmp/DRfold2
echo "[1] build Arena with g++"
which g++ || apt-get install -y g++ 2>&1 | tail -2
cd Arena
sed -i 's/^CXX.*/CXX = g++/' Makefile 2>/dev/null || true
grep -n "^CXX" Makefile || sed -i '1i CXX = g++' Makefile
make clean 2>/dev/null; make Arena 2>&1 | tail -6
ls -la Arena && ./Arena 2>&1 | head -2
cd ..
echo "[2] clean stale output"
rm -rf /root/autodl-tmp/drfold_out && mkdir -p /root/autodl-tmp/drfold_out
echo "[3] inference PSTVd (single seq)"
time /root/miniconda3/bin/python DRfold_infer.py /root/autodl-tmp/rna_out/rnafold/PSTVd_full.fa /root/autodl-tmp/drfold_out 2>&1 | tail -25
echo DONE
find /root/autodl-tmp/drfold_out -name "*.pdb" -o -name "*.ret" | head -10
ls -la /root/autodl-tmp/drfold_out/relax 2>/dev/null | head -5
