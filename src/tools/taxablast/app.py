# -*- coding: utf-8 -*-
"""src/tools/taxablast — ICTV TaxaBLAST 独立服务（Flask）。

把 ICTV 的 TaxaBLAST 分类引擎（Docker 镜像 curtish/ictv_taxablast）包装成
不依赖 Drupal / MySQL 的 Web 服务：

  POST /api/jobs                 上传 FASTA（多文件）并排队
  GET  /api/jobs/<job_id>        任务状态 + 精简结果
  GET  /api/jobs/<job_id>/result.json
  GET  /api/jobs/<job_id>/files/<name>
  GET  /api/jobs/<job_id>/download.zip
  GET  /api/health

运行：gunicorn -w 1 --threads 8 -b 127.0.0.1:5031 app:app
（必须单 worker：任务队列在进程内，多 worker 会各跑一份。）
"""

import csv
import html as _html
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

import ictv_remote

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("TAXABLAST_DATA", "/opt/plant_virus_db/taxablast_data"))
JOBS_DIR = DATA_DIR / "jobs"
DB_PATH = DATA_DIR / "taxablast.db"
IMAGE = os.environ.get(
    "TAXABLAST_IMAGE",
    "docker.1panel.live/curtish/ictv_taxablast:VMR_MSL41.v1.20260320.exemplar_only2.c8f06da",
)
RUNTIME = os.environ.get("TAXABLAST_RUNTIME", "podman")
CONTAINER_CPUS = os.environ.get("TAXABLAST_CPUS", "3")
CONTAINER_MEMORY = os.environ.get("TAXABLAST_MEMORY", "6g")
JOB_TIMEOUT = int(os.environ.get("TAXABLAST_TIMEOUT", "1800"))
RETENTION_DAYS = int(os.environ.get("TAXABLAST_RETENTION_DAYS", "3"))
MAX_JOBS = int(os.environ.get("TAXABLAST_MAX_JOBS", "200"))
MAX_TOTAL_BYTES = int(os.environ.get("TAXABLAST_MAX_BYTES", str(500 * 1024 * 1024)))
MAX_RECORDS = int(os.environ.get("TAXABLAST_MAX_RECORDS", "100"))
DAILY_LIMIT = int(os.environ.get("TAXABLAST_DAILY_LIMIT", "50"))
MIN_FREE_BYTES = int(os.environ.get("TAXABLAST_MIN_FREE_BYTES", str(2 * 1024 ** 3)))
# SELinux 关闭（服务器 getenforce=Disabled）时不要加 :Z；开启的机器可设 ":Z"
MOUNT_SUFFIX = os.environ.get("TAXABLAST_MOUNT_SUFFIX", "")

# 运行后端：local = 本地 Podman 镜像；ictv = 转发 ICTV 公共服务
BACKEND = os.environ.get("TAXABLAST_BACKEND", "local").strip().lower()
if BACKEND not in ("local", "ictv"):
    BACKEND = "local"
ICTV_MIN_INTERVAL = float(os.environ.get("TAXABLAST_ICTV_MIN_INTERVAL", "5"))
_remote_submit_lock = threading.Lock()
_last_remote_submit = 0.0

TASKS = {
    "blastn": "核苷酸 → 核苷酸（常规）",
    "megablast": "核苷酸 → 核苷酸（相近序列，快）",
    "dc-megablast": "核苷酸 → 核苷酸（远缘，慢）",
    "blastp": "蛋白 → 蛋白",
    "blastx": "核苷酸（按六框翻译）→ 蛋白",
}

# Taxonomic rank order used by the result CSV/TSV/lineage export (same order
# as the UI's RANKS list in static/app.js).
RANKS = ["realm", "subrealm", "kingdom", "subkingdom", "phylum", "subphylum",
         "class", "subclass", "order", "suborder", "family", "subfamily",
         "genus", "subgenus", "species"]

FASTA_EXTS = {".fa", ".fasta", ".fna", ".fas", ".seq", ".txt", ".faa"}
SAFE_DOWNLOAD_EXTS = {".csv", ".html", ".json", ".txt", ".tsv"}
MIMETYPES = {
    ".csv": "text/csv",
    ".html": "text/html",
    ".json": "application/json",
    ".txt": "text/plain",
    ".tsv": "text/tab-separated-values",
}
SEQ_CHARS = re.compile(r"^[A-Za-z*.\-]+$")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_TOTAL_BYTES + 16 * 1024 * 1024
try:
    app.json.ensure_ascii = False
except Exception:
    app.config["JSON_AS_ASCII"] = False

# 共享登录态 / 访客 cookie / 配额（线上存在该模块；本地开发可缺省）
sys.path.insert(0, "/opt/plant_virus_db")
try:
    import pvdb_sso  # type: ignore

    pvdb_sso.install_identity(app)
except Exception:  # pragma: no cover - 本地开发没有该模块
    pvdb_sso = None

try:
    import pvdb_jobs  # type: ignore
except Exception:  # pragma: no cover - local dev / first deploy
    pvdb_jobs = None


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- 存储

def _connect():
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_storage():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                status TEXT NOT NULL,
                task TEXT NOT NULL,
                max_target_seqs INTEGER NOT NULL,
                max_hsps INTEGER NOT NULL,
                file_count INTEGER NOT NULL DEFAULT 0,
                sequence_count INTEGER NOT NULL DEFAULT 0,
                total_bytes INTEGER NOT NULL DEFAULT 0,
                message TEXT,
                owner TEXT,
                user_uid TEXT,
                input_names TEXT,
                name TEXT
            );
            CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created);
            """
        )
        cols = [r[1] for r in conn.execute("PRAGMA table_info(jobs)")]
        if "name" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN name TEXT")
        # 服务重启后不可能还有活任务，避免永久 running
        conn.execute(
            "UPDATE jobs SET status='error', updated=?, message=? "
            "WHERE status IN ('queued','running')",
            (time.time(), "service restarted before the job finished; please resubmit"),
        )
        conn.commit()


def _row_to_job(row):
    if row is None:
        return None
    job = dict(row)
    try:
        job["input_names"] = json.loads(job.get("input_names") or "[]")
    except Exception:
        job["input_names"] = []
    return job


def get_job(job_id):
    with _connect() as conn:
        return _row_to_job(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


def _owner_component(owner):
    if pvdb_sso is not None and hasattr(pvdb_sso, "owner_dir_name"):
        return pvdb_sso.owner_dir_name(owner)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
    return safe or "_anonymous"


def job_dir(job_id, owner=None):
    """Per-user layout: JOBS_DIR/<owner>/<job_id> (legacy flat fallback)."""
    if owner:
        return JOBS_DIR / _owner_component(owner) / job_id
    return JOBS_DIR / job_id


def resolve_job_dir(job_id, owner=None):
    if owner is None:
        job = get_job(job_id)
        owner = (job or {}).get("owner") or ""
    if owner:
        nested = JOBS_DIR / _owner_component(owner) / job_id
        if nested.exists():
            return nested
    legacy = JOBS_DIR / job_id
    if legacy.exists():
        return legacy
    return job_dir(job_id, owner)


def update_job(job_id, **fields):
    fields["updated"] = time.time()
    keys = ", ".join(f"{k}=?" for k in fields)
    values = list(fields.values()) + [job_id]
    with _connect() as conn:
        conn.execute(f"UPDATE jobs SET {keys} WHERE id=?", values)
        conn.commit()
    try:
        _register_job(get_job(job_id))
    except Exception:
        pass


TERMINAL_STATUS = {"complete", "error", "cancelled"}


def _job_name(job):
    """Custom name, else the first uploaded filename, else a short job UID."""
    name = (job.get("name") or "").strip()
    if name:
        return name
    for item in job.get("input_names") or []:
        candidate = item.get("name") if isinstance(item, dict) else str(item)
        if candidate and candidate.strip():
            return candidate.strip()
    return "TaxaBLAST " + (job.get("id") or "")[:8]


def public_job(job):
    """Job payload safe to hand out on a shareable /?job=<uid> link.

    The full job UID is the capability: anyone with it can read the job (like
    ICTV TaxaBLAST's job UID).  Owner / user UID are deliberately omitted.
    """
    now = time.time()
    created = float(job.get("created") or 0)
    updated = float(job.get("updated") or 0)
    status = job.get("status") or ""
    if status in TERMINAL_STATUS and updated:
        duration = max(0.0, updated - created)
    elif created:
        duration = max(0.0, now - created)
    else:
        duration = None
    return {
        "id": job["id"],
        "name": _job_name(job),
        "created": created,
        "updated": updated,
        "status": status,
        "task": job.get("task"),
        "max_target_seqs": job.get("max_target_seqs"),
        "max_hsps": job.get("max_hsps"),
        "file_count": job.get("file_count"),
        "sequence_count": job.get("sequence_count"),
        "total_bytes": job.get("total_bytes"),
        "message": job.get("message"),
        "input_names": job.get("input_names") or [],
        "duration": round(duration, 1) if duration is not None else None,
        "retention_days": RETENTION_DAYS,
        "expires_at": (created + RETENTION_DAYS * 86400) if created else None,
        "backend": BACKEND,
        "engine": (IMAGE if BACKEND == "local"
                   else "ICTV TaxaBLAST (app.ictv.global)"),
    }


def _register_job(job):
    """Mirror the job into the platform-wide registry (Task Center)."""
    if pvdb_jobs is None or not job:
        return
    try:
        pvdb_jobs.register_job(
            "taxablast", job["id"],
            owner=job.get("owner") or "",
            user_uid=job.get("user_uid") or "",
            title=_job_name(job),
            status=job.get("status") or "queued",
            message=job.get("message") or "",
            url="/taxablast/?job=" + job["id"],
            public=True,
            meta={"task": job.get("task"),
                  "files": job.get("file_count"),
                  "sequences": job.get("sequence_count"),
                  "retention_days": RETENTION_DAYS},
            created=job.get("created"),
        )
    except Exception:
        pass


def _unregister_job(job_id):
    if pvdb_jobs is None or not job_id:
        return
    try:
        pvdb_jobs.remove_job("taxablast", job_id)
    except Exception:
        pass


# ---------------------------------------------------------------- 输入校验

def _validate_fasta_file(path: Path, filename: str):
    """逐行校验已落盘的 FASTA，返回记录数（内存占用与文件大小无关）。"""
    records = 0
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                if line.startswith(">"):
                    records += 1
                    continue
                if records == 0:
                    raise InputError(f"{filename}: sequence data before the first '>' header")
                if not SEQ_CHARS.match(line):
                    raise InputError(f"{filename}: invalid character in sequence line")
    except UnicodeDecodeError:
        raise InputError(f"{filename}: not UTF-8 text (binary or compressed files are not supported)")
    if records == 0:
        raise InputError(f"{filename}: no FASTA records found")
    return records


def _stage_one(upload, dest: Path, filename: str):
    """流式写入磁盘，避免 500MB 上传把整个文件读进内存。"""
    size = 0
    with open(dest, "wb") as out:
        while True:
            chunk = upload.stream.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_TOTAL_BYTES:
                raise InputError(
                    f"{filename}: file exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MB"
                )
            out.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise InputError(f"{filename}: empty file")
    try:
        records = _validate_fasta_file(dest, filename)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return records, size


def stage_uploads(files, owner=""):
    """保存上传文件到任务目录，返回 (job_id, job_dir, seq_in, input_names, records, total_bytes)。"""
    if not files:
        raise InputError("no files uploaded")
    job_id = uuid.uuid4().hex
    job_path = job_dir(job_id, owner)
    job_path.mkdir(parents=True, exist_ok=True)
    seq_in = job_path / "seq_in"
    seq_in.mkdir(parents=True, exist_ok=False)

    total_bytes = 0
    total_records = 0
    input_names = []
    used_names = set()

    try:
        for index, upload in enumerate(files):
            original = Path(upload.filename or "").name
            safe = secure_filename(original) or f"input_{index + 1}.fasta"
            if Path(safe).suffix.lower() not in FASTA_EXTS:
                raise InputError(
                    f"{original or safe}: unsupported extension; allowed: "
                    + ", ".join(sorted(FASTA_EXTS))
                )
            # 防止重名覆盖
            stem, suffix = Path(safe).stem, Path(safe).suffix
            candidate = safe
            n = 2
            while candidate.lower() in used_names:
                candidate = f"{stem}_{n}{suffix}"
                n += 1
            used_names.add(candidate.lower())

            records, size = _stage_one(upload, seq_in / candidate, original or candidate)
            total_bytes += size
            if total_bytes > MAX_TOTAL_BYTES:
                raise InputError(
                    f"total upload exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MB"
                )
            total_records += records
            if total_records > MAX_RECORDS:
                raise InputError(f"too many FASTA records (limit {MAX_RECORDS})")

            input_names.append({"name": original or candidate, "stored": candidate,
                                "records": records, "bytes": size})
    except Exception:
        shutil.rmtree(job_path, ignore_errors=True)
        raise

    return job_id, job_path, seq_in, input_names, total_records, total_bytes


# ---------------------------------------------------------------- 运行容器

def container_available():
    try:
        proc = subprocess.run(
            [RUNTIME, "image", "exists", IMAGE],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        return proc.returncode == 0
    except Exception:
        return False


def backend_ready():
    if BACKEND == "ictv":
        return ictv_remote.client.probe()
    return container_available()


def _remote_meta_path(job_id):
    return resolve_job_dir(job_id) / "remote.json"


def _read_remote_meta(job_id):
    try:
        return json.loads(_remote_meta_path(job_id).read_text(encoding="utf-8"))
    except Exception:
        return None


def build_command(seq_in: Path, out_dir: Path, task: str, max_target_seqs: int, max_hsps: int):
    return [
        RUNTIME, "run", "--rm",
        "--network", "none",
        "--cpus", CONTAINER_CPUS,
        "--memory", CONTAINER_MEMORY,
        "--security-opt", "no-new-privileges",
        "-v", f"{seq_in}:/seq_in{MOUNT_SUFFIX}",
        "-v", f"{out_dir}:/tax_out{MOUNT_SUFFIX}",
        IMAGE,
        "./taxablast",
        "-task", task,
        "-indir", "/seq_in",
        "-outdir", "/tax_out",
        "-max_target_seqs", str(max_target_seqs),
        "-max_hsps", str(max_hsps),
    ]


def summarize(result):
    """把完整 tax_results.json 压成前端列表需要的精简结构。"""
    out = {
        "database_title": result.get("database_title"),
        "program_name": result.get("program_name"),
        "task": result.get("task"),
        "files": [],
        "errors": result.get("errors") or [],
    }
    for f in result.get("files") or []:
        item = {"filename": f.get("filename"), "errors": f.get("errors") or [], "sequences": []}
        for s in f.get("sequences") or []:
            hits = s.get("hits") or []
            top = hits[0] if hits else None
            item["sequences"].append({
                "qseqid": s.get("qseqid"),
                "length": s.get("sequence_length"),
                "status": s.get("status"),
                "errors": s.get("errors") or [],
                "hit_count": len(hits),
                "top_hit": ({
                    "sseqid": top.get("sseqid"),
                    "pident": top.get("pident"),
                    "evalue": top.get("evalue"),
                    "bitscore": top.get("bitscore"),
                    "length": top.get("length"),
                    "qstart": top.get("qstart"),
                    "qend": top.get("qend"),
                    "lineage": ((top.get("sseq_ictv") or {}).get("lineage") or {}),
                    "segment_name": (top.get("sseq_ictv") or {}).get("segment_name"),
                    "isolate_exemplar": (top.get("sseq_ictv") or {}).get("isolate_exemplar"),
                } if top else None),
            })
        out["files"].append(item)
    return out


def run_job(job_id):
    job = get_job(job_id)
    if not job:
        return
    if BACKEND == "ictv":
        return run_remote_job(job_id, job)
    job_dir = resolve_job_dir(job_id, job.get("owner"))
    seq_in = job_dir / "seq_in"
    out_dir = job_dir / "tax_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = job_dir / "job.log"

    update_job(job_id, status="running", message=None)
    cmd = build_command(seq_in, out_dir, job["task"], job["max_target_seqs"], job["max_hsps"])
    started = time.time()
    try:
        with open(log_path, "w", encoding="utf-8") as log:
            log.write("$ " + " ".join(cmd) + "\n")
            log.flush()
            proc = subprocess.Popen(
                cmd, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True, cwd=str(BASE_DIR),
            )
            try:
                exit_code = proc.wait(timeout=JOB_TIMEOUT)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), 15)
                    proc.wait(timeout=20)
                except Exception:
                    try:
                        os.killpg(os.getpgid(proc.pid), 9)
                    except Exception:
                        pass
                update_job(job_id, status="error",
                           message=f"job timed out after {JOB_TIMEOUT}s")
                return

        if exit_code != 0:
            tail = _tail(log_path)
            update_job(job_id, status="error",
                       message=f"TaxaBLAST exited with code {exit_code}. {tail}")
            return

        result_path = out_dir / "tax_results.json"
        if not result_path.exists():
            update_job(job_id, status="error",
                       message="tax_results.json was not produced. " + _tail(log_path))
            return
        result = json.loads(result_path.read_text(encoding="utf-8"))
        summary = summarize(result)
        (job_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False), encoding="utf-8"
        )
        n_hits = sum(1 for f in summary["files"] for s in f["sequences"] if s["hit_count"])
        n_seq = sum(len(f["sequences"]) for f in summary["files"])
        update_job(job_id, status="complete",
                   message=f"{n_seq} sequence(s), {n_hits} with hits, "
                           f"{time.time() - started:.1f}s")
    except Exception as exc:  # noqa: BLE001
        update_job(job_id, status="error", message=f"{type(exc).__name__}: {exc}")


def run_remote_job(job_id, job):
    """把任务转发给 ICTV 公共服务并轮询结果。"""
    global _last_remote_submit
    job_dir = resolve_job_dir(job_id, job.get("owner"))
    seq_in = job_dir / "seq_in"
    out_dir = job_dir / "tax_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = job_dir / "job.log"
    update_job(job_id, status="running", message=None)

    remote_uid = ictv_remote.anonymous_uid(job.get("owner") or "anonymous")
    started = time.time()
    try:
        inputs = []
        for item in job.get("input_names") or []:
            path = seq_in / item["stored"]
            inputs.append((item["name"], path.read_text(encoding="utf-8-sig")))
        if not inputs:
            raise RuntimeError("no input files")

        # 控制提交频率，避免把 ICTV 公共服务当成免费计算集群
        with _remote_submit_lock:
            wait = ICTV_MIN_INTERVAL - (time.time() - _last_remote_submit)
            if wait > 0:
                time.sleep(wait)
            job_uid = ictv_remote.client.submit(
                inputs, job["task"], job["max_hsps"], job["max_target_seqs"],
                job.get("input_names", [{}])[0].get("name", ""), remote_uid,
            )
            _last_remote_submit = time.time()

        _remote_meta_path(job_id).write_text(
            json.dumps({"jobUID": job_uid, "userUID": remote_uid, "files": {}},
                       ensure_ascii=False),
            encoding="utf-8",
        )

        deadline = time.time() + JOB_TIMEOUT
        last_status = "pending"
        consecutive_errors = 0
        while time.time() < deadline:
            try:
                resp = ictv_remote.client.get_job(job_uid)
                consecutive_errors = 0
            except ictv_remote.RemoteError as exc:
                # 网络抖动重试几次；持续失败则终止
                consecutive_errors += 1
                last_status = f"poll error: {exc}"
                if consecutive_errors >= 5:
                    raise RuntimeError(f"ICTV polling failed repeatedly: {exc}")
                time.sleep(3)
                continue
            status = (resp.get("status") or "").lower()
            last_status = status
            if status == "complete":
                data = resp.get("data")
                if not isinstance(data, dict) or not data.get("files"):
                    raise RuntimeError("ICTV job completed without result data")
                (out_dir / "tax_results.json").write_text(
                    json.dumps(data, ensure_ascii=False), encoding="utf-8")
                summary = summarize(data)
                (job_dir / "summary.json").write_text(
                    json.dumps(summary, ensure_ascii=False), encoding="utf-8")

                remote_files = {}
                for file in data.get("files") or []:
                    for seq in file.get("sequences") or []:
                        for kind in ("csv", "html"):
                            src = seq.get(f"blast_{kind}")
                            if src:
                                remote_files[f"{file.get('filename')}.{kind}"] = Path(src).name
                meta = _read_remote_meta(job_id) or {}
                meta["files"] = remote_files
                meta["completedAt"] = time.time()
                _remote_meta_path(job_id).write_text(
                    json.dumps(meta, ensure_ascii=False), encoding="utf-8")

                n_hits = sum(1 for f in summary["files"] for s in f["sequences"] if s["hit_count"])
                n_seq = sum(len(f["sequences"]) for f in summary["files"])
                duration = float(resp.get("duration") or (time.time() - started))
                update_job(job_id, status="complete",
                           message=f"{n_seq} sequence(s), {n_hits} with hits, "
                                   f"{duration:.1f}s (ICTV remote)")
                log_path.write_text(
                    f"ICTV jobUID: {job_uid}\nstatus: complete\n"
                    f"duration: {duration}s\nfiles: {len(remote_files)}\n",
                    encoding="utf-8")
                return

            if status in ("error", "crashed", "invalid"):
                message = resp.get("message") or status
                log_path.write_text(f"ICTV jobUID: {job_uid}\nstatus: {status}\n{message}\n",
                                    encoding="utf-8")
                update_job(job_id, status="error", message=f"ICTV: {message}")
                return
            time.sleep(3)

        update_job(job_id, status="error",
                   message=f"ICTV job timed out after {JOB_TIMEOUT}s (last status: {last_status})")
    except Exception as exc:  # noqa: BLE001
        try:
            log_path.write_text(f"remote error: {type(exc).__name__}: {exc}\n", encoding="utf-8")
        except Exception:
            pass
        update_job(job_id, status="error", message=f"{type(exc).__name__}: {exc}")


def _tail(path: Path, limit=2000):
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    return data[-limit:].strip()


# ---------------------------------------------------------------- 清理

def cleanup_old_jobs():
    cutoff = time.time() - RETENTION_DAYS * 86400
    with _connect() as conn:
        rows = conn.execute("SELECT id,owner FROM jobs WHERE created < ?", (cutoff,)).fetchall()
        for row in rows:
            shutil.rmtree(resolve_job_dir(row["id"], row["owner"]), ignore_errors=True)
            shutil.rmtree(JOBS_DIR / row["id"], ignore_errors=True)  # legacy flat
            conn.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
            _unregister_job(row["id"])
        # 兜底：数量上限只淘汰已经超过保留期的任务，绝不早于 3 天删除。
        extra = conn.execute(
            "SELECT id,owner FROM jobs WHERE created < ? "
            "ORDER BY created DESC LIMIT -1 OFFSET ?", (cutoff, MAX_JOBS)
        ).fetchall()
        for row in extra:
            shutil.rmtree(resolve_job_dir(row["id"], row["owner"]), ignore_errors=True)
            shutil.rmtree(JOBS_DIR / row["id"], ignore_errors=True)
            conn.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
            _unregister_job(row["id"])
        conn.commit()


def cleanup_loop():
    while True:
        try:
            cleanup_old_jobs()
        except Exception:
            pass
        time.sleep(6 * 3600)


# ---------------------------------------------------------------- 路由

@app.route("/")
def index():
    return render_template("index.html", limits={
        "max_mb": MAX_TOTAL_BYTES // (1024 * 1024),
        "max_records": MAX_RECORDS,
        "tasks": TASKS,
        "retention_days": RETENTION_DAYS,
    }, backend=BACKEND, remote_url=ictv_remote.client._app_url or "https://app.ictv.global",
       embed=request.args.get("embed") == "1")


@app.route("/api/health")
def api_health():
    usage = shutil.disk_usage(str(DATA_DIR))
    ready = backend_ready()
    payload = {
        "ok": True,
        "backend": BACKEND,
        "ready": ready,
        # 旧前端字段：本地模式表示镜像存在；外接模式没有本地镜像，返回 null
        "image_present": ready if BACKEND == "local" else None,
        "runtime": RUNTIME,
        "image": IMAGE,
        "disk_free_gb": round(usage.free / 1024 ** 3, 2),
        "limits": {"max_bytes": MAX_TOTAL_BYTES, "max_records": MAX_RECORDS},
        "retention_days": RETENTION_DAYS,
        "max_jobs": MAX_JOBS,
    }
    if BACKEND == "ictv":
        payload["remote_url"] = ictv_remote.client._app_url or "https://app.ictv.global"
        payload["remote_error"] = ictv_remote.client.last_error
    return jsonify(payload)


@app.route("/api/jobs", methods=["POST"])
def api_create_job():
    task = (request.form.get("task") or "").strip()
    if task not in TASKS:
        return jsonify({"error": f"invalid task; allowed: {', '.join(TASKS)}"}), 400
    try:
        max_target_seqs = int(request.form.get("max_target_seqs") or 25)
        max_hsps = int(request.form.get("max_hsps") or 25)
    except ValueError:
        return jsonify({"error": "max_target_seqs / max_hsps must be integers"}), 400
    if not 1 <= max_target_seqs <= 500:
        return jsonify({"error": "max_target_seqs must be between 1 and 500"}), 400
    if not 1 <= max_hsps <= 100:
        return jsonify({"error": "max_hsps must be between 1 and 100"}), 400

    if not backend_ready():
        if BACKEND == "ictv":
            detail = ictv_remote.client.last_error or "ICTV service is not reachable"
            return jsonify({"error": f"ICTV TaxaBLAST 公共服务暂时不可用：{detail}"}), 503
        return jsonify({"error": "TaxaBLAST container image is not available on this server"}), 503
    usage = shutil.disk_usage(str(DATA_DIR))
    if usage.free < MIN_FREE_BYTES:
        return jsonify({"error": "server disk space is running low; try again later"}), 503

    name = (request.form.get("name") or "").strip()
    if len(name) > 200:
        return jsonify({"error": "job name must be at most 200 characters"}), 400

    user = getattr(g, "pvdb_user", None)
    owner = getattr(g, "pvdb_owner", None) or "anonymous"

    try:
        job_id, job_dir, seq_in, names, n_records, n_bytes = stage_uploads(
            request.files.getlist("files"), owner=owner)
    except InputError as exc:
        return jsonify({"error": str(exc)}), 400

    if pvdb_sso is not None and user:
        allowed, used = pvdb_sso.quota_consume(
            str(DB_PATH), "taxablast", user["uid"], DAILY_LIMIT)
        if not allowed:
            shutil.rmtree(job_dir, ignore_errors=True)
            return jsonify({"error": f"daily TaxaBLAST limit reached ({used}/{DAILY_LIMIT})"}), 429

    now = time.time()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO jobs(id,created,updated,status,task,max_target_seqs,max_hsps,"
            "file_count,sequence_count,total_bytes,message,owner,user_uid,input_names,name) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, now, now, "queued", task, max_target_seqs, max_hsps,
             len(names), n_records, n_bytes, None, owner,
             user["uid"] if user else None,
             json.dumps(names, ensure_ascii=False), name or None),
        )
        conn.commit()

    _register_job(get_job(job_id))
    executor.submit(run_job, job_id)
    return jsonify({"job": public_job(get_job(job_id))}), 202


@app.route("/api/jobs/<job_id>")
def api_get_job(job_id):
    job = get_job(job_id)
    if not job:
        abort(404)
    payload = {"job": public_job(job)}
    summary_path = resolve_job_dir(job_id, job.get("owner")) / "summary.json"
    if job["status"] == "complete" and summary_path.exists():
        try:
            payload["summary"] = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            payload["summary"] = None
    return jsonify(payload)


@app.route("/api/jobs/<job_id>/result.json")
def api_result(job_id):
    job = get_job(job_id)
    if not job:
        abort(404)
    path = resolve_job_dir(job_id, job.get("owner")) / "tax_out" / "tax_results.json"
    if not path.exists():
        abort(404)
    return send_file(path, mimetype="application/json", as_attachment=True,
                     download_name=f"tax_results_{job_id[:8]}.json")


def _taxa_result_path(job_id, job):
    return resolve_job_dir(job_id, job.get("owner")) / "tax_out" / "tax_results.json"


def _taxa_load_result(job_id, job):
    path = _taxa_result_path(job_id, job)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _taxa_flatten_rows(result):
    rows = []
    for file_doc in result.get("files") or []:
        filename = file_doc.get("filename") or ""
        for seq in file_doc.get("sequences") or []:
            hits = seq.get("hits") or []
            base = {
                "filename": filename,
                "qseqid": seq.get("qseqid") or "",
                "sequence_length": seq.get("sequence_length") or "",
                "status": seq.get("status") or "",
                "blast_csv": basename_path(seq.get("blast_csv")),
                "blast_html": basename_path(seq.get("blast_html")),
            }
            if not hits:
                row = dict(base)
                row.update({"sseqid": "", "species": "", "lineage": "",
                            "pident": "", "ppos": "", "hit_length": "",
                            "qstart": "", "qend": "", "sstart": "", "send": "",
                            "evalue": "", "bitscore": ""})
                rows.append(row)
                continue
            for hit in hits:
                meta = hit.get("sseq_ictv") or {}
                lin = meta.get("lineage") or {}
                lineage = " > ".join(str(lin.get(r) or "") for r in RANKS
                                     if lin.get(r))
                row = dict(base)
                row.update({
                    "sseqid": hit.get("sseqid") or "",
                    "species": lin.get("species") or "",
                    "lineage": lineage,
                    "pident": hit.get("pident", ""),
                    "ppos": hit.get("ppos", ""),
                    "hit_length": hit.get("length", ""),
                    "qstart": hit.get("qstart", ""),
                    "qend": hit.get("qend", ""),
                    "sstart": hit.get("sstart", ""),
                    "send": hit.get("send", ""),
                    "evalue": hit.get("evalue", ""),
                    "bitscore": hit.get("bitscore", ""),
                })
                rows.append(row)
    return rows


def basename_path(path):
    if not path:
        return ""
    return str(path).replace("\\", "/").split("/")[-1]


TAXA_EXPORT_COLS = ["filename", "qseqid", "sequence_length", "status",
                    "sseqid", "species", "lineage", "pident", "ppos",
                    "hit_length", "qstart", "qend", "sstart", "send",
                    "evalue", "bitscore", "blast_csv", "blast_html"]


def _taxa_table_bytes(result, delimiter):
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(TAXA_EXPORT_COLS)
    for row in _taxa_flatten_rows(result):
        writer.writerow([row.get(c, "") for c in TAXA_EXPORT_COLS])
    return buf.getvalue().encode("utf-8")


def _taxa_summary_svg(result, job_id):
    rows = _taxa_flatten_rows(result)
    hits = [r for r in rows if r.get("sseqid")]
    top = {}
    for r in hits:
        key = (r.get("filename"), r.get("qseqid"))
        if key not in top:
            top[key] = r
    items = list(top.values())[:24]
    width = 1100
    row_h = 30
    height = max(180, 110 + row_h * max(1, len(items)))
    esc = _html.escape
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" font-family="Arial,Helvetica,sans-serif">'
        % (width, height, width, height),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (width, height),
        '<text x="30" y="32" font-size="17" font-weight="700" fill="#1a5276">'
        'TaxaBLAST hit summary · job %s</text>' % esc(job_id[:8]),
        '<text x="30" y="54" font-size="11.5" fill="#556">'
        'Top hit per query (%d queries, %d hit rows) · bar = %% identity'
        % (len(top), len(hits)) + '</text>',
        '<text x="30" y="78" font-size="11" fill="#556">Task: %s · Program: %s'
        % (esc(str(result.get("task") or "-")),
           esc(str(result.get("program_name") or "-"))) + '</text>',
    ]
    bar_x, bar_w = 330, 560
    for i, r in enumerate(items):
        y = 100 + i * row_h
        try:
            pident = max(0.0, min(100.0, float(r.get("pident") or 0)))
        except (TypeError, ValueError):
            pident = 0.0
        fill = "#2c6e49" if pident >= 90 else ("#d97706" if pident >= 70 else "#b3402e")
        label = "%s · %s" % (r.get("qseqid") or "", r.get("species") or r.get("sseqid") or "")
        if len(label) > 44:
            label = label[:43] + "…"
        parts.append(
            '<text x="%d" y="%d" text-anchor="end" font-size="10.5" fill="#1c2733">%s</text>'
            % (bar_x - 10, y + 14, esc(label)))
        parts.append(
            '<rect x="%d" y="%d" width="%d" height="15" rx="2" fill="#e6edf3"/>'
            % (bar_x, y + 2, bar_w))
        parts.append(
            '<rect x="%d" y="%d" width="%.1f" height="15" rx="2" fill="%s"/>'
            % (bar_x, y + 2, bar_w * pident / 100.0, fill))
        parts.append(
            '<text x="%d" y="%d" font-size="10.5" fill="#1c2733">%.1f%% · E=%s</text>'
            % (bar_x + bar_w + 10, y + 14, pident, esc(str(r.get("evalue") or "-"))))
        ref = r.get("sseqid") or ""
        if len(ref) > 34:
            ref = ref[:33] + "…"
        parts.append(
            '<text x="%d" y="%d" font-size="9.5" fill="#667">%s</text>'
            % (bar_x, y + 28, esc(ref)))
    if not items:
        parts.append(
            '<text x="30" y="120" font-size="12" fill="#777">No hits in this job.</text>')
    parts.append('</svg>')
    return "".join(parts)


@app.route("/api/jobs/<job_id>/result.csv")
@app.route("/api/jobs/<job_id>/result.tsv")
def api_result_table(job_id):
    job = get_job(job_id)
    if not job:
        abort(404)
    result = _taxa_load_result(job_id, job)
    if result is None:
        abort(404)
    delimiter = "," if request.path.endswith(".csv") else "\t"
    ext = "csv" if delimiter == "," else "tsv"
    mimetype = "text/csv" if delimiter == "," else "text/tab-separated-values"
    return send_file(
        io.BytesIO(_taxa_table_bytes(result, delimiter)),
        mimetype=mimetype, as_attachment=True,
        download_name=f"taxablast_{job_id[:8]}_hits.{ext}")


@app.route("/api/jobs/<job_id>/summary.svg")
def api_summary_svg(job_id):
    job = get_job(job_id)
    if not job:
        abort(404)
    result = _taxa_load_result(job_id, job)
    if result is None:
        abort(404)
    svg = _taxa_summary_svg(result, job_id)
    return send_file(
        io.BytesIO(svg.encode("utf-8")), mimetype="image/svg+xml",
        as_attachment=True,
        download_name=f"taxablast_{job_id[:8]}_summary.svg")


@app.route("/api/jobs/<job_id>/files/<path:name>")
def api_file(job_id, name):
    job = get_job(job_id)
    if not job:
        abort(404)
    safe = Path(name).name
    if Path(safe).suffix.lower() not in SAFE_DOWNLOAD_EXTS:
        abort(404)
    job_root = resolve_job_dir(job_id, job.get("owner"))
    path = job_root / "tax_out" / safe
    if not path.is_file():
        # taxablast 可能把结果放在子目录里
        matches = list((job_root / "tax_out").rglob(safe))
        if not matches:
            meta = _read_remote_meta(job_id)
            remote_name = ((meta or {}).get("files") or {}).get(safe)
            if BACKEND == "ictv" and remote_name:
                try:
                    raw, _ = ictv_remote.client.get_output_file(
                        meta["jobUID"], meta["userUID"], remote_name)
                except ictv_remote.RemoteError as exc:
                    return jsonify({"error": f"ICTV 文件获取失败：{exc}"}), 502
                return send_file(
                    io.BytesIO(raw),
                    mimetype=MIMETYPES.get(Path(safe).suffix.lower(), "application/octet-stream"),
                    as_attachment=True, download_name=safe)
            abort(404)
        path = matches[0]
    return send_file(path, as_attachment=True, download_name=safe)


@app.route("/api/jobs/<job_id>/download.zip")
def api_zip(job_id):
    job = get_job(job_id)
    if not job:
        abort(404)
    out_dir = resolve_job_dir(job_id, job.get("owner")) / "tax_out"
    if not out_dir.is_dir():
        abort(404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(out_dir.rglob("*")):
            if path.is_file() and path.stat().st_size <= 50 * 1024 * 1024:
                zf.write(path, path.relative_to(out_dir).as_posix())
        # 远端模式：结果 JSON 在本地，CSV 按需从 ICTV 拉取（最多 20 个）
        if BACKEND == "ictv":
            meta = _read_remote_meta(job_id) or {}
            csv_items = [(name, remote) for name, remote in (meta.get("files") or {}).items()
                         if name.endswith(".csv")]
            for name, remote_name in csv_items[:20]:
                try:
                    raw, _ = ictv_remote.client.get_output_file(
                        meta["jobUID"], meta["userUID"], remote_name)
                    zf.writestr(name, raw)
                except Exception:
                    continue
            if len(csv_items) > 20:
                zf.writestr(
                    "README.txt",
                    "CSV files beyond the first 20 were omitted from this ZIP; "
                    "use the per-file CSV links in the result page.\n")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"taxablast_{job_id[:8]}.zip")


@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": f"upload too large (limit {MAX_TOTAL_BYTES // (1024 * 1024)} MB)"}), 413


@app.errorhandler(404)
def not_found(_exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "not found"}), 404
    return "Not Found", 404


init_storage()
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="taxablast")
threading.Thread(target=cleanup_loop, daemon=True).start()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5031")), debug=False)
