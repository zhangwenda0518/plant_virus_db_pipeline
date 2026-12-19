# -*- coding: utf-8 -*-
"""Submit Data -> admin review queue (tools/vgv_jobs/submissions.py + admin.py).

Run::

    python -m pytest tests/test_submissions.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/web/tools" / "vgv_jobs"))
sys.path.insert(0, str(ROOT / "src/web/tools"))

# test_agent_interfaces.py imports src/web/api_gateway/store.py first during
# collection; that module has no configure()/init_db(). Drop the stale copy so
# the vgv_jobs store wins (same guard as in test_agent_interfaces.py).
if "store" in sys.modules and not hasattr(sys.modules["store"], "configure"):
    del sys.modules["store"]

import admin  # noqa: E402
import store  # noqa: E402
import submissions  # noqa: E402

ADMIN_PW = "submit-review-pw"
GUEST = "g_" + "0" * 32


def build_app(tmp_path, monkeypatch):
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret-for-pytest")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "revocations.json"))
    store.configure(str(tmp_path / "jobs.sqlite"))
    store.init_db()

    flask_app = Flask(__name__)
    flask_app.secret_key = "pytest-session-secret"
    flask_app.config["SESSION_COOKIE_SECURE"] = False
    out_dir = tmp_path / "public"
    out_dir.mkdir()
    flask_app.register_blueprint(submissions.make_submissions_blueprint({
        "store": store, "guest_owner": lambda: GUEST,
    }))
    flask_app.register_blueprint(admin.make_admin_blueprint({
        "job_dir": lambda jid: str(tmp_path / "jobs" / jid),
        "dir_bytes": lambda p: 0, "cleanup": lambda: None,
        "store": store, "out_dir": str(out_dir), "evo_root": str(tmp_path),
        "admin_password": ADMIN_PW, "admin_emails": "",
    }))
    return flask_app


@pytest.fixture()
def app(tmp_path, monkeypatch):
    return build_app(tmp_path, monkeypatch)


def submit_sequence(client, **overrides):
    payload = {
        "type": "sequence",
        "contributor": "Test Person",
        "email": "person@example.org",
        "fields": {
            "Accession": "MN123456",
            "Species_NCBI": "Tomato spotted wilt virus",
            "Host": "Solanum lycopersicum",
            "Notes": "Test record",
        },
    }
    payload.update(overrides)
    return client.post("/submit/api/submissions", json=payload)


def admin_login(client):
    r = client.post("/admin/login", data={"password": ADMIN_PW})
    assert r.status_code == 302


def test_submission_is_pending_then_approved(app, tmp_path):
    c = app.test_client()
    r = submit_sequence(c)
    assert r.status_code == 201
    data = r.get_json()
    sid = data["id"]
    assert data["status"] == "pending"
    assert sid.startswith("sub_")

    status = c.get("/submit/api/submissions/" + sid).get_json()
    assert status["status"] == "pending"
    assert status["type"] == "sequence"
    assert status["title"] == "MN123456"

    admin_login(c)
    page = c.get("/admin/submissions")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert sid in body and "MN123456" in body

    detail = c.get("/admin/submissions/" + sid)
    assert detail.status_code == 200
    assert "MN123456" in detail.get_data(as_text=True)

    r = c.post("/admin/submissions/" + sid + "/approve", data={"note": "checked"})
    assert r.status_code == 302
    sub = store.get_submission(sid)
    assert sub["status"] == "approved"
    assert sub["review_note"] == "checked"
    assert sub["reviewer"] == "password-session"
    export = Path(sub["export_path"])
    assert export.is_file()
    exported = json.loads(export.read_text(encoding="utf-8"))
    assert exported["submission_id"] == sid
    assert exported["status"] == "approved"
    assert exported["fields"]["Accession"] == "MN123456"

    status = c.get("/submit/api/submissions/" + sid).get_json()
    assert status["status"] == "approved"
    assert status["review_note"] == "checked"


def test_reject_then_reopen(app, tmp_path):
    c = app.test_client()
    sid = submit_sequence(c).get_json()["id"]
    admin_login(c)
    c.post("/admin/submissions/" + sid + "/reject", data={"note": "no voucher"})
    sub = store.get_submission(sid)
    assert sub["status"] == "rejected"
    rejected = Path(sub["export_path"])
    assert rejected.is_file()
    assert rejected.parent.name == "rejected"

    c.post("/admin/submissions/" + sid + "/reopen")
    sub = store.get_submission(sid)
    assert sub["status"] == "pending"
    assert not rejected.exists()


def test_required_fields_are_enforced(app):
    c = app.test_client()
    r = submit_sequence(c, fields={"Species_NCBI": "No accession"})
    assert r.status_code == 400
    assert r.get_json()["code"] == "missing_required"


def test_unknown_type_and_bad_payload(app):
    c = app.test_client()
    r = c.post("/submit/api/submissions", json={"type": "nope", "fields": {}})
    assert r.status_code == 400
    assert r.get_json()["code"] == "bad_type"
    r = c.post("/submit/api/submissions", data="not-json",
               content_type="text/plain")
    assert r.status_code == 415


def test_cross_origin_post_is_blocked(app):
    c = app.test_client()
    r = c.post("/submit/api/submissions", json={"type": "photo", "fields": {"Virus": "X"}},
               headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert r.get_json()["code"] == "cross_origin"


def test_honeypot_is_discarded(app):
    c = app.test_client()
    r = submit_sequence(c, website="http://spam.example")
    assert r.status_code == 201
    assert r.get_json()["id"] == ""
    assert store.stats_submissions()["total"] == 0


def test_unknown_submission_status_is_404(app):
    c = app.test_client()
    r = c.get("/submit/api/submissions/sub_20260101_000000_deadbeef")
    assert r.status_code == 404


def test_public_fields_are_escaped_in_admin_page(app):
    c = app.test_client()
    payload = "<script>alert(1)</script>"
    sid = submit_sequence(c, fields={"Accession": payload,
                                     "Notes": payload}).get_json()["id"]
    admin_login(c)
    html = c.get("/admin/submissions/" + sid).get_data(as_text=True)
    assert payload not in html
    assert "&lt;script&gt;" in html
