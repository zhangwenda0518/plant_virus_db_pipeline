# -*- coding: utf-8 -*-
"""Owner-scoped cron-style scheduler for background agent work.

Supported schedules:

- ``every:<seconds>`` (also ``every:15m`` / ``every:2h`` / ``every:1d``; 10s..30d)
- standard 5-field cron ``minute hour day-of-month month day-of-week`` with
  ``*``, ``*/n``, comma lists, ranges and ranges with step (UTC).

A job action is either ``{"type":"task", "kind":"analysis", "instructions":
"...", "input":{...}}`` (creates a queued task for the TaskWorker) or
``{"type":"notification", "message":"..."}`` (adds an owner task
notification).  Jobs are stored per owner (raw owner id kept only for
execution inside the same SQLite row, queries always filter by hashed owner).
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

MIN_INTERVAL_S = 10
MAX_INTERVAL_S = 30 * 24 * 3600


def _now_iso(ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(),
                                  timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _owner_hash(owner: str) -> str:
    return hashlib.sha256(str(owner or "").encode("utf-8")).hexdigest()[:32]


_INTERVAL_RE = r"^every:\s*(\d+)\s*([smhd]?)$"


def _parse_interval(schedule: str) -> Optional[int]:
    import re
    m = re.match(_INTERVAL_RE, str(schedule or "").strip().lower())
    if not m:
        return None
    value = int(m.group(1))
    unit = m.group(2) or "s"
    seconds = value * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    if seconds < MIN_INTERVAL_S or seconds > MAX_INTERVAL_S:
        raise ValueError("schedule interval must be between %ds and 30d" % MIN_INTERVAL_S)
    return seconds


def _parse_cron_field(expr: str, lo: int, hi: int, *, dow: bool = False) -> set:
    text = str(expr or "").strip()
    if not text:
        raise ValueError("empty cron field")
    out = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty cron field part")
        step = 1
        if "/" in part:
            base, raw_step = part.split("/", 1)
            if not raw_step.isdigit() or int(raw_step) <= 0:
                raise ValueError("invalid cron step %r" % raw_step)
            step = int(raw_step)
        else:
            base = part
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            raw_a, raw_b = base.split("-", 1)
            if not raw_a.isdigit() or not raw_b.isdigit():
                raise ValueError("invalid cron range %r" % base)
            start, end = int(raw_a), int(raw_b)
        elif base.isdigit():
            start = int(base)
            end = start if "/" not in part else hi
        else:
            raise ValueError("invalid cron field %r" % part)
        if start < lo or end > hi or start > end:
            raise ValueError("cron value out of range in %r" % expr)
        out.update(range(start, end + 1, step))
    if dow:
        # accept Sunday as 0 or 7
        if 7 in out:
            out.discard(7)
            out.add(0)
    if not out:
        raise ValueError("cron field selects no values")
    return out


def parse_schedule(schedule: str) -> Dict[str, Any]:
    text = str(schedule or "").strip()
    interval = _parse_interval(text)
    if interval is not None:
        return {"type": "interval", "seconds": interval, "raw": text}
    parts = text.split()
    if len(parts) != 5:
        raise ValueError("schedule must be 'every:<seconds>' or a 5-field cron expression")
    minute = _parse_cron_field(parts[0], 0, 59)
    hour = _parse_cron_field(parts[1], 0, 23)
    dom = _parse_cron_field(parts[2], 1, 31)
    month = _parse_cron_field(parts[3], 1, 12)
    dow = _parse_cron_field(parts[4], 0, 7, dow=True)
    return {"type": "cron", "minute": minute, "hour": hour, "dom": dom,
            "month": month, "dow": dow, "dom_star": parts[2].strip() == "*",
            "dow_star": parts[4].strip() == "*", "raw": text}


def next_run(schedule: str, after: Optional[float] = None) -> float:
    """Return the next epoch timestamp strictly after ``after`` (default now)."""
    base = time.time() if after is None else float(after)
    spec = parse_schedule(schedule)
    if spec["type"] == "interval":
        return base + spec["seconds"]
    # Start at the next whole minute strictly after base.
    candidate = int(base // 60) * 60 + 60
    limit = candidate + 366 * 24 * 3600 * 4
    while candidate <= limit:
        dt = datetime.fromtimestamp(candidate, timezone.utc)
        if dt.month not in spec["month"]:
            # jump to first day of next allowed month
            year, month = dt.year, dt.month
            for _ in range(24):
                month += 1
                if month > 12:
                    month = 1
                    year += 1
                if month in spec["month"]:
                    break
            candidate = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp())
            continue
        dom_match = dt.day in spec["dom"]
        dow_match = (dt.weekday() + 1) % 7 in spec["dow"]  # python Monday=0 -> cron Sunday=0
        if spec["dom_star"] and spec["dow_star"]:
            day_match = True
        elif spec["dom_star"]:
            day_match = dow_match
        elif spec["dow_star"]:
            day_match = dom_match
        else:
            day_match = dom_match or dow_match
        if not day_match:
            candidate = int((datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc).timestamp())
                            + 86400)
            continue
        if dt.hour not in spec["hour"]:
            hour_start = int(datetime(dt.year, dt.month, dt.day, dt.hour, tzinfo=timezone.utc)
                             .timestamp())
            candidate = hour_start + 3600
            continue
        if dt.minute not in spec["minute"]:
            candidate += 60
            continue
        return float(candidate)
    raise ValueError("schedule has no occurrence within the next 4 years")


ALLOWED_ACTION_TYPES = ("task", "notification")


def validate_action(action: Any) -> Dict[str, Any]:
    if not isinstance(action, dict):
        raise ValueError("action must be an object")
    kind = str(action.get("type") or "notification").strip().lower()
    if kind not in ALLOWED_ACTION_TYPES:
        raise ValueError("action.type must be one of: %s" % ", ".join(ALLOWED_ACTION_TYPES))
    if kind == "task":
        instructions = str(action.get("instructions") or "").strip()
        if not instructions or len(instructions) > 8000:
            raise ValueError("task action requires instructions (1-8000 chars)")
        task_kind = str(action.get("kind") or "analysis").strip()[:40] or "analysis"
        raw_input = action.get("input") or {}
        if not isinstance(raw_input, dict):
            raise ValueError("task action input must be an object")
        return {"type": "task", "kind": task_kind, "instructions": instructions,
                "input": raw_input}
    message = str(action.get("message") or "").strip()
    if not message or len(message) > 8000:
        raise ValueError("notification action requires message (1-8000 chars)")
    return {"type": "notification", "message": message}


class CronStore:
    """SQLite-backed owner-scoped cron job store (with an in-process scheduler)."""

    def __init__(self, path: str):
        self.path = str(path)
        parent = str(Path(self.path).parent)
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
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
        with self._lock, self._session() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_crons ("
                "id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, owner_id TEXT NOT NULL, "
                "name TEXT NOT NULL, schedule TEXT NOT NULL, action_json TEXT NOT NULL, "
                "enabled INTEGER NOT NULL DEFAULT 1, next_run_at REAL NOT NULL, "
                "last_run_at REAL, last_status TEXT NOT NULL DEFAULT '', "
                "last_error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, "
                "updated_at REAL NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_crons_owner "
                         "ON agent_crons(owner_key, enabled, next_run_at)")

    @staticmethod
    def _row(row: sqlite3.Row) -> Dict[str, Any]:
        try:
            action = json.loads(row["action_json"] or "{}")
        except (TypeError, ValueError):
            action = {}
        return {"id": row["id"], "name": row["name"], "schedule": row["schedule"],
                "action": action, "enabled": bool(row["enabled"]),
                "next_run_at": float(row["next_run_at"] or 0),
                "next_run_iso": _now_iso(float(row["next_run_at"] or 0)),
                "last_run_at": float(row["last_run_at"]) if row["last_run_at"] else None,
                "last_status": row["last_status"] or "",
                "last_error": row["last_error"] or "",
                "created_at": float(row["created_at"] or 0),
                "updated_at": float(row["updated_at"] or 0)}

    def create(self, owner: str, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("cron job must be an object")
        name = str(payload.get("name") or "").strip()
        if not name or len(name) > 120:
            raise ValueError("name is required (1-120 chars)")
        schedule = str(payload.get("schedule") or "").strip()
        action = validate_action(payload.get("action"))
        nxt = next_run(schedule)
        now = time.time()
        jid = "cron_" + secrets.token_hex(8)
        enabled = 1 if payload.get("enabled", True) else 0
        with self._lock, self._session() as conn:
            conn.execute(
                "INSERT INTO agent_crons(id, owner_key, owner_id, name, schedule, action_json, "
                "enabled, next_run_at, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (jid, _owner_hash(owner), str(owner), name, schedule,
                 json.dumps(action, ensure_ascii=False), enabled, nxt, now, now))
            row = conn.execute("SELECT * FROM agent_crons WHERE id=?", (jid,)).fetchone()
        return self._row(row)

    def list(self, owner: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_crons WHERE owner_key=? ORDER BY created_at DESC",
                (_owner_hash(owner),)).fetchall()
        return [self._row(r) for r in rows]

    def get(self, owner: str, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_crons WHERE id=? AND owner_key=?",
                (str(job_id), _owner_hash(owner))).fetchone()
        return self._row(row) if row else None

    def delete(self, owner: str, job_id: str) -> bool:
        with self._lock, self._session() as conn:
            cur = conn.execute("DELETE FROM agent_crons WHERE id=? AND owner_key=?",
                               (str(job_id), _owner_hash(owner)))
            return cur.rowcount > 0

    def update(self, owner: str, job_id: str, patch: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(patch, dict):
            raise ValueError("patch must be an object")
        current = self.get(owner, job_id)
        if current is None:
            return None
        name = current["name"]
        schedule = current["schedule"]
        action = current["action"]
        enabled = current["enabled"]
        next_at = current["next_run_at"]
        if "name" in patch:
            name = str(patch.get("name") or "").strip()
            if not name or len(name) > 120:
                raise ValueError("name must be 1-120 chars")
        if "schedule" in patch:
            schedule = str(patch.get("schedule") or "").strip()
            next_at = next_run(schedule)
        if "action" in patch:
            action = validate_action(patch.get("action"))
        if "enabled" in patch:
            enabled = bool(patch.get("enabled"))
            if enabled and next_at <= time.time():
                next_at = next_run(schedule)
        now = time.time()
        with self._lock, self._session() as conn:
            conn.execute(
                "UPDATE agent_crons SET name=?, schedule=?, action_json=?, enabled=?, "
                "next_run_at=?, updated_at=? WHERE id=? AND owner_key=?",
                (name, schedule, json.dumps(action, ensure_ascii=False), 1 if enabled else 0,
                 next_at, now, str(job_id), _owner_hash(owner)))
            row = conn.execute("SELECT * FROM agent_crons WHERE id=?", (str(job_id),)).fetchone()
        return self._row(row)

    def due(self, now: Optional[float] = None, limit: int = 50) -> List[Dict[str, Any]]:
        ts = time.time() if now is None else float(now)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_crons WHERE enabled=1 AND next_run_at<=? "
                "ORDER BY next_run_at LIMIT ?",
                (ts, max(1, min(200, int(limit or 50))))).fetchall()
        out = []
        for row in rows:
            item = self._row(row)
            item["_owner_id"] = row["owner_id"]
            out.append(item)
        return out

    def _mark_run(self, job: Dict[str, Any], status: str, error: str, now: float,
                  next_at: float) -> None:
        with self._lock, self._session() as conn:
            conn.execute(
                "UPDATE agent_crons SET last_run_at=?, last_status=?, last_error=?, "
                "next_run_at=?, updated_at=? WHERE id=?",
                (now, status[:80], str(error or "")[:300], next_at, now, job["id"]))

    def run_due(self, *, executor: Optional[Callable[[Dict[str, Any]], Any]] = None,
                task_store: Optional[Any] = None,
                now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Execute every due job once, recording results and advancing schedules."""
        ts = time.time() if now is None else float(now)
        results: List[Dict[str, Any]] = []
        for job in self.due(now=ts):
            owner_id = str(job.pop("_owner_id") or "")
            action = job.get("action") or {}
            status, error, outcome = "ok", "", None
            try:
                if callable(executor):
                    outcome = executor({**job, "owner": owner_id})
                elif action.get("type") == "task":
                    if task_store is None:
                        raise RuntimeError("task_store required for task cron action")
                    task, created = task_store.submit(
                        owner_id, str(action.get("instructions") or "scheduled task"),
                        kind=str(action.get("kind") or "analysis"),
                        input={**dict(action.get("input") or {}), "cron_id": job["id"]})
                    outcome = {"task_id": task["task_id"], "bg_id": task.get("bg_id"),
                               "created": created}
                elif action.get("type") == "notification":
                    if task_store is not None:
                        task_store.add_notification(
                            owner_id, job["id"], "cron_fired",
                            str(action.get("message") or "scheduled notification"))
                    outcome = {"notified": True}
                else:
                    raise ValueError("unsupported cron action")
            except Exception as exc:  # noqa: BLE001 - record failure and keep scheduler alive
                status = "error"
                error = "%s: %s" % (type(exc).__name__, str(exc)[:240])
            try:
                nxt = next_run(job["schedule"], after=max(ts, float(job.get("next_run_at") or ts)))
            except ValueError:
                nxt = ts + MAX_INTERVAL_S
            self._mark_run(job, status, error, ts, nxt)
            results.append({"id": job["id"], "name": job.get("name"), "status": status,
                            "error": error, "outcome": outcome, "next_run_at": nxt})
        return results


class CronScheduler:
    """Optional daemon thread polling ``CronStore.run_due`` at a fixed interval."""

    def __init__(self, store: CronStore, *, task_store: Optional[Any] = None,
                 executor: Optional[Callable[[Dict[str, Any]], Any]] = None,
                 poll_seconds: float = 30.0):
        self.store = store
        self.task_store = task_store
        self.executor = executor
        self.poll_seconds = max(1.0, float(poll_seconds or 30.0))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def tick(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        return self.store.run_due(executor=self.executor, task_store=self.task_store, now=now)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pvdb-agent-cron", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self._stop.wait(self.poll_seconds)
