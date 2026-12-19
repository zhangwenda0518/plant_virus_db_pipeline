"""Platform-wide SSO helpers shared by PlantVirusDB services.

The account service (tools/vgv_jobs) signs a small JSON payload into the
``pvdb_sso`` cookie with HMAC-SHA256.  Every other Flask app only needs to
verify that cookie and read ``uid``/``email``; it never talks to the account
database directly.

Deployment copy: /opt/plant_virus_db/pvdb_sso.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager

COOKIE_NAME = "pvdb_sso"
GUEST_COOKIE = "pvdb_guest"
DEFAULT_SECRET_FILE = "/opt/plant_virus_db/sso_secret"
DEFAULT_REVOCATIONS_FILE = "/opt/plant_virus_db/evolution/sso_revocations.json"
SESSION_TTL = 30 * 86400
GUEST_RE = re.compile(r"^g_[0-9a-f]{32}$")
_REVOKE_LOCK = threading.Lock()


def secret() -> str:
    for key in ("PVDB_SSO_SECRET", "VGV_SSO_SECRET"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    path = os.environ.get("PVDB_SSO_SECRET_FILE") or DEFAULT_SECRET_FILE
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _revocations_path() -> str:
    return os.environ.get("PVDB_SSO_REVOCATIONS") or DEFAULT_REVOCATIONS_FILE


def revocations() -> dict:
    try:
        with open(_revocations_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def revoke_sessions(uid: str, when: float | None = None) -> float:
    """Record a per-user cutoff; every service rejects older ``iat`` values."""
    if not uid:
        return 0.0
    cutoff = float(when if when is not None else time.time())
    path = _revocations_path()
    with _REVOKE_LOCK:
        data = revocations()
        data[uid] = max(float(data.get(uid) or 0), cutoff)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = path + ".tmp." + uuid.uuid4().hex[:8]
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, separators=(",", ":"))
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o644)
        except OSError:
            pass
    return cutoff


def sign_session(uid: str, email: str = "", ttl: int = SESSION_TTL,
                 secret_value: str | None = None) -> str:
    sec = secret_value or secret()
    if not sec:
        raise RuntimeError("PVDB_SSO_SECRET is not configured")
    now = time.time()
    payload = {"uid": uid, "email": email or "", "iat": now, "exp": now + ttl}
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(sec.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return body + "." + sig


def verify_session(value: str | None) -> dict | None:
    if not value or "." not in value:
        return None
    body, sig = value.rsplit(".", 1)
    sec = secret()
    if not sec:
        return None
    want = hmac.new(sec.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, want):
        return None
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except Exception:
        return None
    if not payload.get("uid") or int(payload.get("exp") or 0) < time.time():
        return None
    cutoff = float(revocations().get(payload["uid"]) or 0)
    if cutoff and float(payload.get("iat") or 0) < cutoff:
        return None
    return payload


def current_user(request) -> dict | None:
    """Return {'uid','email',...} for a logged-in request, else None."""
    return verify_session(request.cookies.get(COOKIE_NAME))


def guest_id(request) -> tuple[str, str | None]:
    """Return (owner, new_cookie_value).  Reuses the evolution guest cookie."""
    value = (request.cookies.get(GUEST_COOKIE) or "").strip()
    if GUEST_RE.match(value):
        return value, None
    value = "g_" + uuid.uuid4().hex
    return value, value


def owner_and_user(request):
    """Return (owner, user_or_None, new_guest_cookie)."""
    user = current_user(request)
    if user:
        return user["uid"], user, None
    owner, new_guest = guest_id(request)
    return owner, None, new_guest


def can_access_job(request, owner="", user_id="", allow_legacy=True):
    """Global capability-link policy for tool job reads.

    Every tool job is readable by anyone who knows its job ID (the URL is the
    capability).  ``owner`` / ``user_id`` are still recorded for Task Center
    listing, cross-device claiming and write-action ownership checks; they do
    not restrict reads.  Callers must resolve the job ID first so a missing
    job still returns 404.
    """
    return True


def can_manage_job(request, owner="", user_id="", allow_legacy=True):
    """Whether the current browser/account may mutate or delete a job.

    Read access is capability-based (see :func:`can_access_job`), but retry /
    delete / cancel actions remain limited to the submitting browser or the
    account that claimed the job.  Legacy jobs without ownership stay usable.
    """
    owner = (owner or "").strip()
    user_id = (user_id or "").strip()
    if not owner and not user_id:
        return bool(allow_legacy)
    user = current_user(request)
    uid = ((user or {}).get("uid") or "").strip()
    if uid and (uid == user_id or uid == owner):
        return True
    guest = (request.cookies.get(GUEST_COOKIE) or "").strip()
    if guest and not GUEST_RE.match(guest):
        guest = ""
    return bool(owner and guest and owner == guest)


def matches_private_task(request, owner, account="", claimed_by=""):
    """Check task ownership without relying on the task ID or a legacy public flag.

    A verified account claim supersedes the browser. Conflicting ownership
    records must be reconciled by the operator rather than granting two readers.
    """
    if account and claimed_by and account != claimed_by:
        return False
    uid = account or claimed_by
    if uid:
        return (current_user(request) or {}).get("uid") == uid
    guest = request.cookies.get(GUEST_COOKIE) or ""
    return bool(owner and GUEST_RE.fullmatch(guest) and owner == guest)


def owner_dir_name(owner):
    """A safe, deterministic single path component for a job owner.

    Layout used by every tool: ``<tool_root>/<owner_dir_name>/<job_id>``.
    Guest ids (``g_<32 hex>``) and account uids pass through unchanged; any
    unusual value is sanitised and gets a short hash suffix so two owners can
    never collide after sanitising.
    """
    raw = (owner or "").strip()
    if not raw or raw == "_anonymous":
        return "_anonymous"
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", raw).strip("._-")
    if not safe:
        safe = "_anonymous"
    if safe != raw or len(safe) > 64:
        safe = (safe[:48] or "owner") + "-" + hashlib.sha1(
            raw.encode("utf-8")).hexdigest()[:12]
    return safe


def set_guest_cookie(response, value: str | None, max_age: int | None = None):
    """Use a first-party session cookie unless an explicit lifetime is supplied."""
    if value:
        response.set_cookie(GUEST_COOKIE, value, max_age=max_age,
                            httponly=True, secure=True, samesite="Lax", path="/")
    return response


def set_sso_cookie(response, uid: str, email: str = "", max_age: int | None = None):
    """The server-side validity limit is not consent to a persistent browser cookie."""
    response.set_cookie(COOKIE_NAME, sign_session(uid, email),
                        max_age=max_age, httponly=True, secure=True, samesite="Lax", path="/")
    return response


def clear_sso_cookie(response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


def whoami_payload(request) -> dict:
    user = current_user(request)
    if not user:
        return {"logged_in": False, "uid": None, "email": None}
    return {"logged_in": True, "uid": user.get("uid"),
            "email": user.get("email") or ""}


def install_identity(app, whoami_path: str = "/whoami"):
    """Install /whoami + shared guest cookie + g.pvdb_owner/g.pvdb_user."""
    from flask import g, request

    @app.before_request
    def _pvdb_sso_identity():
        owner, user, new_guest = owner_and_user(request)
        g.pvdb_owner = owner
        g.pvdb_user = user
        g.pvdb_new_guest = new_guest

    @app.after_request
    def _pvdb_sso_guest_cookie(resp):
        set_guest_cookie(resp, getattr(g, "pvdb_new_guest", None))
        return resp

    @app.route(whoami_path)
    def _pvdb_sso_whoami():
        return whoami_payload(request)


def admit(request, db_path: str, tool: str, daily_limit: int):
    """Return (allowed, user, used).  Guests are never blocked here."""
    user = current_user(request)
    if not user:
        return True, None, 0
    ok, used = quota_consume(db_path, tool, user["uid"], int(daily_limit))
    return ok, user, used


# ---------------------------------------------------------------- quotas

def _connect(db_path: str):
    parent = os.path.dirname(db_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=20)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS sso_usage("
        "tool TEXT NOT NULL, owner TEXT NOT NULL, ts REAL NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS sso_usage_lookup ON sso_usage(tool, owner, ts)"
    )
    conn.commit()
    return conn


def quota_consume(db_path: str, tool: str, owner: str, limit: int,
                  window: float = 86400.0) -> tuple[bool, int]:
    """Atomically check and record one use.  Returns (allowed, used_before)."""
    if not owner:
        return False, limit
    if os.environ.get("PVDB_DAILY_QUOTA") == "0":
        return True, 0
    try:
        conn = _connect(db_path)
    except Exception:
        # Never break a tool because the quota ledger is unwritable.
        return True, 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        since = time.time() - float(window)
        used = conn.execute(
            "SELECT COUNT(*) FROM sso_usage WHERE tool=? AND owner=? AND ts>=?",
            (tool, owner, since),
        ).fetchone()[0]
        if used >= limit:
            conn.rollback()
            return False, used
        conn.execute("INSERT INTO sso_usage(tool,owner,ts) VALUES(?,?,?)",
                     (tool, owner, time.time()))
        conn.commit()
        return True, used
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        print("pvdb_sso quota_consume failed:", exc, file=sys.stderr)
        return True, 0
    finally:
        conn.close()


def quota_used(db_path: str, tool: str, owner: str, window: float = 86400.0) -> int:
    try:
        conn = _connect(db_path)
    except Exception:
        return 0
    try:
        since = time.time() - float(window)
        return conn.execute(
            "SELECT COUNT(*) FROM sso_usage WHERE tool=? AND owner=? AND ts>=?",
            (tool, owner, since),
        ).fetchone()[0]
    except Exception:
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------- global lease
# A tiny cross-tool CPU broker.  Each heavy job takes one slot; the lease DB is
# shared by every service on the host.  It is intentionally file-backed so no
# extra daemon is needed; failures fail open (a job must not be lost because the
# broker is unavailable).
LEASE_DB = os.environ.get("PVDB_LEASE_DB", "/opt/plant_virus_db/evolution/lease.sqlite")
LEASE_SLOTS = int(os.environ.get("PVDB_LEASE_SLOTS", "3"))
LEASE_TTL = int(os.environ.get("PVDB_LEASE_TTL", "14400"))


def _lease_conn():
    parent = os.path.dirname(LEASE_DB)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(LEASE_DB, timeout=20)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS leases("
        "id TEXT PRIMARY KEY, tool TEXT NOT NULL, owner TEXT DEFAULT '', "
        "state TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS leases_state ON leases(state, expires)")
    conn.commit()
    try:
        os.chmod(LEASE_DB, 0o666)
    except OSError:
        pass
    return conn


def lease_acquire(tool: str, owner: str = "", ttl: int | None = None):
    """Try to take one global job slot. Returns (lease_id|None, position)."""
    try:
        conn = _lease_conn()
    except Exception:
        return None, -1
    try:
        now = time.time()
        ttl = int(ttl or LEASE_TTL)
        conn.execute("DELETE FROM leases WHERE expires<=?", (now,))
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        running = conn.execute("SELECT COUNT(*) FROM leases WHERE state='running'").fetchone()[0]
        same_tool = conn.execute(
            "SELECT COUNT(*) FROM leases WHERE state='running' AND tool=?", (tool,)).fetchone()[0]
        same_owner = 0
        if owner:
            same_owner = conn.execute(
                "SELECT COUNT(*) FROM leases WHERE state='running' AND owner=?", (owner,)).fetchone()[0]
        if running >= LEASE_SLOTS or same_tool >= 1 or (owner and same_owner >= 1):
            conn.rollback()
            return None, running + 1
        lid = "l_" + uuid.uuid4().hex
        conn.execute(
            "INSERT INTO leases(id,tool,owner,state,created,expires) VALUES(?,?,?,'running',?,?)",
            (lid, tool, owner or "", now, now + ttl))
        conn.commit()
        return lid, 1
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None, 1
    finally:
        conn.close()


def lease_release(lease_id: str | None) -> None:
    if not lease_id:
        return
    try:
        conn = _lease_conn()
        conn.execute("DELETE FROM leases WHERE id=?", (lease_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass


def lease_heartbeat(lease_id: str | None, ttl: int | None = None) -> None:
    if not lease_id:
        return
    try:
        conn = _lease_conn()
        conn.execute("UPDATE leases SET expires=? WHERE id=?",
                     (time.time() + int(ttl or LEASE_TTL), lease_id))
        conn.commit()
        conn.close()
    except Exception:
        pass


@contextmanager
def job_lease(tool: str, owner: str = "", timeout: float = 1800.0):
    """Block until a global slot is free, then release it on exit."""
    deadline = time.time() + float(timeout)
    lid = None
    while time.time() < deadline:
        lid, pos = lease_acquire(tool, owner)
        if lid or pos < 0:
            break
        time.sleep(5)
    try:
        yield lid
    finally:
        lease_release(lid)
