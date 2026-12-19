# -*- coding: utf-8 -*-
"""Regression tests for the account / admin consoles (tools/vgv_jobs).

Run::

    python -m pytest tests/test_account_auth.py -q
"""
from __future__ import annotations

import sys
import urllib.parse
from pathlib import Path

import pytest
from flask import Flask
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/web/tools" / "vgv_jobs"))
sys.path.insert(0, str(ROOT / "src/web/tools"))

import account  # noqa: E402
import admin  # noqa: E402
import store  # noqa: E402

ADMIN_PW = "test-admin-password"
PRIMARY = "1771182368@qq.com"


def build_app(tmp_path, monkeypatch, admin_emails=""):
    """Fresh DB + app.  By default there is no administrator yet; the first
    ``admin`` login creates the only one (single-administrator policy)."""
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret-for-pytest")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "revocations.json"))
    monkeypatch.setenv("PVDB_LEASE_DB", str(tmp_path / "lease.sqlite"))
    store.configure(str(tmp_path / "jobs.sqlite"))
    store.init_db()
    store.create_user("u_primary", PRIMARY, generate_password_hash(
        ADMIN_PW, method="pbkdf2:sha256"), role="user")
    store.create_user("u_user", "user@example.com", generate_password_hash(
        "password123", method="pbkdf2:sha256"), role="user")

    flask_app = Flask(__name__)
    flask_app.secret_key = "pytest-session-secret"
    flask_app.config["SESSION_COOKIE_SECURE"] = False
    out_dir = tmp_path / "public"
    out_dir.mkdir()
    flask_app.register_blueprint(account.make_account_blueprint({
        "store": store, "guest_owner": lambda: "g_" + "0" * 32,
        "job_dir": lambda jid: str(tmp_path / "jobs" / jid),
        "out_dir": str(out_dir), "max_jobs_per_user_day": 50,
        "admin_emails": admin_emails, "admin_token": "secret-token",
        "admin_password": ADMIN_PW,
    }))
    flask_app.register_blueprint(admin.make_admin_blueprint({
        "job_dir": lambda jid: str(tmp_path / "jobs" / jid),
        "dir_bytes": lambda p: 0, "cleanup": lambda: None,
        "store": store, "out_dir": str(out_dir), "evo_root": str(tmp_path),
        "admin_password": ADMIN_PW, "admin_emails": admin_emails,
    }))
    return flask_app


@pytest.fixture()
def app(tmp_path, monkeypatch):
    return build_app(tmp_path, monkeypatch)


@pytest.fixture()
def admin_grant_app(tmp_path, monkeypatch):
    return build_app(tmp_path, monkeypatch, admin_emails="user@example.com")


def login(client, email, password, nxt=None):
    url = "/account/login"
    if nxt is not None:
        url += "?next=" + urllib.parse.quote(nxt, safe="")
    return client.post(url, data={"email": email, "password": password})


def test_admin_is_an_independent_account(app):
    c = app.test_client()
    r = login(c, "admin", ADMIN_PW)
    assert r.status_code == 302
    who = c.get("/account/whoami").get_json()
    assert who["email"] == "admin" and who["is_admin"] is True
    assert who["user_id"] != "u_primary"
    assert store.get_user_by_email("admin")["role"] == "admin"
    # The admin's job list is its own (the primary account's job is invisible).
    store.insert_job("vgv_20261206_010101_aaaaaaaa", "g_" + "1" * 32, "1.1.1.1",
                     "primary job", {}, user_id="u_primary")
    assert b"primary job" not in c.get("/account/").data


def test_email_account_remains_separate(app):
    c = app.test_client()
    assert login(c, PRIMARY, ADMIN_PW).status_code == 302
    who = c.get("/account/whoami").get_json()
    assert who["email"] == PRIMARY and who["user_id"] == "u_primary"
    assert who["is_admin"] is False


def test_single_administrator_policy(app):
    c = app.test_client()
    login(c, "admin", ADMIN_PW)
    assert store.count_admins() == 1
    uid = store.get_user_by_email("user@example.com")["id"]
    r = c.post("/admin/users/%s/role" % uid, data={"role": "admin"})
    assert "only+one+administrator" in r.headers.get("Location", "")
    assert store.get_user_by_email("user@example.com")["role"] == "user"
    assert store.count_admins() == 1
    assert b"Make admin" not in c.get("/admin/users").data


def test_bootstrap_email_only_promotes_when_no_admin(admin_grant_app):
    c = admin_grant_app.test_client()
    assert login(c, "user@example.com", "password123").status_code == 302
    assert store.count_admins() == 1
    assert store.get_user_by_email("user@example.com")["role"] == "admin"
    # The username bootstrap must not create a second administrator.
    c2 = admin_grant_app.test_client()
    r = login(c2, "admin", ADMIN_PW)
    assert r.status_code == 200 and b"incorrect" in r.data
    assert store.get_user_by_email("admin") is None
    assert store.count_admins() == 1


@pytest.mark.parametrize("bad_next", [
    "//evil.example", "/\\evil.example", "/%5Cevil.example",
    "/%2F%2Fevil.example", "https://evil.example", "javascript:alert(1)",
    "/\r\nX-Test: 1",
])
def test_open_redirect_is_blocked(app, bad_next):
    r = login(app.test_client(), PRIMARY, ADMIN_PW, nxt=bad_next)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/account/")


def test_local_next_is_kept(app):
    r = login(app.test_client(), PRIMARY, ADMIN_PW, nxt="/tools/evolution/?x=1")
    assert "/tools/evolution/?x=1" in r.headers["Location"]


def test_login_rotates_session(app):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["admin"] = True
        sess["uid"] = "attacker"
    assert login(c, "user@example.com", "password123").status_code == 302
    with c.session_transaction() as sess:
        assert "admin" not in sess
        assert sess.get("uid") == "u_user"


def test_cross_origin_posts_are_blocked(app):
    c = app.test_client()
    r = c.post("/account/login", data={"email": "user@example.com",
                                      "password": "password123"},
               headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/admin/login", data={"password": ADMIN_PW},
               headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/account/login", data={"email": "user@example.com",
                                      "password": "password123"},
               headers={"Origin": "http://localhost"})
    assert r.status_code == 302


def test_disabled_admin_is_not_auto_reenabled(app):
    login(app.test_client(), "admin", ADMIN_PW)  # create the row first
    uid = store.get_user_by_email("admin")["id"]
    store.set_user_status(uid, "disabled")
    r = login(app.test_client(), "admin", ADMIN_PW)
    assert r.status_code == 200 and b"disabled" in r.data
    assert store.get_user_by_email("admin")["status"] == "disabled"


def test_admin_console_role_gates(app):
    user = app.test_client()
    login(user, "user@example.com", "password123")
    assert user.get("/account/admin-token").status_code == 403
    assert user.get("/admin/").status_code == 302

    adm = app.test_client()
    login(adm, "admin", ADMIN_PW)
    assert adm.get("/account/admin-token").get_json()["token"] == "secret-token"
    assert adm.get("/admin/").status_code == 200

    pw = app.test_client()
    assert pw.post("/admin/login", data={"password": ADMIN_PW}).status_code == 302
    assert pw.get("/admin/").status_code == 200


def test_password_change_rotates_and_env_password_survives(app):
    c = app.test_client()
    login(c, "admin", ADMIN_PW)
    r = c.post("/account/password", data={"current": ADMIN_PW,
                                          "new": "adminpass77",
                                          "new2": "adminpass77"})
    assert r.status_code == 302 and "message=" in r.headers["Location"]
    assert login(app.test_client(), "admin", "adminpass77").status_code == 302
    assert login(app.test_client(), "admin", ADMIN_PW).status_code == 302


def test_non_ascii_password_does_not_crash(app):
    c = app.test_client()
    r = c.post("/account/login", data={"email": "admin", "password": "密码abc"})
    assert r.status_code == 200 and b"incorrect" in r.data
    r = c.post("/admin/login", data={"password": "密码"})
    assert r.status_code == 200 and b"Wrong password" in r.data


def test_oversized_credentials_are_rejected(app):
    c = app.test_client()
    r = c.post("/account/login", data={"email": "a" * 300, "password": "x" * 300})
    assert r.status_code == 200 and b"incorrect" in r.data
    r = c.post("/account/register", data={"email": "a" * 300, "password": "x" * 300,
                                         "password2": "x" * 300})
    assert b"valid email" in r.data


def test_logout_is_single_device(app):
    a = app.test_client()
    b = app.test_client()
    login(a, "user@example.com", "password123")
    login(b, "user@example.com", "password123")
    assert a.post("/account/logout").status_code == 302
    assert a.get("/account/whoami").get_json()["logged_in"] is False
    assert b.get("/account/whoami").get_json()["logged_in"] is True


def test_guest_jobs_are_claimed_on_login(app):
    store.insert_job("vgv_20261206_000001_aaaaaaaa", "g_" + "0" * 32, "1.1.1.1",
                     "guest job", {}, user_id=None)
    c = app.test_client()
    login(c, "user@example.com", "password123")
    job = store.get_job("vgv_20261206_000001_aaaaaaaa")
    assert job["user_id"] == "u_user"
    assert int(job["published"]) == 0


def test_account_email_is_html_escaped(app):
    """Operator-visible subheadings must escape the account identifier."""
    evil = "<b>evil</b>@example.com"
    store.create_user("u_xss", evil, generate_password_hash(
        "password123", method="pbkdf2:sha256"), role="user")
    c = app.test_client()
    assert login(c, evil, "password123").status_code == 302
    for path in ("/account/", "/account/password"):
        html = c.get(path).data
        assert b"<b>evil</b>@example.com" not in html
        assert b"&lt;b&gt;evil&lt;/b&gt;@example.com" in html


def test_admin_check_gate(app):
    """nginx auth_request target: 401 guest, 403 user, 200 administrator."""
    assert app.test_client().get("/account/admin-check").status_code == 401
    user = app.test_client()
    login(user, "user@example.com", "password123")
    assert user.get("/account/admin-check").status_code == 403
    admin = app.test_client()
    login(admin, "admin", ADMIN_PW)
    assert admin.get("/account/admin-check").status_code == 200
