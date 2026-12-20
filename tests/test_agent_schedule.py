"""Project-level queue integration tests: local data only; never dispatch external analysis."""

import json
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/tools/virus_primer"))
import agent_chat
import agent_checks
from agent_project_worker import serve
from agent_runtime.tasks import TaskStore
from agent_reviews import ReviewQueue
from agent_schedule import ScheduleError, MAX_ATTEMPTS
from agent_workspace import _owner_key, WorkspaceStore

OWNER = "g_" + "a" * 32
KEY = _owner_key(OWNER)


def client(app, owner=OWNER):
    c = app.test_client()
    c.set_cookie("pvdb_guest", owner)
    return c


@pytest.fixture
def system(tmp_path):
    docs = []
    records = {
        "papers": [
            ("101", "A", "2020", "10.1000/abc"),
            ("101", "A", "2020", "10.1000/abc"),
            ("102", "B", "2020", None),
            ("", "C", "2020", None),
            ("120", "A", "2022", ""),
        ],
        "curated": [
            ("101", "A", "2020", "https://doi.org/10.1000/ABC"),
            ("105", "B", "2020", "10.1001/q"),
        ],
    }
    for label, rows in records.items():
        with (
            closing(
                sqlite3.connect(tmp_path / ("ds_literature." + label + ".db"))
            ) as db,
            db,
        ):
            db.execute("CREATE TABLE t(pmid TEXT,journal TEXT,year TEXT,doi TEXT)")
            db.executemany("INSERT INTO t VALUES(?,?,?,?)", rows)
        docs.append(
            dict(
                endpoint="/api/v1/literature/" + label,
                pk="pmid",
                filter=["journal", "year"],
                count=len(rows),
            )
        )
    cfg = dict(
        PVDB_AGENT_TASKS_DB=str(tmp_path / "tasks.db"),
        PVDB_AGENT_WORKSPACE_DB=str(tmp_path / "db"),
        PVDB_AGENT_CHAT_LOG=str(tmp_path / "audit.jsonl"),
        PVDB_SKILLS_DIR=str(ROOT / "skills"),
    )
    app = Flask(__name__)
    app.config["TESTING"] = True
    agent_chat.register_agent_chat_routes(
        app, config=cfg, llm_factory=lambda *_: pytest.fail("no model calls")
    )
    q = app.extensions["pvdp_reviews"]
    q.beat(time.time())
    q.check_class = partial(
        agent_checks.ProjectChecks,
        root=tmp_path,
        load_catalog=lambda: dict(modules=dict(literature=dict(datasets=docs))),
    )
    pid = q.store.create_project(OWNER, "A")["id"]
    return app, q, pid, "/api/agent/projects/" + pid + "/monitor"


def schedule(q, pid, kind="citations", key=KEY, **kwargs):
    return q.schedule(key, pid, dict(action="schedule", kind=kind, **kwargs))[0]


def test_api_ownership_and_deduplication(system):
    app, q, pid, path = system
    guest = client(app)
    other = client(app, "g_" + "b" * 32)
    body = {
        "action": "schedule",
        "kind": "literature",
        "year": 2020,
        "request_id": "UI-demo-2234",
    }
    a = guest.post(path, json=body)
    assert a.status_code == 202
    jid = a.get_json()["id"]
    for payload in (body, dict(body, request_id="another-request")):
        repeat = guest.post(path, json=payload)
        assert repeat.status_code == 200 and repeat.get_json() == dict(
            ok=True, id=jid, created=False
        )
    assert guest.post(path, json=dict(body, year=2021)).status_code == 409
    assert (
        other.get(path).status_code == 404
        and other.get(path + "?job=" + jid).status_code == 404
    )
    assert other.post(path, json=dict(action="cancel", id=jid)).status_code == 404
    assert (
        guest.post(
            path, json=body, headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    second = q.store.create_project(OWNER, "B")["id"]
    second_path = path.replace(pid, second)
    assert (
        guest.post(second_path, json=dict(action="cancel", id=jid)).status_code == 404
    )
    q.store.create_project("g_" + "b" * 32, "Private")
    info = guest.get(path).get_json()["schedule"]
    assert (
        len(info["projects"]) == 2
        and "Private" not in str(info)
        and info["worker"]["online"]
    )
    assert info["jobs"][0]["state"] == "queued" and "owner" not in info["jobs"][0]
    assert guest.post(path, json={"action": "cancel", "id": jid}).status_code == 200
    assert guest.post(path, json={"action": "retry", "id": jid}).status_code == 200
    q.execute(q.claim())
    detail = guest.get(path + "?job=" + jid).get_json()["job"]
    assert detail["state"] == "done"
    assert detail["progress"] == 100 and detail["events"][-1]["event"] == "done"
    assert guest.post(path, json=body).get_json()["created"] is False
    assert guest.post(path, json=dict(action="retry", id=jid)).status_code == 409
    assert guest.get(path + "?mode=active").get_json()["schedule"]["jobs"] == []
    assert (
        guest.get(path + "?mode=closed").get_json()["schedule"]["jobs"][0]["id"] == jid
    )
    assert guest.get(path + "?mode=issues").get_json()["schedule"]["jobs"] == []
    assert guest.get(path + "?mode=invalid").status_code == 400
    assert guest.get(path + "?offset=-1").status_code == 400


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(kind="external"),
        dict(kind="sequence"),
        dict(kind="project", url="http://invalid"),
        dict(kind="project", tool="unregistered"),
        dict(kind="versions", year=2020),
        dict(kind="literature", year=True),
        dict(kind="literature", year=2150),
        dict(kind="literature", priority="high"),
        dict(kind="citations", priority=3),
        dict(kind="project", at=1),
        dict(kind="project", at=9999999999),
        dict(kind="replay", filters={"journal": "x"}),
        dict(kind="literature", request_id=[]),
    ],
)
def test_fixed_job_contract(system, kwargs):
    app, q, _, path = system
    assert (
        client(app).post(path, json=dict(action="schedule", **kwargs)).status_code
        == 400
    )
    assert q.claim() is None


def test_literature_scope_and_missing(system):
    _, q, pid, _ = system
    for year in [2020, 2019]:
        jid = schedule(q, pid, "literature", year=year)
        q.execute(q.claim())
        r = q.detail(KEY, pid, jid)["report"]["sections"]["literature"]
        if year == 2020:
            assert (r["shared"], r["left_only"], r["right_only"], r["union"]) == (
                1,
                1,
                1,
                3,
            )
            assert r["coverage_pct"] == 50 and r["coverage_denominator"] == 2
            left = r["results"][0]
            assert (
                left["selected"],
                left["distinct"],
                left["duplicates"],
                left["missing"],
                left["completeness_pct"],
            ) == (4, 2, 1, 1, 75)
        else:
            assert r["coverage_pct"] is None and r["results"][0]["valid_pct"] is None


def test_project_snapshot_replay_and_local_citations(system):
    _, q, pid, _ = system
    cid = q.store.create_conversation(OWNER, pid)["id"]
    cid2 = q.store.create_conversation(OWNER, pid)["id"]
    old = dict(
        recipe=dict(
            rule="trim-v1",
            dataset="literature.papers",
            keys=["pmid"],
            filters={"year": "2020"},
        )
    )
    base = q.check_class(
        q.store, dict(owner=KEY, project=pid), lambda *_: None
    ).compute(old["recipe"])

    def add(baseline):
        meta = {
            "presentation": [
                dict(
                    type="table",
                    tool="pvdp_dictionary",
                    dataset="literature.papers",
                    reference=old,
                    rows=[baseline],
                )
            ]
        }
        q.store.append_message(
            OWNER,
            cid,
            "assistant",
            "<think>PMID: 666</think> PMID:101 doi:10.1000/abc.",
            meta,
        )

    add(base["results"][0])
    add(dict(base["results"][0], cache_version="old"))
    add(dict(base["results"][0], selected=2))
    q.store.append_message(OWNER, cid, "user", "PMID:888")
    q.store.append_message(
        OWNER, cid2, "assistant", "PMID:105; PMID:109. https://doi.org/10.1001/q"
    )
    other = q.store.create_project(OWNER, "Not this project")["id"]
    other_cid = q.store.create_conversation(OWNER, other)["id"]
    q.store.append_message(OWNER, other_cid, "assistant", "PMID:900")
    with closing(q.store._connect()) as db, db:
        db.execute(
            "CREATE TABLE agent_artifacts(id,owner_key,project_id,version,deleted,snapshot,created)"
        )
        db.executemany(
            "INSERT INTO agent_artifacts VALUES(?,?,?,?,?,?,?)",
            [
                (
                    "1",
                    KEY,
                    pid,
                    1,
                    0,
                    json.dumps(
                        {"literature.papers": base["results"][0]["cache_version"]}
                    ),
                    1,
                ),
                ("2", KEY, pid, 2, 0, json.dumps({"literature.papers": "old"}), 1),
                ("3", KEY, pid, 3, 0, "", 1),
                ("4", KEY, pid, 4, 1, "", 1),
                ("5", "other", pid, 1, 0, "", 1),
            ],
        )
    jid = schedule(q, pid, "project", year=2020)
    q.execute(q.claim())
    v = q.detail(KEY, pid, jid)
    assert v["state"] == "partial" and v["report"]["incomplete"] == ["versions"]
    assert v["finding"] == "counts_changed"
    sections = v["report"]["sections"]
    c = sections["citations"]
    r = sections["replay"]
    a = sections["versions"]
    assert (
        c["answers"],
        c["pmids"],
        c["matched_pmids"],
        c["matched_dois"],
        c["unresolved_pmids"],
    ) == (
        4,
        3,
        2,
        2,
        ["109"],
    )
    assert (r["baselines"], r["unchanged"], r["changed"], r["version_only"]) == (
        3,
        1,
        1,
        1,
    )
    assert (a["files"], a["changed"], a["unchanged"], a["unavailable"]) == (3, 1, 1, 1)
    assert "user" not in str(sections) and "PMID:900" not in str(sections)
    with closing(q.store._connect()) as db:
        assert db.execute(
            "SELECT snapshot FROM agent_artifacts WHERE id='2'"
        ).fetchone()[0] == json.dumps({"literature.papers": "old"})


def test_bibliographic_findings_are_not_job_failures(system):
    app, q, pid, path = system
    guest = client(app)
    cid = q.store.create_conversation(OWNER, pid)["id"]
    q.store.append_message(
        OWNER,
        cid,
        "assistant",
        "该文PMID：101，**PMID:** 43210. 文献 https://doi.org/10.1000/abc). <think>PMID:77</think>",
    )
    jid = schedule(q, pid)
    q.execute(q.claim())
    item = q.detail(KEY, pid, jid)
    assert item["state"] == "done" and item["finding"] == "missing_ids"
    ids = item["report"]["sections"]["citations"]
    assert (
        ids["pmids"] == 2
        and ids["matched_dois"] == 1
        and ids["unresolved_pmids"] == ["43210"]
    )
    jid_empty = schedule(q, pid, "replay")
    q.execute(q.claim())
    assert q.detail(KEY, pid, jid_empty)["finding"] == "no_input"
    overview = guest.get(path + "?view=queue&mode=issues").get_json()["schedule"]
    assert len(overview["jobs"]) == 1 and overview["jobs"][0]["id"] == jid
    assert (
        overview["projects"][0]["issues"] == 1 and overview["projects"][0]["done"] == 2
    )
    assert (
        len(guest.get(path + "?view=queue&mode=done").get_json()["schedule"]["jobs"])
        == 2
    )


def test_summary_scope_and_worker_offline(system):
    app, q, pid, path = system
    other = q.store.create_project("other", "foreign")["id"]
    schedule(q, other, key=_owner_key("other"))
    second = q.store.create_project(OWNER, "second")["id"]
    q.change(KEY, pid, {"action": "pause"})
    schedule(q, pid)
    schedule(q, second)
    api = client(app)
    url = path + "?view=summary"
    info = api.get(url)
    assert info.headers["Cache-Control"] == "no-store"
    assert info.get_json() == dict(
        ok=True, summary=dict(pending=2, running=0, online=True)
    )
    with closing(q.store._connect()) as db, db:
        db.execute("UPDATE pvdp_worker SET seen=0")
    assert not api.get(url).get_json()["summary"]["online"]
    q.wake()
    assert q.thread is None
    q.beat(time.time())
    q.claim()
    q.claim()
    assert api.get(url).get_json()["summary"] == dict(pending=2, running=1, online=True)
    for mode, project in [("queued", pid), ("running", second)]:
        items = api.get(path + "?view=queue&all=1&mode=" + mode).get_json()["schedule"][
            "jobs"
        ]
        assert [i["project"] for i in items] == [project]


def test_automatic_review_capacity_notice_is_recoverable(system):
    import agent_reviews

    app, q, pid, path = system
    guest = client(app)
    cid = q.store.create_conversation(OWNER, pid)["id"]
    guest.post(path, json=dict(action="auto", enabled=True))
    # Use the same hook as chat persistence. Mark a skipped candidate rather than
    # assuming that enabling auto-review ensures every request is delivered.
    secondary = Flask("review-notice")
    persisted = agent_reviews.install(
        secondary, q.store, q.tasks_db, lambda: (OWNER, None), None
    )
    ids = [schedule(q, pid, "literature", year=y) for y in range(2000, 2012)]
    meta = dict(
        provider_kind="server",
        stopped="final",
        presentation=[
            dict(type="table", dataset="literature.papers", rows=[dict(pmid="101")])
        ],
    )
    mid = q.store.append_message(
        OWNER, cid, "assistant", "Saved public evidence", meta
    )["id"]
    persisted(OWNER, pid, mid)
    data = guest.get(path + "?view=answers").get_json()
    assert (
        data["missed"] == 1 and data["candidates"][0]["missed"] and not data["reviews"]
    )
    assert guest.post(path, json=dict(action="cancel", id=ids[0])).status_code == 200
    assert guest.post(path, json=dict(action="review", message=mid)).status_code == 202
    assert guest.get(path + "?view=answers").get_json()["missed"] == 0
    later = q.store.append_message(
        OWNER, cid, "assistant", "Another saved answer", meta
    )["id"]
    persisted(OWNER, pid, later)
    assert guest.get(path).get_json()["missed"] == 1
    q.store.delete_conversation(OWNER, cid)
    assert guest.get(path).get_json()["missed"] == 0


def test_project_timeout_is_not_hidden_by_partial_report(system, monkeypatch):
    import agent_schedule

    _, q, pid, _ = system
    jid = schedule(q, pid, "project", year=2020)
    item = q.claim()
    item["_start"] -= agent_schedule.JOB_TIMEOUT + 10
    q.execute(item)
    d = q.detail(KEY, pid, jid)
    assert (
        d["state"] == "queued" and d["reason"] == "timeout" and d["phase"] == "backoff"
    )
    q.change(KEY, pid, dict(action="reschedule", id=jid, at=0))
    assert q.detail(KEY, pid, jid)["phase"] == "queued"
    q.execute(q.claim())
    assert q.detail(KEY, pid, jid)["state"] == "done"


def test_inconsistent_catalog_never_publishes_counts(system):
    _, q, pid, _ = system
    q.check_class.keywords["load_catalog"]()["modules"]["literature"]["datasets"][0][
        "count"
    ] = 1234567
    jid = schedule(q, pid, "literature", year=2020)
    q.execute(q.claim())
    r = q.detail(KEY, pid, jid)
    assert (
        r["state"] == "queued"
        and r["reason"] == "source_unavailable"
        and not r["report"]
    )


def test_claim_races_pause_priority_and_stale_writes(system):
    app, q, pid, path = system
    c = client(app)
    assert c.post(path, json={"action": "pause"}).status_code == 200
    first = schedule(q, pid, "citations", priority=0)
    urgent = schedule(q, pid, "versions", priority=2, at=int(time.time() + 600))
    assert q.claim() is None and not q.waiting()
    assert (
        c.post(path, json={"action": "reschedule", "at": 0, "id": urgent}).status_code
        == 200
    )
    assert c.post(path, json={"action": "resume"}).status_code == 200
    assert q.waiting()
    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = list(pool.map(lambda _: q.claim(), range(6)))
    assert sum(bool(r) for r in claims) == 1
    running = next(job for job in claims if job)
    assert running["id"] == urgent
    assert (
        c.post(path, json=dict(action="reschedule", id=urgent, priority=0)).status_code
        == 409
    )
    assert q.claim() is None
    assert c.post(path, json=dict(action="cancel", id=urgent)).status_code == 200
    assert c.post(path, json=dict(action="retry", id=urgent)).status_code == 200
    replacement = q.claim()
    assert replacement["id"] == urgent and not q.write(running, "done", {"stale": 1})
    q.execute(replacement)
    assert q.detail(KEY, pid, urgent)["state"] == "done"
    assert q.claim()["id"] == first


def test_job_lifetime_follows_project(system):
    _, q, pid, _ = system
    jid = schedule(q, pid)
    job = q.claim()
    q.change(KEY, pid, dict(action="pause"))
    q.store.delete_project(OWNER, pid)
    assert not q.write(job, "done", {})
    with closing(q.store._connect()) as db:
        assert not db.execute(
            "SELECT id FROM pvdp_dispatch WHERE id=?", (jid,)
        ).fetchone()
        assert not db.execute(
            "SELECT id FROM pvdp_dispatch_events WHERE job=?", (jid,)
        ).fetchone()
        assert not db.execute("SELECT project FROM pvdp_paused").fetchone()
    with pytest.raises(ScheduleError):
        schedule(q, pid)


def test_concurrency_limit_and_owner_fairness(system):
    _, q, pid, _ = system
    a2 = q.store.create_project(OWNER, "A2")["id"]
    b1 = q.store.create_project("guest2", "B1")["id"]
    schedule(q, pid)
    one = q.claim()
    assert one
    a = schedule(q, a2, priority=2)
    b = schedule(q, b1, key=_owner_key("guest2"), priority=0)
    two = q.claim()
    assert two["id"] == b
    assert q.claim() is None
    q.execute(one)
    assert q.claim()["id"] == a


def test_transient_backoff_and_attempt_limit(system):
    _, q, pid, _ = system
    jid = schedule(q, pid, "literature")

    def broken(*args, **kwargs):
        raise OSError("private/path")

    q.check_class = broken
    for attempt in range(1, MAX_ATTEMPTS + 1):
        job = q.claim()
        assert job
        q.execute(job)
        row = q.detail(KEY, pid, jid)
        assert row["attempts"] == attempt and "private" not in str(row)
        if attempt < MAX_ATTEMPTS:
            assert (
                row["state"] == "queued"
                and row["ready_at"] > time.time()
                and q.claim() is None
            )
            q.change(KEY, pid, dict(action="reschedule", at=0, id=jid))
    assert (
        row["state"] == "failed"
        and row["reason"] == "source_unavailable"
        and not q.waiting()
    )
    with pytest.raises(ScheduleError):
        q.change(KEY, pid, dict(action="retry", id=jid))


def test_orphaned_job_recovered_after_restart_without_browser(system):
    _, q, pid, _ = system
    jid = schedule(q, pid, at=int(time.time()) + 600)
    assert q.claim() is None
    with closing(q.store._connect()) as db, db:
        db.execute("UPDATE pvdp_project_checks SET ready_at=0")
    orphan = q.claim()
    assert orphan
    with closing(q.store._connect()) as db, db:
        db.execute("UPDATE pvdp_project_checks SET updated=0")
    restarted = ReviewQueue(q.store, q.tasks_db, q.factory)
    stop = threading.Event()
    thread = threading.Thread(target=serve, args=(restarted, stop, 0.02))
    thread.start()
    try:
        for _ in range(150):
            d = q.detail(KEY, pid, jid)
            if d["state"] == "done":
                break
            stop.wait(0.02)
        assert (
            d["state"] == "done"
            and d["attempts"] == 2
            and not q.write(orphan, "failed", {})
        )
        assert "lease_expired" in [e["event"] for e in d["events"]]
    finally:
        stop.set()
        thread.join(3)
    assert not thread.is_alive()


def test_non_destructive_migration(tmp_path):
    store = WorkspaceStore(tmp_path / "workspace.db")
    p = store.create_project(OWNER)
    cid = store.create_conversation(OWNER, p["id"])["id"]
    mid = store.append_message(OWNER, cid, "assistant", "test")["id"]
    with closing(store._connect()) as db, db:
        db.execute("""CREATE TABLE pvdp_reviews(id TEXT PRIMARY KEY, owner TEXT NOT NULL, project TEXT NOT NULL,
            message INTEGER UNIQUE NOT NULL,state TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,
            attempts INTEGER DEFAULT 0,report TEXT DEFAULT '{}')""")
        db.execute(
            "INSERT INTO pvdp_reviews VALUES(?,?,?,?,?,?,?,?,?)",
            ("r", KEY, p["id"], mid, "done", 20, 23, 1, '{"decision":"supported"}'),
        )
    for _ in range(2):
        queue = ReviewQueue(store, tmp_path / "tasks.db", None)
        detail = queue.detail(KEY, p["id"], "r")
        assert detail["finished"] == 23 and detail["report"]["decision"] == "supported"
        assert detail["progress"] == 100 and detail["kind"] == "review"


def test_page_through_finished_jobs(system):
    app, q, pid, path = system
    for _ in range(17):
        schedule(q, pid)
        q.execute(q.claim())
    api = client(app)
    a = api.get(path).get_json()["schedule"]
    b = api.get(path + "?offset=15").get_json()["schedule"]
    assert (
        a["more"]
        and not b["more"]
        and len({j["id"] for j in a["jobs"] + b["jobs"]}) == 17
    )


def test_analysis_scope_uses_only_this_owner_and_status_fields(system):
    app, q, pid, path = system
    guest = client(app)
    other = "g_" + "b" * 32
    second = q.store.create_project(OWNER, "Other owned project")["id"]
    foreign = q.store.create_project(other, "Not my project")["id"]
    tasks = TaskStore(str(q.tasks_db))
    private = "omitted-test-value"
    live, _ = tasks.submit(OWNER, private, input={"description": private})
    not_visible, _ = tasks.submit(other, private)
    tasks.update(
        OWNER,
        live["task_id"],
        status="working",
        progress=58,
        stage="review",
        message=private,
    )
    tasks.update(other, not_visible["task_id"], progress=92, stage=private)

    def link(owner, project, task_id, status):
        cid = q.store.create_conversation(owner, project)["id"]
        card = dict(
            type="task",
            task_id=task_id,
            status=status,
            message=private,
            deliverables=[private],
        )
        q.store.append_message(
            owner, cid, "assistant", private, dict(presentation=[card])
        )

    link(OWNER, pid, live["task_id"], "queued")
    link(OWNER, pid, live["task_id"], "working")
    link(OWNER, second, "no-backend", "done")
    link(OWNER, second, not_visible["task_id"], "saved")
    link(other, foreign, "not-visible", private)
    one = guest.get(path + "?view=tasks")
    assert one.headers["Cache-Control"] == "no-store"
    items = one.get_json()["tasks"]
    assert len(items) == 1 and items[0]["live"] and items[0]["occurrences"] == 2
    assert items[0]["progress"] == 58 and items[0]["stage"] == "review"
    group = guest.get(path + "?view=tasks&all=1").get_json()
    assert (
        private not in str(group)
        and "not-visible" not in str(group)
        and foreign not in str(group)
    )
    assert len(group["tasks"]) == 3 and sum(r["live"] for r in group["tasks"]) == 1
    assert all(
        "instructions" not in r and "input" not in r and "token_id" not in r
        for r in group["tasks"]
    )
    snapshot = next(r for r in group["tasks"] if r["task_id"] == not_visible["task_id"])
    assert (
        not snapshot["live"]
        and snapshot["status"] == "saved"
        and "stage" not in snapshot
    )
    assert client(app, other).get(path + "?view=tasks&all=1").status_code == 404
    assert guest.get(path + "?view=queue&all=1").get_json()["tasks"] == []
    q.store.delete_project(OWNER, second)
    assert len(guest.get(path + "?view=tasks&all=1").get_json()["tasks"]) == 1


def test_monitor_browser_and_real_routes(system):
    """Real Flask routes, real SQLite, real JS in Chromium: no model or production access."""
    pw = pytest.importorskip("playwright.sync_api")
    app, queue, pid, _ = system
    api = client(app)
    site = ROOT / "src/web/site"
    second = queue.store.create_project(OWNER, "B - a longer project title for mobile")[
        "id"
    ]
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("No browser installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("dialog", lambda d: d.accept())

        def serve_page(route):
            req = route.request
            path = req.url.split("test.invalid", 1)[1]
            if "/api/agent/" in path:
                res = api.open(
                    path,
                    method=req.method,
                    json=req.post_data_json if req.method == "POST" else None,
                )
                route.fulfill(status=res.status_code, json=res.get_json())
            else:
                route.fulfill(content_type="text/html", body="<main></main>")

        page.route("**/*", serve_page)
        page.goto("https://test.invalid/agent/")
        page.add_style_tag(path=site / "agent/agent.css")
        js = (
            (site / "agent/agent.js")
            .read_text(encoding="utf8")
            .split("  if (document.readyState")[0]
        )
        page.evaluate(
            js
            + """window.start=function(pid){state.projectId=pid;state.projects=[{id:pid,title:'A'}];projectMonitor();};})();"""
        )

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        def fits():
            assert page.locator("dialog[open]").last.evaluate(
                "d=>d.scrollWidth<=d.clientWidth"
            )
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")

        # A slow client clock must not turn immediate runs into past-due scheduled jobs.
        page.evaluate(
            "window.realClock=Date.now; Date.now=()=>window.realClock()-180000"
        )
        page.evaluate("pid=>start(pid)", pid)
        page.get_by_text("Worker online").wait_for()
        fits()
        click("Pause project")
        page.get_by_text("Resume project", exact=True).wait_for()
        click("+ New check")
        page.get_by_label("Check type").select_option("literature")
        page.get_by_label("Publication year").fill("2020")
        page.get_by_label("Start", exact=True).select_option("later")
        page.get_by_label("Priority", exact=True).select_option("2")
        fits()
        click("Queue check")
        page.locator(".pv-q-row[data-state=queued]").wait_for()
        fits()
        click("Adjust")
        assert page.get_by_label("Start", exact=True).input_value() == "later"
        with closing(queue.store._connect()) as db:
            instant = db.execute("SELECT ready_at FROM pvdp_project_checks").fetchone()[
                0
            ]
        assert instant > time.time() + 450
        page.get_by_label("Priority", exact=True).select_option("1")
        click("Save changes")
        page.locator(".pv-q-form").wait_for(state="detached")
        with closing(queue.store._connect()) as db:
            scheduled = db.execute(
                "SELECT ready_at,priority FROM pvdp_project_checks"
            ).fetchone()
            assert tuple(scheduled) == (instant, 1)
        click("Adjust")
        page.get_by_label("Priority", exact=True).select_option("2")
        page.get_by_label("Start", exact=True).select_option("now")
        click("Save changes")
        page.locator(".pv-q-form").wait_for(state="detached")
        page.get_by_text("Submitted: 1", exact=True).wait_for()
        page.get_by_text("High priority", exact=False).wait_for()
        click("Adjust")
        assert page.get_by_label("Start", exact=True).input_value() == "now"
        page.keyboard.press("Escape")
        click("Resume project")
        page.get_by_text("Pause project", exact=True).wait_for()
        item = queue.claim()
        assert item and item["priority"] == 2 and item["year"] == 2020
        queue.execute(item)
        click("Refresh")
        page.locator(".pv-q-row[data-state=done]").wait_for()
        page.locator(".pv-q-meters [data-state=done]").click()
        assert page.get_by_label("Filter status").input_value() == "done"
        page.locator(".pv-q-meters [data-state=done][aria-pressed=true]").click()
        assert page.get_by_label("Filter status").input_value() == "all"
        click("Details")
        page.get_by_text("1 / 2 = 50.00%", exact=False).wait_for()
        fits()
        with page.expect_download() as download:
            click("Download JSON")
        saved = json.loads(download.value.path().read_text(encoding="utf8"))
        assert saved["report"]["sections"]["literature"]["shared"] == 1
        assert any(e["event"] == "reschedule" for e in saved["events"])
        page.keyboard.press("Escape")
        click("+ New check")
        page.get_by_label("Check type").select_option("citations")
        page.get_by_label("B - a longer project title", exact=False).check()
        click("Queue check")
        page.get_by_text("Submitted: 2", exact=True).wait_for()
        assert page.get_by_label("Queue scope").input_value() == "all"
        page.get_by_label("Filter status").select_option("active")
        page.wait_for_function("document.querySelectorAll('.pv-q-row').length===2")
        page.locator(".pv-q-actions").first.get_by_text("Cancel").click()
        page.wait_for_function("document.querySelectorAll('.pv-q-row').length===1")
        page.get_by_label("Filter status").select_option("closed")
        click("Retry")
        page.wait_for_function(
            "!document.querySelector('.pv-q-row[data-state=cancelled]')"
        )
        page.get_by_label("Queue scope").select_option("one")
        page.get_by_label("Project to inspect").select_option(second)
        page.get_by_label("Filter status").select_option("active")
        page.locator(".pv-q-row[data-state=queued]").wait_for()
        page.set_viewport_size({"width": 1366, "height": 900})
        fits()
        click("Answer reviews")
        page.get_by_text("No reviews yet").wait_for()
        click("Analysis status")
        page.get_by_text("No linked tasks").wait_for()
        task_store = TaskStore(str(queue.tasks_db))
        live, _ = task_store.submit(OWNER, "do-not-export")
        task_store.update(
            OWNER, live["task_id"], progress=14, stage="test", status="working"
        )
        cid = queue.store.create_conversation(OWNER, pid, title="=safe")["id"]
        queue.store.append_message(
            OWNER,
            cid,
            "assistant",
            "do-not-export",
            dict(
                presentation=[
                    dict(type="task", task_id=live["task_id"], status="queued"),
                    dict(type="task", task_id="saved-record", status="completed"),
                ]
            ),
        )
        page.get_by_label("Analysis scope").select_option("all")
        page.get_by_text("Showing 2 / 2", exact=True).wait_for()
        page.get_by_label("Status source").select_option("live")
        page.get_by_text("Showing 1 / 2", exact=True).wait_for()
        with page.expect_download() as download:
            click("Download TSV")
        tsv = download.value.path().read_text(encoding="utf8")
        assert live["task_id"] in tsv and "working" in tsv and "'=safe" in tsv
        assert "saved-record" not in tsv and "do-not-export" not in tsv
        page.get_by_label("Status source").select_option("saved")
        page.get_by_role("searchbox").fill("absent")
        page.get_by_text("Showing 0 / 2", exact=True).wait_for()
        page.get_by_role("searchbox").fill("saved-record")
        page.get_by_text("Showing 1 / 2", exact=True).wait_for()
        page.set_viewport_size({"width": 360, "height": 780})
        fits()
        click("Task queue")
        fits()
        page.keyboard.press("Escape")
        assert not errors
        browser.close()
