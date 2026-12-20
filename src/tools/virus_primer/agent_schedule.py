"""Persistent scheduler for PVDP evidence and bibliographic checks only.

Two data tables share one dispatch view. The original answer review rows stay
intact, including the unique message constraint and the conversation TTL.
"""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import closing

from agent_checks import KINDS, ProjectChecks

MAX_ATTEMPTS = 3
PARALLEL = 2
LEASE_SECONDS = 150
HEARTBEAT_LIMIT = 20
JOB_TIMEOUT = 120
QUEUE_LIMIT = 40
MAX_DELAY = 7 * 86400
DONE = ("done", "partial", "failed", "cancelled")
COLUMNS = {
    "ready_at": "REAL NOT NULL DEFAULT 0",
    "priority": "INTEGER NOT NULL DEFAULT 1",
    "started": "REAL",
    "finished": "REAL",
    "progress": "INTEGER NOT NULL DEFAULT 0",
    "phase": "TEXT NOT NULL DEFAULT 'queued'",
    "reason": "TEXT NOT NULL DEFAULT ''",
    "finding": "TEXT NOT NULL DEFAULT ''",
}


class ScheduleError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Superseded(Exception):
    """Project removed, job cancelled, or another attempt now owns the lease."""


def ready_time(value, now):
    if value is None or (type(value) is int and value == 0):
        return now
    if type(value) is not int or value < now - 60 or value > now + MAX_DELAY:
        raise ScheduleError("Start time must be within the next 7 days")
    return max(now, value)


def priority(value):
    if type(value) is not int or value not in (0, 1, 2):
        raise ScheduleError("Invalid priority")
    return value


def table_for(kind):
    if kind == "review":
        return "pvdp_reviews"
    if kind in KINDS:
        return "pvdp_project_checks"
    raise ScheduleError("Unsupported project check")


def result_note(kind, report):
    """A finished check can still need attention; empty input is never a clean verdict."""
    if kind == "review":
        verdict = report.get("decision")
        return verdict if verdict in ("conflict", "insufficient") else ""
    sections = report.get("sections", {})
    replay = sections.get("replay", {})
    versions = sections.get("versions", {})
    citations = sections.get("citations", {})
    if replay.get("changed"):
        return "counts_changed"
    if versions.get("changed") or replay.get("version_only"):
        return "source_changed"
    if citations.get("unresolved_dois") or citations.get("unresolved_pmids"):
        return "missing_ids"
    if kind == "replay" and not replay.get("baselines"):
        return "no_input"
    if kind == "versions" and not versions.get("files"):
        return "no_input"
    if kind == "citations" and not citations.get("with_ids"):
        return "no_input"
    return ""


def migrate(db):
    # START IMMEDIATE serializes migration when several WSGI workers start together.
    db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE IF NOT EXISTS pvdp_project_checks(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL,
        year INTEGER, state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
        attempts INTEGER DEFAULT 0, report TEXT DEFAULT '{}', request_id TEXT,
        UNIQUE(owner,project,request_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS pvdp_dispatch_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, stamp REAL NOT NULL,
        event TEXT NOT NULL, attempt INTEGER NOT NULL, detail TEXT NOT NULL)""")
    db.execute(
        "CREATE INDEX IF NOT EXISTS pvdp_dispatch_log ON pvdp_dispatch_events(job,id)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS pvdp_paused(owner TEXT NOT NULL,project TEXT PRIMARY KEY)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS pvdp_worker(id INTEGER PRIMARY KEY,seen REAL NOT NULL,since REAL NOT NULL)"
    )
    db.execute("""CREATE TABLE IF NOT EXISTS pvdp_review_missed(
           message INTEGER PRIMARY KEY, owner TEXT NOT NULL, project TEXT NOT NULL, stamp REAL NOT NULL)""")
    db.execute(
        "CREATE INDEX IF NOT EXISTS pvdp_missed_project ON pvdp_review_missed(owner,project)"
    )
    db.execute("""CREATE TRIGGER IF NOT EXISTS pvdp_clear_missed AFTER DELETE ON agent_messages BEGIN
           DELETE FROM pvdp_review_missed WHERE message=OLD.id; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS pvdp_claim_missed AFTER INSERT ON pvdp_reviews BEGIN
           DELETE FROM pvdp_review_missed WHERE message=NEW.message; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS pvdp_clear_dispatch AFTER DELETE ON agent_projects BEGIN
        DELETE FROM pvdp_paused WHERE owner=OLD.owner_key AND project=OLD.id;
        DELETE FROM pvdp_project_checks WHERE owner=OLD.owner_key AND project=OLD.id; END""")
    for name in ("pvdp_project_checks", "pvdp_reviews"):
        cols = {r[1] for r in db.execute("PRAGMA table_info(" + name + ")")}
        for k, ddl in COLUMNS.items():
            if k not in cols:
                db.execute("ALTER TABLE " + name + " ADD COLUMN " + k + " " + ddl)
        db.execute(
            "CREATE INDEX IF NOT EXISTS "
            + name
            + "_dispatch ON "
            + name
            + "(state,ready_at,project)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS "
            + name
            + "_history ON "
            + name
            + "(owner,project,updated)"
        )
        db.execute(
            "CREATE TRIGGER IF NOT EXISTS "
            + name
            + "_events AFTER DELETE ON "
            + name
            + " BEGIN DELETE FROM pvdp_dispatch_events WHERE job=OLD.id; END"
        )
    view = {r[1] for r in db.execute("PRAGMA table_info(pvdp_dispatch)")}
    if view and "finding" not in view:
        db.execute("DROP VIEW pvdp_dispatch")
    db.execute("""CREATE VIEW IF NOT EXISTS pvdp_dispatch AS
        SELECT id,owner,project,'review' AS kind,message,NULL AS year,state,created,updated,attempts,
               ready_at,priority,started,finished,progress,phase,reason,finding FROM pvdp_reviews
        UNION ALL
        SELECT id,owner,project,kind,NULL AS message,year,state,created,updated,attempts,
               ready_at,priority,started,finished,progress,phase,reason,finding FROM pvdp_project_checks""")
    # Only update pre-migration rows, preserving the saved reviews themselves.
    for row in db.execute(
        "SELECT id,report FROM pvdp_reviews WHERE ready_at=0 AND state='done'"
    ).fetchall():
        try:
            note = result_note("review", json.loads(row["report"]))
        except (ValueError, TypeError, AttributeError):
            note = "insufficient"
        if note:
            db.execute(
                "UPDATE pvdp_reviews SET finding=? WHERE id=?", (note, row["id"])
            )
    db.execute("""UPDATE pvdp_reviews SET ready_at=created,phase=state,
        progress=CASE WHEN state='done' THEN 100 ELSE progress END,
        finished=CASE WHEN state IN ('done','partial','failed','cancelled') THEN updated END
        WHERE ready_at=0""")


def record(db, jid, event, attempt, detail=""):
    db.execute(
        "INSERT INTO pvdp_dispatch_events(job,stamp,event,attempt,detail) VALUES(?,?,?,?,?)",
        (jid, time.time(), event, attempt, detail),
    )


def visible(db, key, pid):
    return (
        db.execute(
            "SELECT 1 FROM agent_projects WHERE owner_key=? AND id=? AND archived=0",
            (key, pid),
        ).fetchone()
        is not None
    )


def paused(db, key, pid):
    return (
        db.execute(
            "SELECT 1 FROM pvdp_paused WHERE owner=? AND project=?", (key, pid)
        ).fetchone()
        is not None
    )


def health(db):
    h = db.execute("SELECT seen,since FROM pvdp_worker WHERE id=1").fetchone()
    return dict(
        online=bool(h and time.time() - h["seen"] <= HEARTBEAT_LIMIT),
        seen=h["seen"] if h else None,
        since=h["since"] if h else None,
        slots=PARALLEL,
    )


def job_item(row):
    return {
        k: v for k, v in dict(row).items() if k not in ("owner", "report", "request_id")
    }


def check_id(jid):
    if not isinstance(jid, str) or not jid or len(jid) > 64:
        raise ScheduleError("Invalid task id")


def fetch_job(db, key, pid, jid):
    check_id(jid)
    row = db.execute(
        "SELECT * FROM pvdp_dispatch WHERE id=? AND owner=? AND project=?",
        (jid, key, pid),
    ).fetchone()
    if not row:
        raise ScheduleError("Job not found", 404)
    return row


class ProjectSchedule:
    """Shared state machine. A write is accepted only for the current attempt."""

    def _init_schedule(self):
        self.check_class = ProjectChecks
        with closing(self.store._connect()) as db, db:
            migrate(db)

    @staticmethod
    def capacity(db, key, review=False, retry=False):
        now = time.time()
        if (
            review
            and not retry
            and db.execute(
                "SELECT count(*) FROM pvdp_reviews WHERE owner=? AND created>?",
                (key, now - 3600),
            ).fetchone()[0]
            >= 12
        ):
            raise ScheduleError("每小时最多审查 12 条回答", 429)
        if (
            not review
            and not retry
            and db.execute(
                "SELECT count(*) FROM pvdp_project_checks WHERE owner=? AND created>?",
                (key, now - 3600),
            ).fetchone()[0]
            >= 40
        ):
            raise ScheduleError("每小时最多提交 40 项检查", 429)
        if (
            db.execute(
                "SELECT count(*) FROM pvdp_dispatch WHERE owner=? AND state IN ('queued','running')",
                (key,),
            ).fetchone()[0]
            >= 12
        ):
            raise ScheduleError("每个账号最多同时保留 12 个待办或运行任务", 429)
        if (
            db.execute(
                "SELECT count(*) FROM pvdp_dispatch WHERE state IN ('queued','running')"
            ).fetchone()[0]
            >= QUEUE_LIMIT
        ):
            raise ScheduleError("队列繁忙，请稍后重试", 429)

    def schedule(self, key, pid, body):
        if set(body) - {"action", "kind", "year", "at", "priority", "request_id"}:
            raise ScheduleError("Unexpected parameters")
        kind = body.get("kind")
        year = body.get("year")
        token = body.get("request_id")
        if kind not in KINDS:
            raise ScheduleError("Unsupported project check")
        if year is not None and (
            type(year) is not int
            or not 1800 <= year <= 2100
            or kind not in ("literature", "project")
        ):
            raise ScheduleError("Invalid publication year")
        if token is not None and (
            not isinstance(token, str) or not 8 <= len(token) <= 80
        ):
            raise ScheduleError("Invalid request identifier")
        now = time.time()
        p = priority(body.get("priority", 1))
        with closing(self.store._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not visible(db, key, pid):
                raise ScheduleError("Project unavailable", 404)
            if token:
                row = db.execute(
                    "SELECT * FROM pvdp_project_checks WHERE owner=? AND project=? AND request_id=?",
                    (key, pid, token),
                ).fetchone()
                if row:
                    if (row["kind"], row["year"]) != (kind, year):
                        raise ScheduleError("Request identifier already used", 409)
                    return row["id"], False
            when = ready_time(body.get("at"), now)
            active = db.execute(
                """SELECT id FROM pvdp_project_checks WHERE owner=? AND project=? AND kind=?
                AND year IS ? AND state IN ('queued','running')""",
                (key, pid, kind, year),
            ).fetchone()
            if active:
                return active[0], False
            self.capacity(db, key)
            jid = uuid.uuid4().hex
            db.execute(
                """INSERT INTO pvdp_project_checks(id,owner,project,kind,year,state,created,updated,ready_at,priority,request_id)
                VALUES(?,?,?,?,?,'queued',?,?,?,?,?)""",
                (jid, key, pid, kind, year, now, now, when, p, token),
            )
            record(db, jid, "queued", 0, kind)
        self.wake()
        return jid, True

    def change(self, key, pid, body):
        now = time.time()
        action = body.get("action")
        with closing(self.store._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not visible(db, key, pid):
                raise ScheduleError("Project unavailable", 404)
            if action in ("pause", "resume"):
                if action == "pause":
                    db.execute(
                        "INSERT OR IGNORE INTO pvdp_paused VALUES(?,?)", (key, pid)
                    )
                else:
                    db.execute(
                        "DELETE FROM pvdp_paused WHERE owner=? AND project=?",
                        (key, pid),
                    )
            else:
                jid = body.get("id")
                row = fetch_job(db, key, pid, jid)
                name = table_for(row["kind"])
                state = row["state"]
                attempt = row["attempts"]
                detail = ""
                if action == "cancel" and state in ("queued", "running"):
                    db.execute(
                        "UPDATE "
                        + name
                        + " SET state='cancelled',phase='cancelled',updated=?,finished=?,reason='user' WHERE id=?",
                        (now, now, jid),
                    )
                elif (
                    action == "retry"
                    and state in ("failed", "partial", "cancelled")
                    and attempt < MAX_ATTEMPTS
                ):
                    if (
                        row["kind"] != "review"
                        and db.execute(
                            """SELECT 1 FROM pvdp_project_checks WHERE owner=? AND project=?
                        AND kind=? AND year IS ? AND state IN ('queued','running')""",
                            (key, pid, row["kind"], row["year"]),
                        ).fetchone()
                    ):
                        raise ScheduleError("An equivalent job is already active", 409)
                    self.capacity(db, key, row["kind"] == "review", retry=True)
                    db.execute(
                        "UPDATE "
                        + name
                        + " SET state='queued',phase='queued',reason='',finding='',updated=?,ready_at=?,progress=0,started=NULL,finished=NULL,report='{}' WHERE id=?",
                        (now, now, jid),
                    )
                elif action == "reschedule" and state == "queued":
                    p = priority(body.get("priority", row["priority"]))
                    when = (
                        ready_time(body["at"], now) if "at" in body else row["ready_at"]
                    )
                    db.execute(
                        "UPDATE "
                        + name
                        + " SET priority=?,ready_at=?,updated=?,phase='queued',reason='' WHERE id=?",
                        (p, when, now, jid),
                    )
                    detail = "priority=%d at=%d" % (p, when)
                else:
                    raise ScheduleError(
                        "Task state changed or retry limit reached", 409
                    )
                record(db, jid, action, attempt, detail)
        if action not in ("cancel", "pause"):
            self.wake()

    def wake(self):
        # In production the system service owns dispatch. Keep immediate, local
        # dev/test requests working when a worker has never registered.
        with closing(self.store._connect()) as db:
            if health(db)["seen"] is not None:
                return
        with self.lock:
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(
                    target=self.drain, daemon=True, name="pvdp-review"
                )
                self.thread.start()

    def claim(self):
        with closing(self.store._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            for stale in db.execute(
                "SELECT id,kind,attempts FROM pvdp_dispatch WHERE state='running' AND updated<?",
                (now - LEASE_SECONDS,),
            ).fetchall():
                state = "queued" if stale["attempts"] < MAX_ATTEMPTS else "failed"
                db.execute(
                    "UPDATE "
                    + table_for(stale["kind"])
                    + " SET state=?,phase=?,updated=?,reason='lease_expired',finished=? WHERE id=?",
                    (
                        state,
                        state,
                        now,
                        now if state == "failed" else None,
                        stale["id"],
                    ),
                )
                record(db, stale["id"], "lease_expired", stale["attempts"], state)
            if (
                db.execute(
                    "SELECT count(*) FROM pvdp_dispatch WHERE state='running'"
                ).fetchone()[0]
                >= PARALLEL
            ):
                return None
            # One active job per project. Prefer free owners, then priority with
            # age boosting so a succession of new jobs cannot starve old work.
            row = db.execute(
                """SELECT j.* FROM pvdp_dispatch j
                JOIN agent_projects p ON p.id=j.project AND p.owner_key=j.owner AND p.archived=0
                WHERE j.state='queued' AND j.ready_at<=? AND j.attempts<?
                AND NOT EXISTS(SELECT 1 FROM pvdp_paused h WHERE h.project=j.project AND h.owner=j.owner)
                AND NOT EXISTS(SELECT 1 FROM pvdp_dispatch r WHERE r.state='running' AND r.project=j.project)
                ORDER BY EXISTS(SELECT 1 FROM pvdp_dispatch r WHERE r.state='running' AND r.owner=j.owner),
                    j.ready_at-j.priority*90,j.created,j.id LIMIT 1""",
                (now, MAX_ATTEMPTS),
            ).fetchone()
            if not row:
                return None
            db.execute(
                "UPDATE "
                + table_for(row["kind"])
                + " SET state='running',phase='starting',reason='',finding='',attempts=attempts+1,updated=?,started=?,finished=NULL,progress=1,report='{}' WHERE id=?",
                (now, now, row["id"]),
            )
            record(db, row["id"], "running", row["attempts"] + 1)
            result = dict(row)
            result["_start"] = time.monotonic()
            return result

    def write(self, job, state, report, reason=""):
        now = time.time()
        attempt = job["attempts"] + 1
        name = table_for(job["kind"])
        finished = now if state in DONE else None
        reviews = len(report.get("reviews", []))
        pct = 100 if state in ("done", "partial") else min(99, 5 + 30 * reviews)
        phase = "review" if state == "running" else state
        finding = (
            result_note(job["kind"], report) if state in ("done", "partial") else ""
        )
        with closing(self.store._connect()) as db, db:
            count = db.execute(
                "UPDATE "
                + name
                + """ SET updated=?,state=?,report=?,phase=?,progress=?,finished=?,reason=?,finding=?
                WHERE id=? AND state='running' AND attempts=?""",
                (
                    now,
                    state,
                    json.dumps(report, ensure_ascii=False),
                    phase,
                    pct,
                    finished,
                    reason,
                    finding,
                    job["id"],
                    attempt,
                ),
            ).rowcount
            if count:
                record(
                    db,
                    job["id"],
                    phase,
                    attempt,
                    reason
                    or finding
                    or (str(reviews) + "/3" if state == "running" else ""),
                )
            return count

    def progress(self, job, pct, phase):
        # A cancelled or superseded attempt must not write into a subsequent retry.
        now = time.time()
        stamp = time.monotonic()
        if stamp - job["_start"] > JOB_TIMEOUT:
            raise TimeoutError()
        last = job.get("_tick", 0)
        if stamp - last < 0.25 and job.get("_phase") == phase:
            return
        with closing(self.store._connect()) as db, db:
            count = db.execute(
                """UPDATE pvdp_project_checks SET updated=?,progress=?,phase=?
                WHERE id=? AND state='running' AND attempts=?""",
                (now, max(1, min(99, pct)), phase, job["id"], job["attempts"] + 1),
            ).rowcount
            if not count:
                raise Superseded()
            if job.get("_phase") != phase:
                record(db, job["id"], "phase", job["attempts"] + 1, phase)
            job.update(_tick=stamp, _phase=phase)

    def _failure(self, job, reason, transient):
        attempt = job["attempts"] + 1
        if not transient or attempt >= MAX_ATTEMPTS:
            self.write(job, "failed", {}, reason)
            return
        now = time.time()
        when = now + 5 * attempt
        with closing(self.store._connect()) as db, db:
            count = db.execute(
                "UPDATE "
                + table_for(job["kind"])
                + """ SET state='queued',phase='backoff',reason=?,
                updated=?,ready_at=?,progress=0 WHERE id=? AND state='running' AND attempts=?""",
                (reason, now, when, job["id"], attempt),
            ).rowcount
            if count:
                record(db, job["id"], "backoff", attempt, reason)

    def run(self, job):
        if job["kind"] == "review":
            self.run_review(job)
            return
        checks = self.check_class(
            self.store, job, lambda pct, phase: self.progress(job, pct, phase)
        )
        result = checks.run(job["kind"], job["year"])
        self.write(job, "partial" if result["incomplete"] else "done", result)

    def execute(self, job):
        try:
            self.run(job)
        except Superseded:
            return
        except TimeoutError:
            self._failure(job, "timeout", True)
        except (OSError, sqlite3.OperationalError):
            self._failure(job, "source_unavailable", True)
        except (ValueError, KeyError, TypeError):
            self._failure(job, "invalid_source", False)
        except Exception:
            self._failure(job, "internal", False)

    def drain(self):
        while True:
            with self.lock:
                job = self.claim()
                if not job:
                    self.thread = None
                    return
            self.execute(job)

    def beat(self, since):
        with closing(self.store._connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO pvdp_worker(id,seen,since) VALUES(1,?,?)",
                (time.time(), since),
            )

    def waiting(self):
        with closing(self.store._connect()) as db:
            now = time.time()
            return bool(
                db.execute(
                    """SELECT 1 FROM pvdp_dispatch j JOIN agent_projects p
                ON p.id=j.project AND p.archived=0 AND p.owner_key=j.owner
                WHERE (j.state='running' AND j.updated<?) OR (j.state='queued' AND j.ready_at<=?
                AND NOT EXISTS(SELECT 1 FROM pvdp_paused h WHERE h.project=j.project AND h.owner=j.owner)
                AND NOT EXISTS(SELECT 1 FROM pvdp_dispatch r WHERE r.state='running' AND r.project=j.project))
                LIMIT 1""",
                    (now - LEASE_SECONDS, now),
                ).fetchone()
            )

    def detail(self, key, pid, jid):
        with closing(self.store._connect()) as db:
            db.execute("BEGIN")
            row = fetch_job(db, key, pid, jid)
            raw = db.execute(
                "SELECT report FROM "
                + table_for(row["kind"])
                + " WHERE id=? AND owner=? AND project=?",
                (jid, key, pid),
            ).fetchone()
            if not raw:
                raise ScheduleError("Job no longer available", 404)
            events = [
                dict(e)
                for e in db.execute(
                    """SELECT stamp,event,attempt,detail FROM pvdp_dispatch_events
                WHERE job=? ORDER BY id DESC LIMIT 100""",
                    (jid,),
                )
            ]
            return dict(
                job_item(row),
                report=json.loads(raw["report"]),
                events=list(reversed(events)),
            )

    @staticmethod
    def summary(db, key):
        """Small all-project indicator; no labels, job details or other users' activity."""
        row = db.execute(
            """SELECT count(*) AS pending,coalesce(sum(j.state='running'),0) AS running
            FROM pvdp_dispatch j JOIN agent_projects p ON p.id=j.project AND p.owner_key=j.owner
            WHERE p.owner_key=? AND p.archived=0 AND j.state IN ('queued','running')""",
            (key,),
        ).fetchone()
        return dict(row, online=health(db)["online"])

    @staticmethod
    def overview(db, key, pid, offset=0, mode="all", across=False):
        filters = {
            "all": "",
            "active": " AND state IN ('queued','running')",
            "running": " AND state='running'",
            "queued": " AND state='queued'",
            "done": " AND state='done'",
            "issues": " AND (state IN ('failed','partial') OR finding NOT IN ('','no_input'))",
            "closed": " AND state IN ('done','cancelled')",
        }
        if mode not in filters or not 0 <= offset <= 100000:
            raise ScheduleError("Invalid schedule filter")
        # A user can see the health of the shared service but not other tenants' load.
        panels = [
            dict(r)
            for r in db.execute(
                """SELECT p.id,p.title, h.project IS NOT NULL AS paused,
            coalesce(sum(j.state='queued'),0) AS queued,coalesce(sum(j.state='running'),0) AS running,
            coalesce(sum(j.state IN ('partial','failed') OR j.finding NOT IN ('','no_input')),0) AS issues,
            coalesce(sum(j.state='done'),0) AS done,
            count(j.id) AS total
            FROM agent_projects p LEFT JOIN pvdp_dispatch j ON j.project=p.id AND j.owner=p.owner_key
            LEFT JOIN pvdp_paused h ON h.project=p.id AND h.owner=p.owner_key
            WHERE p.owner_key=? AND p.archived=0 GROUP BY p.id ORDER BY p.updated_at DESC""",
                (key,),
            )
        ]
        rows = db.execute(
            """SELECT * FROM pvdp_dispatch WHERE owner=? AND (? OR project=?)
            AND EXISTS(SELECT 1 FROM agent_projects p WHERE p.id=pvdp_dispatch.project
                AND p.owner_key=pvdp_dispatch.owner AND p.archived=0)"""
            + filters[mode]
            + """
            ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END,
            CASE WHEN state='queued' THEN ready_at-priority*90 END,updated DESC,id LIMIT 16 OFFSET ?""",
            (key, across, pid, offset),
        ).fetchall()
        return dict(
            worker=health(db),
            paused=paused(db, key, pid),
            projects=panels,
            jobs=[job_item(r) for r in rows[:15]],
            offset=offset,
            more=len(rows) > 15,
            mode=mode,
            across=across,
        )
