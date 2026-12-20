# -*- coding: utf-8 -*-
"""Task Center identity/retention audit tests.

Covers:
* registry public-flag preservation, legacy status aliases, SQL search escaping,
  cleanup updated-time/active protection, queue aliases, guest->account claim;
* Task Center private list/lookup isolation + URL sanitization;
* retention sweepers for analyze / structure / agent runtime plus fixed
  updated/finished timestamps for TaxaBLAST/Evolution/Fold/Identify/Docking;
* Analyze app guest/account identity, registry ownership, restart recovery;
* SimilarityService 7-day expiry + purge.
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src/web/tools", ROOT / "src/web/tools" / "vgv_jobs",
             ROOT / "src/web/api_gateway"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import pvdb_jobs as jobs  # noqa: E402
import pvdb_retention as retention  # noqa: E402
import pvdb_sso  # noqa: E402
import task_center  # noqa: E402

NOW = 1800000000.0
DAY = 86400.0
OLD = NOW - 4 * DAY
FRESH = NOW - 1 * DAY
GUEST_A = "g_" + "a" * 32
GUEST_B = "g_" + "b" * 32


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


def _sqlite(path, script):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()


def _dir(root, name, mtime=OLD):
    path = os.path.join(root, name)
    os.makedirs(path, exist_ok=True)
    os.utime(path, (mtime, mtime))
    return path


def _file(path, text="", mtime=OLD):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
        os.utime(os.path.dirname(path), (mtime, mtime))
    return path


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite"
    monkeypatch.setenv("PVDB_JOB_REGISTRY", str(path))
    with jobs._connect():
        pass  # create schema
    return path


# --------------------------------------------------------------------------- #
# Registry semantics
# --------------------------------------------------------------------------- #

def test_register_job_preserves_public_on_refresh_and_allows_explicit_flip(registry):
    jobs.register_job("analyze", "j1", owner=GUEST_A, title="T",
                      status="queued", public=True)
    assert jobs.get_job("analyze", "j1")["public"] is True
    # Refresh without the public argument must not unpublish the job.
    jobs.register_job("analyze", "j1", owner=GUEST_A, status="running")
    row = jobs.get_job("analyze", "j1")
    assert row["public"] is True and row["status"] == "running"
    # Explicit False unpublishes.
    jobs.register_job("analyze", "j1", public=False)
    assert jobs.get_job("analyze", "j1")["public"] is False
    # New private job defaults to non-public.
    jobs.register_job("taxablast", "j2", owner=GUEST_A)
    assert jobs.get_job("taxablast", "j2")["public"] is False


def test_list_jobs_status_aliases_q_escape_and_claim(registry, tmp_path):
    conn = sqlite3.connect(str(registry))
    # Legacy raw rows written before status normalization existed.
    rows = [
        ("analyze", "leg_done", GUEST_A, "", "Done job", "done", 100.0, 100.0),
        ("analyze", "leg_finished", GUEST_A, "", "Finished job", "finished", 90.0, 90.0),
        ("analyze", "leg_failed", GUEST_A, "", "Failed job", "failed", 80.0, 80.0),
        ("taxablast", "leg_collect", GUEST_A, "", "Collecting 100%", "collecting", 70.0, 70.0),
        ("taxablast", "leg_work", GUEST_A, "", "Working_a", "working", 60.0, 60.0),
        ("taxablast", "leg_pending", GUEST_A, "", "Pending job", "pending", 50.0, 50.0),
        ("analyze", "plainjob", GUEST_A, "", "NoSeparator", "complete", 40.0, 40.0),
    ]
    conn.executemany(
        "INSERT INTO jobs(service,job_id,owner,user_uid,title,status,url,public,created,updated,meta) "
        "VALUES(?,?,?,?,?,?,'',0,?,?,'{}')",
        [(s, j, o, u, t, st, c, up) for s, j, o, u, t, st, c, up in rows],
    )
    conn.commit()
    conn.close()

    complete = jobs.list_jobs(owners=[GUEST_A], status="complete")
    assert {r["job_id"] for r in complete} == {"leg_done", "leg_finished", "plainjob"}
    failed = jobs.list_jobs(owners=[GUEST_A], status="failed")
    assert {r["job_id"] for r in failed} == {"leg_failed"}
    running = jobs.list_jobs(owners=[GUEST_A], status="running")
    assert {r["job_id"] for r in running} == {"leg_collect", "leg_work"}
    queued = jobs.list_jobs(owners=[GUEST_A], status="queued")
    assert {r["job_id"] for r in queued} == {"leg_pending"}

    # q is case-insensitive and treats % / _ literally (SQL LIKE escaping).
    assert [r["job_id"] for r in jobs.list_jobs(owners=[GUEST_A], q="100%")] == ["leg_collect"]
    assert [r["job_id"] for r in jobs.list_jobs(owners=[GUEST_A], q="%")] == ["leg_collect"]
    assert [r["job_id"] for r in jobs.list_jobs(owners=[GUEST_A], q="WORKING_")] == ["leg_work"]
    underscore_ids = {r["job_id"] for r in jobs.list_jobs(owners=[GUEST_A], q="_")}
    assert "plainjob" not in underscore_ids and "leg_done" in underscore_ids
    assert jobs.list_jobs(owners=[GUEST_B]) == []

    # Guest -> account claim attaches every service row to the account uid.
    assert jobs.claim_jobs(GUEST_A, "u_1") == 7
    claimed = jobs.list_jobs(owners=[GUEST_B], user_uid="u_1", limit=100)
    assert {r["job_id"] for r in claimed} == {r[1] for r in rows}
    assert jobs.list_jobs(owners=[GUEST_A], user_uid="u_1", q="done")
    assert jobs.claim_jobs(GUEST_A, "u_1") == 0  # idempotent
    assert jobs.claim_jobs("", "u_1") == 0 and jobs.claim_jobs(GUEST_A, "") == 0


def test_cleanup_uses_updated_time_and_protects_all_active_aliases(registry):
    now = time.time()
    conn = sqlite3.connect(str(registry))
    old = now - 5 * DAY
    rows = [
        # job_id, status, created, updated
        ("old_complete", "complete", old, old),
        ("old_error", "failed", old, old),
        ("old_collect", "collecting", old, old),
        ("old_ingest", "ingesting", old, old),
        ("old_work", "working", old, old),
        ("old_pending", "pending", old, old),
        ("longjob_done", "complete", old, now - 60),  # old created, just finished
    ]
    conn.executemany(
        "INSERT INTO jobs(service,job_id,status,created,updated) VALUES('analyze',?,?,?,?)",
        rows)
    conn.commit()
    conn.close()
    removed = jobs.cleanup(days=3)
    assert removed == 2
    conn = sqlite3.connect(str(registry))
    left = {r[0] for r in conn.execute("SELECT job_id FROM jobs")}
    conn.close()
    assert left == {"old_collect", "old_ingest", "old_work", "old_pending", "longjob_done"}


def test_queue_snapshot_and_counts_include_legacy_active_aliases(registry):
    now = NOW
    conn = sqlite3.connect(str(registry))
    conn.executemany(
        "INSERT INTO jobs(service,job_id,owner,title,status,url,public,created,updated,meta) "
        "VALUES(?,?,?,'secret','?','',0,?,?,'{}')".replace("'?'", "?"),
        [
            ("analyze", "q_pending_12345", "g_x", "pending", now - 50, now - 50),
            ("fold", "q_collect_12345", "g_x", "collecting", now - 40, now - 30),
            ("docking", "q_ingest_12345", "g_x", "ingesting", now - 20, now - 10),
        ])
    conn.commit()
    conn.close()
    snap = jobs.queue_snapshot(limit=10, now=now)
    assert [x["service"] for x in snap] == ["analyze", "fold", "docking"]
    assert [x["status"] for x in snap] == ["queued", "running", "running"]
    for item in snap:
        assert set(item) == {"service", "job_id_masked", "status", "created",
                             "wait_seconds", "running_seconds"}
        assert "12345" not in item["job_id_masked"]
    assert jobs.queue_counts() == {"queued": 1, "running": 2}
    assert jobs.queue_service_counts() == [
        {"service": "analyze", "queued": 1, "running": 0},
        {"service": "docking", "queued": 0, "running": 1},
        {"service": "fold", "queued": 0, "running": 1},
    ]


# --------------------------------------------------------------------------- #
# Task Center isolation + sanitization
# --------------------------------------------------------------------------- #

@pytest.fixture()
def tc_app(registry, tmp_path, monkeypatch):
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "revocations.json"))
    app = Flask("pvdb_task_center_audit_test")
    app.register_blueprint(task_center.make_task_center_blueprint({}))
    return app


def _client(app, cookies=None):
    client = app.test_client()
    for key, value in (cookies or {}).items():
        client.set_cookie(key, value)
    return client


def test_task_center_private_isolation_public_share_and_url_safety(tc_app):
    jobs.register_job("analyze", "mine_job_0001", owner=GUEST_A, title="My private job",
                      status="complete", url="/analyze/?jobID=mine_job_0001", public=False,
                      created=NOW - 10)
    jobs.register_job("analyze", "other_job_0002", owner=GUEST_B, title="Other secret job",
                      status="running", url="/analyze/?jobID=other_job_0002", public=False,
                      created=NOW - 20)
    jobs.register_job("primer", "public_job_0003", owner=GUEST_B, title="Public primer job",
                      status="complete", url="/primers/design?job_id=public_job_0003",
                      public=True, created=NOW - 30)
    jobs.register_job("taxablast", "evil_url_0004", owner=GUEST_A, title="Evil URL job",
                      status="complete", url="javascript:alert(1)", public=True,
                      created=NOW - 40)

    client = _client(tc_app, {"pvdb_guest": GUEST_A})
    html = client.get("/task-center/").get_data(as_text=True)
    assert "My private job" in html and "mine_job_0001" in html
    assert "Other secret job" not in html and "other_job_0002" not in html
    assert "Public primer job" not in html  # list itself is owner-scoped
    assert "javascript:" not in html

    # Lookup JSON: capability-link policy - any known Job ID is readable.
    own = client.get("/task-center/api/lookup?jobID=mine_job_0001")
    assert own.status_code == 200 and own.get_json()["job"]["job_id"] == "mine_job_0001"
    assert "owner" not in own.get_json()["job"] and "user_uid" not in own.get_json()["job"]
    other = client.get("/task-center/api/lookup?jobID=other_job_0002")
    assert other.status_code == 200 and other.get_json()["job"]["job_id"] == "other_job_0002"
    assert other.get_json()["job"]["public"] is True
    pub = _client(tc_app).get("/task-center/api/lookup?jobID=public_job_0003")
    assert pub.status_code == 200
    pjob = pub.get_json()["job"]
    assert pjob["public"] is True and pjob["url"].startswith("/primers/")
    evil = client.get("/task-center/api/lookup?jobID=evil_url_0004")
    assert evil.status_code == 200 and evil.get_json()["job"]["url"] == ""

    # Search + status alias filtering in the Task Center list.
    assert "My private job" in client.get("/task-center/?q=PRIVATE").get_data(as_text=True)
    assert "My private job" not in client.get("/task-center/?q=nomatch").get_data(as_text=True)
    assert "Evil URL job" in client.get("/task-center/?status=done").get_data(as_text=True)
    assert "Evil URL job" not in client.get("/task-center/?status=running").get_data(as_text=True)


def test_task_center_logged_in_account_sees_claimed_guest_jobs(tc_app):
    jobs.register_job("primer", "guest_claimed_01", owner=GUEST_A, title="Claimed primer",
                      status="complete", url="/primers/design?job_id=guest_claimed_01",
                      public=False, created=NOW - 5)
    jobs.claim_jobs(GUEST_A, "u_777")
    cookie = pvdb_sso.sign_session("u_777", "user@example.com")
    client = _client(tc_app, {"pvdb_sso": cookie})
    html = client.get("/task-center/").get_data(as_text=True)
    assert "Claimed primer" in html and "guest_claimed_01" in html
    assert client.get("/task-center/api/lookup?jobID=guest_claimed_01").status_code == 200


# --------------------------------------------------------------------------- #
# Retention sweepers: analyze / structure / agent + timestamp fixes
# --------------------------------------------------------------------------- #

def _base_config(tmp):
    return {
        "days": 3,
        "registry": os.path.join(tmp, "registry", "jobs.sqlite"),
        "taxablast": {"jobs": os.path.join(tmp, "tax", "jobs"),
                      "db": os.path.join(tmp, "tax", "taxablast.db")},
        "evolution": {"root": os.path.join(tmp, "evo")},
        "identify": {"jobs": os.path.join(tmp, "identify")},
        "orf": {"jobs": os.path.join(tmp, "orf")},
        "primer": {"jobs": [os.path.join(tmp, "primer")]},
        "fold": {"jobs": os.path.join(tmp, "fold", "jobs"),
                 "db": os.path.join(tmp, "fold", "fold_jobs.db")},
        "docking": {"jobs": os.path.join(tmp, "docking")},
        "ncbi": {"packages": os.path.join(tmp, "ncbi", "packages"),
                 "batches": os.path.join(tmp, "ncbi", "batches"),
                 "pipelines": os.path.join(tmp, "ncbi", "pipelines")},
        "analyze": {"jobs": os.path.join(tmp, "analyze")},
        "structure": {"jobs": os.path.join(tmp, "structure")},
        "agent": {
            "tasks_db": os.path.join(tmp, "agent", "agent_tasks.db"),
            "similarity_db": os.path.join(tmp, "agent", "agent_similarity.db"),
            "inputs": os.path.join(tmp, "agent", "inputs"),
            "similarity_days": 7,
        },
    }


def _make_registry(path):
    _sqlite(path, """
        CREATE TABLE jobs (
            service TEXT NOT NULL, job_id TEXT NOT NULL, owner TEXT DEFAULT '',
            user_uid TEXT DEFAULT '', title TEXT DEFAULT '', status TEXT DEFAULT 'queued',
            message TEXT DEFAULT '', url TEXT DEFAULT '', public INTEGER DEFAULT 0,
            created REAL NOT NULL, updated REAL NOT NULL, meta TEXT DEFAULT '{}',
            PRIMARY KEY (service, job_id));
    """)


def _reg_row(path, service, job_id, status, created, updated=None):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO jobs(service,job_id,status,created,updated) VALUES(?,?,?,?,?)",
            (service, job_id, status, created, updated if updated is not None else created))
        conn.commit()
    finally:
        conn.close()


def _reg_ids(path, service):
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT job_id FROM jobs WHERE service=?", (service,))}
    finally:
        conn.close()


def test_retention_analyze_structure_agent_and_owner_dirs(tmp_path):
    tmp = str(tmp_path)
    cfg = _base_config(tmp)
    _make_registry(cfg["registry"])

    # ---- Analyze: owner-scoped + flat legacy + active + fresh ----
    aroot = cfg["analyze"]["jobs"]
    _file(os.path.join(aroot, GUEST_A, "anl_20260101_000001_aaaaaaaa", "state.json"),
          json.dumps({"job_id": "anl_20260101_000001_aaaaaaaa", "status": "complete",
                      "created": _iso(OLD), "finished": _iso(OLD), "owner": GUEST_A}), OLD)
    _file(os.path.join(aroot, GUEST_A, "anl_20260101_000002_bbbbbbbb", "state.json"),
          json.dumps({"job_id": "anl_20260101_000002_bbbbbbbb", "status": "running",
                      "created": _iso(OLD), "owner": GUEST_A}), OLD)
    _file(os.path.join(aroot, "anl_20260101_000003_cccccccc", "state.json"),
          json.dumps({"job_id": "anl_20260101_000003_cccccccc", "status": "complete",
                      "created": _iso(FRESH), "finished": _iso(FRESH)}), FRESH)
    _dir(aroot, "anl_20260101_000004_dddddddd", OLD)  # orphan crash dir without state
    _reg_row(cfg["registry"], "analyze", "anl_20260101_000001_aaaaaaaa", "complete", OLD)
    _reg_row(cfg["registry"], "analyze", "anl_20260101_000002_bbbbbbbb", "running", OLD)
    _reg_row(cfg["registry"], "analyze", "anl_20260101_000003_cccccccc", "complete", FRESH)

    # ---- Structure: done old, failed old, running old, fresh done ----
    sroot = cfg["structure"]["jobs"]
    for jid, status, ts, owner in (
            ("aaaaaaaaaa", "done", OLD, GUEST_A),
            ("bbbbbbbbbb", "failed", OLD, None),
            ("cccccccccc", "running", OLD, GUEST_A),
            ("dddddddddd", "done", FRESH, GUEST_A)):
        base = os.path.join(sroot, owner, jid) if owner else os.path.join(sroot, jid)
        _file(os.path.join(base, "result.json"),
              json.dumps({"status": status, "created": ts, "finished": ts}), ts)
        _reg_row(cfg["registry"], "structure", jid, status, ts)

    # ---- Agent runtime DBs + stored input FASTAs ----
    tasks_db = cfg["agent"]["tasks_db"]
    _sqlite(tasks_db, """
        CREATE TABLE agent_tasks (
            task_id TEXT PRIMARY KEY, token_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'analysis',
            instructions TEXT NOT NULL, status TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
            stage TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '',
            input_json TEXT NOT NULL DEFAULT '{}', deliverables_json TEXT NOT NULL DEFAULT '[]',
            provenance_json TEXT NOT NULL DEFAULT '{}', result_json TEXT NOT NULL DEFAULT '',
            provider_job_id TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
            idempotency_key TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '');
        CREATE TABLE agent_task_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
            ts TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
    """)
    # Insert rows separately so ISO values are bound (not interpolated).
    conn = sqlite3.connect(tasks_db)
    conn.executemany(
        "INSERT INTO agent_tasks(task_id,token_id,instructions,status,created_at,updated_at,finished_at) "
        "VALUES(?,?,?,?,?,?,?)",
        [
            ("task_old_done", "t1", "x", "completed", _iso(OLD), _iso(OLD), _iso(OLD)),
            ("task_old_working", "t1", "x", "working", _iso(OLD), _iso(OLD), ""),
            ("task_fresh_done", "t1", "x", "completed", _iso(FRESH), _iso(FRESH), _iso(FRESH)),
        ])
    conn.executemany(
        "INSERT INTO agent_task_events(task_id,ts,event,detail) VALUES(?,?,?,?)",
        [("task_old_done", _iso(OLD), "submitted", ""),
         ("task_old_done", _iso(OLD), "completed", ""),
         ("task_old_working", _iso(OLD), "submitted", ""),
         ("task_fresh_done", _iso(FRESH), "submitted", "")])
    conn.commit()
    conn.close()
    inputs = cfg["agent"]["inputs"]
    _file(os.path.join(inputs, "task_old_done.fasta"), ">x\nACGT\n", OLD)
    _file(os.path.join(inputs, "task_old_working.fasta"), ">x\nACGT\n", OLD)
    _file(os.path.join(inputs, "task_fresh_done.fasta"), ">x\nACGT\n", FRESH)
    _file(os.path.join(inputs, "task_orphan_999.fasta"), ">x\nACGT\n", OLD)

    sim_db = cfg["agent"]["similarity_db"]
    _sqlite(sim_db, """
        CREATE TABLE agent_similarity (
            search_id TEXT PRIMARY KEY, token_id TEXT NOT NULL, status TEXT NOT NULL,
            provider_job_id TEXT NOT NULL DEFAULT '', request_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, created_ts REAL NOT NULL);
    """)
    conn = sqlite3.connect(sim_db)
    conn.executemany(
        "INSERT INTO agent_similarity(search_id,token_id,status,created_at,updated_at,created_ts) "
        "VALUES(?,?,?,?,?,?)",
        [("sim_expired_done", "t1", "done", _iso(NOW - 8 * DAY), _iso(NOW - 8 * DAY), NOW - 8 * DAY),
         ("sim_4d_done", "t1", "done", _iso(NOW - 4 * DAY), _iso(NOW - 4 * DAY), NOW - 4 * DAY),
         ("sim_fresh", "t1", "done", _iso(FRESH), _iso(FRESH), FRESH)])
    conn.commit()
    conn.close()

    summary = retention.Sweeper(cfg, now=NOW, dry_run=False).run()

    # Analyze assertions
    assert not os.path.exists(os.path.join(aroot, GUEST_A, "anl_20260101_000001_aaaaaaaa"))
    assert os.path.exists(os.path.join(aroot, GUEST_A, "anl_20260101_000002_bbbbbbbb"))
    assert os.path.exists(os.path.join(aroot, "anl_20260101_000003_cccccccc"))
    assert not os.path.exists(os.path.join(aroot, "anl_20260101_000004_dddddddd"))
    assert _reg_ids(cfg["registry"], "analyze") == {
        "anl_20260101_000002_bbbbbbbb", "anl_20260101_000003_cccccccc"}

    # Structure assertions
    assert not os.path.exists(os.path.join(sroot, GUEST_A, "aaaaaaaaaa"))
    assert not os.path.exists(os.path.join(sroot, "bbbbbbbbbb"))
    assert os.path.exists(os.path.join(sroot, GUEST_A, "cccccccccc"))
    assert os.path.exists(os.path.join(sroot, GUEST_A, "dddddddddd"))
    assert _reg_ids(cfg["registry"], "structure") == {"cccccccccc", "dddddddddd"}

    # Agent assertions
    conn = sqlite3.connect(tasks_db)
    task_ids = {r[0] for r in conn.execute("SELECT task_id FROM agent_tasks")}
    ev_ids = {r[0] for r in conn.execute("SELECT task_id FROM agent_task_events")}
    conn.close()
    assert task_ids == {"task_old_working", "task_fresh_done"}
    assert "task_old_done" not in ev_ids and "task_old_working" in ev_ids
    assert not os.path.exists(os.path.join(inputs, "task_old_done.fasta"))
    assert os.path.exists(os.path.join(inputs, "task_old_working.fasta"))
    assert os.path.exists(os.path.join(inputs, "task_fresh_done.fasta"))
    assert not os.path.exists(os.path.join(inputs, "task_orphan_999.fasta"))
    conn = sqlite3.connect(sim_db)
    sim_ids = {r[0] for r in conn.execute("SELECT search_id FROM agent_similarity")}
    conn.close()
    assert sim_ids == {"sim_4d_done", "sim_fresh"}

    # Dry-run must not mutate.
    summary2 = retention.Sweeper(cfg, now=NOW, dry_run=True).run()
    assert summary2["actions"] and _reg_ids(cfg["registry"], "structure") == {
        "cccccccccc", "dddddddddd"}
    assert os.path.exists(os.path.join(inputs, "task_old_working.fasta"))


def test_retention_uses_updated_finished_and_active_history(tmp_path):
    tmp = str(tmp_path)
    cfg = _base_config(tmp)
    _make_registry(cfg["registry"])

    # TaxaBLAST with updated column: old created + fresh update survives.
    _sqlite(cfg["taxablast"]["db"], """
        CREATE TABLE jobs(id TEXT PRIMARY KEY, status TEXT, created REAL,
                          updated REAL, owner TEXT DEFAULT '');
    """)
    conn = sqlite3.connect(cfg["taxablast"]["db"])
    conn.executemany("INSERT INTO jobs VALUES(?,?,?,?,?)", [
        ("tax_long_done", "complete", OLD, FRESH, GUEST_A),
        ("tax_old_done", "complete", OLD, OLD, GUEST_A),
    ])
    conn.commit()
    conn.close()
    _dir(cfg["taxablast"]["jobs"], "tax_long_done", OLD)
    _dir(cfg["taxablast"]["jobs"], "tax_old_done", OLD)

    # Evolution with finished column: old created + fresh finish survives.
    evo_db = os.path.join(cfg["evolution"]["root"], "db", "evolution.sqlite")
    _sqlite(evo_db, "CREATE TABLE jobs(id TEXT PRIMARY KEY, owner TEXT, state TEXT, created REAL, finished REAL);")
    conn = sqlite3.connect(evo_db)
    conn.executemany("INSERT INTO jobs VALUES(?,?,?,?,?)", [
        ("evo_long_done", GUEST_A, "done", OLD, FRESH),
        ("evo_old_done", GUEST_A, "done", OLD, OLD),
    ])
    conn.commit()
    conn.close()
    _dir(os.path.join(cfg["evolution"]["root"], "jobs", GUEST_A), "evo_long_done", OLD)
    _dir(os.path.join(cfg["evolution"]["root"], "jobs", GUEST_A), "evo_old_done", OLD)

    # Fold with finished column: old created + fresh finished survives.
    _sqlite(cfg["fold"]["db"], """
        CREATE TABLE jobs(id INTEGER PRIMARY KEY, status TEXT, created TEXT,
                          workdir TEXT, owner TEXT DEFAULT '', finished TEXT DEFAULT '');
    """)
    conn = sqlite3.connect(cfg["fold"]["db"])
    conn.executemany("INSERT INTO jobs VALUES(?,?,?,?,?,?)", [
        (1, "done", _iso(OLD), os.path.join(cfg["fold"]["jobs"], "job0001"), GUEST_A, _iso(FRESH)),
        (2, "done", _iso(OLD), os.path.join(cfg["fold"]["jobs"], "job0002"), GUEST_A, _iso(OLD)),
    ])
    conn.commit()
    conn.close()
    _dir(cfg["fold"]["jobs"], "job0001", OLD)
    _dir(cfg["fold"]["jobs"], "job0002", OLD)

    # Identify: latest history says active -> keep; finished -> delete.
    mroot = cfg["identify"]["jobs"]
    _dir(mroot, "dddddddddddd", OLD)
    _dir(mroot, "eeeeeeeeeeee", OLD)
    hist_lines = [
        {"id": "dddddddddddd", "event": "submit", "status": "queued", "ts": _iso(OLD)},
        {"id": "dddddddddddd", "event": "start", "status": "running", "ts": _iso(OLD)},
        {"id": "eeeeeeeeeeee", "event": "submit", "status": "queued", "ts": _iso(OLD)},
        {"id": "eeeeeeeeeeee", "event": "finish", "status": "done", "ts": _iso(OLD)},
    ]
    _file(os.path.join(mroot, "task_history.jsonl"),
          "\n".join(json.dumps(x) for x in hist_lines) + "\n", OLD)

    # Docking with ISO finished string.
    droot = cfg["docking"]["jobs"]
    _file(os.path.join(droot, "dock_iso_old", "result.json"),
          json.dumps({"status": "done", "finished": _iso(OLD)}), OLD)
    _file(os.path.join(droot, "dock_iso_fresh", "result.json"),
          json.dumps({"status": "done", "finished": _iso(FRESH)}), OLD)

    retention.Sweeper(cfg, now=NOW, dry_run=False).run()

    conn = sqlite3.connect(cfg["taxablast"]["db"])
    tax_ids = {r[0] for r in conn.execute("SELECT id FROM jobs")}
    conn.close()
    assert tax_ids == {"tax_long_done"}
    assert os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_long_done"))
    assert not os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_old_done"))

    conn = sqlite3.connect(evo_db)
    evo_ids = {r[0] for r in conn.execute("SELECT id FROM jobs")}
    conn.close()
    assert evo_ids == {"evo_long_done"}
    assert os.path.exists(os.path.join(cfg["evolution"]["root"], "jobs", GUEST_A, "evo_long_done"))
    assert not os.path.exists(os.path.join(cfg["evolution"]["root"], "jobs", GUEST_A, "evo_old_done"))

    conn = sqlite3.connect(cfg["fold"]["db"])
    fold_ids = {r[0] for r in conn.execute("SELECT id FROM jobs")}
    conn.close()
    assert fold_ids == {1}
    assert os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0001"))
    assert not os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0002"))

    assert os.path.isdir(os.path.join(mroot, "dddddddddddd"))
    assert not os.path.exists(os.path.join(mroot, "eeeeeeeeeeee"))

    assert not os.path.exists(os.path.join(droot, "dock_iso_old"))
    assert os.path.isdir(os.path.join(droot, "dock_iso_fresh"))


# --------------------------------------------------------------------------- #
# Analyze identity + restart recovery
# --------------------------------------------------------------------------- #

def _load_analyze_app():
    path = ROOT / "src/web/tools" / "analyze_jobs" / "app.py"
    spec = importlib.util.spec_from_file_location("pvdb_analyze_app_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_analyze_fixture(root: Path, seq: str) -> None:
    """Create the small data contract needed by the Analyze worker.

    The production FASTA and curated JSON layers are release artifacts and are
    intentionally gitignored.  This test covers identity, ownership and restart
    recovery, so a self-contained synthetic panel keeps it deterministic without
    weakening any production-data checks.
    """
    site = root / "data" / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "DATA_VERSION").write_text("VERSION=test-fixture\n", encoding="utf-8")
    (site / "Plant_Virus_Ref.fasta").write_text(">SYN00000001\n" + seq + "\n", encoding="utf-8")
    columns = [
        "Accession", "Taxid", "Species_NCBI", "Species_ICTV", "Segment", "Length",
        "Nuc_Completeness", "VMR_Family", "VMR_Genus", "VMR_Species",
        "Species_Canonical", "Host", "Country", "Sequence_MD5", "Accession_Versioned",
    ]
    row = [
        "SYN00000001", "", "Synthetic test virus", "Synthetic test virus", "", str(len(seq)),
        "Complete", "", "", "Synthetic test virus", "Synthetic test virus",
        "Synthetic host", "", "", "SYN00000001.1",
    ]
    (site / "Plant_Virus_Ref.Info.tsv").write_text(
        "\t".join(columns) + "\n" + "\t".join(row) + "\n", encoding="utf-8"
    )
    (site / "virus_host_full.json").write_text('{"vtax": {}, "pairs": []}\n', encoding="utf-8")
    (site / "relation_evidence.json").write_text('{"viruses": {}}\n', encoding="utf-8")
    (site / "disease_layers_index.json").write_text(
        '{"virus_index": {}, "diseases": {}, "name_map": {}}\n', encoding="utf-8"
    )
    (site / "virus_regulatory_status.json").write_text('[]\n', encoding="utf-8")
    (site / "evidence.json").write_text('[]\n', encoding="utf-8")


def test_analyze_app_identity_registry_owner_and_recovery(tmp_path, monkeypatch, registry):
    rng = __import__("random").Random(11)
    seq = "".join(rng.choice("ACGT") for _ in range(320))
    fixture_root = tmp_path / "repo"
    _write_analyze_fixture(fixture_root, seq)
    monkeypatch.setenv("PVDB_ROOT", str(fixture_root))
    monkeypatch.setenv("PVDB_ANALYZE_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("PVDB_JOB_REGISTRY", str(tmp_path / "jobs.sqlite"))
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    analyze_app = _load_analyze_app()
    jobs_dir = tmp_path / "jobs"
    app = analyze_app.create_app(jobs_dir=str(jobs_dir))
    app.config["TESTING"] = True
    client = app.test_client()
    resp = client.post("/jobs", json={
        "fasta": ">tiny_guest_test\n" + seq + "\n",
        "params": {"min_len": 200, "tree_top_n": 2},
        "title": "Guest owned job",
    })
    assert resp.status_code == 202
    body = resp.get_json()
    job_id = body["job_id"]
    cookies = resp.headers.getlist("Set-Cookie")
    guest_cookie = next((c for c in cookies if c.startswith("pvdb_guest=")), "")
    assert guest_cookie, cookies
    guest = guest_cookie.split(";", 1)[0].split("=", 1)[1]
    assert pvdb_sso.GUEST_RE.match(guest)

    state_path = jobs_dir / job_id / "state.json"
    deadline = time.time() + 30
    state = {}
    while time.time() < deadline:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") in ("complete", "error"):
            break
        time.sleep(0.05)
    assert state.get("status") == "complete", state
    assert state.get("owner") == guest and state.get("user_uid") == ""

    # state.json is written just before the optional registry mirror; allow
    # that final update to become visible before asserting the mirrored meta.
    registry_deadline = time.time() + 5
    row = jobs.lookup_job(job_id)
    while time.time() < registry_deadline and (
        row is None or (row.get("meta") or {}).get("progress") != 100
    ):
        time.sleep(0.02)
        row = jobs.lookup_job(job_id)
    assert row is not None
    assert row["service"] == "analyze" and row["owner"] == guest
    assert row["user_uid"] == "" and row["public"] is False
    assert row["title"] == "Guest owned job"
    assert row["meta"].get("progress") == 100
    assert row["meta"].get("stage") == "done"

    # Account SSO submit fills user_uid.
    sso_cookie = pvdb_sso.sign_session("u_42", "u42@example.com")
    client2 = app.test_client()
    client2.set_cookie("pvdb_sso", sso_cookie)
    resp2 = client2.post("/jobs", json={
        "fasta": ">tiny_account_test\n" + seq + "\n",
        "params": {"min_len": 200, "tree_top_n": 2},
        "title": "Account owned job",
    })
    assert resp2.status_code == 202
    job2 = resp2.get_json()["job_id"]
    deadline = time.time() + 30
    while time.time() < deadline:
        st2 = json.loads((jobs_dir / job2 / "state.json").read_text(encoding="utf-8"))
        if st2.get("status") in ("complete", "error"):
            break
        time.sleep(0.05)
    assert st2["owner"] == "u_42" and st2["user_uid"] == "u_42"
    row2 = jobs.lookup_job(job2)
    assert row2["owner"] == "u_42" and row2["user_uid"] == "u_42"

    # Startup recovery: a queued/running state left by a dead process -> error.
    stuck = jobs_dir / "anl_20260101_000009_deadbeef"
    stuck.mkdir(parents=True)
    (stuck / "state.json").write_text(json.dumps({
        "job_id": stuck.name, "status": "running", "progress": 20,
        "stage": "classify", "message": "running", "title": "Stuck", "created": _iso(OLD),
        "finished": "", "params": {}, "owner": guest, "user_uid": "",
    }), encoding="utf-8")
    recovered_app = analyze_app.create_app(jobs_dir=str(jobs_dir))
    st = json.loads((stuck / "state.json").read_text(encoding="utf-8"))
    assert st["status"] == "error" and st["finished"]
    assert "restarted" in st["message"]
    recovered_app.config["TESTING"] = True
    poll = recovered_app.test_client().get("/jobs/" + stuck.name).get_json()
    assert poll["status"] == "error"


# --------------------------------------------------------------------------- #
# Similarity 7-day expiry + purge
# --------------------------------------------------------------------------- #

def test_similarity_service_expires_and_purges_rows(tmp_path):
    from agent_runtime.envelope import ToolError
    from agent_runtime.similarity import SimilarityService

    db_path = str(tmp_path / "sim.sqlite")

    class DummyApi:
        pass

    svc = SimilarityService(db_path, DummyApi(), taxablast_url="http://tax.test")
    with svc._session() as conn:
        conn.executemany(
            "INSERT INTO agent_similarity(search_id,token_id,status,result_json,"
            "created_at,updated_at,created_ts) VALUES(?,?,?,?,?,?,?)",
            [
                ("sim_done_old", "tok", "done", '{"hits":[]}', "x", "x", time.time() - 8 * 86400),
                ("sim_fail_old", "tok", "failed", "", "x", "x", time.time() - 8 * 86400),
                ("sim_done_fresh", "tok", "done", '{"hits":[]}', "x", "x", time.time() - 60),
            ])
    # Service init purges both terminal expired rows.
    svc2 = SimilarityService(db_path, DummyApi(), taxablast_url="http://tax.test")
    with svc2._session() as conn:
        left = {r[0] for r in conn.execute("SELECT search_id FROM agent_similarity")}
    assert left == {"sim_done_fresh"}

    # Expired rows read after startup are rejected and deleted lazily.
    with svc2._session() as conn:
        conn.execute(
            "INSERT INTO agent_similarity(search_id,token_id,status,created_at,updated_at,created_ts) "
            "VALUES(?,?,?,?,?,?)",
            ("sim_done_old2", "tok", "done", "x", "x", time.time() - 9 * 86400))
    with pytest.raises(ToolError) as exc:
        svc2.get("tok", "sim_done_old2")
    assert exc.value.code == "not_found" and "expired" in exc.value.message
    with svc2._session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM agent_similarity WHERE search_id=?",
                            ("sim_done_old2",)).fetchone()[0] == 0
    # Wrong token still gets plain not_found; fresh done row still readable.
    assert svc2.get("tok", "sim_done_fresh")["outcome"] == "no_hits"
    with pytest.raises(ToolError):
        svc2.get("other", "sim_done_fresh")
