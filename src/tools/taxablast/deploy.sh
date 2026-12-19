#!/usr/bin/env bash
# 部署 src/tools/taxablast 到生产服务器（root@39.106.101.94）
#
#   bash deploy.sh              # 上传 + 建 venv + 安装/重启 systemd + 健康检查
#   SKIP_PIP=1 bash deploy.sh   # venv 已就绪时跳过 pip
#   RESTART=0 bash deploy.sh    # 只落文件
#
# 前置条件：
#   外接模式（TAXABLAST_BACKEND=ictv）不需要本地镜像；
#   本地模式（local）才需要先 podman pull <TAXABLAST_IMAGE>。
#   镜像未就绪时服务仍可启动，/api/health 会返回 ready=false。
set -euo pipefail

SRV=${SRV:-root@39.106.101.94}
REMOTE_DIR=${REMOTE_DIR:-/opt/plant_virus_db/taxablast}
DATA_DIR=${DATA_DIR:-/opt/plant_virus_db/taxablast_data}
HERE=$(cd "$(dirname "$0")" && pwd)
TS=$(date +%Y%m%d_%H%M%S)

echo "[1/5] 本地语法检查"
python -m py_compile "$HERE/app.py" "$HERE/ictv_remote.py"
node --check "$HERE/static/app.js" 2>/dev/null || echo "  (node 不可用，跳过 JS 检查)"

echo "[2/5] 创建目录 + 备份线上旧版本"
ssh "$SRV" "mkdir -p '$REMOTE_DIR/templates' '$REMOTE_DIR/static' '$DATA_DIR/jobs'
  if [ -f '$REMOTE_DIR/app.py' ]; then
    cp -a '$REMOTE_DIR/app.py' '$REMOTE_DIR/app.py.bak_$TS'
    cp -a '$REMOTE_DIR/ictv_remote.py' '$REMOTE_DIR/ictv_remote.py.bak_$TS' 2>/dev/null || true
    cp -a '$REMOTE_DIR/templates/index.html' '$REMOTE_DIR/templates/index.html.bak_$TS' 2>/dev/null || true
    cp -a '$REMOTE_DIR/static/app.js' '$REMOTE_DIR/static/app.js.bak_$TS' 2>/dev/null || true
    cp -a '$REMOTE_DIR/static/style.css' '$REMOTE_DIR/static/style.css.bak_$TS' 2>/dev/null || true
  fi"

echo "[3/5] 上传代码"
scp -q "$HERE/app.py" "$HERE/ictv_remote.py" "$HERE/requirements.txt" "$SRV:$REMOTE_DIR/"
scp -q "$HERE/templates/index.html" "$SRV:$REMOTE_DIR/templates/"
scp -q "$HERE/static/app.js" "$HERE/static/style.css" "$SRV:$REMOTE_DIR/static/"
scp -q "$HERE/taxablast.service" "$SRV:/etc/systemd/system/taxablast.service"

echo "[4/5] Python 环境"
if ! ssh "$SRV" "test -x '$REMOTE_DIR/venv/bin/python'"; then
  ssh "$SRV" "/usr/bin/python3.8 -m venv '$REMOTE_DIR/venv'"
fi
if [ "${SKIP_PIP:-0}" != "1" ]; then
  ssh "$SRV" "'$REMOTE_DIR/venv/bin/pip' install -q --disable-pip-version-check \
    -i https://pypi.tuna.tsinghua.edu.cn/simple -r '$REMOTE_DIR/requirements.txt'"
fi

echo "[5/5] 安装并重启服务"
ssh "$SRV" "systemctl daemon-reload && systemctl enable taxablast.service >/dev/null 2>&1 || true"
if [ "${RESTART:-1}" = "1" ]; then
  ssh "$SRV" "systemctl restart taxablast.service"
fi
sleep 2
ssh "$SRV" "systemctl --no-pager --lines=5 status taxablast.service || true"
echo "--- health ---"
ssh "$SRV" "curl -s --max-time 30 http://127.0.0.1:5031/api/health" || true
echo
echo "完成。生产 nginx 已配置 /taxablast/（plant-virus.conf + sync_nginx_conf.sh push）。"
echo "新环境部署时，把 src/tools/taxablast/nginx_taxablast.conf 合并进 server{} 后 nginx -t && nginx -s reload。"
