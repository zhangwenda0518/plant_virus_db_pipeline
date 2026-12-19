#!/usr/bin/env bash
# On-server health check for the Plant Virus DB API gateway (systemd unit
# `api-gateway`, gunicorn on 127.0.0.1:5010 behind nginx /api/v1/).
#
# Usage (root on 39.106.101.94):
#   bash deploy/check_api_gateway.sh
#   bash deploy/check_api_gateway.sh --public      # also probe http://39.106.101.94
#
# Exit status: 0 = local gateway healthy, 1 = anything failed.
set -u

PORT="${PVDB_API_PORT:-5010}"
PUBLIC_URL="http://39.106.101.94"
FAILED=0

say()  { printf '%s\n' "$*"; }
ok()   { printf '[PASS] %s\n' "$*"; }
bad()  { printf '[FAIL] %s\n' "$*"; FAILED=1; }

say "== systemd unit =="
if systemctl is-enabled --quiet api-gateway 2>/dev/null; then
  ok "api-gateway is enabled"
else
  bad "api-gateway is not enabled (systemctl enable api-gateway)"
fi
if systemctl is-active --quiet api-gateway 2>/dev/null; then
  ok "api-gateway is active"
else
  bad "api-gateway is not active (systemctl status api-gateway)"
fi

say "== listener =="
if ss -lnt 2>/dev/null | grep -q "127.0.0.1:${PORT}"; then
  ok "something listens on 127.0.0.1:${PORT}"
else
  bad "nothing listens on 127.0.0.1:${PORT}"
fi

say "== local HTTP =="
health="$(curl -s -m 15 -w '\n%{http_code}' "http://127.0.0.1:${PORT}/api/v1/health" 2>/dev/null)"
code="$(printf '%s' "$health" | tail -n1)"
body="$(printf '%s' "$health" | sed '$d' | head -c 200)"
if [ "$code" = "200" ] && printf '%s' "$body" | grep -q '"status":"ok"'; then
  ok "GET /api/v1/health -> 200 ${body}"
else
  bad "GET /api/v1/health -> ${code:-no-response} ${body}"
fi

catalog_code="$(curl -s -m 20 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${PORT}/api/v1/" 2>/dev/null)"
if [ "$catalog_code" = "200" ]; then
  ok "GET /api/v1/ -> 200"
else
  bad "GET /api/v1/ -> ${catalog_code:-no-response}"
fi

search_code="$(curl -s -m 20 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${PORT}/api/v1/search?q=tylcv&limit=3" 2>/dev/null)"
if [ "$search_code" = "200" ]; then
  ok "GET /api/v1/search?q=tylcv -> 200"
else
  bad "GET /api/v1/search?q=tylcv -> ${search_code:-no-response}"
fi

if [ "${1:-}" = "--public" ]; then
  say "== public HTTP =="
  pub="$(curl -s -m 20 -w '\n%{http_code}' "${PUBLIC_URL}/api/v1/health" 2>/dev/null)"
  pcode="$(printf '%s' "$pub" | tail -n1)"
  pbody="$(printf '%s' "$pub" | sed '$d' | head -c 200)"
  if [ "$pcode" = "200" ] && printf '%s' "$pbody" | grep -q '"status":"ok"'; then
    ok "GET ${PUBLIC_URL}/api/v1/health -> 200 ${pbody}"
  else
    bad "GET ${PUBLIC_URL}/api/v1/health -> ${pcode:-no-response} ${pbody}"
  fi
fi

if [ "$FAILED" -ne 0 ]; then
  say ""
  say "== last journal lines =="
  journalctl -u api-gateway -n 30 --no-pager 2>/dev/null
  say ""
  say "RESULT: FAILED"
  exit 1
fi

say ""
say "RESULT: OK"
exit 0
