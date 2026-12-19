#!/bin/bash
# 等 MAFFT 结束后自动跑 IQ-TREE。放在服务器上后台执行，避免 SSH 超时把进程带走。
# 注意：pgrep 的模式必须用 [d]isttbfast 这种「方括号技巧」，
# 否则 pgrep 会匹配到自己的命令行，死循环。
set -u
cd /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/phylo/work || exit 1

log=pilot.log
echo "[$(date +%F' '%T)] 等待 MAFFT 结束…" >> "$log"
while pgrep -f '[d]isttbfast' > /dev/null 2>&1; do sleep 10; done

echo "[$(date +%F' '%T)] MAFFT 结束" >> "$log"
ls -la Caulimoviridae.fa.aln >> "$log"
echo "比对后序列数: $(grep -c '^>' Caulimoviridae.fa.aln)" >> "$log"

echo "[$(date +%F' '%T)] 启动 IQ-TREE (MFP + UFBoot1000, seed 42, 2 线程)" >> "$log"
nice -n 19 /root/.pixi/bin/iqtree \
    -s Caulimoviridae.fa.aln \
    -m MFP -B 1000 \
    --seed 42 -T 2 \
    -pre Caulimoviridae \
    >> "$log" 2>&1
rc=$?
echo "[$(date +%F' '%T)] IQ-TREE 结束 rc=$rc" >> "$log"
ls -la Caulimoviridae.iqtree Caulimoviridae.treefile 2>&1 >> "$log"
