#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=pilot2.log
: > $log
echo "[$(date +%F' '%T)] 开始比对（内存护栏 2.2GB；FFT-NS-2 + 6mer 距离，规避 L-INS-i 的 OOM）" >> $log
ulimit -v 2200000
/usr/bin/time -v nice -n 19 mafft --retree 2 --maxiterate 0 --6merpair --thread 2 \
    Caulimoviridae.fa > Caulimoviridae.fa.aln 2> mafft2.err
rc=$?
echo "[$(date +%F' '%T)] MAFFT rc=$rc" >> $log
grep -E "Maximum resident set size|Exit status|Command being timed" mafft2.err >> $log
if [ "$rc" -ne 0 ] || [ ! -s Caulimoviridae.fa.aln ]; then
  echo "[$(date +%F' '%T)] 比对失败，放弃建树" >> $log
  exit 1
fi
echo "[$(date +%F' '%T)] 比对完成：$(grep -c '>' Caulimoviridae.fa.aln) 条序列，$(wc -c < Caulimoviridae.fa.aln) 字节" >> $log
echo "[$(date +%F' '%T)] 启动 IQ-TREE (MFP + UFBoot1000, seed 42, 2 线程)" >> $log
nice -n 19 /root/.pixi/bin/iqtree -s Caulimoviridae.fa.aln -m MFP -B 1000 --seed 42 -T 2 -pre Caulimoviridae >> $log 2>&1
echo "[$(date +%F' '%T)] IQ-TREE 结束 rc=$?" >> $log
