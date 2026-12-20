#!/usr/bin/env python3
"""Flask async job API for the PVDB end_to_end analysis engine (default :8073).

Routes (nginx strips /analyze/api/ -> upstream /):
    GET  /health
    POST /jobs
    GET  /jobs/<job_id>
    GET  /jobs/<job_id>/result
    GET  /jobs/<job_id>/files/<path:name>
    GET  /jobs/<job_id>/download.zip
    GET  /queue

State is persisted per job on disk:
    <jobs_dir>/<job_id>/state.json        job status/progress/metadata
    <jobs_dir>/<job_id>/input/input.fasta submitted FASTA
    <jobs_dir>/<job_id>/output/...        engine output files

A single background daemon worker thread consumes a bounded in-process queue
(queue.Queue).  The service is designed for one process (gunicorn -w 1
--threads 4) so that job state and the worker thread live in the same process;
state.json keeps status readable across restarts.
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import secrets
import shutil
import sys
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from flask import Flask, Response, g, jsonify, request

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
for _sso_path in ("/opt/plant_virus_db", str(_HERE.parent)):
    if _sso_path not in sys.path:
        sys.path.append(_sso_path)
try:  # platform SSO / guest cookie identity (optional in minimal checkouts)
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover
    _pvdb_sso = None
import engine  # noqa: E402

ENGINE_VERSION = engine.ENGINE_VERSION
SERVICE_NAME = "pvdb-analyze"
MAX_BODY_BYTES = int(2.5 * 1024 * 1024)      # 2.5 MB request body cap
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

ALLOWED_TOP_FILES = {
    "summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv", "tree.newick",
    "manifest.json", "README.txt",
}
ALLOWED_UNCERTAIN_FILES = {"reasons.json", "README.txt", "unclassified.fasta"}


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _repo_root() -> Path:
    env = os.environ.get("PVDB_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[2].parent.parent


def default_jobs_dir() -> Path:
    env = os.environ.get("PVDB_ANALYZE_JOBS")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent / "jobs"


def _urls(job_id: str) -> Dict[str, str]:
    return {
        "status_url": "/analyze/api/jobs/%s" % job_id,
        "result_url": "/analyze/api/jobs/%s/result" % job_id,
        "download_url": "/analyze/api/jobs/%s/download.zip" % job_id,
        "result_page": "/analyze/?jobID=%s" % job_id,
    }


def _json_response(payload: Dict[str, Any], status: int = 200) -> Response:
    resp = jsonify(payload)
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp%d_%d" % (os.getpid(), threading.get_ident()))
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# optional platform job registry (tools/pvdb_jobs.py); never breaks job flow
# ---------------------------------------------------------------------------

_REG_LOCK = threading.Lock()
_REG_TRIED = False
_REG_MODULE: Any = None


def _registry_module() -> Any:
    global _REG_TRIED, _REG_MODULE
    with _REG_LOCK:
        if not _REG_TRIED:
            _REG_TRIED = True
            try:
                tools_dir = str(_repo_root() / "src/web/tools")
                if tools_dir not in sys.path:
                    sys.path.insert(0, tools_dir)
                import pvdb_jobs as _pj  # type: ignore
                _REG_MODULE = _pj
            except Exception:
                _REG_MODULE = None
        return _REG_MODULE


def _registry_enabled() -> bool:
    if os.environ.get("PVDB_JOB_REGISTRY"):
        return True
    try:
        return Path("/opt/plant_virus_db/job_registry").is_dir()
    except OSError:
        return False


def _register_job(state: Dict[str, Any]) -> None:
    if not _registry_enabled():
        return
    mod = _registry_module()
    if mod is None:
        return
    try:
        job_id = state.get("job_id", "")
        mod.register_job(
            "analyze",
            job_id,
            owner=state.get("owner", "") or "",
            user_uid=state.get("user_uid", "") or "",
            title=state.get("title", "") or "",
            status=state.get("status", "queued"),
            message=state.get("message", "") or "",
            url="/analyze/?jobID=%s" % job_id,
            public=False,
            meta={"tool": "end_to_end", "params": state.get("params") or {},
                  "progress": int(state.get("progress", 0) or 0),
                  "stage": state.get("stage", "") or ""},
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# runtime + worker
# ---------------------------------------------------------------------------

class _Runtime:
    def __init__(self, jobs_dir: Path, queue_max: int = 64) -> None:
        self.jobs_dir = jobs_dir
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.queue: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=max(1, int(queue_max)))
        self.lock = threading.Lock()
        self.worker: Optional[threading.Thread] = None
        self.active: Dict[str, Dict[str, Any]] = {}
        self.current_job: Optional[str] = None


def _recover_interrupted(runtime: _Runtime) -> int:
    """Mark queued/running jobs left by a previous process as failed."""
    recovered = 0
    try:
        entries = list(runtime.jobs_dir.iterdir())
    except OSError:
        return 0
    for job_dir in entries:
        if not job_dir.is_dir() or not JOB_ID_RE.fullmatch(job_dir.name):
            continue
        state = _load_state(runtime, job_dir.name)
        if not state:
            continue
        if str(state.get("status") or "").lower() not in ("queued", "running"):
            continue
        _save_state(
            runtime, job_dir, state, status="error", stage="error",
            message="service restarted before the job finished; please resubmit",
            error="service restarted before the job finished; please resubmit",
            finished=_iso_now(),
        )
        recovered += 1
    return recovered


def _load_state(runtime: _Runtime, job_id: str) -> Optional[Dict[str, Any]]:
    if not JOB_ID_RE.fullmatch(job_id or ""):
        return None
    p = runtime.jobs_dir / job_id / "state.json"
    if not p.is_file():
        return None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return obj
    except Exception:
        return None
    return None


def _status_payload(state: Dict[str, Any]) -> Dict[str, Any]:
    job_id = str(state.get("job_id", ""))
    urls = _urls(job_id)
    return {
        "ok": True,
        "job_id": job_id,
        "status": state.get("status", "queued"),
        "progress": int(state.get("progress", 0) or 0),
        "stage": state.get("stage", "") or "",
        "message": state.get("message", "") or "",
        "title": state.get("title", "") or "",
        "created": state.get("created", "") or "",
        "finished": state.get("finished", "") or "",
        "result_url": state.get("result_url") or urls["result_url"],
        "download_url": state.get("download_url") or urls["download_url"],
        "result_page": state.get("result_page") or urls["result_page"],
        "params": state.get("params") or {},
    }


def _ensure_worker(runtime: _Runtime) -> None:
    with runtime.lock:
        if runtime.worker is None or not runtime.worker.is_alive():
            t = threading.Thread(target=_worker_loop, args=(runtime,),
                                 name="pvdb-analyze-worker", daemon=True)
            runtime.worker = t
            t.start()


def _worker_loop(runtime: _Runtime) -> None:
    while True:
        item = runtime.queue.get()
        job_id = str(item.get("job_id", ""))
        try:
            with runtime.lock:
                runtime.current_job = job_id
                entry = runtime.active.get(job_id)
                if entry is not None:
                    entry["status"] = "running"
            _process_job(runtime, item)
        except Exception:
            try:
                _mark_error(runtime, job_id, "internal worker error")
            except Exception:
                pass
        finally:
            with runtime.lock:
                runtime.current_job = None
                runtime.active.pop(job_id, None)
            try:
                runtime.queue.task_done()
            except Exception:
                pass


def _save_state(runtime: _Runtime, job_dir: Path, state: Dict[str, Any], **updates: Any) -> None:
    state.update(updates)
    _write_json_atomic(job_dir / "state.json", state)
    _register_job(state)


def _mark_error(runtime: _Runtime, job_id: str, message: str) -> None:
    state = _load_state(runtime, job_id)
    if state is None:
        return
    job_dir = runtime.jobs_dir / job_id
    _save_state(runtime, job_dir, state, status="error", stage="error",
                message=message[:500], error=message[:500], finished=_iso_now())


def _process_job(runtime: _Runtime, item: Dict[str, Any]) -> None:
    job_id = str(item["job_id"])
    job_dir = runtime.jobs_dir / job_id
    state = _load_state(runtime, job_id)
    if state is None:
        state = {
            "job_id": job_id, "status": "running", "progress": 0, "stage": "",
            "message": "", "title": item.get("title", ""), "created": _iso_now(),
            "finished": "", "params": item.get("params") or {}, "owner": "",
            "result_url": _urls(job_id)["result_url"],
            "download_url": _urls(job_id)["download_url"],
            "result_page": _urls(job_id)["result_page"],
        }
    _save_state(runtime, job_dir, state, status="running", progress=10,
                stage="starting", message="Running end_to_end analysis", error="")
    _save_state(runtime, job_dir, state, status="running", progress=20,
                stage="analyzing",
                message="Screening, ORF prediction, annotation and lookups")
    out_dir = job_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        engine.run_analysis(
            item.get("fasta", ""),
            item.get("params") or {},
            str(out_dir),
            title=item.get("title", ""),
        )
    except Exception as exc:
        msg = ("%s: %s" % (type(exc).__name__, exc))[:500]
        _save_state(runtime, job_dir, state, status="error", progress=100,
                    stage="error", message=msg, error=msg, finished=_iso_now())
        return
    _save_state(runtime, job_dir, state, status="running", progress=90,
                stage="finalizing", message="Finalizing result files")
    _save_state(runtime, job_dir, state, status="complete", progress=100,
                stage="done", message="Analysis complete", error="", finished=_iso_now())


# ---------------------------------------------------------------------------
# submission parsing / validation
# ---------------------------------------------------------------------------

def _request_owner() -> str:
    """Current browser/account owner from the shared identity middleware."""
    try:
        return str(getattr(g, "pvdb_owner", "") or "")[:128]
    except Exception:
        return ""


def _request_user_uid() -> str:
    if _pvdb_sso is not None:
        try:
            user = _pvdb_sso.current_user(request) or {}
            return str(user.get("uid") or "")
        except Exception:
            pass
    try:
        user = getattr(g, "pvdb_user", None)
        return str((user or {}).get("uid") or "") if isinstance(user, dict) else ""
    except Exception:
        return ""


def _extract_submission() -> Tuple[str, Any, str, str]:
    """Return (fasta, params_raw, title_raw, owner) from JSON or form/multipart."""
    if request.content_length is not None and request.content_length > MAX_BODY_BYTES:
        raise ValueError("request body too large (max 2.5 MB)")

    ct = (request.content_type or "").lower()
    if request.files or request.mimetype in ("multipart/form-data", "application/x-www-form-urlencoded"):
        upload = request.files.get("files") or request.files.get("file") or request.files.get("fasta_file")
        fasta: Any = request.form.get("fasta")
        if upload is not None:
            raw = upload.read(MAX_BODY_BYTES + 1)
            if len(raw) > MAX_BODY_BYTES:
                raise ValueError("uploaded file too large (max 2.5 MB)")
            try:
                fasta = raw.decode("utf-8")
            except UnicodeDecodeError:
                fasta = raw.decode("utf-8", errors="replace")
        params_raw = request.form.get("params")
        if params_raw is None or str(params_raw).strip() == "":
            params: Any = {}
        else:
            try:
                params = json.loads(params_raw)
            except Exception as exc:
                raise ValueError("params form field must be a JSON object") from exc
        title = request.form.get("title", "") or ""
    else:
        raw_body = request.get_data(cache=False, as_text=False)
        if len(raw_body) > MAX_BODY_BYTES:
            raise ValueError("request body too large (max 2.5 MB)")
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise ValueError("invalid JSON body") from exc
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        fasta = payload.get("fasta")
        params = payload.get("params", {})
        title = payload.get("title", "") or ""

    if not isinstance(fasta, str) or not fasta.strip():
        raise ValueError("fasta is required and must be a non-empty string")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("params must be a JSON object")
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise ValueError("title must be a string")
    # Only the platform identity middleware determines ownership.
    owner = _request_owner()
    return fasta, params, title, owner


def _new_job_id(runtime: _Runtime) -> str:
    for _ in range(32):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        jid = "anl_%s_%s" % (stamp, secrets.token_hex(16))
        if JOB_ID_RE.fullmatch(jid) and not (runtime.jobs_dir / jid).exists():
            return jid
    raise RuntimeError("could not allocate job id")


# ---------------------------------------------------------------------------
# app factory
# ---------------------------------------------------------------------------

def create_app(jobs_dir: Optional[str] = None, queue_max: Optional[int] = None) -> Flask:
    app = Flask(__name__)
    try:
        app.json.ensure_ascii = False
    except Exception:
        pass
    if _pvdb_sso is not None:
        try:
            _pvdb_sso.install_identity(app)
        except Exception:
            pass
    jd = Path(jobs_dir).expanduser().resolve() if jobs_dir else default_jobs_dir()
    if queue_max is None:
        try:
            queue_max = int(os.environ.get("PVDB_ANALYZE_QUEUE_MAX", "64"))
        except ValueError:
            queue_max = 64
    runtime = _Runtime(jd, queue_max)
    try:
        _recover_interrupted(runtime)
    except Exception:
        pass
    app.extensions["pvdb_analyze_runtime"] = runtime

    @app.before_request
    def _private_tasks():
        if request.method == "OPTIONS":
            return None
        if request.path == "/jobs" and request.method == "POST" and not _request_owner():
            return _json_response({"ok": False, "error": "identity_unavailable"}, 503)
        job_id = (request.view_args or {}).get("job_id")
        if not job_id or not JOB_ID_RE.fullmatch(job_id):
            return None  # Route validators still handle malformed identifiers.
        state = _load_state(runtime, job_id)
        if not state or state.get("job_id") != job_id or _pvdb_sso is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        # Global capability-link policy: any known Job ID is readable; owner /
        # account metadata is only used for Task Center history and claiming.

    @app.after_request
    def _private_headers(resp):
        if request.path == "/jobs" or request.path.startswith("/jobs/"):
            resp.headers["Cache-Control"] = "private, no-store"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.vary.add("Cookie")
        return resp

    @app.route("/health", methods=["GET"])
    def health() -> Response:
        with runtime.lock:
            queued = runtime.queue.qsize()
            running = 1 if runtime.current_job else 0
        return _json_response({
            "ok": True, "service": SERVICE_NAME, "version": ENGINE_VERSION,
            "queued": int(queued), "running": int(running),
        })

    @app.route("/queue", methods=["GET"])
    def queue_view() -> Response:
        with runtime.lock:
            # Public queue information must not include task names or links.
            items = [{"status": v.get("status", "queued")} for v in runtime.active.values()]
            running = 1 if runtime.current_job else 0
            queued = runtime.queue.qsize()
        return _json_response({
            "ok": True, "queue": items,
            "totals": {"queued": int(queued), "running": int(running)},
        })

    @app.route("/jobs", methods=["POST"])
    def submit_job() -> Response:
        try:
            fasta, params_raw, title_raw, owner = _extract_submission()
            norm = engine.normalize_params(
                params_raw,
                title_raw if title_raw.strip() != "" else None,
            )
            engine.parse_fasta_text(fasta, max_sequences=norm["max_sequences"])
        except ValueError as exc:
            return _json_response({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:
            return _json_response({"ok": False, "error": "invalid request: %s" % exc}, 400)

        title = norm["title"]
        job_id = _new_job_id(runtime)
        job_dir = runtime.jobs_dir / job_id
        (job_dir / "input").mkdir(parents=True, exist_ok=True)
        (job_dir / "output").mkdir(parents=True, exist_ok=True)
        inp = job_dir / "input" / "input.fasta"
        tmp = inp.with_name(inp.name + ".tmp%d_%d" % (os.getpid(), threading.get_ident()))
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(fasta)
        os.replace(tmp, inp)

        created = _iso_now()
        urls = _urls(job_id)
        state: Dict[str, Any] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "stage": "queued",
            "message": "Queued",
            "title": title,
            "created": created,
            "finished": "",
            "params": norm,
            "owner": owner,
            "user_uid": _request_user_uid(),
            "result_url": urls["result_url"],
            "download_url": urls["download_url"],
            "result_page": urls["result_page"],
            "error": "",
        }
        _write_json_atomic(job_dir / "state.json", state)

        _ensure_worker(runtime)
        with runtime.lock:
            runtime.active[job_id] = {
                "job_id": job_id, "title": title, "status": "queued", "created": created,
            }
        try:
            runtime.queue.put_nowait({
                "job_id": job_id, "fasta": fasta, "params": norm, "title": title,
            })
        except queue.Full:
            with runtime.lock:
                runtime.active.pop(job_id, None)
            try:
                shutil.rmtree(job_dir)
            except Exception:
                pass
            return _json_response({"ok": False, "error": "queue_full"}, 503)

        _register_job(state)
        return _json_response({
            "ok": True,
            "job_id": job_id,
            "status": "queued",
            "visibility": "unlisted", "access_model": "capability_link",
            "status_url": urls["status_url"],
            "result_url": urls["result_url"],
            "download_url": urls["download_url"],
            "result_page": urls["result_page"],
        }, 202)

    @app.route("/jobs/<job_id>", methods=["GET"])
    def job_status(job_id: str) -> Response:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            return _json_response({"ok": False, "error": "invalid_job_id"}, 400)
        state = _load_state(runtime, job_id)
        if state is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        return _json_response(_status_payload(state))

    @app.route("/jobs/<job_id>/result", methods=["GET"])
    def job_result(job_id: str) -> Response:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            return _json_response({"ok": False, "error": "invalid_job_id"}, 400)
        state = _load_state(runtime, job_id)
        if state is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        status = state.get("status", "unknown")
        if status != "complete":
            return _json_response({"ok": False, "error": "not_ready", "status": status}, 409)
        out_dir = runtime.jobs_dir / job_id / "output"
        try:
            blocks = json.loads((out_dir / "blocks.json").read_text(encoding="utf-8"))
            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
        except Exception:
            return _json_response({"ok": False, "error": "result_missing"}, 500)
        payload: Dict[str, Any] = {"ok": True, "job_id": job_id, "status": "complete"}
        for key in ("schema", "engine_version", "generated", "data_version", "title",
                    "primary_query_id", "params", "summary", "sequences", "blocks", "sources"):
            if key in blocks:
                payload[key] = blocks[key]
        payload["manifest"] = manifest
        return _json_response(payload)

    def _resolve_allowed(output_dir: Path, name: str) -> Optional[Path]:
        raw = str(name or "").replace("\\", "/")
        if not raw or "\x00" in raw or raw.startswith("/"):
            return None
        clean = []
        for part in raw.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                return None
            clean.append(part)
        if not clean:
            return None
        if len(clean) == 1:
            if clean[0] not in ALLOWED_TOP_FILES:
                return None
        elif clean[0] == "uncertain":
            if len(clean) != 2 or clean[1] not in ALLOWED_UNCERTAIN_FILES:
                return None
        else:
            return None
        base = os.path.realpath(str(output_dir))
        full = os.path.realpath(os.path.join(base, *clean))
        if not (full == base or full.startswith(base + os.sep)):
            return None
        p = Path(full)
        if not p.is_file():
            return None
        return p

    @app.route("/jobs/<job_id>/files/<path:name>", methods=["GET"])
    def job_file(job_id: str, name: str) -> Response:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            return _json_response({"ok": False, "error": "invalid_job_id"}, 400)
        state = _load_state(runtime, job_id)
        if state is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        out_dir = runtime.jobs_dir / job_id / "output"
        full = _resolve_allowed(out_dir, name)
        if full is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        try:
            data = full.read_bytes()
        except OSError:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        if full.suffix.lower() == ".json":
            ctype = "application/json; charset=utf-8"
        else:
            ctype = "text/plain; charset=utf-8"
        resp = Response(data, content_type=ctype)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.route("/jobs/<job_id>/download.zip", methods=["GET"])
    def job_download(job_id: str) -> Response:
        if not JOB_ID_RE.fullmatch(job_id or ""):
            return _json_response({"ok": False, "error": "invalid_job_id"}, 400)
        state = _load_state(runtime, job_id)
        if state is None:
            return _json_response({"ok": False, "error": "not_found"}, 404)
        status = state.get("status", "unknown")
        if status != "complete":
            return _json_response({"ok": False, "error": "not_ready", "status": status}, 409)
        out_dir = runtime.jobs_dir / job_id / "output"
        if not out_dir.is_dir():
            return _json_response({"ok": False, "error": "result_missing"}, 404)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(out_dir.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(out_dir).as_posix())
        data = buf.getvalue()
        resp = Response(data, mimetype="application/zip")
        resp.headers["Content-Disposition"] = 'attachment; filename="pvdb_analyze_%s.zip"' % job_id
        resp.headers["Content-Length"] = str(len(data))
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.errorhandler(404)
    def _not_found(_err: Any) -> Response:
        return _json_response({"ok": False, "error": "not_found"}, 404)

    @app.errorhandler(405)
    def _method_not_allowed(_err: Any) -> Response:
        return _json_response({"ok": False, "error": "method_not_allowed"}, 405)

    return app


app = create_app()


if __name__ == "__main__":
    try:
        _port = int(os.environ.get("PVDB_ANALYZE_PORT", "8073"))
    except ValueError:
        _port = 8073
    app.run(host="127.0.0.1", port=_port, threaded=True)
