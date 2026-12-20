#!/usr/bin/env bash
# scripts/sync_nginx_conf.sh — nginx 配置唯一真源对账（拉取/推送一步完成）
#
# 仓库 src/web/deploy/plant-virus.conf ⇄ 生产 /etc/nginx/conf.d/plant-virus.conf
# pvdp-top.conf（plantvirusdb.top 域名 vhost）由 scripts/pvdp_top_vhost.py 从
# plant-virus.conf 生成，push/diff 会一并核对与推送，避免两个 vhost 路由分叉。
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
TOP_LIVE=/etc/nginx/conf.d/pvdp-top.conf
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)/src/web/deploy/plant-virus.conf"
TOP_GEN="$SCRIPT_DIR/pvdp_top_vhost.py"
PY="${PYTHON:-python}"
MODE="${1:-diff}"
TOP_TMP=""
cleanup() { [ -n "$TOP_TMP" ] && rm -f "$TOP_TMP"; }
trap cleanup EXIT
gen_top() {
  TOP_TMP="$(mktemp)"
  "$PY" "$TOP_GEN" "$REPO" > "$TOP_TMP"
}

case "$MODE" in
  pull)
    scp -q "$HOST:$LIVE" "$REPO"
    echo "[pull] 线上配置已拉取到仓库 plant-virus.conf"
    echo "--- 与 git HEAD 的差异（分叉清单）---"
    git --no-pager diff --stat -- "$REPO" || true
    ;;
  push)
    # 先在本地校验配置与生成脚本，再上传两个 vhost 并原子回滚
    grep -q 'server {' "$REPO"
    gen_top
    scp -q "$REPO" "$HOST:/tmp/plant-virus.conf.new"
    scp -q "$TOP_TMP" "$HOST:/tmp/pvdp-top.conf.new"
    ssh "$HOST" bash -s <<'REMOTE'
set -e
STAMP=$(date +%Y%m%d_%H%M%S)
cp /etc/nginx/conf.d/plant-virus.conf "/etc/nginx/conf.d/plant-virus.conf.bak_sync_push_$STAMP"
cp /etc/nginx/conf.d/pvdp-top.conf "/etc/nginx/conf.d/pvdp-top.conf.bak_sync_push_$STAMP"
cp /etc/nginx/conf.d/plant-virus.conf /etc/nginx/conf.d/plant-virus.conf.bak_sync_push
cp /etc/nginx/conf.d/pvdp-top.conf /etc/nginx/conf.d/pvdp-top.conf.bak_sync_push
cp /tmp/plant-virus.conf.new /etc/nginx/conf.d/plant-virus.conf
cp /tmp/pvdp-top.conf.new /etc/nginx/conf.d/pvdp-top.conf
if /usr/sbin/nginx -t 2>&1; then
    systemctl reload nginx && echo "[push] deployed + reloaded (plant-virus.conf + pvdp-top.conf)"
else
    cp /etc/nginx/conf.d/plant-virus.conf.bak_sync_push /etc/nginx/conf.d/plant-virus.conf
    cp /etc/nginx/conf.d/pvdp-top.conf.bak_sync_push /etc/nginx/conf.d/pvdp-top.conf
    echo "[push] nginx -t FAILED - rolled back" >&2
    exit 1
fi
REMOTE
    ;;
  diff)
    gen_top
    scp -q "$HOST:$LIVE" "/tmp/plant-virus.conf.live.$$"
    scp -q "$HOST:$TOP_LIVE" "/tmp/pvdp-top.conf.live.$$"
    echo "--- plant-virus.conf ---"
    diff -u "$REPO" "/tmp/plant-virus.conf.live.$$" || true
    echo "--- pvdp-top.conf (generated) ---"
    diff -u "$TOP_TMP" "/tmp/pvdp-top.conf.live.$$" || true
    rm -f "/tmp/plant-virus.conf.live.$$" "/tmp/pvdp-top.conf.live.$$"
    ;;
  *)
    echo "用法: sync_nginx_conf.sh [pull|push|diff]" >&2
    exit 1
    ;;
esac
