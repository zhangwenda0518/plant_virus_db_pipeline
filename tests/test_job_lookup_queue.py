# -*- coding: utf-8 -*-
"""Tests for global Job ID lookup, public queue, and usage stats.

Run: python -m pytest tests/test_job_lookup_queue.py -q
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src/web/tools"))
sys.path.insert(0, str(ROOT / "src/web/tools" / "vgv_jobs"))

import pvdb_jobs as jobs  # noqa: E402
import pvdb_sso  # noqa: E402
import task_center  # noqa: E402


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("PVDB_JOB_REGISTRY", str(tmp_path / "jobs.sqlite"))
    return tmp_path / "jobs.sqlite"


@pytest.fixture()
def tc_app(registry, tmp_path, monkeypatch):
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "revocations.json"))
    app = Flask("pvdb_task_center_test")
    app.register_blueprint(task_center.make_task_center_blueprint({}))
    return app


def _client(app, cookies=None):
    """Flask test client with cookies set through the cookie jar (Werkzeug 3
    ignores a raw ``Cookie`` header passed via ``headers=``)."""
    client = app.test_client()
    for key, value in (cookies or {}).items():
        client.set_cookie(key, value)
    return client


# --------------------------------------------------------------------------- #
# mask_job_id
# --------------------------------------------------------------------------- #
def test_mask_job_id_deterministic_and_hides_raw():
    long_id = "vgv_20261217_abcdef123456"
    masked = jobs.mask_job_id(long_id)
    assert masked == jobs.mask_job_id(long_id)
    assert masked != long_id
    assert long_id not in masked
    assert masked.endswith(long_id[-4:])
    assert "abcdef12" not in masked
    assert jobs.mask_job_id("  " + long_id + "  ") == masked

    no_sep = "abcdefghijklmnop"
    m2 = jobs.mask_job_id(no_sep)
    assert m2.startswith("abc")
    assert m2.endswith("mnop")
    assert no_sep not in m2

    # Short IDs: <= 4 -> "***"; 5..10 -> first 2 + *** + last 2.
    assert jobs.mask_job_id("abcd") == "***"
    assert jobs.mask_job_id("abc") == "***"
    assert jobs.mask_job_id("job_1234") == "jo***34"
    assert jobs.mask_job_id("abcdefghij") == "ab***ij"
    assert jobs.mask_job_id("") == ""
    assert jobs.mask_job_id("   ") == ""
    assert jobs.mask_job_id(None) == ""

    # 11-char boundary with separator still hides at least two middle chars.
    raw_11 = "abcd_efghij"
    m11 = jobs.mask_job_id(raw_11)
    assert raw_11 not in m11
    assert m11.endswith("ghij")
    assert m11 != raw_11


# --------------------------------------------------------------------------- #
# lookup_job
# --------------------------------------------------------------------------- #
def test_lookup_job_found_missing_and_newest(registry, tmp_path, monkeypatch):
    jobs.register_job(
        "analyze", "an_20261217_aaaa1111",
        owner="g_" + "a" * 32, user_uid="u_1",
        title="Tomato assembly", status="queued",
        url="/analyze/?job=an_20261217_aaaa1111",
        meta={"tool": "analyze"}, created=100.0,
    )

    row = jobs.lookup_job(" an_20261217_aaaa1111 ")
    assert row is not None
    assert row["service"] == "analyze"
    assert row["job_id"] == "an_20261217_aaaa1111"
    assert row["title"] == "Tomato assembly"
    assert row["meta"] == {"tool": "analyze"}
    assert row["public"] is False

    # Exact, case-sensitive, and empty lookups return None.
    assert jobs.lookup_job("AN_20261217_AAAA1111") is None
    assert jobs.lookup_job("missing_job_id") is None
    assert jobs.lookup_job("") is None
    assert jobs.lookup_job("   ") is None
    assert jobs.lookup_job(None) is None

    # Same ID across services: newest-updated row wins.
    jobs.register_job("taxablast", "shared_job_0001", title="old",
                      status="complete", created=200.0)
    jobs.register_job("analyze", "shared_job_0001", title="new",
                      status="running", created=150.0)
    with sqlite3.connect(str(registry)) as conn:
        conn.execute(
            "UPDATE jobs SET updated=? WHERE service=? AND job_id=?",
            (300.0, "taxablast", "shared_job_0001"))
        conn.execute(
            "UPDATE jobs SET updated=? WHERE service=? AND job_id=?",
            (400.0, "analyze", "shared_job_0001"))
        conn.commit()
    got = jobs.lookup_job("shared_job_0001")
    assert got["service"] == "analyze"
    assert got["title"] == "new"


# --------------------------------------------------------------------------- #
# queue_snapshot / queue_counts
# --------------------------------------------------------------------------- #
def test_queue_snapshot_only_active_sorted_masked(registry):
    now = 1800000000.0
    jobs.register_job("analyze", "an_20261217_aaaa1111",
                      owner="g_owner1", user_uid="u_1",
                      title="secret title A", status="queued", created=now - 120)
    jobs.register_job("taxablast", "tb_20261217_bbbb2222",
                      owner="g_owner2", title="secret title B",
                      status="running", created=now - 200)
    jobs.register_job("identify", "mb_20261217_cccc3333",
                      owner="g_owner3", title="secret title C",
                      status="complete", created=now - 300)
    jobs.register_job("analyze", "an_20261217_dddd4444",
                      title="secret title D", status="queued", created=now - 60)
    with sqlite3.connect(str(registry)) as conn:
        conn.execute("UPDATE jobs SET updated=? WHERE job_id=?",
                     (now - 30.0, "tb_20261217_bbbb2222"))
        conn.execute("UPDATE jobs SET updated=? WHERE job_id=?",
                     (now - 120.0, "an_20261217_aaaa1111"))
        conn.execute("UPDATE jobs SET updated=? WHERE job_id=?",
                     (now - 60.0, "an_20261217_dddd4444"))
        conn.commit()

    snap = jobs.queue_snapshot(limit=20, now=now)
    assert [x["service"] for x in snap] == ["taxablast", "analyze", "analyze"]
    assert [x["status"] for x in snap] == ["running", "queued", "queued"]
    assert snap[0]["running_seconds"] == 30
    assert snap[0]["wait_seconds"] == 0
    assert snap[1]["wait_seconds"] == 120
    assert snap[1]["running_seconds"] == 0
    assert snap[2]["wait_seconds"] == 60

    allowed = {"service", "job_id_masked", "status", "created",
               "wait_seconds", "running_seconds"}
    for item in snap:
        assert set(item) == allowed
        assert item["job_id_masked"] == jobs.mask_job_id(
            {"taxablast": "tb_20261217_bbbb2222",
             "analyze": "an_20261217_aaaa1111" if item["created"] == now - 120
             else "an_20261217_dddd4444"}[item["service"]]
        )

    blob = json.dumps(snap)
    for raw in ("an_20261217_aaaa1111", "tb_20261217_bbbb2222",
                "an_20261217_dddd4444"):
        assert raw not in blob
    for secret in ("secret title", "g_owner", "u_1", "title", "owner",
                   "user_uid", "job_id\""):
        assert secret not in blob

    limited = jobs.queue_snapshot(limit=2, now=now)
    assert limited == snap[:2]
    assert len(jobs.queue_snapshot(now=now)) == 3
    assert jobs.queue_counts() == {"queued": 2, "running": 1}


def test_queue_empty(registry):
    assert jobs.queue_snapshot() == []
    assert jobs.queue_counts() == {"queued": 0, "running": 0}


# --------------------------------------------------------------------------- #
# usage_stats
# --------------------------------------------------------------------------- #
def test_usage_stats_totals_statuses_and_days(registry):
    now = 1800000000.0
    day = 86400.0
    jobs.register_job("analyze", "an_usage_1", status="queued", created=now - 60)
    jobs.register_job("analyze", "an_usage_2", status="complete",
                      created=now - 2 * day)
    jobs.register_job("analyze", "an_usage_3", status="error",
                      created=now - 10 * day)
    jobs.register_job("taxablast", "tb_usage_1", status="running", created=now)
    jobs.register_job("taxablast", "tb_usage_2", status="complete",
                      created=now - 6 * day)
    jobs.register_job("taxablast", "tb_usage_3", status="complete",
                      created=now - 7 * day)
    with sqlite3.connect(str(registry)) as conn:
        # Legacy alias must normalize to 'complete'.
        conn.execute("UPDATE jobs SET status='finished' WHERE job_id='tb_usage_2'")
        conn.execute(
            "INSERT INTO jobs(service,job_id,status,created,updated) "
            "VALUES(?,?,?,?,?)",
            ("identify", "mb_usage_1", "failed", now - 3 * day, now - 3 * day),
        )
        conn.commit()

    stats = jobs.usage_stats(now=now)
    today = int(now // day)
    expected_days = [
        time.strftime("%Y-%m-%d", time.gmtime((today - 6 + i) * day))
        for i in range(7)
    ]
    assert stats["days"] == expected_days
    assert stats["total_jobs"] == 7
    assert stats["active"] == 2
    assert stats["last_7d"] == 5
    assert stats["totals"]["statuses"] == {
        "complete": 3, "error": 2, "queued": 1, "running": 1}
    assert stats["totals"]["daily"] == [1, 0, 0, 1, 1, 0, 2]

    services = stats["services"]
    assert set(services) == {"analyze", "identify", "taxablast"}
    assert services["analyze"]["total"] == 3
    assert services["analyze"]["active"] == 1
    assert services["analyze"]["statuses"] == {
        "complete": 1, "error": 1, "queued": 1}
    assert services["analyze"]["daily"] == [0, 0, 0, 0, 1, 0, 1]
    assert services["taxablast"]["total"] == 3
    assert services["taxablast"]["active"] == 1
    assert services["taxablast"]["statuses"] == {"complete": 2, "running": 1}
    assert services["taxablast"]["daily"] == [1, 0, 0, 0, 0, 0, 1]
    assert services["identify"]["statuses"] == {"error": 1}
    assert services["identify"]["daily"] == [0, 0, 0, 1, 0, 0, 0]

    assert jobs.usage_stats(now=now) == stats
    json.dumps(stats)


# --------------------------------------------------------------------------- #
# Task Center JSON API
# --------------------------------------------------------------------------- #
def test_api_lookup_missing_job_id(tc_app):
    client = tc_app.test_client()
    for suffix in ("", "?jobID=", "?jobID=%20%20", "?job_id="):
        resp = client.get("/task-center/api/lookup" + suffix)
        assert resp.status_code == 400
        assert resp.get_json() == {"ok": False, "error": "missing_job_id"}
        assert "no-store" in resp.headers.get("Cache-Control", "")


def test_api_lookup_permissions_and_payload(tc_app, registry):
    guest_owner = "g_" + "a" * 32
    job_id = "an_api_20261217_abcd1234"
    jobs.register_job(
        "analyze", job_id, owner=guest_owner, user_uid="",
        title="Tomato assembly", status="running", message="step 2",
        url="/analyze/?job=" + job_id, public=False,
        meta={"step": 2}, created=1700000000.0,
    )
    client = tc_app.test_client()
    url = "/task-center/api/lookup?jobID=" + job_id

    # Capability link: anonymous and wrong-cookie browsers can open a known ID.
    for resp in (client.get(url),
                 _client(tc_app, {"pvdb_guest": "g_" + "b" * 32}).get(url)):
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("Cache-Control", "")
        assert resp.get_json()["job"]["job_id"] == job_id
        assert resp.get_json()["job"]["title"] == "Tomato assembly"

    # Case-sensitive lookup does not match.
    resp = _client(tc_app, {"pvdb_guest": guest_owner}).get(
        "/task-center/api/lookup?jobID=" + job_id.upper())
    assert resp.status_code == 404

    # Owner cookie succeeds; job_id/jobId aliases also resolve.
    owner_client = _client(tc_app, {"pvdb_guest": guest_owner})
    for query in ("?jobID=" + job_id, "?job_id=" + job_id, "?jobId=" + job_id):
        resp = owner_client.get("/task-center/api/lookup" + query)
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("Cache-Control", "")
        assert resp.headers.getlist("Set-Cookie") == []
        data = resp.get_json()
        assert data["ok"] is True
        job = data["job"]
        assert job["service"] == "analyze"
        assert job["label_en"] == "PVDB Analyze"
        assert job["label_zh"] == "PVDB 分析工作台"
        assert job["job_id"] == job_id
        assert job["title"] == "Tomato assembly"
        assert job["status"] == "running"
        assert job["status_en"] == "Running"
        assert job["status_zh"] == "运行中"
        assert job["message"] == "step 2"
        assert job["url"] == "/analyze/?job=" + job_id
        assert job["public"] is True
        assert job["created"] == 1700000000.0
        assert isinstance(job["updated"], (int, float))
        assert job["created_str"]
        assert job["meta"] == {"step": 2}
        assert "owner" not in job and "user_uid" not in job

    # Public job is readable without any cookie.
    public_id = "tb_public_20261217_ffff6666"
    jobs.register_job("taxablast", public_id, owner="g_" + "z" * 32,
                      title="Public job", status="queued", public=True,
                      url="/taxablast/?job=" + public_id)
    resp = tc_app.test_client().get("/task-center/api/lookup?jobID=" + public_id)
    assert resp.status_code == 200
    job = resp.get_json()["job"]
    assert job["public"] is True
    assert job["title"] == "Public job"

    # Logged-in account matches user_uid (and owner when owner is the uid).
    account_job = "tb_account_20261217_eeee5555"
    jobs.register_job("taxablast", account_job, owner="",
                      user_uid="u_account_1", title="Account job",
                      status="complete", created=1700000000.0)
    uid = "u_account_1"
    cookie = pvdb_sso.sign_session(uid, "u@example.com")
    resp = _client(tc_app, {"pvdb_sso": cookie}).get(
        "/task-center/api/lookup?jobID=" + account_job)
    assert resp.status_code == 200
    assert resp.get_json()["job"]["job_id"] == account_job

    # Capability links: another account can also read a known Job ID.
    other_cookie = pvdb_sso.sign_session("u_other_2", "o@example.com")
    resp = _client(tc_app, {"pvdb_sso": other_cookie}).get(
        "/task-center/api/lookup?jobID=" + account_job)
    assert resp.status_code == 200
    assert resp.get_json()["job"]["job_id"] == account_job

    # Unknown ID returns the same generic 404.
    resp = tc_app.test_client().get(
        "/task-center/api/lookup?jobID=does_not_exist_123")
    assert resp.status_code == 404
    assert resp.get_json() == {"ok": False, "error": "not_found"}


def test_api_queue_endpoint_masks_and_counts(tc_app, registry):
    base = time.time()
    queued_id = "an_queue_20261217_aaaa1111"
    running_id = "tb_queue_20261217_bbbb2222"
    done_id = "mb_queue_20261217_cccc3333"
    jobs.register_job("analyze", queued_id, owner="g_" + "c" * 32,
                      title="queue secret title", status="queued",
                      created=base - 100)
    jobs.register_job("taxablast", running_id, owner="g_" + "d" * 32,
                      title="running secret title", status="running",
                      created=base - 50)
    jobs.register_job("identify", done_id, owner="g_" + "e" * 32,
                      title="complete secret title", status="complete",
                      created=base - 300)
    with sqlite3.connect(str(registry)) as conn:
        conn.execute("UPDATE jobs SET updated=? WHERE job_id=?",
                     (base - 20, running_id))
        conn.commit()

    client = tc_app.test_client()
    resp = client.get("/task-center/api/queue")
    assert resp.status_code == 200
    assert "no-store" in resp.headers.get("Cache-Control", "")
    data = resp.get_json()
    assert data["ok"] is True
    assert isinstance(data["generated_at"], (int, float))
    assert data["totals"] == {"queued": 1, "running": 1}
    queue = data["queue"]
    assert len(queue) == 2
    assert [item["status"] for item in queue] == ["queued", "running"]
    assert queue[0]["job_id_masked"] == jobs.mask_job_id(queued_id)
    assert queue[1]["job_id_masked"] == jobs.mask_job_id(running_id)
    assert queue[0]["wait_seconds"] >= 90
    assert queue[0]["running_seconds"] == 0
    assert queue[1]["running_seconds"] >= 10
    assert queue[1]["wait_seconds"] == 0
    for item in queue:
        assert set(item) == {
            "service", "job_id_masked", "status", "created",
            "wait_seconds", "running_seconds"}

    body = resp.get_data(as_text=True)
    for raw in (queued_id, running_id, done_id):
        assert raw not in body
    for secret in ("queue secret title", "running secret title",
                   "complete secret title", "g_" + "c" * 32,
                   "g_" + "d" * 32):
        assert secret not in body

    lim = client.get("/task-center/api/queue?limit=1").get_json()
    assert len(lim["queue"]) == 1
    assert lim["totals"] == {"queued": 1, "running": 1}
    bad = client.get("/task-center/api/queue?limit=abc").get_json()
    assert bad["ok"] is True and len(bad["queue"]) == 2


# --------------------------------------------------------------------------- #
# Task Center HTML page additions
# --------------------------------------------------------------------------- #
def test_task_center_page_lookup_form_and_masked_queue(tc_app):
    job_id = "an_page_20261217_abcd1234"
    jobs.register_job("analyze", job_id, owner="g_" + "c" * 32,
                      title="page secret title", status="queued",
                      created=time.time() - 60)
    resp = tc_app.test_client().get("/task-center/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'id="tc-job-lookup"' in html
    assert 'action="/task-center/"' in html
    assert "Public queue (anonymous)" in html
    assert "Look up by Job ID" in html
    assert "/task-center/?jobID=" in html
    assert jobs.mask_job_id(job_id) in html
    assert job_id not in html
    assert "page secret title" not in html


def test_task_center_page_empty_queue_idle(tc_app):
    resp = tc_app.test_client().get("/task-center/")
    assert resp.status_code == 200
    assert "Queue is idle." in resp.get_data(as_text=True)


def test_task_center_page_job_lookup_view(tc_app):
    now = time.time()
    public_id = "an_lookup_public_20261218_abcd1234"
    jobs.register_job("analyze", public_id, owner="g_" + "a" * 32,
                      title="Public TMV demo", status="running", message="step 2",
                      url="/analyze/?jobID=" + public_id, public=True,
                      created=now - 30)
    private_id = "an_lookup_private_20261218_beef5678"
    jobs.register_job("analyze", private_id, owner="g_" + "b" * 32,
                      title="Private sample title", status="complete",
                      url="/analyze/?jobID=" + private_id, public=False,
                      created=now - 20)

    # Public job: lookup view renders inside Task Center (no separate page).
    html = tc_app.test_client().get("/task-center/?jobID=" + public_id).get_data(as_text=True)
    assert 'id="tc-jobview"' in html
    assert 'data-job-id="%s"' % public_id in html
    assert 'data-status="running"' in html
    assert "Public TMV demo" in html
    assert "Open result" in html
    assert 'value="%s"' % public_id in html

    # Unknown job: generic not-found card on the same page.
    html = tc_app.test_client().get("/task-center/?jobID=does_not_exist_xyz").get_data(as_text=True)
    assert "Job not found" in html
    assert 'id="tc-jobview"' in html
    assert "Traceback" not in html

    # Capability link: another browser also sees the job view by Job ID.
    resp = tc_app.test_client().get("/task-center/?jobID=" + private_id)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Private sample title" in html
    assert 'data-job-id="%s"' % private_id in html
    assert "Job not found" not in html

    # Owner cookie sees the same job.
    html = _client(tc_app, {"pvdb_guest": "g_" + "b" * 32}).get(
        "/task-center/?jobID=" + private_id).get_data(as_text=True)
    assert "Private sample title" in html
    assert 'data-job-id="%s"' % private_id in html
    assert "Job not found" not in html

    # job_id alias also resolves.
    html = tc_app.test_client().get("/task-center/?job_id=" + public_id).get_data(as_text=True)
    assert "Public TMV demo" in html


def test_task_center_lookup_is_capability_link_even_for_forged_cookie(tc_app):
    # Reads are capability-based; a forged cookie cannot change that (and
    # cannot gain write access, which is tested with the ownership helpers).
    victim_owner = "u_victim_acct"
    job_id = "mt_private_20261218_aaaa1111"
    jobs.register_job("identify", job_id, owner=victim_owner,
                      title="Victim sample", status="complete",
                      url="/identify/?job=" + job_id, public=False)
    forged = _client(tc_app, {"pvdb_guest": victim_owner})
    resp = forged.get("/task-center/api/lookup?jobID=" + job_id)
    assert resp.status_code == 200
    assert resp.get_json()["job"]["job_id"] == job_id
    page = forged.get("/task-center/?jobID=" + job_id).get_data(as_text=True)
    assert "Victim sample" in page


def test_task_center_normalizes_legacy_statuses(tc_app):
    jobs.register_job("evolution", "ev_legacy_20261218_1111", owner="",
                      title="Legacy finished job", status="finished",
                      url="/tools/evolution/?jobID=ev_legacy_20261218_1111",
                      public=True)
    resp = tc_app.test_client().get("/task-center/api/lookup?jobID=ev_legacy_20261218_1111")
    assert resp.status_code == 200
    job = resp.get_json()["job"]
    assert job["status"] == "complete"
    assert job["status_en"] == "Completed"
