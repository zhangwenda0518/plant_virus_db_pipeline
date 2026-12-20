"""Platform-wide job registry shared by every PlantVirusDB service.

ICTV-Drupal keeps TaxaBLAST jobs in one central ``job`` table (jobUID +
userUID + status + results) so the UI can list/open any job by UID.  This
module is the same idea for our services: each tool writes a small metadata
row here (the result files stay in the tool's own storage), and the unified
Task Center reads it.

Deployment copy: /opt/plant_virus_db/pvdb_jobs.py
Registry:        /opt/plant_virus_db/job_registry/jobs.sqlite (0666)
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

DB_PATH = os.environ.get(
    "PVDB_JOB_REGISTRY", "/opt/plant_virus_db/job_registry/jobs.sqlite")

TERMINAL = {"complete", "error", "cancelled"}
STATUS_ALIASES = {
    "finished": "complete",
    "completed": "complete",
    "done": "complete",
    "failed": "error",
    "canceled": "cancelled",
    "cancelled": "cancelled",
    "pending": "queued",
    "working": "running",
    "collecting": "running",
    "ingesting": "running",
    "submitted": "running",
}
# Raw values that mean "still active" (protect in cleanup/retention SQL).
ACTIVE_RAW = ("queued", "pending", "running", "working", "collecting",
              "ingesting", "submitted")


def _db_path():
    return os.environ.get("PVDB_JOB_REGISTRY") or DB_PATH


@contextmanager
def _connect():
    path = _db_path()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
        try:
            os.chmod(parent, 0o777)
        except OSError:
            pass
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            service   TEXT NOT NULL,
            job_id    TEXT NOT NULL,
            owner     TEXT DEFAULT '',
            user_uid  TEXT DEFAULT '',
            title     TEXT DEFAULT '',
            status    TEXT DEFAULT 'queued',
            message   TEXT DEFAULT '',
            url       TEXT DEFAULT '',
            public    INTEGER DEFAULT 0,
            created   REAL NOT NULL,
            updated   REAL NOT NULL,
            meta      TEXT DEFAULT '{}',
            PRIMARY KEY (service, job_id)
        );
        CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, created);
        CREATE INDEX IF NOT EXISTS jobs_user ON jobs(user_uid, created);
        CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created);
        CREATE INDEX IF NOT EXISTS jobs_service ON jobs(service, created);
        """
    )
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            os.chmod(path + suffix, 0o666)
        except OSError:
            pass
    try:
        yield conn
    finally:
        conn.close()


def _norm_status(status):
    status = (status or "").strip().lower()
    return STATUS_ALIASES.get(status, status or "queued")


def _meta_json(meta):
    if meta is None:
        return "{}"
    if isinstance(meta, str):
        return meta
    try:
        return json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return "{}"


def register_job(service, job_id, owner="", user_uid="", title="",
                 status="queued", message="", url="", public=None,
                 meta=None, created=None):
    """Create or refresh a job row (idempotent; keeps the original created).

    ``public=None`` preserves the existing public flag on update (use this for
    status refreshes); pass True/False to explicitly publish/unpublish.
    """
    if not service or not job_id:
        return
    now = time.time()
    try:
        created = float(created or now)
    except (TypeError, ValueError):
        created = now
    status = _norm_status(status)
    pub_value = 1 if public else 0
    pub_set = 0 if public is None else 1
    with _connect() as conn:
        conn.execute(
            "INSERT INTO jobs(service,job_id,owner,user_uid,title,status,message,"
            "url,public,created,updated,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(service,job_id) DO UPDATE SET "
            "owner=CASE WHEN excluded.owner<>'' THEN excluded.owner ELSE jobs.owner END,"
            "user_uid=CASE WHEN excluded.user_uid<>'' THEN excluded.user_uid ELSE jobs.user_uid END,"
            "title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE jobs.title END,"
            "status=excluded.status,"
            "message=CASE WHEN excluded.message<>'' THEN excluded.message ELSE jobs.message END,"
            "url=CASE WHEN excluded.url<>'' THEN excluded.url ELSE jobs.url END,"
            "public=CASE WHEN ? THEN excluded.public ELSE jobs.public END,"
            "updated=excluded.updated,"
            "meta=CASE WHEN excluded.meta<>'{}' THEN excluded.meta ELSE jobs.meta END",
            (service, job_id, owner or "", user_uid or "", title or "",
             status, message or "", url or "", pub_value,
             created, now, _meta_json(meta), pub_set),
        )
        conn.commit()


def update_job(service, job_id, status=None, message=None, title=None,
               url=None, public=None, meta=None, owner=None, user_uid=None):
    """Update an existing job; silently ignores unknown (service, job_id)."""
    if not service or not job_id:
        return
    fields, values = ["updated=?"], [time.time()]
    if status is not None:
        fields.append("status=?")
        values.append(_norm_status(status))
    if message is not None:
        fields.append("message=?")
        values.append(str(message))
    if title is not None:
        fields.append("title=?")
        values.append(str(title))
    if url is not None:
        fields.append("url=?")
        values.append(str(url))
    if public is not None:
        fields.append("public=?")
        values.append(1 if public else 0)
    if meta is not None:
        fields.append("meta=?")
        values.append(_meta_json(meta))
    if owner is not None:
        fields.append("owner=?")
        values.append(str(owner))
    if user_uid is not None:
        fields.append("user_uid=?")
        values.append(str(user_uid))
    values.extend([service, job_id])
    with _connect() as conn:
        conn.execute(
            "UPDATE jobs SET " + ",".join(fields) + " WHERE service=? AND job_id=?",
            values,
        )
        conn.commit()


def remove_job(service, job_id):
    if not service or not job_id:
        return
    with _connect() as conn:
        conn.execute("DELETE FROM jobs WHERE service=? AND job_id=?", (service, job_id))
        conn.commit()


def claim_jobs(owner, user_uid):
    """Attach jobs submitted by this browser (guest id) to a logged-in account."""
    owner = (owner or "").strip()
    uid = (user_uid or "").strip()
    if not owner or not uid or owner == uid:
        return 0
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE jobs SET user_uid=? "
            "WHERE owner=? AND (user_uid='' OR user_uid IS NULL)",
            (uid, owner),
        )
        conn.commit()
        return max(0, cur.rowcount)


def get_job(service, job_id):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE service=? AND job_id=?", (service, job_id)
        ).fetchone()
        return _row(row)


def _row(row):
    if row is None:
        return None
    job = dict(row)
    try:
        job["meta"] = json.loads(job.get("meta") or "{}")
    except Exception:
        job["meta"] = {}
    # Old auto-published guest records are not consent to list titles, URLs
    # or private metadata. A public example has its own distinct web page.
    job["public"] = job.get("service") != "evolution" and bool(job.get("public"))
    return job


def _like_escape(value):
    return (str(value or "").replace("\\", "\\\\")
            .replace("%", "\\%").replace("_", "\\_"))


def _status_aliases(target):
    """Raw status strings that normalize to ``target`` (for legacy rows)."""
    target = _norm_status(target)
    return sorted({k for k, v in STATUS_ALIASES.items() if v == target} | {target})


def list_jobs(owners=None, user_uid="", service="", status="", q="", limit=300):
    """Jobs for the current browser/account, newest first.

    ``owners`` is the list of current owner ids (SSO uid + pvdb_guest cookie);
    ``user_uid`` additionally matches jobs claimed by the account.  ``status``
    matches legacy aliases (finished/completed/done, failed, pending, ...) and
    ``q`` searches title/job_id case-insensitively in SQL.
    """
    owners = [o for o in (owners or []) if o]
    user_uid = (user_uid or "").strip()
    if not owners and not user_uid:
        return []
    where, values = [], []
    if owners:
        where.append("owner IN (%s)" % ",".join("?" for _ in owners))
        values.extend(owners)
    if user_uid:
        where.append("user_uid=?")
        values.append(user_uid)
    clause = "(" + " OR ".join(where) + ")"
    # Once claimed, an account job should not be listed by its former guest ID.
    clause += " AND (service NOT IN ('evolution','analyze') OR COALESCE(user_uid,'')='' OR user_uid=?)"
    values.append(user_uid)
    if service:
        clause += " AND service=?"
        values.append(service)
    if status:
        aliases = _status_aliases(status)
        clause += " AND LOWER(status) IN (%s)" % ",".join("?" for _ in aliases)
        values.extend(aliases)
    q = str(q or "").strip()
    if q:
        pat = "%" + _like_escape(q.lower()) + "%"
        clause += (" AND (LOWER(COALESCE(title,'')) LIKE ? ESCAPE '\\'"
                   " OR LOWER(COALESCE(job_id,'')) LIKE ? ESCAPE '\\')")
        values.extend([pat, pat])
    values.append(int(limit))
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE " + clause + " ORDER BY created DESC LIMIT ?",
            values,
        ).fetchall()
        return [_row(r) for r in rows]


def mask_job_id(job_id):
    """Deterministic privacy mask for public queue listings.

    Keeps a short service-like prefix (before the first ``_``/``-`` when it
    appears in the first few characters, plus the first two characters after
    it; otherwise the first three characters) and the last four characters,
    replacing the middle with an ellipsis.  IDs up to 10 characters keep only
    two characters on each side; very short IDs become ``***``.  The raw ID
    never appears in the result.
    """
    if job_id is None:
        return ""
    text = str(job_id).strip()
    if not text:
        return ""
    n = len(text)
    if n <= 4:
        masked = "***"
    elif n <= 10:
        masked = text[:2] + "***" + text[-2:]
    else:
        sep = -1
        for i in range(1, min(5, n)):
            if text[i] in ("_", "-"):
                sep = i
                break
        head_len = (sep + 3) if sep >= 1 else 3
        # Always hide at least two middle characters before the last four.
        max_head = n - 6
        if head_len > max_head:
            head_len = max_head if max_head > 0 else 0
        if head_len <= 0:
            masked = "***" + text[-4:]
        else:
            masked = text[:head_len] + "…" + text[-4:]
    if masked == text:
        return "***"
    return masked


def lookup_job(job_id):
    """Find the newest-updated row matching an exact (case-sensitive) Job ID.

    Searches every service in the shared registry.  Returns the existing
    ``_row`` dict (including parsed ``meta``) or ``None`` when the ID is
    missing/empty.
    """
    if job_id is None:
        return None
    raw = str(job_id).strip()
    if not raw:
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE job_id=? "
            "ORDER BY updated DESC, created DESC LIMIT 1",
            (raw,),
        ).fetchone()
        return _row(row)


def queue_snapshot(limit=20, now=None):
    """Active (queued/running) jobs, oldest first, safe for public display.

    Returned dicts contain only ``service``, ``job_id_masked``, ``status``,
    ``created``, ``wait_seconds`` and ``running_seconds`` -- never the raw
    job id, title, message, owner or user_uid.
    """
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 20
    if limit < 0:
        limit = 0
    now = time.time() if now is None else float(now)
    active = list(ACTIVE_RAW)
    placeholders = ",".join("?" for _ in active)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT service, job_id, status, created, updated FROM jobs "
            "WHERE LOWER(status) IN (%s) "
            "ORDER BY created ASC, updated ASC, service ASC, job_id ASC "
            "LIMIT ?" % placeholders,
            tuple(active) + (limit,),
        ).fetchall()
    out = []
    for row in rows:
        status = _norm_status(row["status"] or "queued")
        if status not in ("queued", "running"):
            status = "running"
        try:
            created = float(row["created"] or 0)
        except (TypeError, ValueError):
            created = 0.0
        try:
            updated = float(row["updated"] or created)
        except (TypeError, ValueError):
            updated = created
        if status == "running":
            wait_seconds = 0
            running_seconds = int(max(0.0, now - updated))
        else:
            wait_seconds = int(max(0.0, now - created))
            running_seconds = 0
        out.append({
            "service": row["service"] or "",
            "job_id_masked": mask_job_id(row["job_id"]),
            "status": status,
            "created": created,
            "wait_seconds": wait_seconds,
            "running_seconds": running_seconds,
        })
    return out


def queue_counts():
    """Totals of active jobs by status: ``{"queued": n, "running": m}``."""
    active = list(ACTIVE_RAW)
    placeholders = ",".join("?" for _ in active)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM jobs "
            "WHERE LOWER(status) IN (%s) GROUP BY status" % placeholders,
            tuple(active),
        ).fetchall()
    counts = {"queued": 0, "running": 0}
    for row in rows:
        st = _norm_status(row["status"])
        if st in counts:
            counts[st] += int(row["n"] or 0)
    return counts


def queue_service_counts():
    """Aggregate active-job counts by service; never returns task identifiers."""
    active = list(ACTIVE_RAW)
    placeholders = ",".join("?" for _ in active)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT service, status, COUNT(*) AS n FROM jobs "
            "WHERE LOWER(status) IN (%s) GROUP BY service, status "
            "ORDER BY service ASC" % placeholders,
            tuple(active),
        ).fetchall()
    grouped = {}
    for row in rows:
        service = str(row["service"] or "")
        st = _norm_status(row["status"])
        if st not in ("queued", "running"):
            st = "running"
        bucket = grouped.setdefault(service, {"service": service, "queued": 0, "running": 0})
        bucket[st] += int(row["n"] or 0)
    return [grouped[key] for key in sorted(grouped)]


def usage_stats(now=None):
    """Aggregate job counts for dashboards (``/statistics/``).

    All-time totals per service and normalized status, plus daily counts for
    the last seven UTC calendar days (oldest -> newest, ending on the day of
    ``now``) using the job ``created`` timestamp.  Deterministic for a given
    ``now`` and database state.
    """
    now = time.time() if now is None else float(now)
    day_len = 86400.0
    today = int(now // day_len)
    start_day = today - 6
    start_ts = start_day * day_len
    days = [
        time.strftime("%Y-%m-%d", time.gmtime((start_day + i) * day_len))
        for i in range(7)
    ]
    with _connect() as conn:
        rows = conn.execute(
            "SELECT service, status, created FROM jobs"
        ).fetchall()
    total_jobs = 0
    active = 0
    total_statuses = {}
    total_daily = [0] * 7
    last_7d = 0
    services = {}
    for row in rows:
        total_jobs += 1
        service = row["service"] or ""
        status = _norm_status(row["status"])
        try:
            created = float(row["created"] or 0)
        except (TypeError, ValueError):
            created = 0.0
        svc = services.get(service)
        if svc is None:
            svc = {
                "total": 0,
                "active": 0,
                "statuses": {},
                "daily": [0] * 7,
            }
            services[service] = svc
        svc["total"] += 1
        svc["statuses"][status] = svc["statuses"].get(status, 0) + 1
        total_statuses[status] = total_statuses.get(status, 0) + 1
        if status in ("queued", "running"):
            active += 1
            svc["active"] += 1
        idx = int((created - start_ts) // day_len) if created else -1
        if 0 <= idx < 7:
            svc["daily"][idx] += 1
            total_daily[idx] += 1
            last_7d += 1
    return {
        "generated_at": now,
        "total_jobs": total_jobs,
        "active": active,
        "last_7d": last_7d,
        "days": days,
        "totals": {
            "statuses": {k: total_statuses[k] for k in sorted(total_statuses)},
            "daily": total_daily,
        },
        "services": {
            name: {
                "total": services[name]["total"],
                "active": services[name]["active"],
                "statuses": {
                    k: services[name]["statuses"][k]
                    for k in sorted(services[name]["statuses"])
                },
                "daily": services[name]["daily"],
            }
            for name in sorted(services)
        },
    }


def cleanup(days=3):
    """Drop terminal metadata older than ``days``; active jobs are never removed.

    Uses the last update time (not creation), so a long-running job that just
    finished is never deleted immediately, and protects every active status
    alias (queued/pending/running/working/collecting/ingesting/submitted).
    """
    cutoff = time.time() - float(days) * 86400
    placeholders = ",".join("?" for _ in ACTIVE_RAW)
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM jobs WHERE COALESCE(updated, created) < ? "
            "AND LOWER(status) NOT IN (%s)" % placeholders,
            (cutoff,) + ACTIVE_RAW)
        conn.commit()
        return cur.rowcount
