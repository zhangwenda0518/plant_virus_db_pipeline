#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=ceiling.log
: > $log
echo "[$(date +%F' '%T)] 天花板测试：固定方法（FFT-NS-2+6mer），只改序列条数" >> $log
echo "  抽样用 seqkit sample -s 42（带种子，可复现）" >> $log
for N in 20 40 60 80; do
  seqkit sample -n $N -s 42 Caulimoviridae.fa > sub$N.fa 2>/dev/null
  real=$(grep -c '>' sub$N.fa)
  bp=$(awk '/^>/{next}{n+=length($0)}END{print n+0}' sub$N.fa)
  /usr/bin/time -v nice -n 19 mafft --retree 2 --maxiterate 0 --6merpair --thread 2 \
      sub$N.fa > sub$N.fa.aln 2> sub$N.err
  rc=$?
  peak=$(awk '/Maximum resident set size/{print $NF}' sub$N.err)
  secs=$(awk -F'[:(]' '/Elapsed \(wall/{print $2*60+$3}' sub$N.err)
  out=$(wc -c < sub$N.fa.aln)
  echo "[$(date +%F' '%T)] N=$N 实际=$real条 ${bp}bp  rc=$rc  峰值RSS=${peak}kB  墙钟=${secs}s  输出=${out}字节" >> $log
done
echo "[$(date +%F' '%T)] 完成" >> $log
