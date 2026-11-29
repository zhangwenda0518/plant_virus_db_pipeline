#!/bin/bash
cd "$(dirname "$0")"
URL="https://github.com/soedinglab/MMseqs2/releases/download/18-8cc5c/mmseqs-linux-gpu.tar.gz"
SIZE=148278980
N=20
CHUNK=$(( (SIZE + N - 1) / N ))
dl_part() {
  local i=$1
  local start=$(( CHUNK * i ))
  local end=$(( start + CHUNK - 1 ))
  [ $end -ge $SIZE ] && end=$(( SIZE - 1 ))
  for try in 1 2 3 4 5 6 7 8; do
    curl -sL --ssl-no-revoke -r ${start}-${end} --max-time 480 -o parts/part_$i "$URL" 2>/dev/null
    local got=$(stat -c %s parts/part_$i 2>/dev/null || echo 0)
    local want=$(( end - start + 1 ))
    if [ "$got" -eq "$want" ]; then echo "part $i OK ($want)"; return 0; fi
    echo "part $i retry$try got=$got want=$want"; sleep 3
  done
  echo "part $i FAILED"
  return 1
}
JOBS=0
for i in $(seq 0 $((N-1))); do
  dl_part $i &
  JOBS=$((JOBS+1))
  if [ $JOBS -ge 5 ]; then wait -n; JOBS=$((JOBS-1)); fi
done
wait
echo "--- merging ---"
cat $(for i in $(seq 0 $((N-1))); do echo parts/part_$i; done) > gpu18.tar.gz
SZ=$(stat -c %s gpu18.tar.gz)
echo "merged size=$SZ (expect $SIZE)"
if [ "$SZ" -eq "$SIZE" ] && tar tzf gpu18.tar.gz >/dev/null 2>&1; then
  echo "ALL-OK"; tar xzf gpu18.tar.gz mmseqs/bin/mmseqs -O > gpu_mmseqs.bin && ls -la gpu_mmseqs.bin
else
  echo "MERGE-OR-TAR-FAIL"
fi
