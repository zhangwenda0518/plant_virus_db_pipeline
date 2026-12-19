#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=lenscale.log
: > $log
echo "[$(date +%F' '%T)] 长度标度实验：固定 N=12 条，只改序列长度" >> $log
echo "  假设：MAFFT 内存/时间 ∝ L^2（DP 矩阵），与 L 线性增长无关" >> $log
seqkit sample -n 12 -s 42 Caulimoviridae.fa > n12.fa 2>/dev/null
for L in 1000 2500 5000 7786; do
  seqkit subseq -r 1:$L n12.fa > n12_L$L.fa 2>/dev/null
  real=$(grep -c '>' n12_L$L.fa); bp=$(awk '/^>/{next}{n+=length($0)}END{print n+0}' n12_L$L.fa)
  s=$(date +%s)
  /usr/bin/time -v nice -n 19 mafft --retree 2 --maxiterate 0 --thread 1 \
      n12_L$L.fa > n12_L$L.aln 2> n12_L$L.err
  rc=$?; e=$(date +%s)
  peak=$(awk '/Maximum resident set size/{print $NF}' n12_L$L.err)
  echo "[$(date +%F' '%T)] L=$L  ${real}条/${bp}bp  rc=$rc  峰值RSS=${peak}kB  墙钟=$((e-s))s  输出=$(wc -c < n12_L$L.aln)B" >> $log
done
echo "[$(date +%F' '%T)] 完成" >> $log
