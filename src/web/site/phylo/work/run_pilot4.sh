#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=pilot4.log
: > $log
: > rss4.log
echo "[$(date +%F' '%T)] 试验4：--parttree --partsize 30（MAFFT 专为压内存设计的模式）" >> $log

# RSS 记录器：每 5 秒记一次 mafft 进程树的总 RSS（kB）
( while pgrep -f '[d]isttbfast' > /dev/null 2>&1; do
    echo "$(date +%F' '%T) $(ps -eo rss,comm | awk '/disttbfast/ {s += $1} END {print s+0}')" >> rss4.log
    sleep 5
  done ) &
mon=$!

/usr/bin/time -v nice -n 19 mafft --parttree --partsize 30 --retree 2 --maxiterate 0 \
    --6merpair --thread 2 Caulimoviridae.fa > Caulimoviridae.fa.aln 2> mafft4.err
rc=$?
kill $mon 2>/dev/null
echo "[$(date +%F' '%T)] MAFFT rc=$rc" >> $log
grep -E "Maximum resident set size|Exit status|Elapsed" mafft4.err >> $log
echo "  RSS 曲线峰值: $(awk '{if($3>m)m=$3} END{print m+0}' rss4.log) kB   采样数: $(wc -l < rss4.log)" >> $log
if [ "$rc" -ne 0 ] || [ ! -s Caulimoviridae.fa.aln ]; then
  echo "[$(date +%F' '%T)] 比对失败" >> $log
  exit 1
fi
echo "[$(date +%F' '%T)] 比对完成：$(grep -c '>' Caulimoviridae.fa.aln) 条，$(wc -c < Caulimoviridae.fa.aln) 字节" >> $log
echo "[$(date +%F' '%T)] 启动 IQ-TREE (MFP + UFBoot1000, seed 42)" >> $log
/usr/bin/time -v nice -n 19 /root/.pixi/bin/iqtree -s Caulimoviridae.fa.aln \
    -m MFP -B 1000 --seed 42 -T 2 -pre Caulimoviridae > iqtree4.out 2> iqtree4.err
echo "[$(date +%F' '%T)] IQ-TREE 结束 rc=$?" >> $log
grep -E "Maximum resident set size" iqtree4.err >> $log
