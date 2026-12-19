#!/bin/bash
# 部署在线对接服务到 39.106.101.94
# 用法: bash deploy.sh   (在本地 src/tools/docking/server_deploy 目录执行, 需已配 ssh key)
set -e
HOST=root@39.106.101.94
DIR=/opt/docking
scp app.py docking-api.service $HOST:$DIR/
scp -r ../../docs/docking/run $HOST:/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site/docking/
# 先等在跑/排队的对接任务结束再重启, 避免进行中的 Vina 进程随服务一起被杀掉
# (2026-12-18: 任务 09ad77c6e8 在 16:42:28 启动, 16:42:36 的 systemctl restart 把它杀在 8.8s)
ssh $HOST 'bash -s' <<'REMOTE'
set -e
n=0
for i in $(seq 1 310); do
  h=$(curl -s --max-time 5 http://127.0.0.1:8700/api/health || true)
  q=$(printf '%s' "$h" | grep -o '"queued":[0-9]*' | head -1 | cut -d: -f2)
  r=$(printf '%s' "$h" | grep -o '"running":[0-9]*' | head -1 | cut -d: -f2)
  n=$(( ${q:-0} + ${r:-0} ))
  if [ "$n" -eq 0 ]; then break; fi
  echo "docking: $n active job(s), waiting before restart..."
  sleep 3
done
if [ "$n" -gt 0 ]; then
  echo "docking still has $n active job(s); aborting restart" >&2
  exit 1
fi
cp /opt/docking/docking-api.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable docking-api
systemctl restart docking-api
sleep 2
systemctl is-active docking-api
curl -s http://127.0.0.1:8700/api/health
echo
REMOTE
echo "nginx: 请把 nginx_docking_conf 内容加入站点 server 块后 nginx -t && nginx -s reload"
