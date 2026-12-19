# Deploying the PVDB agent runtime (Phase 1)

Target: `agent_runtime/server.py` as `pvdb-agent.service` on `127.0.0.1:5020`,
behind nginx at `/mcp` and `/api/agent/v2/`. No existing service is replaced.

## 1. Files on the server

```
/opt/plant_virus_db/plant_virus_db_pipeline/src/web/api_gateway/agent_runtime/   # this package
/opt/plant_virus_db/plant_virus_db_pipeline/tools/pvdb_sso.py               # SSO cookie verify
/etc/systemd/system/pvdb-agent.service                                      # from pvdb-agent.service
```

```bash
sudo cp src/web/api_gateway/agent_runtime/pvdb-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pvdb-agent
curl -s 127.0.0.1:5020/health         # {"status":"ok","service":"pvdb-agent","tools":N,...}
```

Dependencies already on the server: Python 3.10+ with `mcp` (`>=1.8,<2`),
`starlette`, `uvicorn`, `requests`. Production uses the existing MCP-capable venv
`/opt/plant_virus_db/shim_web/mcp-venv/bin/python` (the miniconda base Python
does not ship `mcp`/`starlette`/`uvicorn`). Verify it with:

```bash
/opt/plant_virus_db/shim_web/mcp-venv/bin/python -c "import mcp, starlette, uvicorn, requests"
```

The legacy `pvdb-mcp.service` (`src/web/api_gateway/mcp_server.py`, also on :5020)
is stopped and disabled when the hosted runtime is installed; the hosted
service exposes the full 23-tool registry and `/api/agent/v2/` token admin.

`pvdb-agent.service` sets `StateDirectory=pvdb-agent` → SQLite databases in
`/var/lib/pvdb-agent/` (`agent_tokens.db`, `agent_tasks.db`). Secrets:
put `PVDB_AGENT_ADMIN_KEY=...` in `/etc/pvdb-agent.env` (mode 0600) only if you
need scripted token management; browser users get tokens via the platform SSO
cookie (`pvdb_sso`, same HMAC secret as `/account/`). Leave the admin key unset
if all tokens should come from signed-in accounts.

## 2. nginx

Append `nginx-agent.conf` inside the main `server {}` block of
`plant-virus.conf` (before the generic `location /api/`), then:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

Check from the internet:

```bash
curl -s https://39.106.101.94/help/mcp.html | head -5
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://39.106.101.94/mcp   # 401 without token
```

The existing `location /api/agent/` (deterministic plan/run + `/api/agent/chat`
on `:5000`) keeps working; `/api/agent/v2/` is the longer prefix and goes to
`:5020`.

## 3. Issue a token

Browser: sign in at `/account/`, open `/help/mcp.html#token`, click **Create
token** (calls `POST /api/agent/v2/tokens` with the SSO cookie; the plaintext
`pvdb_ak_...` is shown once). Or with the optional admin key:

```bash
curl -s -X POST http://127.0.0.1:5020/api/agent/v2/tokens \
  -H "X-Admin-Key: $PVDB_AGENT_ADMIN_KEY" -H 'Content-Type: application/json' \
  -d '{"name":"claude-code","ttl_days":90,"daily_gb":2}'
```

## 4. Client config

```json
{
  "mcpServers": {
    "pvdb": {
      "url": "https://39.106.101.94/mcp",
      "headers": { "Authorization": "Bearer ${PVDB_MCP_TOKEN}" }
    }
  }
}
```

## 5. Checks

```bash
cd src/web/api_gateway && python -m pytest ../tests/test_agent_runtime.py -q
python -m agent_runtime.check_docs agent_runtime/README.md ../docs/help/mcp.html
```

- `/help/mcp.html` is checked by `check_docs.py` against the live registry
  (`tools:begin`/`tools:end` block). Add the check to CI so a new tool cannot
  ship undocumented.
- Rollback: `systemctl disable --now pvdb-agent`; remove the two nginx
  locations and reload. No existing route or data is touched.
