# -*- coding: utf-8 -*-
"""Identity isolation, response caching guards and retention cleanup."""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

import pytest
from flask import Flask, jsonify

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/tools/virus_primer"))

import agent_chat  # noqa: E402
from agent_identity import browser_scope, install_privacy, private_identity  # noqa: E402
from agent_workspace import WorkspaceStore  # noqa: E402

GUEST_A = "g_" + "a" * 32
GUEST_B = "g_" + "b" * 32


class FakeSSO:
    def __init__(self, result=None, error=False):
        self.result = result
        self.error = error
        self.calls = 0

    def owner_and_user(self, _request):
        self.calls += 1
        if self.error:
            raise RuntimeError("sso unavailable")
        return self.result


def identity_app(sso):
    app = Flask(__name__)
    app.config["TESTING"] = True
    install_privacy(app)

    @app.route("/api/agent/probe")
    def probe():
        owner, _user, cookie = private_identity(sso)
        # The request-local cache must keep the freshly issued guest stable.
        again, _user2, _cookie2 = private_identity(sso)
        assert again == owner
        return jsonify(ok=True, scope=browser_scope(owner), cookie=cookie, calls=sso.calls)

    @app.route("/public/probe")
    def public():
        return jsonify(ok=True)

    return app


def test_guest_scope_guard_and_fresh_cookie_are_request_local():
    sso = FakeSSO((GUEST_A, None, GUEST_A))
    app = identity_app(sso)
    client = app.test_client()
    good = client.get("/api/agent/probe", headers={"X-PVDP-Workspace": browser_scope(GUEST_A)})
    assert good.status_code == 200
    data = good.get_json()
    assert data["scope"] == browser_scope(GUEST_A) and data["cookie"] == GUEST_A
    assert data["calls"] == 1  # private_identity was called twice in the route
    assert good.headers["Cache-Control"] == "no-store"
    assert "Cookie" in good.headers["Vary"]
    assert client.get("/public/probe").headers.get("Cache-Control") != "no-store"
    changed = client.get("/api/agent/probe", headers={"X-PVDP-Workspace": browser_scope(GUEST_B)})
    assert changed.status_code == 409
    assert changed.get_json()["code"] == "identity_changed"
    assert changed.headers["X-PVDP-Session"] == "identity_changed"
    assert changed.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "result,error",
    [
        ((None, None, None), False),
        (("web_anonymous", None, None), False),
        ((GUEST_A, {"uid": "someone-else"}, None), False),
        ((GUEST_A, None, GUEST_B), False),
        ((123, None, None), False),
        (("g_short", None, None), False),
        (None, True),
    ],
)
def test_identity_failures_are_closed_without_data(result, error):
    app = identity_app(FakeSSO(result, error=error))
    response = app.test_client().get("/api/agent/probe")
    assert response.status_code == 503
    body = response.get_json()
    assert body == {
        "ok": False,
        "code": "identity_unavailable",
        "error": "Workspace identity unavailable. Please try again.",
    }
    assert response.headers["X-PVDP-Session"] == "identity_unavailable"
    assert response.headers["Cache-Control"] == "no-store"


def test_signed_account_identity_requires_matching_uid():
    owner = "user-123"
    app = identity_app(FakeSSO((owner, {"uid": owner, "email": "a@example.test"}, None)))
    response = app.test_client().get("/api/agent/probe")
    assert response.status_code == 200
    assert response.get_json()["scope"] == browser_scope(owner)


def test_workspace_guest_cookie_scope_and_fail_closed_http(tmp_path, monkeypatch):
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "skills.db"),
        "PVDB_AGENT_WORKSPACE_DB": str(tmp_path / "workspace.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "AI_MODEL": "deepseek-flash",
    }
    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, config=cfg, llm_factory=lambda *_: pytest.fail("no model"))
    client = app.test_client()
    first = client.get("/api/agent/workspace/meta")
    assert first.status_code == 200
    meta = first.get_json()
    assert meta["history_retention_days"] == 30
    assert meta["retention_basis"] == {"conversation": "updated_at", "upload": "created_at"}
    cookies = first.headers.getlist("Set-Cookie")
    assert any(c.startswith("pvdb_guest=g_") and "HttpOnly" in c for c in cookies)
    guest = next(c.split(";", 1)[0].split("=", 1)[1] for c in cookies if c.startswith("pvdb_guest="))
    scope = meta["workspace_scope"]
    assert scope == browser_scope(guest)
    assert "no-store" in first.headers["Cache-Control"]
    assert "Cookie" in first.headers["Vary"]
    client.set_cookie("pvdb_guest", guest)
    session = client.get("/api/agent/workspace/session", headers={"X-PVDP-Workspace": scope})
    assert session.status_code == 200 and session.get_json()["workspace_scope"] == scope

    blocked = client.post("/api/agent/projects", json={"title": "stale tab"},
                          headers={"X-PVDP-Workspace": browser_scope(GUEST_B)})
    assert blocked.status_code == 409 and blocked.get_json()["code"] == "identity_changed"
    assert client.get("/api/agent/projects").get_json()["projects"] == []

    created = client.post("/api/agent/projects", json={"title": "private project"},
                          headers={"X-PVDP-Workspace": scope})
    assert created.status_code == 200
    pid = created.get_json()["project"]["id"]
    other = app.test_client()
    other.set_cookie("pvdb_guest", GUEST_B)
    assert other.get("/api/agent/projects/" + pid).status_code == 404

    def unavailable(_request):
        raise RuntimeError("directory offline")

    monkeypatch.setattr(agent_chat._pvdb_sso, "owner_and_user", unavailable)
    closed = app.test_client().get("/api/agent/workspace/meta")
    assert closed.status_code == 503 and closed.get_json()["code"] == "identity_unavailable"
    assert "pvdb_guest=" not in closed.headers.get("Set-Cookie", "")


def test_cleanup_uses_last_update_cutoff_and_dry_run(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace.db")
    owner = GUEST_A
    project = store.create_project(owner, "retention")
    pid = project["id"]
    old = store.create_conversation(owner, pid, "old")
    fresh = store.create_conversation(owner, pid, "fresh")
    store.append_message(owner, old["id"], "user", "old message")
    store.append_message(owner, fresh["id"], "user", "fresh message")
    now = time.time()
    cutoff = now - 30 * 86400
    with sqlite3.connect(tmp_path / "workspace.db") as db:
        db.execute("UPDATE agent_conversations SET updated_at=? WHERE id=?", (cutoff - 10, old["id"]))
        db.execute("UPDATE agent_messages SET created_at=? WHERE conversation_id=?", (cutoff - 10, old["id"]))
        db.execute("UPDATE agent_conversations SET updated_at=? WHERE id=?", (cutoff + 10, fresh["id"]))

    preview = store.cleanup(days=30, now=now, dry_run=True)
    assert preview["deleted_conversations"] == 1
    assert store.get_conversation(owner, old["id"])["id"] == old["id"]

    actual = store.cleanup(days=30, now=now)
    assert actual["deleted_conversations"] == 1
    assert actual["deleted_messages"] == 1
    assert store.get_conversation(owner, fresh["id"])["id"] == fresh["id"]
    with pytest.raises(Exception) as exc:
        store.get_conversation(owner, old["id"])
    assert getattr(exc.value, "status", None) == 404


def test_browser_storage_and_stale_tab_guard_are_scoped():
    pw = pytest.importorskip("playwright.sync_api")
    site = ROOT / "src/web/site"
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page()
        html = ('<div id="account-box"><span id="account-label"></span><a id="account-link"></a>'
                '<div id="retention-note"></div></div>')
        page.route("https://test.invalid/", lambda route: route.fulfill(content_type="text/html", body=html))
        page.goto("https://test.invalid/")
        js = (site / "agent/agent.js").read_text(encoding="utf8").split("  if (document.readyState")[0]
        page.evaluate("window.PVDB_i18n={t:function(en){return en;}};" + js + ";\n" + "window.__test={state:state,api:api,saveProviders:saveProviders,loadProviders:loadProviders,saveSelection:saveSelection,loadSavedSelection:loadSavedSelection,artifactStore:artifactStore,renderAccount:renderAccount,agentBackupPrefix:agentBackupPrefix};\n})();")
        assert page.evaluate("""async () => {
          __test.state.workspaceScope='scope-a';
          __test.state.providers=[{id:'custom-a',name:'A',base_url:'https://a.invalid/v1',api_key:'key-a',models:['m1']}];
          __test.saveProviders();
          __test.state.providerSelection={provider:'custom-a',model:'m1'}; __test.saveSelection();
          __test.state.workspaceScope='scope-b';
          const hidden=__test.loadProviders().length===0 && __test.loadSavedSelection()===null;
          __test.state.workspaceScope='scope-a';
          return hidden && __test.loadProviders()[0].api_key==='key-a' && __test.agentBackupPrefix()==='agent-scope-a-';
        }""")
        # Browser artifact copies must not be listed under another identity scope.
        assert page.evaluate("""async () => {
          __test.state.workspaceScope='scope-a';
          await __test.artifactStore('p','save',{id:'f1',name:'a.txt',project:'p',blob:new Blob(['a']),ext:'txt'});
          __test.state.workspaceScope='scope-b';
          const hidden=await __test.artifactStore('p','list');
          __test.state.workspaceScope='scope-a';
          const own=await __test.artifactStore('p','list');
          return hidden.length===0 && own.length===1 && own[0].name==='a.txt';
        }""")
        # A stale tab receives no body, locks before any later request, and shows a reload dialog.
        assert page.evaluate("""async () => {
          __test.state.workspaceScope='scope-old'; __test.state.identityLocked=false;
          window.__calls=[];
          window.fetch=async function(path,init){window.__calls.push((init.headers||{})['X-PVDP-Workspace']||'');
            return {ok:false,status:409,json:async()=>({ok:false,code:'identity_changed',error:'changed'}),headers:{get:function(){return 'identity_changed';}}};};
          let first=null; try{await __test.api('/api/agent/projects');}catch(e){first=e.code;}
          let second=null; try{await __test.api('/api/agent/workspace/meta');}catch(e){second=e.code;}
          return first==='identity_changed' && second==='identity_changed' && __test.state.identityLocked && window.__calls.length===1 && window.__calls[0]==='scope-old' && !!document.getElementById('pvdp-identity-lock');
        }""")
        assert page.evaluate("""() => {
          __test.state.meta={authenticated:false,login_url:'/login',history_retention_days:30};
          __test.renderAccount();
          return document.getElementById('retention-note').textContent.indexOf('PVDP server')>=0 &&
                 document.getElementById('retention-note').textContent.indexOf('30 days')>=0;
        }""")
        browser.close()

def test_first_visit_bootstrap_race_can_retry_without_locking():
    pw = pytest.importorskip("playwright.sync_api")
    site = ROOT / "src/web/site"
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page()
        html = ('<div id="account-box"><span id="account-label"></span><a id="account-link"></a>'
                '<div id="retention-note"></div></div>')
        page.route("https://test.invalid/", lambda route: route.fulfill(content_type="text/html", body=html))
        page.goto("https://test.invalid/")
        js = (site / "agent/agent.js").read_text(encoding="utf8").split("  if (document.readyState")[0]
        page.evaluate("window.PVDB_i18n={t:function(en){return en;}};" + js + ";\n" + "window.__test={state:state,api:api};\n})();")
        assert page.evaluate("""async () => {
          __test.state.workspaceScope='scope-old'; __test.state.identityLocked=false;
          __test.state.bootstrapping=true;
          window.fetch=async function(){return {ok:false,status:409,json:async()=>({ok:false,code:'identity_changed',error:'changed'}),headers:{get:function(){return 'identity_changed';}}};};
          let first=null; try{await __test.api('/api/agent/projects');}catch(e){first=e.code;}
          const quiet=first==='identity_changed' && __test.state.identityLocked===false && !document.getElementById('pvdp-identity-lock');
          __test.state.bootstrapping=false;
          let second=null; try{await __test.api('/api/agent/workspace/meta');}catch(e){second=e.code;}
          return quiet && second==='identity_changed' && __test.state.identityLocked===true && !!document.getElementById('pvdp-identity-lock');
        }""")
        browser.close()
