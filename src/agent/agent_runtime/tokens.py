# -*- coding: utf-8 -*-
"""Personal access tokens for the hosted PVDB agent service.

Mirrors PhageAgent-MCP's token model (2026-12-18 review):

* plaintext token shown **once** at creation, only SHA-256 stored;
* ``pvdb_ak_`` prefix so secret scanners can spot leaked tokens;
* default 90-day expiry; revoke any time; list without secrets;
* per-token daily byte quota (default 2 GiB/token/day); over quota raises
  :class:`QuotaExceeded` carrying ``retry_after`` seconds (UTC midnight);
* capability scope: ``read`` (default; read-only tools only) or ``write``
  (also allows side-effecting tools such as job submission).  Tokens created
  before scoping existed migrate to ``read``.

SQLite is enough for a single-host service and requires no new dependency.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

TOKEN_PREFIX = "pvdb_ak_"
DEFAULT_TTL_DAYS = 90
DEFAULT_DAILY_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB / token / day
TOKEN_SCOPES = ("read", "write")
DEFAULT_SCOPE = "read"


def normalize_scope(value: Any, default: str = DEFAULT_SCOPE) -> str:
    """Return a valid token scope (``read`` or ``write``) or raise ValueError."""
    scope = str(value or "").strip().lower()
    if not scope:
        return default
    if scope not in TOKEN_SCOPES:
        raise ValueError("scope must be one of: read, write")
    return scope


def scope_satisfies(scope: Optional[str], required: str) -> bool:
    """True when ``scope`` grants ``required`` (``read`` or ``write``)."""
    required = normalize_scope(required)
    granted = normalize_scope(scope)
    if required == "read":
        return True
    return granted == "write"


class QuotaExceeded(Exception):
    """Raised when a token has used its daily byte budget."""

    def __init__(self, retry_after: int, limit: int, used: int):
        super().__init__("daily byte quota exceeded")
        self.retry_after = max(1, int(retry_after))
        self.limit = int(limit)
        self.used = int(used)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _stored_scope(row: sqlite3.Row) -> str:
    """Read a row's scope defensively: unknown/legacy values fall back to read."""
    try:
        raw = row["scope"]
    except (IndexError, KeyError):
        raw = ""
    try:
        return normalize_scope(raw)
    except ValueError:
        return DEFAULT_SCOPE


class TokenStore:
    def __init__(self, db_path: str, *, now: Optional[Callable[[], datetime]] = None):
        self.db_path = str(db_path)
        self._now = now or _now
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    # -- storage ---------------------------------------------------------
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
                CREATE TABLE IF NOT EXISTS agent_tokens (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    owner TEXT NOT NULL DEFAULT '',
                    token_hash TEXT NOT NULL UNIQUE,
                    token_prefix TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT NOT NULL DEFAULT '',
                    last_used_at TEXT NOT NULL DEFAULT '',
                    daily_byte_limit INTEGER NOT NULL,
                    day TEXT NOT NULL DEFAULT '',
                    bytes_used INTEGER NOT NULL DEFAULT 0,
                    scope TEXT NOT NULL DEFAULT 'read'
                )
                """
            )
            # Migration for databases created before owner scoping (SSO accounts).
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(agent_tokens)").fetchall()}
            if "owner" not in cols:
                conn.execute("ALTER TABLE agent_tokens ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
            # Migration for databases created before token scopes existed:
            # pre-scope tokens become read-only by default.
            if "scope" not in cols:
                conn.execute("ALTER TABLE agent_tokens ADD COLUMN scope TEXT NOT NULL DEFAULT 'read'")

    @staticmethod
    def _public(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "owner": row["owner"] or None,
            "token_prefix": row["token_prefix"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "revoked_at": row["revoked_at"] or None,
            "last_used_at": row["last_used_at"] or None,
            "daily_byte_limit": int(row["daily_byte_limit"]),
            "day": row["day"] or None,
            "bytes_used_today": int(row["bytes_used"]) if row["day"] else 0,
            "scope": _stored_scope(row),
        }

    # -- lifecycle -------------------------------------------------------
    def create(self, name: str, *, ttl_days: int = DEFAULT_TTL_DAYS,
               daily_byte_limit: int = DEFAULT_DAILY_BYTES,
               owner: str = "", scope: str = DEFAULT_SCOPE) -> Dict[str, Any]:
        name = str(name or "").strip()
        if not name:
            raise ValueError("name is required")
        if len(name) > 80:
            raise ValueError("name too long (max 80)")
        if ttl_days < 1 or ttl_days > 3650:
            raise ValueError("ttl_days must be 1..3650")
        if daily_byte_limit < 1:
            raise ValueError("daily_byte_limit must be positive")
        scope = normalize_scope(scope)
        owner = str(owner or "").strip()[:120]
        now = self._now()
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        token_id = "tok_" + secrets.token_hex(8)
        expires = now + timedelta(days=int(ttl_days))
        with self._session() as conn:
            conn.execute(
                "INSERT INTO agent_tokens (id, name, owner, token_hash, token_prefix, created_at, "
                "expires_at, daily_byte_limit, scope) VALUES (?,?,?,?,?,?,?,?,?)",
                (token_id, name, owner, _hash_token(token), token[:16], _iso(now), _iso(expires),
                 int(daily_byte_limit), scope),
            )
            row = conn.execute("SELECT * FROM agent_tokens WHERE id=?", (token_id,)).fetchone()
        public = self._public(row)
        public["token"] = token  # shown once; never persisted in plaintext
        return public

    def list(self, owner: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._session() as conn:
            if owner:
                rows = conn.execute(
                    "SELECT * FROM agent_tokens WHERE owner=? ORDER BY created_at DESC, id DESC",
                    (owner,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_tokens ORDER BY created_at DESC, id DESC"
                ).fetchall()
        return [self._public(r) for r in rows]

    def get(self, token_id: str) -> Optional[Dict[str, Any]]:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM agent_tokens WHERE id=?", (token_id,)).fetchone()
        return self._public(row) if row else None

    def revoke(self, token_id: str, owner: Optional[str] = None) -> bool:
        now = _iso(self._now())
        with self._session() as conn:
            if owner:
                cur = conn.execute(
                    "UPDATE agent_tokens SET revoked_at=? WHERE id=? AND owner=? AND revoked_at=''",
                    (now, token_id, owner),
                )
            else:
                cur = conn.execute(
                    "UPDATE agent_tokens SET revoked_at=? WHERE id=? AND revoked_at=''",
                    (now, token_id),
                )
            return cur.rowcount > 0

    # -- verification & quota -------------------------------------------
    def verify(self, token: str, *, touch: bool = True) -> Optional[Dict[str, Any]]:
        token = str(token or "").strip()
        if not token.startswith(TOKEN_PREFIX) or len(token) < len(TOKEN_PREFIX) + 16:
            return None
        now = self._now()
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM agent_tokens WHERE token_hash=?", (_hash_token(token),)
            ).fetchone()
            if row is None:
                return None
            if row["revoked_at"]:
                return None
            if _parse_iso(row["expires_at"]) <= now:
                return None
            if touch:
                conn.execute(
                    "UPDATE agent_tokens SET last_used_at=? WHERE id=?",
                    (_iso(now), row["id"]),
                )
        return self._public(row)

    def _reset_if_new_day(self, conn: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> sqlite3.Row:
        today = now.strftime("%Y-%m-%d")
        if row["day"] != today:
            conn.execute(
                "UPDATE agent_tokens SET day=?, bytes_used=0 WHERE id=?",
                (today, row["id"]),
            )
            row = conn.execute("SELECT * FROM agent_tokens WHERE id=?", (row["id"],)).fetchone()
        return row

    def remaining_today(self, token_id: str) -> Optional[int]:
        now = self._now()
        with self._session() as conn:
            row = conn.execute("SELECT * FROM agent_tokens WHERE id=?", (token_id,)).fetchone()
            if row is None:
                return None
            row = self._reset_if_new_day(conn, row, now)
            return max(0, int(row["daily_byte_limit"]) - int(row["bytes_used"]))

    def charge(self, token_id: str, nbytes: int) -> int:
        """Charge ``nbytes`` to today's budget; returns remaining bytes."""
        if nbytes < 0:
            raise ValueError("nbytes must be >= 0")
        now = self._now()
        with self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM agent_tokens WHERE id=?", (token_id,)).fetchone()
            if row is None or row["revoked_at"]:
                conn.rollback()
                raise QuotaExceeded(60, 0, 0)
            row = self._reset_if_new_day(conn, row, now)
            limit = int(row["daily_byte_limit"])
            used = int(row["bytes_used"])
            if used + nbytes > limit:
                conn.rollback()
                tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                retry = int((tomorrow - now).total_seconds())
                raise QuotaExceeded(retry, limit, used)
            new_used = used + nbytes
            conn.execute(
                "UPDATE agent_tokens SET bytes_used=? WHERE id=?", (new_used, token_id)
            )
            conn.commit()
        return limit - new_used


# ---------------------------------------------------------------------------
# CLI: python -m agent_runtime.tokens --db tokens.db create --name claude-code
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Manage PVDB agent access tokens")
    parser.add_argument("--db", default=str(Path(__file__).resolve().parent / "agent_tokens.db"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="create a token (plaintext shown once)")
    p_create.add_argument("--name", required=True)
    p_create.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS)
    p_create.add_argument("--daily-gb", type=float, default=2.0)
    p_create.add_argument("--scope", choices=list(TOKEN_SCOPES), default=DEFAULT_SCOPE,
                          help="read (default; read-only tools) or write (also allow side-effecting tools)")

    sub.add_parser("list", help="list tokens (no secrets)")
    p_revoke = sub.add_parser("revoke", help="revoke a token by id")
    p_revoke.add_argument("token_id")

    args = parser.parse_args(argv)
    store = TokenStore(args.db)
    if args.cmd == "create":
        out = store.create(args.name, ttl_days=args.ttl_days,
                           daily_byte_limit=int(args.daily_gb * 1024 ** 3),
                           scope=args.scope)
    elif args.cmd == "list":
        out = store.list()
    else:
        out = {"revoked": store.revoke(args.token_id)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
