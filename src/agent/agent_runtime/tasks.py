# -*- coding: utf-8 -*-
"""SQLite task store + single-worker runner for PVDB agent tasks.

Implements the task lifecycle PhageAgent-MCP exposes over MCP:

* ``submit_analysis`` -> returns ``task_id`` immediately; optional
  ``idempotency_key`` prevents duplicate work on retry;
* ``get_analysis_status`` -> ``queued|working|completed|failed|cancelled`` plus
  progress, stage, message and ``retry_in`` hint;
* ``get_analysis_result`` -> summary, deliverables, provenance (only when done);
* ``reply_analysis`` -> continue a finished/failed/cancelled task in the same
  session (queued again; earlier events/input kept);
* ``cancel_analysis`` -> stop a queued/working task at its next checkpoint;
* ``list_analyses`` -> this token's recent tasks, newest first.

The store is deliberately thin; the actual work is a handler callable
registered per task ``kind`` (e.g. ``analyze`` wraps ``POST /analyze/api/jobs``,
future kinds can wrap TaxaBLAST/evolution/fold jobs).  A handler receives
``(task, ctx)`` and calls ``ctx.progress(...)``; it may raise
:class:`TaskCancelled` at checkpoints.
"""
from __future__ import annotations

import json
import queue
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

STATUSES = ("queued", "working", "completed", "failed", "cancelled", "blocked")
ACTIVE_STATUSES = ("queued", "working")
TERMINAL_STATUSES = ("completed", "failed", "cancelled")
REPLYABLE_STATUSES = ("completed", "failed", "cancelled")


class TaskCancelled(Exception):
    """Raised by a handler when it observes the task was cancelled."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TaskStore:
    def __init__(self, db_path: str):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    @contextmanager
    def _session(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self._session() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_tasks (
                    task_id TEXT PRIMARY KEY,
                    token_id TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'analysis',
                    instructions TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    stage TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    input_json TEXT NOT NULL DEFAULT '{}',
                    deliverables_json TEXT NOT NULL DEFAULT '[]',
                    provenance_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '',
                    provider_job_id TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    idempotency_key TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT '',
                    depends_on_json TEXT NOT NULL DEFAULT '[]',
                    claimed_by TEXT NOT NULL DEFAULT '',
                    claimed_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            task_columns = {r[1] for r in conn.execute("PRAGMA table_info(agent_tasks)")}
            for col_name, decl in (("depends_on_json", "TEXT NOT NULL DEFAULT '[]'"),
                                   ("claimed_by", "TEXT NOT NULL DEFAULT ''"),
                                   ("claimed_at", "TEXT NOT NULL DEFAULT ''")):
                if col_name not in task_columns:
                    conn.execute("ALTER TABLE agent_tasks ADD COLUMN %s %s" % (col_name, decl))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_task_notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_id TEXT NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    delivered_at TEXT NOT NULL DEFAULT '',
                    UNIQUE(token_id, task_id, kind)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    event TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_tasks_token ON agent_tasks(token_id, created_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_task_events_task ON agent_task_events(task_id, id)"
            )
            # Retire legacy duplicate idempotency keys before enforcing uniqueness:
            # keep the earliest row's key, clear later duplicates so no task is lost.
            duplicates = conn.execute(
                "SELECT token_id, idempotency_key FROM agent_tasks "
                "WHERE idempotency_key<>'' GROUP BY token_id, idempotency_key HAVING COUNT(*)>1"
            ).fetchall()
            for dup in duplicates:
                rows = conn.execute(
                    "SELECT task_id FROM agent_tasks WHERE token_id=? AND idempotency_key=? "
                    "ORDER BY created_at, rowid",
                    (dup["token_id"], dup["idempotency_key"]),
                ).fetchall()
                for extra in rows[1:]:
                    conn.execute(
                        "UPDATE agent_tasks SET idempotency_key='' WHERE task_id=?",
                        (extra["task_id"],),
                    )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_tasks_idempotency "
                "ON agent_tasks(token_id, idempotency_key) WHERE idempotency_key<>''"
            )

    # -- serialization ---------------------------------------------------
    @staticmethod
    def _task(row: sqlite3.Row) -> Dict[str, Any]:
        def _load(text: str, fallback: Any) -> Any:
            try:
                return json.loads(text) if text else fallback
            except ValueError:
                return fallback
        return {
            "task_id": row["task_id"],
            "bg_id": "bg_" + str(row["task_id"]).split("_", 1)[-1][:16],
            "kind": row["kind"],
            "instructions": row["instructions"],
            "status": row["status"],
            "progress": int(row["progress"] or 0),
            "stage": row["stage"] or "",
            "message": row["message"] or "",
            "input": _load(row["input_json"], {}),
            "deliverables": _load(row["deliverables_json"], []),
            "provenance": _load(row["provenance_json"], {}),
            "result": row["result_json"] or "",
            "provider_job_id": row["provider_job_id"] or "",
            "error": row["error"] or "",
            "idempotency_key": row["idempotency_key"] or None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "finished_at": row["finished_at"] or None,
            "depends_on": _load(row["depends_on_json"], []) if "depends_on_json" in row.keys() else [],
            "claimed_by": (row["claimed_by"] or "") if "claimed_by" in row.keys() else "",
            "claimed_at": (row["claimed_at"] or "") if "claimed_at" in row.keys() else None,
        }

    # -- CRUD ------------------------------------------------------------
    def submit(self, token_id: str, instructions: str, *, kind: str = "analysis",
               input: Optional[Dict[str, Any]] = None,
               idempotency_key: Optional[str] = None,
               depends_on: Optional[List[str]] = None) -> tuple:
        """Create (or return the existing) task. Returns ``(task, created)``.

        ``depends_on`` lists earlier task_ids of the same owner that must reach
        ``completed`` before this task becomes ``queued``.  Tasks with
        unsatisfied dependencies are stored as ``blocked`` and released
        automatically when their dependencies complete.
        """
        instructions = str(instructions or "").strip()
        if not instructions:
            raise ValueError("instructions is required")
        if len(instructions) > 8000:
            raise ValueError("instructions too long (max 8000 chars)")
        if len(input or {}) and not isinstance(input, dict):
            raise ValueError("input must be an object")
        key = str(idempotency_key or "").strip()
        if len(key) > 128:
            raise ValueError("idempotency_key too long (max 128 chars)")
        try:
            input_json = json.dumps(input or {}, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise ValueError("input is not JSON serializable") from exc
        deps: List[str] = []
        if depends_on is not None:
            if not isinstance(depends_on, list) or len(depends_on) > 16:
                raise ValueError("depends_on must be a list of at most 16 task ids")
            for raw_dep in depends_on:
                dep = str(raw_dep or "").strip()
                if not dep.startswith("task_") or len(dep) < 10 or len(dep) > 80:
                    raise ValueError("depends_on entries must be task ids")
                if dep not in deps:
                    deps.append(dep)

        now = _now_iso()
        with self._session() as conn:
            if key:
                row = conn.execute(
                    "SELECT * FROM agent_tasks WHERE token_id=? AND idempotency_key=?",
                    (token_id, key),
                ).fetchone()
                if row is not None:
                    return self._task(row), False
            if deps:
                dep_rows = conn.execute(
                    "SELECT task_id, status FROM agent_tasks WHERE token_id=? AND task_id IN (%s)"
                    % ",".join("?" for _ in deps), (token_id,) + tuple(deps)).fetchall()
                found = {r["task_id"]: r["status"] for r in dep_rows}
                missing = [d for d in deps if d not in found]
                if missing:
                    raise ValueError("unknown depends_on task(s): %s" % ", ".join(missing))
                status = "queued" if all(found[d] == "completed" for d in deps) else "blocked"
            else:
                status = "queued"
            task_id = "task_" + secrets.token_hex(12)
            try:
                conn.execute(
                    "INSERT INTO agent_tasks (task_id, token_id, kind, instructions, status, "
                    "input_json, idempotency_key, created_at, updated_at, depends_on_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (task_id, token_id, kind, instructions, status, input_json, key, now, now,
                     json.dumps(deps)),
                )
            except sqlite3.IntegrityError:
                conn.rollback()
                row = conn.execute(
                    "SELECT * FROM agent_tasks WHERE token_id=? AND idempotency_key=?",
                    (token_id, key),
                ).fetchone()
                if row is None:
                    raise
                return self._task(row), False
            conn.execute(
                "INSERT INTO agent_task_events (task_id, ts, event, detail) VALUES (?,?,?,?)",
                (task_id, now, "submitted", instructions[:500]),
            )
            if status == "blocked":
                conn.execute(
                    "INSERT INTO agent_task_events (task_id, ts, event, detail) VALUES (?,?,?,?)",
                    (task_id, now, "blocked", "waiting for: " + ", ".join(deps)),
                )
            row = conn.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._task(row), True

    def get(self, token_id: str, task_id: str) -> Optional[Dict[str, Any]]:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM agent_tasks WHERE task_id=? AND token_id=?",
                (task_id, token_id),
            ).fetchone()
        return self._task(row) if row else None

    def update(self, token_id: str, task_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {"status", "progress", "stage", "message", "input", "deliverables",
                   "provenance", "result", "provider_job_id", "error", "finished_at"}
        sets, vals = [], []
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError("cannot update field %r" % key)
            if key in ("input", "deliverables", "provenance"):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                col = key + "_json"
            elif key == "result":
                col = "result_json"
            else:
                col = key
            sets.append("%s=?" % col)
            vals.append(value)
        if not sets:
            return self.get(token_id, task_id)
        sets.append("updated_at=?")
        vals.append(_now_iso())
        vals.extend([task_id, token_id])
        with self._session() as conn:
            prev = conn.execute(
                "SELECT status, claimed_by FROM agent_tasks WHERE task_id=? AND token_id=?",
                (task_id, token_id)).fetchone()
            cur = conn.execute(
                "UPDATE agent_tasks SET %s WHERE task_id=? AND token_id=?" % ", ".join(sets),
                vals,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
            new_status = str(row["status"] or "")
            prev_status = str(prev["status"] or "") if prev is not None else ""
            if new_status != prev_status and new_status in TERMINAL_STATUSES:
                body = str(row["message"] or new_status)
                if row["error"]:
                    body = (body + ": " + str(row["error"]))[:500]
                self._notify_conn(conn, token_id, task_id, "task_" + new_status, body[:500])
            if new_status == "completed" and prev_status != "completed":
                self._release_dependents_conn(conn, token_id, task_id)
        return self._task(row)

    @staticmethod
    def _notify_conn(conn: sqlite3.Connection, token_id: str, task_id: str,
                     kind: str, body: str = "") -> None:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO agent_task_notifications"
                "(token_id, task_id, kind, body, created_at) VALUES(?,?,?,?,?)",
                (token_id, task_id, kind, str(body or "")[:500], _now_iso()))
        except sqlite3.Error:
            pass

    def _release_dependents_conn(self, conn: sqlite3.Connection, token_id: str,
                                 completed_task_id: str,
                                 include_released: bool = False) -> List[Dict[str, Any]]:
        released: List[Dict[str, Any]] = []
        if include_released:
            rows = conn.execute(
                "SELECT * FROM agent_tasks WHERE token_id=? AND (status='blocked' OR "
                "(status='queued' AND message LIKE 'Dependencies completed%'))",
                (token_id,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_tasks WHERE token_id=? AND status='blocked'",
                (token_id,)).fetchall()
        for row in rows:
            try:
                deps = json.loads(row["depends_on_json"] or "[]")
            except (TypeError, ValueError):
                deps = []
            if completed_task_id not in deps:
                continue
            statuses = {}
            if deps:
                dep_rows = conn.execute(
                    "SELECT task_id, status FROM agent_tasks WHERE token_id=? AND task_id IN (%s)"
                    % ",".join("?" for _ in deps), (token_id,) + tuple(deps)).fetchall()
                statuses = {r["task_id"]: r["status"] for r in dep_rows}
            if all(statuses.get(d) == "completed" for d in deps):
                if row["status"] == "blocked":
                    now = _now_iso()
                    conn.execute(
                        "UPDATE agent_tasks SET status='queued', message='Dependencies completed; queued', "
                        "updated_at=? WHERE task_id=? AND token_id=?",
                        (now, row["task_id"], token_id))
                    conn.execute(
                        "INSERT INTO agent_task_events(task_id, ts, event, detail) VALUES(?,?,?,?)",
                        (row["task_id"], now, "released", "dependencies completed"))
                    self._notify_conn(conn, token_id, row["task_id"], "task_released",
                                      "dependencies completed; task queued")
                    updated = conn.execute(
                        "SELECT * FROM agent_tasks WHERE task_id=?", (row["task_id"],)).fetchone()
                    released.append(self._task(updated))
                else:
                    released.append(self._task(row))
        return released

    def release_dependents(self, completed_task_id: str,
                           include_released: bool = False) -> List[Dict[str, Any]]:
        """Release newly unblocked tasks after a task completes (idempotent)."""
        with self._session() as conn:
            row = conn.execute(
                "SELECT token_id FROM agent_tasks WHERE task_id=?", (completed_task_id,)).fetchone()
            if row is None:
                return []
            return self._release_dependents_conn(conn, row["token_id"], completed_task_id,
                                                 include_released=include_released)

    def blocked_by(self, token_id: str, task: Dict[str, Any]) -> List[str]:
        """Return dependency task ids that are not yet completed."""
        deps = list(task.get("depends_on") or [])
        if not deps:
            return []
        with self._session() as conn:
            rows = conn.execute(
                "SELECT task_id, status FROM agent_tasks WHERE token_id=? AND task_id IN (%s)"
                % ",".join("?" for _ in deps), (token_id,) + tuple(deps)).fetchall()
        statuses = {r["task_id"]: r["status"] for r in rows}
        return [d for d in deps if statuses.get(d) != "completed"]

    def claim(self, token_id: str, task_id: str, worker_id: str = "worker") -> Optional[Dict[str, Any]]:
        """Atomically claim a queued task for a worker (queued -> working)."""
        now = _now_iso()
        with self._session() as conn:
            cur = conn.execute(
                "UPDATE agent_tasks SET status='working', progress=0, stage='starting', "
                "message='Started', claimed_by=?, claimed_at=?, updated_at=? "
                "WHERE task_id=? AND token_id=? AND status='queued'",
                (str(worker_id or "worker")[:80], now, now, task_id, token_id))
            if cur.rowcount == 0:
                return None
            conn.execute(
                "INSERT INTO agent_task_events(task_id, ts, event, detail) VALUES(?,?,?,?)",
                (task_id, now, "claimed", str(worker_id or "worker")[:80]))
            row = conn.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._task(row)

    def add_notification(self, token_id: str, task_id: str, kind: str, body: str = "") -> None:
        with self._session() as conn:
            self._notify_conn(conn, token_id, task_id, kind, body)

    def notifications(self, token_id: str, *, include_delivered: bool = False,
                      limit: int = 20) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM agent_task_notifications WHERE token_id=?"
        params: List[Any] = [token_id]
        if not include_delivered:
            sql += " AND delivered_at=''"
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(100, int(limit or 20))))
        with self._session() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [{"id": int(r["id"]), "task_id": r["task_id"], "kind": r["kind"],
                 "body": r["body"], "created_at": r["created_at"],
                 "delivered_at": r["delivered_at"] or None}
                for r in reversed(rows)]

    def mark_notifications_delivered(self, token_id: str, notification_ids: List[int]) -> int:
        ids = [int(x) for x in notification_ids if str(x).isdigit()]
        if not ids:
            return 0
        now = _now_iso()
        with self._session() as conn:
            cur = conn.execute(
                "UPDATE agent_task_notifications SET delivered_at=? "
                "WHERE token_id=? AND id IN (%s)" % ",".join("?" for _ in ids),
                (now, token_id) + tuple(ids))
            return int(cur.rowcount)

    def set_provider_job_id(self, token_id: str, task_id: str, job_id: str) -> None:
        self.update(token_id, task_id, provider_job_id=job_id)

    def add_event(self, task_id: str, event: str, detail: str = "") -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO agent_task_events (task_id, ts, event, detail) VALUES (?,?,?,?)",
                (task_id, _now_iso(), event, str(detail or "")[:2000]),
            )

    def events(self, token_id: str, task_id: str, limit: int = 50) -> Optional[List[Dict[str, Any]]]:
        if self.get(token_id, task_id) is None:
            return None
        limit = max(1, min(200, int(limit)))
        with self._session() as conn:
            rows = conn.execute(
                "SELECT ts, event, detail FROM agent_task_events WHERE task_id=? "
                "ORDER BY id DESC LIMIT ?",
                (task_id, limit),
            ).fetchall()
        return [{"ts": r["ts"], "event": r["event"], "detail": r["detail"]} for r in reversed(rows)]

    def reply(self, token_id: str, task_id: str, message: str) -> Optional[Dict[str, Any]]:
        message = str(message or "").strip()
        if not message:
            raise ValueError("message is required")
        if len(message) > 8000:
            raise ValueError("message too long (max 8000 chars)")
        task = self.get(token_id, task_id)
        if task is None:
            return None
        if task["status"] not in REPLYABLE_STATUSES:
            raise ValueError("task is %s; wait for it to finish or cancel it first" % task["status"])
        now = _now_iso()
        with self._session() as conn:
            conn.execute(
                "UPDATE agent_tasks SET status='queued', progress=0, stage='queued', "
                "message='Follow-up queued', error='', finished_at='', updated_at=? "
                "WHERE task_id=? AND token_id=?",
                (now, task_id, token_id),
            )
            conn.execute(
                "INSERT INTO agent_task_events (task_id, ts, event, detail) VALUES (?,?,?,?)",
                (task_id, now, "reply", message[:500]),
            )
            row = conn.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._task(row)

    def cancel(self, token_id: str, task_id: str) -> Optional[Dict[str, Any]]:
        task = self.get(token_id, task_id)
        if task is None:
            return None
        if task["status"] not in ACTIVE_STATUSES and task["status"] != "blocked":
            return task
        now = _now_iso()
        with self._session() as conn:
            conn.execute(
                "UPDATE agent_tasks SET status='cancelled', message='Cancelled by client', "
                "finished_at=?, updated_at=? WHERE task_id=? AND token_id=?",
                (now, now, task_id, token_id),
            )
            conn.execute(
                "INSERT INTO agent_task_events (task_id, ts, event, detail) VALUES (?,?,?,?)",
                (task_id, now, "cancelled", "cancelled by client"),
            )
            self._notify_conn(conn, token_id, task_id, "task_cancelled", "Cancelled by client")
            row = conn.execute("SELECT * FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._task(row)

    def list(self, token_id: str, *, limit: int = 20,
             status: Optional[str] = None) -> List[Dict[str, Any]]:
        limit = max(1, min(50, int(limit)))
        sql = "SELECT * FROM agent_tasks WHERE token_id=?"
        params: List[Any] = [token_id]
        if status:
            if status not in STATUSES:
                raise ValueError("status must be one of %s" % ", ".join(STATUSES))
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY created_at DESC, task_id DESC LIMIT ?"
        params.append(limit)
        with self._session() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._task(r) for r in rows]


class TaskContext:
    """Checkpoint helper passed to task handlers."""

    def __init__(self, store: TaskStore, token_id: str, task_id: str):
        self.store = store
        self.token_id = token_id
        self.task_id = task_id

    def cancelled(self) -> bool:
        task = self.store.get(self.token_id, self.task_id)
        return task is None or task["status"] == "cancelled"

    def check_cancelled(self) -> None:
        if self.cancelled():
            raise TaskCancelled()

    def progress(self, pct: int, stage: str = "", message: str = "") -> None:
        self.check_cancelled()
        pct = max(0, min(100, int(pct)))
        self.store.update(self.token_id, self.task_id, progress=pct, stage=stage, message=message)


class TaskWorker:
    """Single background daemon thread consuming queued tasks in order."""

    def __init__(self, store: TaskStore, handlers: Optional[Dict[str, Callable]] = None):
        self.store = store
        self.handlers: Dict[str, Callable] = dict(handlers or {})
        self._q: "queue.Queue[str]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def register(self, kind: str, fn: Callable) -> None:
        self.handlers[kind] = fn

    def enqueue(self, token_id: str, task_id: str) -> None:
        self._q.put(task_id)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="pvdb-agent-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._q.put("__stop__")
        if self._thread:
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                task_id = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            if task_id == "__stop__":
                break
            try:
                self._run_one(task_id)
            except Exception:  # keep the worker alive; task status already updated
                pass
            finally:
                self._q.task_done()

    def _find_token_id(self, task_id: str) -> Optional[str]:
        with self.store._connect() as conn:
            row = conn.execute("SELECT token_id FROM agent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return row["token_id"] if row else None

    def _run_one(self, task_id: str) -> None:
        token_id = self._find_token_id(task_id)
        if not token_id:
            return
        task = self.store.get(token_id, task_id)
        if task is None or task["status"] != "queued":
            return
        handler = self.handlers.get(task["kind"])
        if handler is None:
            self.store.update(token_id, task_id, status="failed",
                              error="no handler for kind %r" % task["kind"],
                              finished_at=_now_iso())
            self.store.add_event(task_id, "failed", "no handler for kind %r" % task["kind"])
            return
        claimed = self.store.claim(token_id, task_id, worker_id="pvdb-worker")
        if claimed is None:
            return
        task = claimed
        ctx = TaskContext(self.store, token_id, task_id)
        started = time.time()
        try:
            out = handler(task, ctx) or {}
            # A cancellation may have landed while the handler was finishing.
            if ctx.cancelled():
                return
            if not isinstance(out, dict):
                raise ValueError("handler must return a dict")
            self.store.update(
                token_id, task_id,
                status="completed", progress=100, stage="completed",
                message=str(out.get("message") or "Completed")[:500],
                result=str(out.get("result") or ""),
                deliverables=out.get("deliverables") or [],
                provenance=out.get("provenance") or {},
                error="", finished_at=_now_iso(),
            )
            self.store.add_event(task_id, "completed",
                                 "elapsed_seconds=%.3f" % (time.time() - started))
        except TaskCancelled:
            self.store.add_event(task_id, "cancelled", "stopped at checkpoint")
        except Exception as exc:  # noqa: BLE001 - store message for the client
            self.store.update(token_id, task_id, status="failed",
                              message="Failed", error=str(exc)[:500],
                              finished_at=_now_iso())
            self.store.add_event(task_id, "failed", str(exc)[:500])
        finally:
            for dep_task in self.store.release_dependents(task_id, include_released=True):
                self.enqueue(token_id, dep_task["task_id"])
