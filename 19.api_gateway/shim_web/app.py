# -*- coding: utf-8 -*-
"""Plant Virus DB — SHIM web gateway.

SHIM itself is a CLI-only single binary: it has no HTTP surface, no auth and
no per-user session model.  This file adds the missing thin layer:

    browser --POST /api/shim/task--> Flask --spawn--> shim run --yes ...
                                          |
                                          +-- SSE stream of stdout lines

One `shim run` process per task.  SHIM persists the conversation itself in
$SHIM_CONFIG/../sessions/<id>.jsonl, so passing the same `session` id back
continues the thread (SHIM's --resume).

Endpoints
    GET  /api/shim/health
    POST /api/shim/task   {"task": "...", "session": "web-<32 hex>"}
         -> text/event-stream: start / line / done / error

Environment
    SHIM_BIN          path to the shim binary            (/usr/local/bin/shim)
    SHIM_CONFIG       shim config.json path              (/srv/pvdb-agent/shim/config.json)
    SHIM_WORKSPACE    agent workspace (AGENTS.md lives here)
    SHIM_WEB_TOKEN    if set, require header X-Agent-Token (internal use only)
    SHIM_MAX_STEPS    agent step cap                     (12)
    SHIM_TASK_TIMEOUT seconds per task                   (420)
    SHIM_CONCURRENCY  parallel shim processes            (2)
    SHIM_RATE_PER_HOUR per-IP task cap                   (10)
    SHIM_DAILY_TASKS  site-wide daily task cap           (500)
    SHIM_MAX_TASK_CHARS                                  (4000)
    SHIM_ALLOW_USER_KEY  "1" lets the browser supply the model key per task,
                         mirroring /api/chat's localStorage key pattern.
    SHIM_MODEL_KEY_ENV   env var the key is injected into (DEEPSEEK_API_KEY)
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

SHIM_BIN = os.environ.get("SHIM_BIN", "/usr/local/bin/shim")
SHIM_CONFIG = os.environ.get("SHIM_CONFIG", "/srv/pvdb-agent/shim/config.json")
WORKSPACE = os.environ.get("SHIM_WORKSPACE", "/srv/pvdb-agent/ws")
SESSION_DIR = Path(SHIM_CONFIG).parent / "sessions"

AGENT_TOKEN = os.environ.get("SHIM_WEB_TOKEN", "")
MAX_STEPS = int(os.environ.get("SHIM_MAX_STEPS", "12"))
TASK_TIMEOUT = int(os.environ.get("SHIM_TASK_TIMEOUT", "420"))
CONCURRENCY = int(os.environ.get("SHIM_CONCURRENCY", "2"))
RATE_PER_HOUR = int(os.environ.get("SHIM_RATE_PER_HOUR", "10"))
DAILY_LIMIT = int(os.environ.get("SHIM_DAILY_TASKS", "500"))
MAX_TASK_CHARS = int(os.environ.get("SHIM_MAX_TASK_CHARS", "4000"))
ALLOW_USER_KEY = os.environ.get("SHIM_ALLOW_USER_KEY", "0") == "1"
MODEL_KEY_ENV = os.environ.get("SHIM_MODEL_KEY_ENV", "DEEPSEEK_API_KEY")

# Server-generated ids only: "web-" + uuid4().hex.  Rejects path tricks and
# keeps one visitor from resuming another's file even if a name leaks.
SESSION_RE = re.compile(r"^web-[0-9a-f]{32}$")

app = Flask(__name__)

_slots = threading.BoundedSemaphore(CONCURRENCY)
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_day = {"date": "", "count": 0}
_day_lock = threading.Lock()


def _sse(event: str, data: dict) -> str:
    return "event: %s\ndata: %s\n\n" % (
        event,
        json.dumps(data, ensure_ascii=False),
    )


def _client_ip() -> str:
    return request.headers.get("X-Real-IP") or request.remote_addr or "?"


def _rate_ok(ip: str) -> bool:
    now = time.time()
    with _hits_lock:
        q = _hits[ip]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= RATE_PER_HOUR:
            return False
        q.append(now)
        if len(_hits) > 4096:  # crude memory guard
            for key in [k for k, v in _hits.items() if not v][:1024]:
                _hits.pop(key, None)
        return True


def _daily_ok() -> bool:
    today = time.strftime("%Y-%m-%d")
    with _day_lock:
        if _day["date"] != today:
            _day["date"], _day["count"] = today, 0
        if _day["count"] >= DAILY_LIMIT:
            return False
        _day["count"] += 1
        return True


def _authorized() -> bool:
    if not AGENT_TOKEN:
        return True
    return request.headers.get("X-Agent-Token", "") == AGENT_TOKEN


def _popen_kwargs(env_extra: dict | None = None) -> dict:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    kwargs = dict(
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        cwd=WORKSPACE,
        env=env,
    )
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    return kwargs


def _kill(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


@app.get("/agent/")
def agent_page():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "demo.html")


@app.get("/api/shim/health")
def health():
    return jsonify(
        ok=os.path.exists(SHIM_BIN) and os.path.exists(SHIM_CONFIG),
        workspace=os.path.isdir(WORKSPACE),
        queue=CONCURRENCY - _slots._value if hasattr(_slots, "_value") else None,
    )


@app.post("/api/shim/task")
def task():
    if not _authorized():
        return jsonify(error="unauthorized"), 401

    ip = _client_ip()
    if not _rate_ok(ip):
        return jsonify(error="rate_limited", detail="hourly task limit reached"), 429
    if not _daily_ok():
        return jsonify(error="rate_limited", detail="daily site-wide budget reached"), 429
    if not _slots.acquire(blocking=False):
        return jsonify(error="busy", detail="agent is at capacity, retry shortly"), 503

    released = False

    def release() -> None:
        nonlocal released
        if not released:
            released = True
            _slots.release()

    body = request.get_json(silent=True) or {}
    prompt = (body.get("task") or "").strip()
    if not prompt:
        release()
        return jsonify(error="task required"), 400
    if len(prompt) > MAX_TASK_CHARS:
        release()
        return jsonify(error="task too long", limit=MAX_TASK_CHARS), 413

    user_key = ""
    if ALLOW_USER_KEY:
        user_key = (body.get("api_key") or "").strip()
        if user_key and (len(user_key) > 512 or any(c in user_key for c in "\r\n")):
            release()
            return jsonify(error="invalid api_key"), 400
    env_extra = {MODEL_KEY_ENV: user_key} if user_key else None

    session = (body.get("session") or "").strip()
    if session and not SESSION_RE.match(session):
        release()
        return jsonify(error="invalid session id"), 400
    if not session:
        session = "web-" + uuid.uuid4().hex

    try:
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        session_file = SESSION_DIR / (session + ".jsonl")
        if not session_file.exists():
            session_file.touch(mode=0o600)
    except OSError as exc:
        release()
        return jsonify(error="session storage unavailable", detail=str(exc)), 500

    def generate():
        proc = None
        watchdog = None
        started = time.time()
        try:
            cmd = [
                SHIM_BIN,
                "--config", SHIM_CONFIG,
                "--workspace", WORKSPACE,
                "run",
                "--resume", session,
                "--yes",
                "--max-steps", str(MAX_STEPS),
                "--verbose",
                "--", prompt,  # "--" keeps prompts starting with "-" positional
            ]
            yield _sse("start", {"session": session, "max_steps": MAX_STEPS})
            try:
                proc = subprocess.Popen(cmd, **_popen_kwargs(env_extra))
            except OSError as exc:
                yield _sse("error", {"message": "cannot start shim: %s" % exc})
                yield _sse("done", {"session": session, "exit": -1})
                return

            timed = {"hit": False}

            def on_timeout() -> None:
                timed["hit"] = True
                _kill(proc)

            watchdog = threading.Timer(TASK_TIMEOUT, on_timeout)
            watchdog.daemon = True
            watchdog.start()

            for line in iter(proc.stdout.readline, ""):
                yield _sse("line", {"text": line.rstrip("\n")})

            exit_code = proc.wait()
            if timed["hit"]:
                yield _sse("error", {"message": "task timeout after %ss" % TASK_TIMEOUT})
            yield _sse("done", {
                "session": session,
                "exit": exit_code,
                "elapsed": round(time.time() - started, 1),
            })
        except GeneratorExit:  # client disconnected
            if proc is not None and proc.poll() is None:
                _kill(proc)
            raise
        finally:
            if watchdog is not None:
                watchdog.cancel()
            if proc is not None and proc.poll() is None:
                _kill(proc)
            release()

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",  # nginx must not buffer the SSE stream
        "Connection": "keep-alive",
    }
    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers=headers,
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5030, threaded=True)
