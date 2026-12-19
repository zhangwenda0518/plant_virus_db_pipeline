#!/bin/bash
# deploy_serratus_v2.sh — 在 ECS (39.106.101.94) 上部署 Serratus v2 模块
# 用法（ECS 上执行）:
#   bash /tmp/serratus_v2/deploy_serratus_v2.sh
# 前置: 把 serratus_v2.db / serratus_app_v2.py / build_serratus_v2.py 上传到 /tmp/serratus_v2/
set -e

MOD=/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/serratus_explorer
SRC=/tmp/serratus_v2
STAMP=$(date +%Y%m%d_%H%M%S)

echo "== 1. backup =="
mkdir -p "$MOD/_bak_$STAMP"
cp -a "$MOD/serratus_app.py" "$MOD/serratus.db" "$MOD/index.html" "$MOD/_bak_$STAMP/"
echo "backup -> $MOD/_bak_$STAMP"

echo "== 2. install v2 files =="
cp "$SRC/serratus_v2.db" "$MOD/serratus_v2.db"
[ -f "$SRC/index.html" ] && cp "$SRC/index.html" "$MOD/index.html"
cp "$SRC/serratus_app_v2.py" "$MOD/serratus_app_v2.py"
cp "$SRC/build_serratus_v2.py" "$MOD/build_serratus_v2.py"
# systemd 单元 ExecStart 指向 serratus_app:app → 以 v2 覆盖（原文件已备份）
cp "$MOD/serratus_app_v2.py" "$MOD/serratus_app.py"

echo "== 3. python syntax check =="
python3 -c "import ast;ast.parse(open('$MOD/serratus_app.py').read())" && echo "syntax OK"

echo "== 4. restart service =="
systemctl restart serratus-explorer
sleep 4
systemctl is-active serratus-explorer

echo "== 5. smoke (local 5011) =="
for u in /serratus/ /serratus/family /serratus/otu /serratus/contig /serratus/compare /serratus/methods /serratus/api/overview /serratus/api/family.csv; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:5011$u")
  echo "  $u -> $code"
done

echo "== 6. smoke (via nginx) =="
for u in /serratus/ /serratus/family; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1$u")
  echo "  $u -> $code"
done

echo
echo "DONE. 回滚命令（如需）:"
echo "  cp $MOD/_bak_$STAMP/serratus_app.py $MOD/serratus_app.py && systemctl restart serratus-explorer"
