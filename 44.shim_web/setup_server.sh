#!/usr/bin/env bash
# Install the shim binary, the model/MCP config and the agent workspace.
# Run on the Linux server as root:  bash setup_server.sh
#
# NOTE: this installs the upstream binary, which keeps the shell and file
# tools.  That is fine for an internal/trusted workspace, but NOT for the
# public web gateway -- use build_public.sh for that (README "安全边界").
set -euo pipefail

SHIM_VERSION="${SHIM_VERSION:-v0.1.2}"
AGENT_HOME="${AGENT_HOME:-/srv/pvdb-agent}"
AGENT_USER="${AGENT_USER:-pvdb}"
MCP_URL="${MCP_URL:-http://127.0.0.1:5020/mcp}"
MODEL_BASE_URL="${MODEL_BASE_URL:-https://api.deepseek.com/v1}"
MODEL_ID="${MODEL_ID:-deepseek-chat}"
MODEL_NAME="${MODEL_NAME:-ds}"
KEY_ENV="${KEY_ENV:-DEEPSEEK_API_KEY}"

case "$(uname -m)" in
  x86_64)  ARCH=amd64 ;;
  aarch64) ARCH=arm64 ;;
  *) echo "unsupported arch: $(uname -m)" >&2; exit 1 ;;
esac

if ! id "$AGENT_USER" >/dev/null 2>&1; then
  useradd --system --home "$AGENT_HOME" --shell /usr/sbin/nologin "$AGENT_USER"
fi

install -d -m 0700 -o "$AGENT_USER" -g "$AGENT_USER" \
  "$AGENT_HOME" "$AGENT_HOME/shim" "$AGENT_HOME/shim/sessions" "$AGENT_HOME/ws"
cp -a "$(dirname "$0")/workspace/." "$AGENT_HOME/ws/"
chown -R "$AGENT_USER:$AGENT_USER" "$AGENT_HOME/ws"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL \
  "https://github.com/Balanov/shim/releases/download/${SHIM_VERSION}/shim_linux_${ARCH}.tar.gz" \
  -o "$TMP/shim.tgz"
tar -xzf "$TMP/shim.tgz" -C "$TMP"
install -m 0755 "$TMP/shim_linux_${ARCH}" /usr/local/bin/shim
/usr/local/bin/shim --version

export SHIM_CONFIG="$AGENT_HOME/shim/config.json"
sudo -u "$AGENT_USER" env SHIM_CONFIG="$SHIM_CONFIG" /usr/local/bin/shim \
  model add custom "$MODEL_ID" --name "$MODEL_NAME" \
  --base-url "$MODEL_BASE_URL" --key-env "$KEY_ENV" --use
sudo -u "$AGENT_USER" env SHIM_CONFIG="$SHIM_CONFIG" /usr/local/bin/shim \
  mcp add pvdb "$MCP_URL" || echo "MCP not reachable yet; add it once mcp_server.py is up"

cat <<EOF

Installed.
  1. Put the model key in /etc/pvdb-shim.env:
       $KEY_ENV=sk-...
       SHIM_CONFIG=$SHIM_CONFIG
       SHIM_WORKSPACE=$AGENT_HOME/ws
       SHIM_WEB_TOKEN=$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')
  2. systemctl daemon-reload && systemctl enable --now pvdb-shim-web
  3. curl -s http://127.0.0.1:5030/api/agent/health

Verify the model + MCP wiring:
  sudo -u $AGENT_USER env SHIM_CONFIG=$SHIM_CONFIG $KEY_ENV=... HOME=$AGENT_HOME \\
    /usr/local/bin/shim doctor
EOF
