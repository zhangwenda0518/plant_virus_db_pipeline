#!/bin/bash
while ! grep -q ALL-COPIED /root/pv/copy_dbs.log 2>/dev/null; do sleep 20; done
echo "[$(date +%H:%M)] dbs ready, starting batch MSA for 11017 reps"
export PATH=/opt/conda/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH
MM=/root/pv/mmseqs/bin/mmseqs
cd /root/pv
mkdir -p msa_out
[ -f qdb11k ] || $MM createdb reps11017.fasta qdb11k
for lib in small_bfd_db uniref90_db mgnify_db uniprot_cluster_annot_db; do
  [ -f msa_out/msa_$lib.a3m.done ] && continue
  echo "[$(date +%H:%M)] search $lib ..."
  $MM search qdb11k /root/pv/dbs/$lib res_$lib /root/pv/tmp_$lib --gpu 1 --threads 32 2>&1 | tail -1
  echo "[$(date +%H:%M)] result2msa $lib ..."
  $MM result2msa qdb11k /root/pv/dbs/$lib res_$lib msa_$lib --msa-format-mode 5 --filter-msa 1 --filter-min-enable 1000 --diff 3000 --qid 0.0,0.2,0.4,0.6,0.8,1.0 --qsc 0 --max-seq-id 0.95 --threads 32 2>&1 | tail -1
  $MM result2flat qdb11k /root/pv/dbs/$lib msa_$lib msa_out/msa_$lib.a3m
  touch msa_out/msa_$lib.a3m.done
  echo "[$(date +%H:%M)] $lib a3m ready"
done
echo "BATCH-MSA-ALL-DONE"
