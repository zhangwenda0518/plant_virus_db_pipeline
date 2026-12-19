# -*- coding: utf-8 -*-
"""Job-style MCP tools: let the agent start whitelisted pipeline tasks.

This is a template, not a service.  Copy next to the other MCP servers, add
one entry per pipeline script in ALLOWED, then register it with shim:

    PVDB_TASK_PORT=5021 python mcp_task_tools.example.py
    shim mcp add tasks http://127.0.0.1:5021/mcp

Design rules (keep them):
  * argv lists, never shell=True; every parameter is validated;
  * one job = one directory (params.json / task.log / status.json);
  * long jobs return a job_id immediately, the agent polls task_status;
  * the job outlives the MCP server (start_new_session), status is on disk.

Environment:
    PVDB_ROOT      pipeline repo root   (/opt/plant_virus_db/plant_virus_db_pipeline)
    PVDB_JOB_DIR   job directory        (/srv/pvdb-agent/jobs)
    PVDB_PYTHON    interpreter          (python3)
    PVDB_TASK_PORT streamable-http port (5021)
    PVDB_MAX_JOBS  concurrent jobs      (2)
"""
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

ROOT = Path(os.environ.get("PVDB_ROOT", "/opt/plant_virus_db/plant_virus_db_pipeline"))
JOBS = Path(os.environ.get("PVDB_JOB_DIR", "/srv/pvdb-agent/jobs"))
PY = os.environ.get("PVDB_PYTHON", "python3")
MAX_JOBS = int(os.environ.get("PVDB_MAX_JOBS", "2"))

JOB_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{8}$")
ONLY_RE = re.compile(r"^[A-Za-z0-9 ._'()/+-]{1,80}$")

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()

mcp = FastMCP("pvdb-tasks")


# ---------------------------------------------------------------------------
# 任务白名单：新增任务只改这里。每个参数都要有类型或正则约束。
# ---------------------------------------------------------------------------

def _argv_genome_map(p: dict) -> list[str]:
    argv = [PY, "src/tools/genome_maps/build_genome_maps.py", "--only", p["only"]]
    if p.get("force"):
        argv.append("--force")
    if p.get("dry_run"):
        argv.append("--dry-run")
    return argv


ALLOWED = {
    "genome_map": {
        "script": "src/tools/genome_maps/build_genome_maps.py",
        "argv": _argv_genome_map,
        "params": {"only": ("str", ONLY_RE), "force": ("bool", None), "dry_run": ("bool", None)},
        "doc": "Regenerate genome maps for species whose name contains `only`.",
    },
    # "primer_design": {...},   # 已在 src/web/api_gateway 的 agent_run 里，无需重复
}


def _validate(kind: str, params: dict) -> dict:
    spec = ALLOWED[kind]["params"]
    unknown = set(params) - set(spec)
    if unknown:
        raise ValueError("unknown params: %s" % ", ".join(sorted(unknown)))
    out = {}
    for key, (typ, pattern) in spec.items():
        if key not in params:
            if typ == "bool":
                continue
            raise ValueError("missing param: %s" % key)
        value = params[key]
        if typ == "str":
            value = str(value)
            if pattern and not pattern.match(value):
                raise ValueError("bad value for %s" % key)
        elif typ == "bool":
            value = bool(value)
        out[key] = value
    return out


def _tail(path: Path, lines: int) -> str:
    if not path.exists():
        return ""
    data = path.read_bytes()[-128 * 1024:]
    text = data.decode("utf-8", "replace").splitlines()[-lines:]
    return "\n".join(text)[-60_000:]


def _watch(job_id: str, proc: subprocess.Popen, started: float) -> None:
    code = proc.wait()
    status = {
        "job_id": job_id,
        "exit": code,
        "ok": code == 0,
        "elapsed": round(time.time() - started, 1),
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    entry = _JOBS.get(job_id)
    if entry:
        (entry["dir"] / "status.json").write_text(
            json.dumps(status, ensure_ascii=False), encoding="utf-8"
        )


@mcp.tool()
def task_list() -> str:
    """List whitelisted pipeline tasks: name, script, parameters, docstring."""
    rows = []
    for name, spec in ALLOWED.items():
        rows.append({
            "task": name,
            "script": spec["script"],
            "params": {k: v[0] for k, v in spec["params"].items()},
            "doc": spec["doc"],
        })
    return json.dumps(rows, ensure_ascii=False, indent=2)


@mcp.tool()
def task_run(task: str, params: dict = None) -> str:
    """Start a whitelisted pipeline task; returns job_id immediately.

    Args:
        task: one of task_list() names, e.g. "genome_map".
        params: task parameters, e.g. {"only": "Tomato", "force": false}.
    """
    if task not in ALLOWED:
        raise ValueError("unknown task %r; call task_list()" % task)
    clean = _validate(task, params or {})

    with _LOCK:
        running = sum(1 for e in _JOBS.values() if e["proc"].poll() is None)
        if running >= MAX_JOBS:
            raise RuntimeError("too many running jobs (%d); wait or cancel one" % running)

        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        job_dir = JOBS / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "params.json").write_text(
            json.dumps({"task": task, "params": clean, "script": ALLOWED[task]["script"]},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log = open(job_dir / "task.log", "wb")
        try:
            proc = subprocess.Popen(
                ALLOWED[task]["argv"](clean),
                cwd=str(ROOT),
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            log.close()
            raise RuntimeError("cannot start task: %s" % exc)
        _JOBS[job_id] = {"proc": proc, "dir": job_dir, "log": log, "started": time.time()}

    threading.Thread(target=_watch, args=(job_id, proc, time.time()), daemon=True).start()
    return json.dumps({"job_id": job_id, "status": "running", "task": task}, ensure_ascii=False)


@mcp.tool()
def task_status(job_id: str) -> str:
    """Return status, exit code and the last 40 log lines of a job."""
    if not JOB_ID_RE.match(job_id):
        raise ValueError("bad job_id")
    job_dir = JOBS / job_id
    entry = _JOBS.get(job_id)
    status_path = job_dir / "status.json"

    if status_path.exists():
        status = json.loads(status_path.read_text(encoding="utf-8"))
    elif entry is not None:
        code = entry["proc"].poll()
        status = {
            "job_id": job_id,
            "state": "running" if code is None else "finished",
            "exit": code,
            "elapsed": round(time.time() - entry["started"], 1),
        }
    elif job_dir.exists():
        status = {"job_id": job_id, "state": "unknown (server restarted; see task.log)"}
    else:
        raise ValueError("unknown job_id")

    status["log_tail"] = _tail(job_dir / "task.log", 40)
    return json.dumps(status, ensure_ascii=False, indent=2)


@mcp.tool()
def task_cancel(job_id: str) -> str:
    """Kill a running job (process group). Safe if it already finished."""
    if not JOB_ID_RE.match(job_id):
        raise ValueError("bad job_id")
    entry = _JOBS.get(job_id)
    if entry is None:
        raise ValueError("job is not running in this server instance")
    proc = entry["proc"]
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, 9)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()
    return json.dumps({"job_id": job_id, "state": "cancelled"}, ensure_ascii=False)


if __name__ == "__main__":
    transport = os.environ.get("PVDB_TASK_TRANSPORT", "streamable-http")
    if transport != "stdio":
        mcp.settings.port = int(os.environ.get("PVDB_TASK_PORT", "5021"))
    mcp.run(transport=transport)
