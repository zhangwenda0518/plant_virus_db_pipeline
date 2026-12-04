#!/bin/bash
# args: idx member rep
idx=$1; m=$2; r=$3
cd ~/plant_virus_db_homolog || exit 9
[ -f "models/$m.pdb" ] && { echo "SKIP $m"; exit 0; }
w="work/$idx"
mkdir -p "$w"
if [ ! -f "templates_pdb/$r.pdb" ]; then echo "NO_TEMPLATE $r"; rmdir "$w" 2>/dev/null; exit 0; fi
cp "templates_pdb/$r.pdb" "$w/template.pdb"
sed "1s/.*/>seq/" "seqs/$m.fa" > "$w/seq.fa"
cd "$w" && timeout 1800 python ~/plant_virus_db_homolog/model_one.py > job.log 2>&1
if [ -f model.pdb ]; then
  mv model.pdb ~/plant_virus_db_homolog/models/"$m".pdb
  cp dope.txt ~/plant_virus_db_homolog/models/"$m".dope 2>/dev/null
  cd .. && rm -rf "$idx"
  echo "OK $m"
else
  echo "ERR $m idx=$idx"
fi
