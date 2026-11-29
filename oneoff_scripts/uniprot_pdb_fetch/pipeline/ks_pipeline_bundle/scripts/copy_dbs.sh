#!/bin/bash
SRC=/root/public_data/data/easyscience/mmseqsDB
DST=/root/pv/dbs
for db in small_bfd_db uniref90_db mgnify_db uniprot_cluster_annot_db; do
  echo "[$(date +%H:%M)] copying $db"
  cp -r $SRC/${db}* $DST/ 2>/dev/null
done
echo "ALL-COPIED $(du -sh $DST)"
