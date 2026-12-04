#!/usr/bin/env bash
# scripts/sync_nginx_conf.sh — nginx 配置唯一真源对账（拉取/推送一步完成）
#
# 仓库 plant-virus.conf ⇄ 生产 /etc/nginx/conf.d/plant-virus.conf
#
# 用法:
#   bash scripts/sync_nginx_conf.sh pull    # 线上 → 仓库（对账，防再次分叉）
#   bash scripts/sync_nginx_conf.sh push    # 仓库 → 线上（自动备份 + nginx -t + 失败自动回滚）
#   bash scripts/sync_nginx_conf.sh diff    # 只看差异，不动任何文件
#
# 依赖: ssh key 直连（本机已配好 root@39.106.101.94）。
set -euo pipefail
HOST="${PVDB_SSH_HOST:-root@39.106.101.94}"
LIVE=/etc/nginx/conf.d/plant-virus.conf
REPO="$(cd "$(dirname "$0")/.." && pwd)/plant-virus.conf"
MODE="${1:-diff}"

case "$MODE" in
  pull)
    scp -q "$HOST:$LIVE" "$REPO"
    echo "[pull] 线上配置已拉取到仓库 plant-virus.conf"
    echo "--- 与 git HEAD 的差异（分叉清单）---"
    git --no-pager diff --stat plant-virus.conf || true
    ;;
  push)
    # 先在本地校验括号/指令完整性（粗检），再上传部署
    grep -q 'server {' "$REPO"
    scp -q "$REPO" "$HOST:/tmp/plant-virus.conf.new"
    ssh "$HOST" bash -s <<'REMOTE'
set -e
cp /etc/nginx/conf.d/plant-virus.conf /etc/nginx/conf.d/plant-virus.conf.bak_sync_push
cp /tmp/plant-virus.conf.new /etc/nginx/conf.d/plant-virus.conf
if /usr/sbin/nginx -t 2>&1; then
    systemctl reload nginx && echo "[push] deployed + reloaded"
else
    cp /etc/nginx/conf.d/plant-virus.conf.bak_sync_push /etc/nginx/conf.d/plant-virus.conf
    echo "[push] nginx -t FAILED - rolled back" >&2
    exit 1
fi
REMOTE
    ;;
  diff)
    scp -q "$HOST:$LIVE" "/tmp/plant-virus.conf.live.$$"
    diff -u plant-virus.conf "/tmp/plant-virus.conf.live.$$" || true
    rm -f "/tmp/plant-virus.conf.live.$$"
    ;;
  *)
    echo "用法: sync_nginx_conf.sh [pull|push|diff]" >&2
    exit 1
    ;;
esac
