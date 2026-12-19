#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=pilot3.log
: > $log
echo "[$(date +%F' '%T)] 第三次：FFT-NS-2 + 6mer，**不用 ulimit -v**" >> $log
echo "  原因：ulimit -v 限的是虚拟地址空间，多线程 glibc 会预留大量未触碰空间，" >> $log
echo "  上次在 RSS 仅 1.70GB 时报 Allocation error(21210 int vec) —— 是被护栏误杀，不是内存不够。" >> $log
echo "  本机可用 2.8GB，1.7GB 峰值装得下。" >> $log
echo "[$(date +%F' '%T)] 护栏改为常驻内存看门狗：>2.4GB 即杀（保护线上站点）" >> $log

(
  while pgrep -f '[d]isttbfast' > /dev/null 2>&1; do
    rss=$(ps -eo rss,comm | awk '/disttbfast/ {s += $1} END {print s+0}')
    if [ "${rss:-0}" -gt 2400000 ]; then
      echo "[$(date +%F' '%T)] [watchdog] disttbfast RSS ${rss}KB 超 2.4GB，杀掉" >> $log
      pkill -f '[d]isttbfast'
      break
    fi
    sleep 5
  done
) &

/usr/bin/time -v nice -n 19 mafft --retree 2 --maxiterate 0 --6merpair --thread 2 \
    Caulimoviridae.fa > Caulimoviridae.fa.aln 2> mafft3.err
rc=$?
echo "[$(date +%F' '%T)] MAFFT rc=$rc" >> $log
grep -E "Maximum resident set size|Exit status|Elapsed" mafft3.err >> $log
if [ "$rc" -ne 0 ] || [ ! -s Caulimoviridae.fa.aln ]; then
  echo "[$(date +%F' '%T)] 比对失败，放弃建树" >> $log
  exit 1
fi
echo "[$(date +%F' '%T)] 比对完成：$(grep -c '>' Caulimoviridae.fa.aln) 条序列，$(wc -c < Caulimoviridae.fa.aln) 字节" >> $log
echo "[$(date +%F' '%T)] 启动 IQ-TREE (MFP + UFBoot1000, seed 42, 2 线程)" >> $log
/usr/bin/time -v nice -n 19 /root/.pixi/bin/iqtree -s Caulimoviridae.fa.aln \
    -m MFP -B 1000 --seed 42 -T 2 -pre Caulimoviridae > iqtree3.out 2> iqtree3.err
echo "[$(date +%F' '%T)] IQ-TREE 结束 rc=$?" >> $log
grep -E "Maximum resident set size" iqtree3.err >> $log
