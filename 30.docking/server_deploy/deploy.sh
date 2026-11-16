#!/bin/bash
# 部署在线对接服务到 39.106.101.94
# 用法: bash deploy.sh   (在本地 30.docking/server_deploy 目录执行, 需已配 ssh key)
set -e
HOST=root@39.106.101.94
DIR=/opt/docking
scp app.py docking-api.service $HOST:$DIR/
scp -r ../../docs/docking/run $HOST:/opt/plant_virus_db/plant_virus_db_pipeline/docs/docking/
ssh $HOST "cp $DIR/docking-api.service /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now docking-api && sleep 2 && systemctl is-active docking-api && curl -s http://127.0.0.1:8700/api/health"
echo "nginx: 请把 nginx_docking.conf 内容加入站点 server 块后 nginx -t && nginx -s reload"
