#!/bin/bash
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1
log=control.log
: > $log
echo "[$(date +%F' '%T)] 对照实验：同一份 sub20.fa（20 条 / 155,736 bp），只换方法" >> $log
echo "  目的：验证 --retree 2 --maxiterate 0 --6merpair 是否病态" >> $log

run () {
  name="$1"; shift
  /usr/bin/time -v nice -n 19 mafft "$@" sub20.fa > c_$name.aln 2> c_$name.err
  rc=$?
  peak=$(awk '/Maximum resident set size/{print $NF}' c_$name.err)
  el=$(grep 'Elapsed (wall' c_$name.err | sed 's/.*): //')
  echo "[$(date +%F' '%T)] $name  rc=$rc  峰值RSS=${peak}kB  墙钟=$el  输出=$(wc -c < c_$name.aln)字节" >> $log
}

run A_auto   --auto
run B_retree --retree 2 --maxiterate 0
run C_6mer   --retree 2 --maxiterate 0 --6merpair
run D_fftns1 --retree 1 --maxiterate 0
echo "[$(date +%F' '%T)] 完成" >> $log
