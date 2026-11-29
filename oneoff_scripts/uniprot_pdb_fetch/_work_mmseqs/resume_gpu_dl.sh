#!/bin/bash
# GPU 包断点续传循环：被掐断就 -C - 续传，轮换源，直到 tar 完整性校验通过
cd "D:\桌面\C-host_classify\plant_virus_db_pipeline\oneoff_scripts\uniprot_pdb_fetch\_work_mmseqs"
F=mmseqs-linux-gpu-18.tar.gz
URLS=(
  "https://ghfast.top/https://github.com/soedinglab/MMseqs2/releases/download/18-8cc5c/mmseqs-linux-gpu.tar.gz"
  "https://github.com/soedinglab/MMseqs2/releases/download/18-8cc5c/mmseqs-linux-gpu.tar.gz"
  "https://gh-proxy.com/https://github.com/soedinglab/MMseqs2/releases/download/18-8cc5c/mmseqs-linux-gpu.tar.gz"
)
for round in $(seq 1 60); do
  for url in "${URLS[@]}"; do
    curl -sL --ssl-no-revoke -C - --max-time 300 -o "$F" "$url" 2>/dev/null
    SZ=$(stat -c %s "$F" 2>/dev/null || echo 0)
    if tar tzf "$F" >/dev/null 2>&1; then
      echo "COMPLETE size=$SZ round=$round"
      exit 0
    fi
    echo "round=$round url=${url:8:20}... size=$SZ incomplete, continuing"
  done
done
echo "FAILED after 60 rounds"
exit 1
