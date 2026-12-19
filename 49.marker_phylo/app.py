#!/usr/bin/env python3
"""Flask async job service for the plant-virus marker-gene phylogeny page.

Default port :8074.  nginx strips /tools/phylo-marker/api/ -> upstream /.

Routes
------
GET  /health
GET  /catalog
POST /jobs                         {"fasta": "...", "family": "Potyviridae", ...}
GET  /jobs/<job_id>                status/progress
GET  /jobs/<job_id>/result         full result JSON (when complete)
GET  /jobs/<job_id>/files/<name>   individual output file
GET  /jobs/<job_id>/download.zip   all output files
GET  /queue                        current queue / recent jobs
"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from flask import Flask, Response, jsonify, request, send_file

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import pipeline  # noqa: E402

SERVICE_NAME = "pvdb-marker-phylo"
ENGINE_VERSION = pipeline.ENGINE_VERSION
MAX_BODY_BYTES = 3 * 1024 * 1024
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
MAX_FASTA_BYTES = 2_000_000
MAX_QUEUE = 32

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
app.config["JSON_SORT_KEYS"] = False

JOBS_DIR = Path(os.environ.get(
    "MARKER_JOBS_DIR",
    "/opt/plant_virus_db/marker_phylo/jobs" if Path("/opt/plant_virus_db").is_dir()
    else str(_HERE / "jobs"),
))
JOBS_DIR.mkdir(parents=True, exist_ok=True)
_STATE_LOCK = threading.Lock()
_QUEUE: "queue.Queue[str]" = queue.Queue()


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json(payload: Dict[str, Any], status: int = 200) -> Response:
    resp = jsonify(payload)
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _state_path(job_id: str) -> Path:
    return JOBS_DIR / job_id / "state.json"


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}_{threading.get_ident()}")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_state(job_id: str) -> Optional[dict]:
    p = _state_path(job_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _update_state(job_id: str, **fields) -> dict:
    with _STATE_LOCK:
        st = _read_state(job_id) or {"job_id": job_id}
        st.update(fields)
        st["updated_at"] = _iso_now()
        _write_json(_state_path(job_id), st)
        return st


def _req_lang() -> str:
    try:
        body = request.get_json(silent=True) if request.is_json else None
        if isinstance(body, dict) and str(body.get("lang") or "").lower() in ("en", "zh"):
            return str(body["lang"]).lower()
    except Exception:
        pass
    h = (request.headers.get("X-PVDB-Lang") or "").lower()
    return "zh" if h.startswith("zh") else "en"


def _lm(lang: str, en: str, zh: str) -> str:
    return zh if lang == "zh" else en


def _urls(job_id: str) -> Dict[str, str]:
    return {
        "status_url": f"/tools/phylo-marker/api/jobs/{job_id}",
        "result_url": f"/tools/phylo-marker/api/jobs/{job_id}/result",
        "download_url": f"/tools/phylo-marker/api/jobs/{job_id}/download.zip",
        "result_page": f"/tools/phylo-marker/?jobID={job_id}",
    }


def _new_job_id() -> str:
    return "mk" + datetime.now(timezone.utc).strftime("%y%m%d%H%M%S") + secrets.token_hex(3)


def _clean_params(body: dict) -> dict:
    def num(name, default, lo, hi):
        try:
            v = float(body.get(name, default))
        except (TypeError, ValueError):
            v = float(default)
        return max(lo, min(hi, v))

    markers = body.get("markers") or []
    if isinstance(markers, str):
        markers = [m.strip() for m in markers.split(",") if m.strip()]
    markers = [str(m).strip() for m in markers if str(m).strip()][:8]
    return {
        "fasta": str(body.get("fasta") or ""),
        "family": str(body.get("family") or "auto").strip() or "auto",
        "genus": str(body.get("genus") or "").strip()[:64],
        "markers": markers,
        "mcov": num("mcov", 50, 0, 100),
        "mpident": num("mpident", 25, 0, 100),
        "min_len": int(num("min_len", 500, 50, 100000)),
        "min_orf_aa": int(num("min_orf_aa", 60, 20, 1000)),
        "concat_mode": str(body.get("concat_mode") or "and").lower(),
        "trim": str(body.get("trim") or "trimal_automated1").lower(),
        "tree_method": str(body.get("tree_method") or "fasttree").lower(),
        "max_refs": int(num("max_refs", 60, 10, 150)),
        "input_type": str(body.get("input_type") or "auto").lower(),
        "lang": "zh" if str(body.get("lang") or "").lower() == "zh" else "en",
        "threads": int(num("threads", 4, 1, 8)),
        "title": str(body.get("title") or "").strip()[:120],
    }


def _worker_loop() -> None:
    while True:
        job_id = _QUEUE.get()
        try:
            st = _read_state(job_id)
            if not st:
                continue
            if st.get("status") == "cancelled":
                continue
            job_dir = JOBS_DIR / job_id
            params = st.get("params") or {}
            started = time.time()

            jlang = str(params.get("lang") or "en")

            def progress(pct: int, stage: str, msg: str = "") -> None:
                _update_state(job_id, status="running", progress=int(pct), stage=stage,
                              message=msg or stage)

            _update_state(job_id, status="running", progress=3, stage="start",
                          message=_lm(jlang, "Job started", "任务开始"))
            result = pipeline.run_job(job_dir, params, progress)
            _update_state(
                job_id, status="complete", progress=100, stage="done",
                message=_lm(jlang, "Done", "完成"), finished_at=_iso_now(), elapsed_seconds=round(time.time() - started, 1),
                summary={
                    "family": result["family"],
                    "family_auto": result["family_auto"],
                    "markers": result["markers"],
                    "n_input": result["n_input"],
                    "n_kept": result["n_kept"],
                    "n_queries_with_any_hit": result["n_queries_with_any_hit"],
                    "concat": result["concat"],
                    "warnings": result["warnings"],
                    "trees": result["trees"],
                },
            )
        except pipeline.PipelineError as exc:
            _update_state(job_id, status="error", progress=100, stage="error",
                          message=str(exc), error=str(exc), finished_at=_iso_now())
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            jlang = str((_read_state(job_id) or {}).get("params", {}).get("lang") or "en")
            _update_state(job_id, status="error", progress=100, stage="error",
                          message=_lm(jlang, f"Internal error: {exc}", f"内部错误: {exc}"),
                          error=str(exc), finished_at=_iso_now())
        finally:
            _QUEUE.task_done()


# Jobs left running/queued by a previous process cannot be resumed after a
# restart (the in-memory queue is gone); mark them as interrupted so clients
# never poll forever.
try:
    for _d in JOBS_DIR.iterdir():
        if _d.is_dir():
            _st = _read_state(_d.name)
            if _st and _st.get("status") in ("queued", "running"):
                _jlang = str((_st.get("params") or {}).get("lang") or "en")
                _update_state(_d.name, status="error", progress=100, stage="error",
                              message=_lm(_jlang, "Service restarted; job interrupted; please resubmit.",
                                          "服务重启，任务已中断，请重新提交。"),
                              error="interrupted by service restart", finished_at=_iso_now())
except Exception:
    pass

_worker = threading.Thread(target=_worker_loop, name="marker-phylo-worker", daemon=True)
_worker.start()


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    return _json({
        "ok": True, "service": SERVICE_NAME, "version": ENGINE_VERSION,
        "queue": _QUEUE.qsize(), "tools": {
            "diamond": pipeline.DIAMOND, "mafft": pipeline.MAFFT,
            "trimal": pipeline.TRIMAL, "fasttree": pipeline.FASTTREE,
            "iqtree": pipeline.IQTREE if pipeline.shutil.which(pipeline.IQTREE) else "",
        },
    })


@app.get("/catalog")
def catalog():
    try:
        cat = pipeline.load_catalog()
    except Exception as exc:
        return _json({"error": {"code": "catalog_unavailable", "message": str(exc)}}, 500)
    return _json(cat)


@app.post("/jobs")
def submit_job():
    if request.content_length and request.content_length > MAX_BODY_BYTES:
        return _json({"error": {"code": "payload_too_large",
                               "message": "请求体超过上限 (3 MB)。"}}, 413)
    body = request.get_json(silent=True)
    lang = _req_lang() if isinstance(body, dict) else (
        "zh" if (request.headers.get("X-PVDB-Lang") or "").lower().startswith("zh") else "en")
    L = lambda en, zh: _lm(lang, en, zh)
    if not isinstance(body, dict):
        return _json({"error": {"code": "invalid_json",
                               "message": L("Request must be a JSON object.", "请求必须是 JSON 对象。")}}, 400)
    params = _clean_params(body)
    fasta = params["fasta"].strip()
    if not fasta:
        return _json({"error": {"code": "invalid_arguments",
                               "message": L("fasta cannot be empty.", "fasta 不能为空。")}}, 400)
    if len(fasta.encode("utf-8")) > MAX_FASTA_BYTES:
        return _json({"error": {"code": "payload_too_large",
                               "message": L("FASTA exceeds the 2 MB limit.", "FASTA 超过 2 MB 上限。")}}, 413)
    records = pipeline.read_fasta_text(fasta)
    if not records:
        return _json({"error": {"code": "invalid_arguments",
                                "message": L("FASTA parsing failed: at least one record starting with '>' is required.",
                                             "FASTA 解析失败：至少需要一条以 > 开头的序列。")}}, 400)
    cat = pipeline.load_catalog()
    if len(records) > int((cat.get("limits") or {}).get("max_sequences") or 50):
        return _json({"error": {"code": "invalid_arguments",
                                "message": L(f"Sequence count exceeds the limit {cat['limits']['max_sequences']}.",
                                             f"序列数超过上限 {cat['limits']['max_sequences']}。")}}, 400)
    if params["family"] != "auto" and params["family"] not in (cat.get("families") or {}):
        return _json({"error": {"code": "invalid_arguments",
                                "message": L(f"Unknown family: {params['family']}", f"未知科名: {params['family']}")}}, 400)
    if _QUEUE.qsize() >= MAX_QUEUE:
        return _json({"error": {"code": "queue_full",
                                "message": L("Queue is full; please try again later.", "队列已满，请稍后再试。")}}, 429)
    job_id = _new_job_id()
    job_dir = JOBS_DIR / job_id
    (job_dir / "input").mkdir(parents=True, exist_ok=True)
    (job_dir / "input" / "input.fasta").write_text(fasta, encoding="utf-8")
    state = {
        "job_id": job_id,
        "status": "queued",
        "progress": 0,
        "stage": "queued",
        "message": _lm(params.get("lang", "en"), "Queued", "排队中"),
        "title": params.pop("title", "") or f"Marker tree {job_id}",
        "created_at": _iso_now(),
        "updated_at": _iso_now(),
        "params": params,
        "input_meta": {
            "n_records": len(records),
            "sha256": pipeline.sha256_text(fasta),
            "family": params["family"],
            "markers": params["markers"],
            "concat_mode": params["concat_mode"],
        },
        "urls": _urls(job_id),
    }
    _write_json(job_dir / "state.json", state)
    _QUEUE.put(job_id)
    resp = _json({
        "job_id": job_id, "status": "queued", "progress": 0,
        **state["urls"],
    }, 202)
    return resp


@app.get("/jobs/<job_id>")
def job_status(job_id: str):
    if not JOB_ID_RE.match(job_id):
        return _json({"error": {"code": "invalid_job_id", "message": "非法 job ID"}}, 400)
    st = _read_state(job_id)
    if not st:
        return _json({"error": {"code": "not_found", "message": "任务不存在"}}, 404)
    public = {
        "job_id": st.get("job_id"), "status": st.get("status"),
        "progress": st.get("progress", 0), "stage": st.get("stage", ""),
        "message": st.get("message", ""), "title": st.get("title", ""),
        "created_at": st.get("created_at"), "updated_at": st.get("updated_at"),
        "finished_at": st.get("finished_at"), "elapsed_seconds": st.get("elapsed_seconds"),
        "params": {k: v for k, v in (st.get("params") or {}).items() if k != "fasta"},
        "input_meta": st.get("input_meta"), "summary": st.get("summary"),
        "error": st.get("error"), "urls": st.get("urls") or _urls(job_id),
    }
    return _json(public)


@app.get("/jobs/<job_id>/result")
def job_result(job_id: str):
    if not JOB_ID_RE.match(job_id):
        return _json({"error": {"code": "invalid_job_id", "message": "非法 job ID"}}, 400)
    st = _read_state(job_id)
    if not st:
        return _json({"error": {"code": "not_found", "message": "任务不存在"}}, 404)
    if st.get("status") != "complete":
        return _json({"error": {"code": "not_ready", "message": "任务尚未完成",
                                "status": st.get("status"), "progress": st.get("progress", 0)}}, 409)
    rp = JOBS_DIR / job_id / "output" / "result.json"
    if not rp.exists():
        return _json({"error": {"code": "not_found", "message": "结果文件缺失"}}, 404)
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except Exception as exc:
        return _json({"error": {"code": "corrupt_result", "message": str(exc)}}, 500)
    res["job_id"] = job_id
    res["title"] = st.get("title", "")
    res["urls"] = _urls(job_id)
    return _json(res)


@app.get("/jobs/<job_id>/files/<path:name>")
def job_file(job_id: str, name: str):
    if not JOB_ID_RE.match(job_id):
        return _json({"error": {"code": "invalid_job_id", "message": "非法 job ID"}}, 400)
    out = (JOBS_DIR / job_id / "output").resolve()
    target = (out / name).resolve()
    try:
        target.relative_to(out)
    except ValueError:
        return _json({"error": {"code": "invalid_path", "message": "非法文件路径"}}, 400)
    if not target.is_file():
        return _json({"error": {"code": "not_found", "message": "文件不存在"}}, 404)
    resp = send_file(target, as_attachment=(request.args.get("download") == "1"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/jobs/<job_id>/download.zip")
def job_zip(job_id: str):
    if not JOB_ID_RE.match(job_id):
        return _json({"error": {"code": "invalid_job_id", "message": "非法 job ID"}}, 400)
    out = JOBS_DIR / job_id / "output"
    if not out.is_dir():
        return _json({"error": {"code": "not_found", "message": "任务不存在"}}, 404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(out).as_posix())
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"marker_tree_{job_id}.zip")


@app.get("/queue")
def queue_info():
    recent = []
    try:
        for d in sorted(JOBS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:20]:
            st = _read_state(d.name)
            if st:
                recent.append({
                    "job_id": st.get("job_id"), "status": st.get("status"),
                    "family": (st.get("input_meta") or {}).get("family"),
                    "created_at": st.get("created_at"),
                })
    except Exception:
        pass
    return _json({"queue": _QUEUE.qsize(), "recent": recent})


@app.errorhandler(404)
def not_found(_e):
    return _json({"error": {"code": "not_found", "message": "路由不存在"}}, 404)


@app.errorhandler(405)
def method_not_allowed(_e):
    return _json({"error": {"code": "method_not_allowed", "message": "方法不允许"}}, 405)


if __name__ == "__main__":
    port = int(os.environ.get("MARKER_PORT", "8074"))
    app.run(host="127.0.0.1", port=port, threaded=True)
