"""SQLite store + queue for the VGV/Evolution job service.

One file keeps users (guest ids), jobs, queue state and admin queries.  It is
deliberately small: SQLite is enough for a single-server deployment, and the
worker loop lives in app.py.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

DB_PATH = os.environ.get("VGV_DB", "")

try:  # platform-wide task registry (optional in local tests)
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None


def configure(path: str) -> None:
    global DB_PATH
    DB_PATH = path


@contextmanager
def conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db() -> None:
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                ip TEXT,
                title TEXT,
                state TEXT NOT NULL,
                stage TEXT,
                message TEXT,
                created REAL,
                started REAL,
                finished REAL,
                cancel_requested INTEGER DEFAULT 0,
                published INTEGER NOT NULL DEFAULT 0,
                publication_approved_at REAL,
                runner TEXT DEFAULT 'local',
                disk_bytes INTEGER DEFAULT 0,
                payload TEXT
            );
            CREATE INDEX IF NOT EXISTS jobs_owner_created ON jobs(owner, created);
            CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state);
            CREATE INDEX IF NOT EXISTS jobs_ip_created ON jobs(ip, created);
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created REAL,
                last_login REAL,
                revoked_before REAL DEFAULT 0,
                status TEXT DEFAULT 'active',
                role TEXT DEFAULT 'user'
            );
            CREATE TABLE IF NOT EXISTS submissions (
                id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                title TEXT,
                payload TEXT NOT NULL,
                contributor TEXT,
                email TEXT,
                user_id TEXT,
                guest TEXT,
                ip TEXT,
                created REAL,
                reviewed_at REAL,
                reviewer TEXT,
                review_note TEXT,
                export_path TEXT
            );
            CREATE INDEX IF NOT EXISTS submissions_status_created
                ON submissions(status, created);
            CREATE INDEX IF NOT EXISTS submissions_type_created
                ON submissions(type, created);
            CREATE INDEX IF NOT EXISTS submissions_ip_created
                ON submissions(ip, created);
            CREATE INDEX IF NOT EXISTS submissions_user_created
                ON submissions(user_id, created);
            """
        )
        ucols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        if "revoked_before" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN revoked_before REAL DEFAULT 0")
        if "role" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'")
        # Older databases predate accounts: add the linkage column in place.
        cols = [r[1] for r in c.execute("PRAGMA table_info(jobs)")]
        if "user_id" not in cols:
            c.execute("ALTER TABLE jobs ADD COLUMN user_id TEXT")
        # Before this change a visitor's published=1 was an automatic default,
        # not a permission record. Never infer approval from that bit.
        if "publication_approved_at" not in cols:
            c.execute("ALTER TABLE jobs ADD COLUMN publication_approved_at REAL")
        c.execute("CREATE INDEX IF NOT EXISTS jobs_user_created ON jobs(user_id, created)")


def insert_job(job_id: str, owner: str, ip: str, title: str, payload: dict,
               user_id=None) -> None:
    now = time.time()
    with conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO jobs(id,owner,ip,title,state,created,payload,user_id,published) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (job_id, owner, ip, title, "queued", now,
             json.dumps(payload, ensure_ascii=False), user_id, 0),
        )
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.register_job(
                "evolution", job_id, owner=owner, user_uid=user_id or "",
                title=title or "", status="queued",
                url="/tools/evolution/?jobID=" + job_id, public=False,
                meta={"tool": "evolution"}, created=now)
        except Exception:
            pass


def get_job(job_id: str):
    with conn() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None


def owner_of(job_id: str):
    with conn() as c:
        row = c.execute("SELECT owner FROM jobs WHERE id=?", (job_id,)).fetchone()
        return row["owner"] if row else None


def set_publication(job_id: str, visible: bool, *, confirmed=False) -> bool:
    """Only a separate, permission-confirmed admin action can publish a result.

    Never publish a Task Center entry, its title, payload or user identity.
    """
    if visible and not confirmed:
        return False
    with conn() as c:
        cur = c.execute(
            "UPDATE jobs SET published=?, publication_approved_at=? "
            "WHERE id=? AND (state='done' OR ?=0)",
            (int(visible), time.time() if visible else None, job_id, int(visible)))
        return cur.rowcount == 1


def set_state(job_id: str, state: str, **kw) -> None:
    if "published" in kw:
        raise ValueError("Use the explicit approval action for publication")
    fields = ["state=?"]
    if state != "done":
        # Permission for a prior completed result cannot follow a rerun.
        fields.extend(("published=0", "publication_approved_at=NULL"))
    vals = [state]
    for k in ("stage", "message", "started", "finished", "disk_bytes", "runner"):
        if k in kw:
            fields.append(k + "=?")
            vals.append(kw[k])
    vals.append(job_id)
    with conn() as c:
        c.execute("UPDATE jobs SET " + ",".join(fields) + " WHERE id=?", vals)
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.update_job(
                "evolution", job_id, status=state,
                message=kw.get("message") if "message" in kw else None,
                public=False)
        except Exception:
            pass


def claim_next(per_owner: int = 1, global_max: int = 2, per_user: int = 2):
    """Atomically take the oldest queued job respecting concurrency limits."""
    with conn() as c:
        row = c.execute(
            """
            SELECT j.* FROM jobs j
            WHERE j.state='queued'
              AND (SELECT COUNT(*) FROM jobs r WHERE r.owner=j.owner AND r.state='running') < ?
              AND (SELECT COUNT(*) FROM jobs r WHERE r.state='running') < ?
              AND (j.user_id IS NULL OR
                   (SELECT COUNT(*) FROM jobs r WHERE r.user_id=j.user_id AND r.state='running') < ?)
            ORDER BY j.created ASC LIMIT 1
            """,
            (per_owner, global_max, per_user),
        ).fetchone()
        if not row:
            return None
        cur = c.execute("UPDATE jobs SET state='running', started=?, stage='running' "
                        "WHERE id=? AND state='queued'", (time.time(), row["id"]))
        if cur.rowcount != 1:
            return None
        return dict(row)


def counts_since(column: str, value: str, seconds: int) -> int:
    since = time.time() - seconds
    if column not in ("owner", "ip"):
        raise ValueError(column)
    with conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM jobs WHERE %s=? AND created>=?" % column,
                        (value, since)).fetchone()
        return row["n"] if row else 0


def running_for(owner: str) -> int:
    with conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM jobs WHERE owner=? AND state='running'",
                        (owner,)).fetchone()
        return row["n"] if row else 0


def queue_position(job_id: str) -> int:
    """1-based position among queued jobs; 0 when running/done/unknown."""
    with conn() as c:
        row = c.execute("SELECT state, created FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row or row["state"] != "queued":
            return 0
        ahead = c.execute(
            "SELECT COUNT(*) AS n FROM jobs WHERE state='queued' AND created<?",
            (row["created"],)).fetchone()["n"]
        return ahead + 1


# ---------------------------------------------------------------- accounts

def create_user(user_id: str, email: str, password_hash: str, role: str = "user") -> None:
    with conn() as c:
        c.execute("INSERT INTO users(id,email,password_hash,created,role) VALUES(?,?,?,?,?)",
                  (user_id, email, password_hash, time.time(),
                   "admin" if role == "admin" else "user"))


def get_user_by_email(email: str):
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        return dict(row) if row else None


def get_user(user_id: str):
    if not user_id:
        return None
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def touch_login(user_id: str) -> None:
    with conn() as c:
        c.execute("UPDATE users SET last_login=? WHERE id=?", (time.time(), user_id))


def revoke_sessions(user_id: str) -> float:
    """Invalidate every SSO cookie issued before now for this account."""
    now = time.time()
    with conn() as c:
        c.execute("UPDATE users SET revoked_before=? WHERE id=?", (now, user_id))
    return now


def claim_guest_jobs(user_id: str, guest: str) -> int:
    """Attach jobs created by this browser before login to the account."""
    if not (user_id and guest):
        return 0
    with conn() as c:
        rows = [r["id"] for r in c.execute(
            "SELECT id FROM jobs WHERE owner=? AND user_id IS NULL", (guest,))]
        cur = c.execute("UPDATE jobs SET user_id=?, published=0, publication_approved_at=NULL WHERE owner=? AND user_id IS NULL",
                        (user_id, guest))
        n = cur.rowcount
    if pvdb_jobs is not None:
        try:
            if hasattr(pvdb_jobs, "claim_jobs"):
                pvdb_jobs.claim_jobs(guest, user_id)
            for job_id in rows:
                pvdb_jobs.update_job("evolution", job_id, user_uid=user_id,
                                     public=False)
        except Exception:
            pass
    return n


def count_user_jobs_since(user_id: str, seconds: int) -> int:
    since = time.time() - seconds
    with conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM jobs WHERE user_id=? AND created>=?",
                        (user_id, since)).fetchone()
        return row["n"] if row else 0


def running_for_user(user_id: str) -> int:
    with conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM jobs WHERE user_id=? AND state='running'",
                        (user_id,)).fetchone()
        return row["n"] if row else 0


def list_user_jobs(user_id: str, limit: int = 100):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM jobs WHERE user_id=? ORDER BY created DESC LIMIT ?",
            (user_id, limit)).fetchall()]


def list_users(limit: int = 500):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT u.*, (SELECT COUNT(*) FROM jobs j WHERE j.user_id=u.id) AS n_jobs "
            "FROM users u ORDER BY u.created DESC LIMIT ?", (limit,)).fetchall()]


def delete_user(user_id: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM users WHERE id=?", (user_id,))


def set_password(user_id: str, password_hash: str) -> None:
    with conn() as c:
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id))


def set_user_status(user_id: str, status: str) -> None:
    if status not in ("active", "disabled"):
        raise ValueError(status)
    with conn() as c:
        c.execute("UPDATE users SET status=? WHERE id=?", (status, user_id))


def set_user_role(user_id: str, role: str) -> None:
    if role not in ("user", "admin"):
        raise ValueError(role)
    with conn() as c:
        c.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))


def count_admins() -> int:
    with conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin' "
                        "AND COALESCE(status,'active')='active'").fetchone()
        return row["n"] if row else 0


def stats_for_user(user_id: str):
    """Job counts for one account, used by the account overview cards."""
    with conn() as c:
        by = {r["state"]: r["n"] for r in c.execute(
            "SELECT state, COUNT(*) AS n FROM jobs WHERE user_id=? GROUP BY state",
            (user_id,))}
        total = c.execute("SELECT COUNT(*) AS n FROM jobs WHERE user_id=?",
                          (user_id,)).fetchone()["n"]
    return {"total": total, "by_state": by}


def list_jobs(limit: int = 100, state: str = "", owner: str = ""):
    sql = "SELECT * FROM jobs WHERE 1=1"
    vals = []
    if state:
        sql += " AND state=?"
        vals.append(state)
    if owner:
        sql += " AND owner=?"
        vals.append(owner)
    sql += " ORDER BY created DESC LIMIT ?"
    vals.append(limit)
    with conn() as c:
        return [dict(r) for r in c.execute(sql, vals).fetchall()]


def stats():
    with conn() as c:
        by = {r["state"]: r["n"] for r in c.execute(
            "SELECT state, COUNT(*) AS n FROM jobs GROUP BY state")}
        total = c.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"]
        disk = c.execute("SELECT COALESCE(SUM(disk_bytes),0) AS n FROM jobs").fetchone()["n"]
        users = c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        owners = [dict(r) for r in c.execute(
            "SELECT owner, COUNT(*) AS n, COALESCE(SUM(disk_bytes),0) AS bytes "
            "FROM jobs GROUP BY owner ORDER BY n DESC LIMIT 10")]
    return {"total": total, "by_state": by, "disk_bytes": disk,
            "owners": owners, "users": users}


def request_cancel(job_id: str) -> bool:
    with conn() as c:
        cur = c.execute("UPDATE jobs SET cancel_requested=1 WHERE id=? AND state='queued'",
                        (job_id,))
        if cur.rowcount:
            c.execute("UPDATE jobs SET state='cancelled', finished=? WHERE id=?",
                      (time.time(), job_id))
            return True
        c.execute("UPDATE jobs SET cancel_requested=1 WHERE id=? AND state='running'", (job_id,))
        return False


def cancel_requested(job_id: str) -> bool:
    with conn() as c:
        row = c.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row["cancel_requested"])


def delete_job(job_id: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.remove_job("evolution", job_id)
        except Exception:
            pass


def stale_running() -> int:
    """Called at startup: jobs left running by a crash are marked error."""
    with conn() as c:
        cur = c.execute("UPDATE jobs SET state='error', message='service restarted', "
                        "finished=? WHERE state='running'", (time.time(),))
        return cur.rowcount


# --------------------------------------------------------------------------- #
# Data submissions (Submit Data page -> /admin/submissions review queue)
# --------------------------------------------------------------------------- #
SUBMISSION_STATES = ("pending", "approved", "rejected")


def insert_submission(*, sid: str, stype: str, title: str, payload: dict,
                      contributor: str = "", email: str = "", user_id: str = "",
                      guest: str = "", ip: str = "") -> float:
    """Insert one pending submission and return its created timestamp."""
    now = time.time()
    with conn() as c:
        c.execute(
            "INSERT INTO submissions(id,type,status,title,payload,contributor,email,"
            "user_id,guest,ip,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (sid, stype, "pending", title, json.dumps(payload, ensure_ascii=False),
             contributor, email, user_id, guest, ip, now),
        )
    return now


def _submission_row(row):
    if not row:
        return None
    out = dict(row)
    try:
        out["fields"] = json.loads(out.get("payload") or "{}")
    except (TypeError, ValueError):
        out["fields"] = {}
    if not isinstance(out["fields"], dict):
        out["fields"] = {}
    return out


def get_submission(sid: str):
    with conn() as c:
        row = c.execute("SELECT * FROM submissions WHERE id=?", (sid,)).fetchone()
    return _submission_row(row)


def list_submissions(limit: int = 300, status: str = "", stype: str = "",
                     q: str = ""):
    sql = "SELECT * FROM submissions WHERE 1=1"
    vals = []
    if status:
        sql += " AND status=?"
        vals.append(status)
    if stype:
        sql += " AND type=?"
        vals.append(stype)
    if q:
        like = "%" + q + "%"
        sql += (" AND (id LIKE ? OR title LIKE ? OR contributor LIKE ?"
                " OR email LIKE ?)")
        vals.extend([like, like, like, like])
    sql += " ORDER BY created DESC LIMIT ?"
    vals.append(limit)
    with conn() as c:
        return [_submission_row(r) for r in c.execute(sql, vals).fetchall()]


def count_submissions(seconds: float, *, ip: str = "", guest: str = "",
                      user_id: str = "") -> int:
    """Spam guard: submissions from one IP / guest / account in a time window."""
    clauses = []
    vals = []
    if ip:
        clauses.append("ip=?")
        vals.append(ip)
    if guest:
        clauses.append("guest=?")
        vals.append(guest)
    if user_id:
        clauses.append("user_id=?")
        vals.append(user_id)
    if not clauses:
        return 0
    vals.append(time.time() - float(seconds))
    with conn() as c:
        row = c.execute(
            "SELECT COUNT(*) AS n FROM submissions WHERE ("
            + " OR ".join(clauses) + ") AND created>=?", vals).fetchone()
        return row["n"] if row else 0


def review_submission(sid: str, status: str, reviewer: str, note: str = "",
                      export_path: str = "") -> bool:
    if status not in SUBMISSION_STATES:
        raise ValueError("bad submission status: %s" % status)
    with conn() as c:
        cur = c.execute(
            "UPDATE submissions SET status=?, reviewed_at=?, reviewer=?, "
            "review_note=?, export_path=? WHERE id=?",
            (status, time.time(), reviewer, note, export_path, sid),
        )
        return bool(cur.rowcount)


def reopen_submission(sid: str) -> bool:
    with conn() as c:
        cur = c.execute(
            "UPDATE submissions SET status='pending', reviewed_at=NULL, "
            "reviewer='', review_note='', export_path='' WHERE id=?", (sid,))
        return bool(cur.rowcount)


def stats_submissions():
    with conn() as c:
        by = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, COUNT(*) AS n FROM submissions GROUP BY status")}
        by_type = {r["type"]: r["n"] for r in c.execute(
            "SELECT type, COUNT(*) AS n FROM submissions GROUP BY type")}
        total = c.execute("SELECT COUNT(*) AS n FROM submissions").fetchone()["n"]
        today = c.execute(
            "SELECT COUNT(*) AS n FROM submissions WHERE created>=?",
            (time.time() - 86400,)).fetchone()["n"]
    return {"total": total, "by_state": by, "by_type": by_type, "today": today}
