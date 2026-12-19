#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbisub_pipeline.py -- 一键全链编排（FASTA -> 鉴定 -> 注释 -> 提交包）。

``POST /api/pipeline`` 只做入参收集，立即返回 ``pipeline_id``；真正的四步
在后台 daemon 线程里跑（gunicorn 1 worker / 4 threads，不能占住请求线程）：:

    orfann_submit     POST {ORFANN_BASE}/api/submit（同步 201，取 job）
    identify_classify POST {IDENTIFY_BASE}/identify/classify + 轮询状态 + 导出
    merge             orfann zip + identify contigs -> organism / meta_rows
    build             bs.build_package -> packages/<pkg_id>

进度写 ``pipelines/<pl_id>.json``（原子替换），每步记录
status / started / finished / elapsed_s / error / job_id。

降级策略
--------
* identify 不可达 / 404 / failed / timeout / no_result -> 记 warning，
  organism 全部走占位命名（``{genus} sp. ctXXXX``），管道继续。
* orfann 提交或导出失败 -> 管道 fail，顶层 error 保留上游错误原文。

服务端 Python 3.8；不要用 3.9+ 语法。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import uuid
import sys as _sys
_sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None

import build_submission as bs
import ncbisub_common as common

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

PL_ID_RE = re.compile(r"^pl[A-Za-z0-9._-]{1,80}$")

STEPS = ("orfann_submit", "identify_classify", "merge", "build")
_PIPELINE_SEM = threading.Semaphore(1)

STEP_LABELS = {
    "orfann_submit": "orfann 注释（/api/submit）",
    "identify_classify": "identify 鉴定（classify → status → export）",
    "merge": "合并 organism / metadata",
    "build": "生成提交包（build_package）",
}

#: 步骤终态
STEP_STATUSES = ("pending", "running", "done", "degraded", "failed", "skipped")

DEFAULT_WAIT_TIMEOUT = 600.0
MIN_WAIT_TIMEOUT = 5.0
MAX_WAIT_TIMEOUT = 3600.0


# ---------------------------------------------------------------------------
# 状态文件
# ---------------------------------------------------------------------------
def pipelines_dir() -> str:
    p = (os.environ.get("NCBISUB_PIPELINES_DIR", "").strip()
         or os.path.join(MODULE_DIR, "pipelines"))
    os.makedirs(p, exist_ok=True)
    return p


def _owner_component(owner: str) -> str:
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
        return safe or "_anonymous"


def pipeline_path(pl_id: str, owner: str = "") -> str:
    """Per-user layout: pipelines/<owner>/<pl_id>.json (legacy flat fallback)."""
    if owner:
        return os.path.join(pipelines_dir(), _owner_component(owner),
                            "%s.json" % pl_id)
    return os.path.join(pipelines_dir(), "%s.json" % pl_id)


def _resolve_pipeline_path(pl_id: str) -> str:
    flat = pipeline_path(pl_id)
    if os.path.isfile(flat):
        return flat
    root = pipelines_dir()
    try:
        for name in os.listdir(root):
            nested = os.path.join(root, name, "%s.json" % pl_id)
            if os.path.isfile(nested):
                return nested
    except OSError:
        pass
    return flat


def new_pipeline_id() -> str:
    return "pl%s%s" % (time.strftime("%Y%m%d%H%M%S"), uuid.uuid4().hex[:6])


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def write_state(state: dict) -> None:
    """原子写 ``pipelines/<pl_id>.json``（临时文件 + os.replace）。"""
    path = pipeline_path(state["pipeline_id"], state.get("owner") or "")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    state["updated"] = _now()
    fd, tmp = tempfile.mkstemp(prefix=".pl_", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        common.replace_with_retry(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.register_job(
                "ncbi", state["pipeline_id"],
                owner=state.get("owner", ""), user_uid=state.get("user_id", ""),
                title="NCBI submission · %s" % (state.get("filename") or state["pipeline_id"]),
                status=state.get("status") or "queued",
                message=state.get("error") or "",
                url="/ncbisub/pipeline/" + state["pipeline_id"],
                public=False,
                meta={"filename": state.get("filename"),
                      "project": state.get("project_name")})
        except Exception:
            pass


def read_state(pl_id: str):
    if not PL_ID_RE.match(pl_id or ""):
        return None
    path = _resolve_pipeline_path(pl_id)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


# ---------------------------------------------------------------------------
# 步骤计时
# ---------------------------------------------------------------------------
def _new_step() -> dict:
    return {"status": "pending", "started": "", "finished": "", "elapsed_s": 0.0,
            "error": "", "job_id": ""}


def _begin(state: dict, name: str) -> float:
    step = state["steps"][name]
    step["status"] = "running"
    step["started"] = _now()
    step["finished"] = ""
    step["error"] = ""
    step["elapsed_s"] = 0.0
    t0 = time.time()
    write_state(state)
    return t0


def _end(state: dict, name: str, status: str, t0: float = None, **extra) -> None:
    step = state["steps"][name]
    step["status"] = status
    step["finished"] = _now()
    if t0 is not None:
        step["elapsed_s"] = round(max(0.0, time.time() - t0), 2)
    for key, value in extra.items():
        step[key] = value
    write_state(state)


def _skip_pending(state: dict) -> None:
    for name in STEPS:
        step = state["steps"][name]
        if step.get("status") in ("pending", "running"):
            step["status"] = "skipped"


def _finish(state: dict, status: str, error: str = "") -> None:
    state["status"] = status
    state["error"] = error
    if status != "done":
        _skip_pending(state)
    try:
        started = state.get("_started_ts") or 0.0
        state["elapsed_s"] = round(max(0.0, time.time() - float(started)), 2)
    except (TypeError, ValueError):
        state["elapsed_s"] = 0.0
    state.pop("_started_ts", None)
    write_state(state)


# ---------------------------------------------------------------------------
# 公开入口
# ---------------------------------------------------------------------------
def start(payload: dict, deps: dict) -> dict:
    """建状态 + 起后台线程；立即返回 ``state``（status=queued）。

    ``deps``::

        packages_dir  str            输出根目录（packages/）
        t2a_bin       str | None     table2asn 可执行文件
        sweep         callable       build 前懒清过期包（可选）
        ledger_record callable(manifest) 台账写入（可选）

    ``payload``::

        fasta_text / filename / meta_tsv_text
        common        _common_inputs() 的结果
        file_level    _file_level() 的结果
        wait_timeout  float（默认 600s）
    """
    pl_id = new_pipeline_id()
    wait_timeout = _clamp_timeout(payload.get("wait_timeout"))
    state = {
        "pipeline_id": pl_id,
        "status": "queued",
        "created": _now(),
        "updated": _now(),
        "user_id": payload.get("user_id") or "",
        "owner": payload.get("owner") or "",
        "filename": payload.get("filename") or "",
        "project_name": (payload.get("common") or {}).get("project_name") or "",
        "wait_timeout": wait_timeout,
        "orfann_job": "",
        "identify_job": "",
        "package_id": "",
        "error": "",
        "warnings": [],
        "steps": dict((name, _new_step()) for name in STEPS),
        "elapsed_s": 0.0,
        "_started_ts": time.time(),
    }
    write_state(state)
    # 线程会就地改 state；返回给调用方的必须是 queued 快照
    queued_snapshot = json.loads(json.dumps(state))
    thread = threading.Thread(target=_run_safe, args=(state, payload, deps),
                              name="pipeline-%s" % pl_id, daemon=True)
    thread.start()
    return queued_snapshot


def _clamp_timeout(value) -> float:
    try:
        raw = float(value)
    except (TypeError, ValueError):
        raw = DEFAULT_WAIT_TIMEOUT
    return max(MIN_WAIT_TIMEOUT, min(MAX_WAIT_TIMEOUT, raw))


def _run_safe(state: dict, payload: dict, deps: dict) -> None:
    """线程外壳：任何未捕获异常都落成 failed 状态，不能静默死掉。"""
    try:
        with _PIPELINE_SEM:
            with pvdb_sso.job_lease("ncbisub", state.get("user_id") or ""):
                _run(state, payload, deps)
    except Exception as exc:  # pragma: no cover - 防御
        try:
            state["status"] = "failed"
            state["error"] = "内部错误: %s" % exc
            _skip_pending(state)
            _finish(state, "failed", state["error"])
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 主流程（后台线程）
# ---------------------------------------------------------------------------
def _run(state: dict, payload: dict, deps: dict) -> None:
    fasta_text = str(payload.get("fasta_text") or "")
    filename = payload.get("filename") or "input.fna"
    common_in = dict(payload.get("common") or {})
    file_level = dict(payload.get("file_level") or {})
    wait_timeout = _clamp_timeout(payload.get("wait_timeout"))
    warnings = []
    state["status"] = "running"
    write_state(state)

    # 1. orfann：同步 201，拿 job id
    t0 = _begin(state, "orfann_submit")
    try:
        submitted = common.submit_orfann(
            fasta_text, filename, mode="fast", wait_timeout=wait_timeout)
    except bs.BuildError as exc:
        _end(state, "orfann_submit", "failed", t0, error=str(exc))
        state["warnings"] = warnings
        _finish(state, "failed", str(exc))
        return
    except Exception as exc:  # pragma: no cover - 防御
        msg = "orfann 调用异常: %s" % exc
        _end(state, "orfann_submit", "failed", t0, error=msg)
        state["warnings"] = warnings
        _finish(state, "failed", msg)
        return
    state["orfann_job"] = submitted.get("job") or ""
    _end(state, "orfann_submit", "done", t0,
         job_id=state["orfann_job"],
         genomes=len(submitted.get("genomes") or []),
         n_orfs=submitted.get("n_orfs") or 0)

    # 2. identify：不可达/超时/no_result 一律降级，不阻断
    t0 = _begin(state, "identify_classify")
    metab = {"job_id": "", "status": "", "export": None}
    try:
        metab = common.run_identify(
            fasta_text, filename, wait_timeout=wait_timeout)
        warnings += list(metab.get("warnings") or [])
        state["identify_job"] = metab.get("job_id") or ""
        if metab.get("export") is not None:
            _end(state, "identify_classify", "done", t0,
                 job_id=state["identify_job"],
                 identify_status=metab.get("status") or "")
        else:
            _end(state, "identify_classify", "degraded", t0,
                 job_id=state["identify_job"],
                 identify_status=metab.get("status") or "",
                 error="；".join(metab.get("warnings") or [])
                 or "identify 无可用导出")
    except bs.BuildError as exc:
        warnings.append("identify 不可用，已降级为占位 organism：%s" % exc)
        _end(state, "identify_classify", "degraded", t0, error=str(exc))
        metab = {"job_id": "", "status": "", "export": None}
    except Exception as exc:  # pragma: no cover - 防御
        warnings.append("identify 调用异常，已降级为占位 organism：%s" % exc)
        _end(state, "identify_classify", "degraded", t0, error=str(exc))
        metab = {"job_id": "", "status": "", "export": None}
    state["warnings"] = warnings
    write_state(state)

    # 3. merge：orfann 导出 + identify contigs -> genomes/meta_rows
    t0 = _begin(state, "merge")
    try:
        blob = common.fetch_orfann_zip(state["orfann_job"])
        records, tbl_text = common.load_orfann_bundle(blob)
        contigs = {}
        if metab.get("export") is not None:
            contigs, w = common.contigs_from_export(metab["export"])
            warnings += w
        else:
            warnings.append("identify 不可用：organism 全部使用占位命名，"
                            "提交前需替换")
        genomes, meta_rows, w = common.annotate_records(
            records, contigs, common_in.get("genome_type") or "RNA")
        warnings += w
        meta_rows, w = common.overlay_metadata(
            meta_rows, payload.get("meta_tsv_text"), "metadata_tsv_upload")
        warnings += w
    except bs.BuildError as exc:
        _end(state, "merge", "failed", t0, error=str(exc))
        state["warnings"] = warnings
        _finish(state, "failed", str(exc))
        return
    except Exception as exc:  # pragma: no cover - 防御
        msg = "合并失败: %s" % exc
        _end(state, "merge", "failed", t0, error=msg)
        state["warnings"] = warnings
        _finish(state, "failed", msg)
        return
    _end(state, "merge", "done", t0,
         sequences=len(genomes), metadata_rows=len(meta_rows))
    state["warnings"] = warnings

    # 4. build
    t0 = _begin(state, "build")
    inputs = dict(common_in)
    inputs.update({
        "genomes": genomes,
        "meta_rows": meta_rows,
        "tbl_text": tbl_text,
        "file_level": file_level,
        "warnings": list(warnings),
        "input_mode": "pipeline",
        "user_id": state.get("user_id") or "",
        "owner": state.get("owner") or "",
        "t2a_bin": deps.get("t2a_bin"),
        "out_root": deps.get("packages_dir"),
    })
    sweep = deps.get("sweep")
    if callable(sweep):
        try:
            sweep()
        except Exception as exc:  # pragma: no cover - 清理失败不影响构建
            warnings.append("TTL 清理失败（不影响构建）: %s" % exc)
    try:
        manifest = bs.build_package(inputs)
    except bs.BuildError as exc:
        _end(state, "build", "failed", t0, error=str(exc))
        state["warnings"] = warnings
        _finish(state, "failed", str(exc))
        return
    except Exception as exc:  # pragma: no cover - 防御
        msg = "构建内部错误: %s" % exc
        _end(state, "build", "failed", t0, error=msg)
        state["warnings"] = warnings
        _finish(state, "failed", msg)
        return

    state["package_id"] = manifest.get("package_id") or ""
    _end(state, "build", "done", t0, package_id=state["package_id"],
         sequences=(manifest.get("counts") or {}).get("sequences", 0))

    record = deps.get("ledger_record")
    if callable(record):
        try:
            record(manifest)
        except Exception as exc:  # pragma: no cover - 台账失败不影响交付
            warnings.append("台账写入失败: %s" % exc)

    state["warnings"] = warnings
    _finish(state, "done")


def public_state(state: dict) -> dict:
    """去掉内部字段，供 JSON API 直接返回。"""
    out = dict(state or {})
    out.pop("_started_ts", None)
    return out
