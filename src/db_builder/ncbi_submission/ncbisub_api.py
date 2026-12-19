#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbisub_api.py -- Flask API for NCBI submission package building.

服务名 ncbisub；gunicorn 启动方式::

    gunicorn -w 1 --threads 4 -b 127.0.0.1:8170 ncbisub_api:app

import 本模块只创建 Flask app，不启动服务、不执行重活；启动块在
``if __name__ == "__main__"``。

端点
----
GET  /healthz                              {"status": "ok", ...}
GET  /                                     HTML 表单
POST /api/build (alias /build)             multipart 或 JSON
POST /api/pipeline                         一键全链（异步，返回 pipeline_id）
GET  /pipeline/<pl_id>                     管道状态页（meta refresh 轮询）
GET  /api/pipeline/<pl_id>                 管道状态 JSON
GET  /package/<pkg_id>                     状态页（含核对清单）
GET  /package/<pkg_id>/edit                编辑页（表格 + CSV 替换）
POST /package/<pkg_id>/rebuild             保存编辑并重跑引擎
GET  /package/<pkg_id>/download/<fname>    单文件下载（防穿越）
GET  /package/<pkg_id>/zip                 整包 zip
GET  /package/<pkg_id>/result.json         结果 JSON 下载（manifest + checklist + files）
GET  /package/<pkg_id>/summary.svg         包摘要可视化 SVG（?download=1 附件下载）
POST /api/gbk2tbl                          GenBank (.gbk/.gb/.gbf) -> .tbl 下载
POST /api/fetch_metadata                   NCBI accession -> metadata 行/TSV
GET  /api/reference_scaffold               参考基因组 -> .tbl 底稿 + stats
POST /api/build_batch                      批量出包（按 isolate/organism 分组）
GET  /batch/<batch_id>                     批次状态页（子包卡片）
GET  /batch/<batch_id>.zip                 批次 zip（zip-of-zips + 合并 bankit）
GET  /ledger                               提交台账页
POST /api/ledger/<pkg_id>                  台账补写提交信息（JSON）
POST /ledger/<pkg_id>                      台账补写（表单，重定向回 /ledger）
GET  /ledger.csv                           台账 CSV 导出

环境变量
--------
ORFANN_BASE      默认 http://127.0.0.1:8160
IDENTIFY_BASE    默认 http://127.0.0.1:5004
TABLE2ASN_BIN    table2asn 可执行文件（未配置则跳过 .sqn）
PACKAGE_TTL_HOURS  包保留小时数（默认 72 = 3 天；到期由后台线程删除）
NCBISUB_NO_SWEEP   设为 1 时不启动 TTL 清理线程（测试用）
NCBISUB_PACKAGES_DIR  包输出目录（默认 模块目录/packages）
NCBISUB_PIPELINES_DIR 管道状态目录（默认 模块目录/pipelines，不受 TTL 清理）
NCBISUB_LEDGER_DIR    提交台账目录（默认 模块目录/ledger，不受 TTL 清理）
NCBISUB_BATCHES_DIR   批次记录目录（默认 模块目录/batches，不受 TTL 清理）
NCBI_EUTILS_BASE  E-utilities 基座（默认官方；测试可指向本地 mock）
NCBI_API_KEY / NCBI_EMAIL  NCBI 请求参数（可选）
NCBISUB_PREFIX   可选挂载前缀（nginx 也会用 X-Forwarded-Prefix 注入）
PORT             仅 __main__ 使用，默认 8170

SUVTK_BIN 已弃用：comments/table2asn 改为仓库内 vendor_suvtk 进程内调用，
本服务不再读取该变量。vendor 代码需要服务端 python 安装 pandas + biopython。
"""

from __future__ import annotations

import html
import io
import json
import hmac
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile

from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, send_from_directory, url_for)
from werkzeug.utils import secure_filename

import build_submission as bs
import ncbi_fetch
import ncbisub_batch as batch
import ncbisub_common as upstream
import ncbisub_ledger as ledger
import ncbisub_pipeline as pipeline

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__,
            template_folder=os.path.join(MODULE_DIR, "templates"),
            static_folder=None)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024 + 65536
app.config["TEMPLATES_AUTO_RELOAD"] = True
pvdb_sso.install_identity(app)

SSO_QUOTA_DB = os.path.join(MODULE_DIR, "_sso.sqlite")
SSO_DAILY_PACKAGES = int(os.environ.get("PVDB_NCBISUB_DAILY_JOBS", "20"))


def _sso_uid():
    user = pvdb_sso.current_user(request)
    return user.get("uid") if user else ""


def _sso_owner():
    """SSO uid when signed in, otherwise the shared pvdb_guest cookie."""
    uid = _sso_uid()
    if uid:
        return uid
    return request.cookies.get(pvdb_sso.GUEST_COOKIE) or ""


def _quota_gate():
    user = pvdb_sso.current_user(request)
    if not user:
        # 2026-12-06: anonymous package creation was unlimited; require a
        # signed-in account (or an explicit local bypass for tests).
        if os.environ.get("NCBISUB_ALLOW_ANON") != "1":
            return jsonify({"error": "sign-in required for submission packages"}), 401
        return None
    ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "ncbisub",
                                      user["uid"], SSO_DAILY_PACKAGES)
    if not ok:
        return jsonify({"error": "daily package limit reached for this account",
                        "used": used, "limit": SSO_DAILY_PACKAGES}), 429
    return None

PKG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

#: /api/gbk2tbl 接受的 GenBank 扩展名（小写比较）
GBK_EXTS = (".gbk", ".gb", ".gbf", ".genbank")


# ---------------------------------------------------------------------------
# 挂载前缀（与 src/db_builder/orf_annotation 相同的约定）
# ---------------------------------------------------------------------------
def _prefix() -> str:
    try:
        hdr = request.headers.get("X-Forwarded-Prefix") or ""
    except RuntimeError:  # 无请求上下文
        hdr = ""
    p = hdr or os.environ.get("NCBISUB_PREFIX", "")
    p = "/" + p.strip("/") if p.strip("/") else ""
    return p


@app.before_request
def _apply_script_name():
    p = _prefix()
    if p:
        request.environ["SCRIPT_NAME"] = p


@app.template_global()
def u(endpoint, **values):
    """带挂载前缀的 url_for。"""
    return _prefix() + url_for(endpoint, **values)


@app.get("/assets/ncbisub.css")
def ncbisub_css():
    return send_from_directory(os.path.join(MODULE_DIR, "static"),
                               "ncbisub.css", mimetype="text/css")


# ---------------------------------------------------------------------------
# 配置读取（请求时读取，测试/部署可动态设置 env）
# ---------------------------------------------------------------------------
def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).rstrip("/")


def _orfann_base() -> str:
    return _env("ORFANN_BASE", "http://127.0.0.1:8160")


def _identify_base() -> str:
    return _env("IDENTIFY_BASE") or _env("METABULI_BASE", "http://127.0.0.1:5004")


def _packages_dir() -> str:
    p = _env("NCBISUB_PACKAGES_DIR") or os.path.join(MODULE_DIR, "packages")
    os.makedirs(p, exist_ok=True)
    return p


def _owner_component(owner: str) -> str:
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
        return safe or "_anonymous"


def _packages_root(owner: str = "") -> str:
    """Per-user layout: packages/<owner>/<pkg_id>."""
    root = _packages_dir()
    return os.path.join(root, _owner_component(owner)) if owner else root


def _iter_package_dirs(root: str = ""):
    root = root or _packages_dir()
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        path = os.path.join(root, name)
        if os.path.islink(path) or not os.path.isdir(path):
            continue
        if os.path.isfile(os.path.join(path, "package.json")):
            yield path
            continue
        try:
            children = os.listdir(path)
        except OSError:
            continue
        for child in children:
            nested = os.path.join(path, child)
            if (os.path.isdir(nested) and not os.path.islink(nested)
                    and os.path.isfile(os.path.join(nested, "package.json"))):
                yield nested


def _resolve_package_dir(pkg_id: str) -> str:
    root = os.path.abspath(_packages_dir())
    for path in _iter_package_dirs(root):
        if os.path.basename(path) == pkg_id:
            return path
    return os.path.join(root, pkg_id)


def _t2a_bin():
    p = os.environ.get("TABLE2ASN_BIN", "").strip()
    return p or None


# ---------------------------------------------------------------------------
# 提交台账（特性 D）：build/rebuild 成功后自动 upsert 一行
# ---------------------------------------------------------------------------
def _record_ledger(manifest: dict) -> None:
    """台账写入失败不能影响构建结果，只记 warning。"""
    try:
        ledger.record(manifest)
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.warning("ledger write failed: %s", exc)


def _package_exists(pkg_id: str) -> bool:
    if not PKG_ID_RE.match(pkg_id or ""):
        return False
    return os.path.isfile(os.path.join(_resolve_package_dir(pkg_id), "package.json"))


# ---------------------------------------------------------------------------
# 包 TTL（特性 1）：启动清一次 + 后台守护线程每 10 分钟 + 每次 build 前懒清
# ---------------------------------------------------------------------------
_SWEEP = {"ts": 0.0}
SWEEP_INTERVAL_SEC = 600
_sweep_thread = None


def _ttl_hours() -> float:
    raw = os.environ.get("PACKAGE_TTL_HOURS", "72").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 72.0
    return value if value >= 0 else 72.0


def _ttl_label() -> str:
    hours = _ttl_hours()
    return str(int(hours)) if hours == int(hours) else ("%g" % hours)


def _sweep_expired_packages(force: bool = False) -> list:
    """删除超过 PACKAGE_TTL_HOURS 的 packages/<pkg_id>。

    force=False 时按 60 秒节流（请求路径用）；后台线程用 force=True。
    删除失败只记 warning，不抛出。返回被删除的目录名列表。
    """
    now = time.time()
    if not force and now - _SWEEP["ts"] < 60:
        return []
    _SWEEP["ts"] = now
    root = _packages_dir()
    ttl = _ttl_hours() * 3600.0
    removed = []
    for path in list(_iter_package_dirs(root)):
        name = os.path.basename(path)
        parent = os.path.dirname(path)
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age <= ttl:
            continue
        try:
            shutil.rmtree(path)
        except OSError as exc:
            app.logger.warning("TTL sweep: 删除 %s 失败: %s", path, exc)
            continue
        if not os.path.isdir(path):
            removed.append(name)
            if parent != root:
                try:
                    if not os.listdir(parent):
                        os.rmdir(parent)
                except OSError:
                    pass
    return removed


def _sweep_loop():
    """常驻清理线程：每 SWEEP_INTERVAL_SEC 秒强制扫一次。"""
    while True:
        try:
            gone = _sweep_expired_packages(force=True)
            if gone:
                app.logger.info("TTL sweep: removed %d expired package(s): %s",
                                len(gone), ", ".join(gone))
        except Exception as exc:  # pragma: no cover - 线程不能死
            app.logger.warning("TTL sweep error: %s", exc)
        time.sleep(SWEEP_INTERVAL_SEC)


def _start_sweeper():
    """幂等启动后台清理线程（gunicorn 每个 worker 一个，无害）。"""
    global _sweep_thread
    if _sweep_thread is not None:
        return _sweep_thread
    thread = threading.Thread(target=_sweep_loop, name="package-ttl-sweeper",
                              daemon=True)
    thread.start()
    _sweep_thread = thread
    return thread


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _authors(value):
    return bs._authors_list(value)


# ---------------------------------------------------------------------------
# 请求解析
# ---------------------------------------------------------------------------
def _payload() -> dict:
    if request.is_json:
        data = request.get_json(silent=True) or {}
        return data if isinstance(data, dict) else {}
    return request.form.to_dict(flat=True)


def _upload_text(field: str):
    f = request.files.get(field)
    if f is None or not f.filename:
        return None
    return f.read().decode("utf-8-sig", "replace")


def _common_inputs(data: dict) -> dict:
    return {
        "genome_type": _clean(data.get("genome_type")) or "RNA",
        # isolate（默认，Genome-Assembly-Data）| metagenome（MIUVIG:5.0-Data）
        "source_kind": bs.normalise_source_kind(data.get("source_kind")),
        "project_name": _clean(data.get("project_name")),
        "submitter_name": _clean(data.get("submitter_name")),
        "submitter_email": _clean(data.get("submitter_email")),
        "affiliation": _clean(data.get("affiliation")),
        "authors": _authors(data.get("authors")),
        "submitter_phone": _clean(data.get("submitter_phone")),
    }


def _file_level(data: dict) -> dict:
    keys = ("seq_meth", "sequencing_technology", "assembly_method",
            "assembly_version", "assembly_parameters", "assembly_software",
            "vir_ident_software", "feat_pred", "sim_ref_db", "ref_db",
            "samp_taxon_id", "investigation_type", "number_contig",
            "pred_genome_struc", "source_kind", "annotation_provider",
            "annotation_software", "annotation_software_version",
            "annotation_parameters", "genome_coverage",
            # 发表/引用 + 延迟公开（写 template.sbt 的 file-level 字段）
            "pub_status", "ref_title", "ref_journal", "ref_year", "doi",
            "hold_until", "submitter_phone")
    out = {k: _clean(data.get(k)) for k in keys if _clean(data.get(k))}
    # 表单里可能直接叫 sim_search_meth
    if _clean(data.get("sim_search_meth")):
        out["sim_search_meth"] = _clean(data.get("sim_search_meth"))
    return out


def _fetch_orfann_zip(job_id: str) -> bytes:
    """兼容入口：实现只有一份，在 ncbisub_common（pipeline 共用）。"""
    return upstream.fetch_orfann_zip(job_id, _orfann_base())


def _fetch_identify_export(job_id: str):
    """兼容入口：实现只有一份，在 ncbisub_common（pipeline 共用）。"""
    return upstream.fetch_identify_export(job_id, _identify_base())


def _job_inputs(data: dict) -> dict:
    job = _clean(data.get("orfann_job"))
    common = _common_inputs(data)
    warnings = []

    blob = _fetch_orfann_zip(job)
    records, tbl_text = upstream.load_orfann_bundle(blob)

    contigs = {}
    mjob = _clean(data.get("identify_job") or data.get("metabuli_job"))
    if mjob:
        export, warn = _fetch_identify_export(mjob)
        if warn:
            warnings.append(warn)
        if export:
            contigs, w = upstream.contigs_from_export(export)
            warnings += w
    else:
        warnings.append("未提供 identify_job（旧名 metabuli_job 也接受）：organism 使用占位，提交前需替换")

    # organism 预填/占位命名与 /api/pipeline 同源（ncbisub_common）
    genomes, meta_rows, w = upstream.annotate_records(
        records, contigs, common["genome_type"])
    warnings += w

    inputs = dict(common)
    inputs.update({
        "genomes": genomes,
        "meta_rows": meta_rows,
        "tbl_text": tbl_text,
        "file_level": _file_level(data),
        "warnings": warnings,
        "input_mode": "orfann_job",
        "t2a_bin": _t2a_bin(),
    })
    return inputs


def _upload_inputs(data: dict) -> dict:
    common = _common_inputs(data)
    warnings = []
    fasta_text = _upload_text("fasta_upload") or str(data.get("fasta_text") or "")
    if not fasta_text.strip():
        raise bs.BuildError("缺少输入：请提供 orfann_job，或上传 fasta_upload / "
                            "fasta_text")
    records = bs.parse_fasta(fasta_text, "fasta_upload")

    genomes = {}
    for name, _desc, seq in records:
        seqid = bs.sanitize_seqid(name)
        if seqid in genomes:
            k = 2
            base = seqid
            while "%s_%d" % (base, k) in genomes:
                k += 1
            new = "%s_%d" % (base, k)
            warnings.append("duplicate seqid %r -> %r" % (seqid, new))
            seqid = new
        genomes[seqid] = seq

    cds_rows = []
    orfs_text = (_upload_text("orfs_tsv_upload")
                 or str(data.get("orfs_tsv_text") or ""))
    if orfs_text.strip():
        try:
            _header, rows = bs.parse_tsv_text(orfs_text, "orfs_tsv_upload")
        except bs.BuildError as exc:
            raise bs.BuildError("ORF TSV 解析失败: %s" % exc) from exc
        cds_rows, w = bs.orfs_to_cds_rows(rows, "orfs_tsv_upload")
        warnings += w

    meta_text = (_upload_text("metadata_tsv_upload")
                 or str(data.get("metadata_tsv_text") or ""))
    if meta_text.strip():
        meta_rows, w = bs.parse_metadata_text(meta_text, "metadata_tsv_upload")
        warnings += w
    else:
        organism = _clean(data.get("organism"))
        if not organism:
            organism = bs.UNCLASSIFIED_ORGANISM
            warnings.append("未提供 metadata TSV 或 organism 字段：organism "
                            "使用占位 %r" % bs.UNCLASSIFIED_ORGANISM)
        meta_rows = [{
            "sequence_name": seqid,
            "organism": organism,
            "isolate": _clean(data.get("isolate")),
            "strain": _clean(data.get("strain")),
            "mol_type": bs.MOL_TYPE.get(common["genome_type"], "genomic RNA"),
            "host": _clean(data.get("host")),
            "collection_date": _clean(data.get("collection_date")),
            "country": _clean(data.get("country")),
            "geo_loc_name": _clean(data.get("geo_loc_name")),
            "lat_lon": _clean(data.get("lat_lon")),
            "note": "",
        } for seqid in genomes]

    inputs = dict(common)
    inputs.update({
        "genomes": genomes,
        "meta_rows": meta_rows,
        "cds_rows": cds_rows,
        "file_level": _file_level(data),
        "warnings": warnings,
        "input_mode": "upload",
        "t2a_bin": _t2a_bin(),
    })
    return inputs


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz():
    try:
        port = int(os.environ.get("PORT", "8170"))
    except ValueError:
        port = 8170
    return jsonify({"status": "ok", "service": "ncbisub", "port": port})


def _recent_packages(limit: int = 8) -> list:
    items = []
    for pdir in _iter_package_dirs(_packages_dir()):
        name = os.path.basename(pdir)
        path = os.path.join(pdir, "package.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                m = json.load(fh)
        except (OSError, ValueError):
            continue
        items.append({
            "package_id": m.get("package_id") or name,
            "created": m.get("created", ""),
            "project_name": m.get("project_name", ""),
            "table2asn": m.get("table2asn", ""),
            "sequences": (m.get("counts") or {}).get("sequences", 0),
            "mtime": os.path.getmtime(path),
        })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items[:limit]


@app.get("/")
def index():
    return render_template("index.html", recent=_recent_packages(),
                           default_genome_type="RNA",
                           t2a_configured=bool(_t2a_bin()),
                           prefix=_prefix())


@app.post("/api/build")
def api_build():
    denied = _quota_gate()
    if denied:
        return denied
    data = _payload()
    # 特性 1：每次 build 前懒清过期包（force=True，不节流）
    try:
        _sweep_expired_packages(force=True)
    except Exception as exc:  # pragma: no cover - 清理失败不影响构建
        app.logger.warning("build 前 TTL 清理失败: %s", exc)
    try:
        if _clean(data.get("orfann_job")):
            inputs = _job_inputs(data)
        else:
            inputs = _upload_inputs(data)
        inputs["out_root"] = _packages_root(_sso_owner())
        inputs["user_id"] = _sso_uid()
        inputs["owner"] = _sso_owner()
        manifest = bs.build_package(inputs)
    except bs.BuildError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.exception("build failed")
        return jsonify({"error": "内部错误: %s" % exc}), 500

    # 特性 D：构建成功 -> 台账自动 upsert（失败不影响响应）
    _record_ledger(manifest)

    return jsonify({
        "package_id": manifest["package_id"],
        "files": [f["name"] for f in manifest["files"]],
        "file_details": manifest["files"],
        "val": manifest["val"],
        "table2asn": manifest["table2asn"],
        "engine": manifest.get("engine"),
        "suvtk_status": manifest.get("suvtk_status"),
        "source_kind": manifest.get("source_kind"),
        "cmt_type": manifest.get("cmt_type"),
        "pub_status": manifest.get("pub_status"),
        "citation_line": manifest.get("citation_line"),
        "hold_until": manifest.get("hold_until"),
        "submitter_phone": manifest.get("submitter_phone"),
        "warnings": manifest["warnings"],
        "counts": manifest["counts"],
        "package_url": u("package_page", pkg_id=manifest["package_id"]),
        "zip_url": u("package_zip", pkg_id=manifest["package_id"]),
    })


@app.post("/build")
def build_alias():
    """deploy/NCBISUB_DEPLOY.md 的直连示例用 /build；与 /api/build 等价。"""
    return api_build()


# ---------------------------------------------------------------------------
# 特性 A：一键全链（POST /api/pipeline -> 异步四步）
# ---------------------------------------------------------------------------
def _wait_timeout_value(data: dict) -> float:
    raw = _clean(data.get("wait_timeout"))
    try:
        return float(raw) if raw else pipeline.DEFAULT_WAIT_TIMEOUT
    except (TypeError, ValueError):
        return pipeline.DEFAULT_WAIT_TIMEOUT


@app.post("/api/pipeline")
def api_pipeline():
    """multipart（fasta_upload 必填）或 JSON（fasta_text）-> 异步管道。"""
    denied = _quota_gate()
    if denied:
        return denied
    data = _payload()
    upload = request.files.get("fasta_upload")
    fasta_text = _upload_text("fasta_upload") or str(data.get("fasta_text") or "")
    if not fasta_text.strip():
        return jsonify({"error": "缺少输入：请上传 fasta_upload（FASTA 文件）"}), 400
    filename = ""
    if upload is not None and upload.filename:
        filename = os.path.basename(upload.filename)
    if not filename:
        filename = _clean(data.get("filename")) or "input.fna"
    meta_text = (_upload_text("metadata_tsv_upload")
                 or str(data.get("metadata_tsv_text") or ""))
    if meta_text.strip():
        try:
            # 上传的 metadata 先校验，别让管道跑到 build 才失败
            bs.parse_metadata_text(meta_text, "metadata_tsv_upload")
        except bs.BuildError as exc:
            return jsonify({"error": str(exc)}), 400

    payload = {
        "fasta_text": fasta_text,
        "filename": filename,
        "meta_tsv_text": meta_text,
        "common": _common_inputs(data),
        "file_level": _file_level(data),
        "wait_timeout": _wait_timeout_value(data),
        "user_id": _sso_uid(),
        "owner": _sso_owner(),
    }
    deps = {
        "packages_dir": _packages_root(_sso_owner()),
        "t2a_bin": _t2a_bin(),
        "sweep": lambda: _sweep_expired_packages(force=True),
        "ledger_record": _record_ledger,
    }
    try:
        state = pipeline.start(payload, deps)
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.exception("pipeline start failed")
        return jsonify({"error": "内部错误: %s" % exc}), 500
    return jsonify({
        "pipeline_id": state["pipeline_id"],
        "status_url": u("pipeline_page", pl_id=state["pipeline_id"]),
        "status": state["status"],
    })


def _pipeline_view(pl_id: str):
    state = pipeline.read_state(pl_id)
    if state is None:
        return None
    state = pipeline.public_state(state)
    state["package_url"] = (u("package_page", pkg_id=state["package_id"])
                            if state.get("package_id") else "")
    state["status_url"] = u("pipeline_page", pl_id=state["pipeline_id"])
    state["api_url"] = u("api_pipeline_status", pl_id=state["pipeline_id"])
    return state


@app.get("/pipeline/<pl_id>")
def pipeline_page(pl_id):
    state = _pipeline_view(pl_id)
    if state is None:
        abort(404)
    if not pvdb_sso.can_access_job(
            request, state.get("owner") or "", state.get("user_id") or ""):
        abort(403)
    return render_template(
        "pipeline.html", state=state, pl_id=state["pipeline_id"],
        prefix=_prefix(), steps=pipeline.STEPS,
        step_labels=pipeline.STEP_LABELS, ttl_label=_ttl_label())


@app.get("/api/pipeline/<pl_id>")
def api_pipeline_status(pl_id):
    state = _pipeline_view(pl_id)
    if state is None:
        return jsonify({"error": "unknown pipeline: %s" % pl_id}), 404
    if not pvdb_sso.can_access_job(
            request, state.get("owner") or "", state.get("user_id") or ""):
        return jsonify({"error": "forbidden"}), 403
    return jsonify(state)


# ---------------------------------------------------------------------------
# 特性 D：提交台账（/ledger 页面 + JSON 更新 + CSV 导出）
# 2026-11-29 P0 安全: 台账含服务器路径/BankIt 号且 POST 无鉴权，此前公网可达。
# 现三层收口: (1) nginx ^~ /ncbisub/ledger → 403; (2) 应用层仅放行回环来源
# (SSH 隧道 ssh -L 8170:127.0.0.1:8170 root@39.106.101.94 后访问
# http://127.0.0.1:8170/ledger)；(3) 如配置 NCBISUB_LEDGER_TOKEN 环境变量，
# 携带 X-Ledger-Token 头亦可访问。
# ---------------------------------------------------------------------------
def _ledger_gate():
    """台账访问门禁: 回环放行，其余需 NCBISUB_LEDGER_TOKEN。返回 None=放行，Response=拒绝。"""
    real_ip = (request.headers.get("X-Real-IP")
               or request.remote_addr or "")
    if real_ip in ("127.0.0.1", "::1", "", "localhost"):
        return None
    token = os.environ.get("NCBISUB_LEDGER_TOKEN", "")
    supplied = request.headers.get("X-Ledger-Token", "")
    if token and supplied and hmac.compare_digest(token, supplied):
        return None
    return jsonify({"error": "ledger is loopback/token-only (see NCBISUB_DEPLOY.md)"}), 403


def _ledger_rows() -> list:
    rows = []
    for entry in ledger.sorted_entries():
        pkg_id = entry.get("pkg_id") or ""
        exists = _package_exists(pkg_id)
        rows.append({
            "entry": entry,
            "status": ledger.status_badge(entry),
            "package_exists": exists,
            "package_url": (u("package_page", pkg_id=pkg_id) if exists else ""),
        })
    return rows


@app.get("/ledger")
def ledger_page():
    _g = _ledger_gate()
    if _g is not None:
        return _g
    rows = _ledger_rows()
    error = _clean(request.args.get("error"))
    return render_template(
        "ledger.html", rows=rows, prefix=_prefix(), error=error,
        statuses=ledger.SUBMISSION_STATUSES, ledger_dir=ledger.ledger_dir(),
        ttl_label=_ttl_label())


@app.post("/api/ledger/<pkg_id>")
def api_ledger_update(pkg_id):
    _g = _ledger_gate()
    if _g is not None:
        return _g
    if not PKG_ID_RE.match(pkg_id or ""):
        return jsonify({"error": "非法 pkg_id: %r" % pkg_id}), 400
    data = _payload()
    values = dict((k, data.get(k)) for k in ledger.UPDATABLE_FIELDS
                  if k in data)
    if not values:
        return jsonify({"error": "没有可更新字段（允许 %s）"
                                 % "/".join(ledger.UPDATABLE_FIELDS)}), 400
    try:
        entry = ledger.update_submission(pkg_id, values)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if entry is None:
        return jsonify({"error": "台账中没有 %s（先构建一次该包）" % pkg_id}), 404
    return jsonify({"entry": entry, "package_exists": _package_exists(pkg_id)})


@app.post("/ledger/<pkg_id>")
def ledger_update_form(pkg_id):
    """无 JS 兜底：表单提交后重定向回 /ledger。"""
    _g = _ledger_gate()
    if _g is not None:
        return _g
    if not PKG_ID_RE.match(pkg_id or ""):
        abort(404)
    values = dict((k, request.form.get(k)) for k in ledger.UPDATABLE_FIELDS
                  if k in request.form)
    try:
        entry = ledger.update_submission(pkg_id, values)
    except ValueError as exc:
        return redirect(u("ledger_page", error=str(exc)))
    if entry is None:
        return redirect(u("ledger_page",
                          error="台账中没有 %s" % pkg_id))
    return redirect(u("ledger_page"))


@app.get("/ledger.csv")
def ledger_csv():
    _g = _ledger_gate()
    if _g is not None:
        return _g
    text = ledger.csv_text(ledger.sorted_entries(),
                           exists_fn=_package_exists)
    data = ("\ufeff" + text).encode("utf-8")
    return send_file(io.BytesIO(data), mimetype="text/csv",
                     as_attachment=True, download_name="ncbisub_ledger.csv")



# ---------------------------------------------------------------------------
# gbk2tbl：GenBank flatfile -> Sequin .tbl（vendor_suvtk，进程内）
# ---------------------------------------------------------------------------
def _gbk_mincontigsize() -> int:
    raw = (request.form.get("mincontigsize") or "0").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise bs.BuildError("mincontigsize 必须是整数: %r" % raw)
    if value < 0:
        raise bs.BuildError("mincontigsize 不能为负数: %r" % raw)
    return value


@app.post("/api/gbk2tbl")
def api_gbk2tbl():
    """上传 .gbk/.gb/.gbf，返回 .tbl 下载 + X-Gbk2tbl-Stats 摘要。"""
    upload = request.files.get("gbk_upload") or request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify({"error": "缺少输入：请上传 .gbk/.gb/.gbf 文件"}), 400
    ext = os.path.splitext(upload.filename)[1].lower()
    if ext not in GBK_EXTS:
        return jsonify({"error": "不支持的文件类型 %r（允许 %s）"
                                 % (ext or "(无扩展名)", "/".join(GBK_EXTS))}), 400
    try:
        mincontigsize = _gbk_mincontigsize()
    except bs.BuildError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        from vendor_suvtk import gbk2tbl as v_gbk2tbl
    except Exception as exc:
        app.logger.exception("vendor_suvtk.gbk2tbl import failed")
        return jsonify({"error": "vendor_suvtk 不可用: %s" % exc}), 500

    tmpdir = tempfile.mkdtemp(prefix="ncbisub_gbk2tbl_")
    try:
        src = os.path.join(tmpdir, "input" + ext)
        upload.save(src)
        prefix = os.path.join(tmpdir, "featuretable")
        try:
            stats = v_gbk2tbl.gbk2tbl(src, mincontigsize, prefix)
        except Exception as exc:
            app.logger.exception("gbk2tbl failed")
            return jsonify({"error": "GenBank 解析失败: %s" % exc}), 400
        tbl_path = prefix + ".tbl"
        if not os.path.isfile(tbl_path):
            return jsonify({"error": "转换未生成 .tbl"}), 500
        if not stats.get("records_total"):
            return jsonify({"error": "没有可解析的 GenBank 记录"}), 400
        if not stats.get("contigs_written"):
            return jsonify({"error": "所有 contig 都小于 mincontigsize=%d"
                                     % mincontigsize}), 400
        with open(tbl_path, "rb") as fh:
            payload = fh.read()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    base = secure_filename(
        os.path.splitext(os.path.basename(upload.filename))[0]) or "featuretable"
    # 不把临时目录绝对路径写进 HTTP 头；只暴露摘要字段。
    public_stats = {
        "input_name": os.path.basename(upload.filename),
        "tbl_name": base + ".tbl",
        "records_total": stats.get("records_total", 0),
        "contigs_written": stats.get("contigs_written", 0),
        "contigs_skipped": stats.get("contigs_skipped", 0),
        "feature_counts": stats.get("feature_counts") or {},
        "cds": stats.get("cds", 0),
        "mincontigsize": mincontigsize,
        "tbl_bytes": stats.get("tbl_path_bytes", len(payload)),
        "fsa_bytes": stats.get("fsa_path_bytes", 0),
    }
    resp = send_file(io.BytesIO(payload), mimetype="text/plain",
                     as_attachment=True, download_name=base + ".tbl")
    # HTTP 头必须是 latin-1，ensure_ascii=True 保证中文文件名也安全。
    resp.headers["X-Gbk2tbl-Stats"] = json.dumps(
        public_stats, ensure_ascii=True, separators=(",", ":"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# 波 2 · B：NCBI accession 元数据回填 + 参考底稿（.tbl）
# ---------------------------------------------------------------------------
def _accession_list(data: dict) -> list:
    """JSON/表单 -> accession 列表（支持数组、换行/逗号/分号分隔字符串）。"""
    raw = data.get("accessions")
    if isinstance(raw, (list, tuple)):
        chunks = []
        for item in raw:
            chunks.extend(re.split(r"[,;\s]+", str(item or "")))
    else:
        chunks = re.split(r"[,;\s]+", str(raw or ""))
    seen, out = set(), []
    for item in chunks:
        value = _clean(item)
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


@app.post("/api/fetch_metadata")
def api_fetch_metadata():
    """NCBI accession 列表 -> metadata rows / warnings / errors / TSV。"""
    data = _payload()
    accessions = _accession_list(data)
    if not accessions:
        return jsonify({"error": "缺少 accessions（JSON 示例: "
                                 "{\"accessions\": [\"SAMN000001\", "
                                 "\"NC_001616.1\"]}）"}), 400
    try:
        rows, warnings, errors = ncbi_fetch.fetch_rows(accessions)
    except Exception as exc:  # pragma: no cover - fetch_rows 自身只收单条错误
        app.logger.exception("fetch_metadata failed")
        return jsonify({"error": "内部错误: %s" % exc}), 500
    metadata_tsv = ncbi_fetch.rows_to_metadata_tsv(rows) if rows else ""
    return jsonify({
        "rows": rows,
        "warnings": warnings,
        "errors": errors,
        "metadata_tsv": metadata_tsv,
        "n_rows": len(rows),
        "n_errors": len(errors),
    })


@app.get("/api/reference_scaffold")
def api_reference_scaffold():
    """nuccore accession -> GenBank 全文转 .tbl 底稿 + 解析摘要。

    复用 :func:`ncbisub_common.convert_gbk_to_tbl`（与 /api/gbk2tbl 唯一
    实现同源），不复制 vendor_suvtk 调用链。
    """
    acc = _clean(request.args.get("acc"))
    if not acc:
        return jsonify({"error": "缺少 acc 参数（示例: ?acc=NC_001616.1）"}), 400
    if ncbi_fetch.classify_accession(acc) != "nuccore":
        return jsonify({"error": "%r 不是 GenBank/RefSeq nuccore accession"
                                 % acc}), 400
    raw_min = _clean(request.args.get("mincontigsize")) or "0"
    try:
        mincontigsize = int(raw_min)
    except (TypeError, ValueError):
        return jsonify({"error": "mincontigsize 必须是整数: %r"
                                 % raw_min}), 400
    if mincontigsize < 0:
        return jsonify({"error": "mincontigsize 不能为负数: %r"
                                 % raw_min}), 400
    try:
        row, gb_text = ncbi_fetch.fetch_nuccore(acc)
    except ncbi_fetch.FetchError as exc:
        return jsonify({"error": str(exc)}), 502
    try:
        tbl_bytes, stats = upstream.convert_gbk_to_tbl(
            gb_text, mincontigsize, ext=".gbf")
    except upstream.Gbk2tblError as exc:
        return jsonify({"error": str(exc)}), (500 if exc.unavailable else 400)
    tbl_text = tbl_bytes.decode("utf-8", "replace")
    tbl_name = (secure_filename(str(row.get("accession") or acc))
                or "reference") + ".tbl"
    return jsonify({
        "accession": row.get("accession") or acc,
        "organism": row.get("organism") or "",
        "definition": row.get("definition") or "",
        "tbl": tbl_text,
        "tbl_name": tbl_name,
        "stats": upstream.public_gbk_stats(stats, len(tbl_bytes), acc),
        "row": row,
    })


# ---------------------------------------------------------------------------
# 波 2 · C：批量出包（按 isolate / organism 分组）
# ---------------------------------------------------------------------------
@app.post("/api/build_batch")
def api_build_batch():
    """multipart（fasta_upload + metadata_tsv_upload）-> 多包批次。"""
    denied = _quota_gate()
    if denied:
        return denied
    data = _payload()
    upload = request.files.get("fasta_upload")
    if (upload is None or not upload.filename) and \
            not _clean(data.get("fasta_text")):
        return jsonify({"error": "批量构建需要 fasta_upload（FASTA 文件）"}), 400
    try:
        _sweep_expired_packages(force=True)
    except Exception as exc:  # pragma: no cover - 清理失败不影响构建
        app.logger.warning("build_batch 前 TTL 清理失败: %s", exc)
    try:
        inputs = _upload_inputs(data)
        inputs["out_root"] = _packages_root(_sso_owner())
        inputs["user_id"] = _sso_uid()
        inputs["owner"] = _sso_owner()
        result = batch.build_batch(inputs)
    except bs.BuildError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.exception("build_batch failed")
        return jsonify({"error": "内部错误: %s" % exc}), 500

    # 子包逐条进台账（manifest 已带 batch_id / group_key）
    for manifest in result.get("manifests") or []:
        _record_ledger(manifest)

    packages = []
    for item in result.get("packages") or []:
        entry = dict(item)
        entry["package_url"] = u("package_page", pkg_id=item["pkg_id"])
        packages.append(entry)
    batch_id = result["batch_id"]
    if pvdb_jobs is not None:
        try:
            pvdb_jobs.register_job(
                "ncbi", batch_id, owner=_sso_owner(), user_uid=_sso_uid(),
                title="NCBI batch · %s" % batch_id, status="done",
                url="/ncbisub/batch/" + batch_id, public=False,
                meta={"n_packages": len(packages)})
        except Exception:
            pass
    return jsonify({
        "batch_id": batch_id,
        "packages": packages,
        "warnings": result.get("warnings") or [],
        "skipped": result.get("skipped") or [],
        "n_packages": len(packages),
        "batch_url": u("batch_page", batch_id=batch_id),
        "zip_url": u("batch_zip", batch_id=batch_id),
    })


@app.get("/batch/<batch_id>")
def batch_page(batch_id):
    record = batch.load_batch(batch_id)
    if record is None:
        abort(404)
    if not pvdb_sso.can_access_job(
            request, record.get("owner") or "", record.get("user_id") or ""):
        abort(403)
    packages = []
    for item in record.get("packages") or []:
        pkg_id = item.get("pkg_id") or ""
        exists = _package_exists(pkg_id)
        packages.append({
            "pkg_id": pkg_id,
            "group_key": item.get("group_key") or "",
            "n_sequences": item.get("n_sequences", 0),
            "val_errors": item.get("val_errors", 0),
            "exists": exists,
            "package_url": (u("package_page", pkg_id=pkg_id)
                            if exists else ""),
        })
    return render_template(
        "batch.html", record=record,
        batch_id=record.get("batch_id") or batch_id,
        packages=packages, warnings=record.get("warnings") or [],
        skipped=record.get("skipped") or [], prefix=_prefix(),
        zip_url=u("batch_zip", batch_id=record.get("batch_id") or batch_id),
        bankit_text=batch.read_batch_text(batch_id, batch.BATCH_BANKIT),
        ttl_label=_ttl_label())


@app.get("/batch/<batch_id>.zip")
def batch_zip(batch_id):
    """zip-of-zips：每个子包一个 zip + 合并 bankit TSV + README。"""
    record = batch.load_batch(batch_id)
    if record is None:
        abort(404)
    if not pvdb_sso.can_access_job(
            request, record.get("owner") or "", record.get("user_id") or ""):
        abort(403)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in record.get("packages") or []:
            pkg_id = item.get("pkg_id") or ""
            if not PKG_ID_RE.match(pkg_id):
                continue
            pdir = os.path.abspath(_resolve_package_dir(pkg_id))
            root = os.path.abspath(_packages_dir())
            if (not pdir.startswith(root + os.sep)
                    or os.path.basename(pdir) != pkg_id):
                continue
            if not os.path.isfile(os.path.join(pdir, "package.json")):
                continue
            inner = io.BytesIO()
            with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as izf:
                for name in sorted(os.listdir(pdir)):
                    if name.startswith(".") or name.endswith(".zip"):
                        continue
                    path = os.path.join(pdir, name)
                    if os.path.isfile(path):
                        izf.write(path, name)
            zf.writestr(pkg_id + ".zip", inner.getvalue())
        zf.writestr(batch.BATCH_BANKIT,
                    batch.read_batch_text(batch_id, batch.BATCH_BANKIT))
        zf.writestr(batch.BATCH_README,
                    batch.read_batch_text(batch_id, batch.BATCH_README))
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name="%s.zip" % batch_id)


def _package_dir_or_404(pkg_id: str) -> str:
    if not PKG_ID_RE.match(pkg_id or ""):
        abort(404)
    pdir = os.path.abspath(_resolve_package_dir(pkg_id))
    root = os.path.abspath(_packages_dir())
    if not pdir.startswith(root + os.sep) or os.path.basename(pdir) != pkg_id:
        abort(404)
    if not os.path.isfile(os.path.join(pdir, "package.json")):
        abort(404)
    manifest = _load_manifest(pdir)
    if not pvdb_sso.can_access_job(
            request, manifest.get("owner") or "", manifest.get("user_id") or ""):
        abort(403)
    return pdir


def _load_manifest(pdir: str) -> dict:
    with open(os.path.join(pdir, "package.json"), "r",
              encoding="utf-8") as fh:
        return json.load(fh)


def _package_files(pdir: str) -> list:
    files = []
    for name in sorted(os.listdir(pdir)):
        if name.startswith(".") or name.endswith(".zip"):
            continue
        path = os.path.join(pdir, name)
        if os.path.isfile(path):
            files.append({"name": name, "size": os.path.getsize(path)})
    return files


def _checklist_for_package(pdir: str, pkg_id: str = "") -> list:
    """提交前核对清单；失败不阻断页面/导出。"""
    try:
        return bs.pre_submit_checklist(pdir)
    except Exception as exc:  # pragma: no cover - 清单失败不阻断页面
        app.logger.warning("checklist failed for %s: %s", pkg_id or pdir, exc)
        return [{"key": "checklist", "item": "提交前核对清单",
                 "status": "warn", "detail": "清单生成失败: %s" % exc}]


def _package_result_payload(pkg_id: str, pdir: str) -> dict:
    """打包结果 JSON 导出内容（manifest + checklist + 文件清单）。"""
    manifest = _load_manifest(pdir)
    return {
        "package_id": pkg_id,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "manifest": manifest,
        "checklist": _checklist_for_package(pdir, pkg_id),
        "files": _package_files(pdir),
        "counts": manifest.get("counts") or {},
        "warnings": manifest.get("warnings") or [],
        "val": manifest.get("val") or {},
        "table2asn": manifest.get("table2asn") or "",
    }


def _svg_text(value, limit: int = 0) -> str:
    text = "" if value is None else str(value)
    if limit and len(text) > limit:
        text = text[:max(0, limit - 1)] + "…"
    return html.escape(text, quote=True)


def _package_summary_svg(pkg_id: str, manifest: dict, files: list,
                         checklist: list) -> str:
    """生成包摘要 SVG 可视化（文件大小条形图 + 核对清单/校验状态）。"""
    W, H = 920, 540
    counts = manifest.get("counts") or {}
    val = manifest.get("val") or {}
    val_errors = val.get("errors") or []
    val_warnings = val.get("warnings") or []
    n_ok = sum(1 for c in checklist if c.get("status") == "ok")
    n_warn = sum(1 for c in checklist if c.get("status") == "warn")
    n_fail = sum(1 for c in checklist if c.get("status") == "fail")
    t2a = str(manifest.get("table2asn") or "unknown")

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" aria-label="NCBI submission package summary">' % (W, H, W, H),
           '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H),
           '<rect x="0" y="0" width="%d" height="64" fill="#1f4e79"/>' % W,
           '<text x="24" y="27" font-family="Segoe UI, Arial, sans-serif" font-size="12" fill="#cfe4f5">NCBI SUBMISSION PACKAGE SUMMARY</text>',
           '<text x="24" y="49" font-family="Segoe UI, Arial, sans-serif" font-size="21" font-weight="700" fill="#ffffff">%s</text>' % _svg_text(pkg_id, 80),
           '<text x="%d" y="49" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#cfe4f5">%s</text>' % (W - 24, _svg_text(manifest.get("created") or "", 32)),
           ]

    cards = [
        ("Sequences", counts.get("sequences", 0)),
        ("CDS features", counts.get("cds", 0)),
        ("CDS bases", counts.get("cds_bases", 0)),
        ("table2asn", t2a),
    ]
    for i, (label, value) in enumerate(cards):
        x = 24 + i * 222
        out.append('<rect x="%d" y="82" width="206" height="62" rx="8" fill="#f4f7fa" stroke="#d9e2ec"/>' % x)
        out.append('<text x="%d" y="106" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#5a6b7b">%s</text>' % (x + 14, _svg_text(label)))
        out.append('<text x="%d" y="132" font-family="Segoe UI, Arial, sans-serif" font-size="21" font-weight="700" fill="#1f4e79">%s</text>' % (x + 14, _svg_text(value, 18)))

    px, py, pw, ph = 24, 164, 560, 334
    out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="8" fill="#ffffff" stroke="#d9e2ec"/>' % (px, py, pw, ph))
    out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="14" font-weight="700" fill="#1f4e79">Package files by size</text>' % (px + 16, py + 26))
    out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#5a6b7b">%d files · sorted by size</text>' % (px + 16, py + 44, len(files)))
    ranked = sorted(files, key=lambda f: (-int(f.get("size") or 0), f.get("name") or ""))[:10]
    max_size = max([int(f.get("size") or 0) for f in ranked] + [1])
    bar_x, bar_max_w = px + 196, 270
    for i, f in enumerate(ranked):
        y = py + 68 + i * 25
        size = int(f.get("size") or 0)
        bw = max(2, int(round(size / max_size * bar_max_w)))
        color = "#2e86c1" if i % 2 == 0 else "#1f6fa9"
        out.append('<text x="%d" y="%d" text-anchor="end" font-family="Consolas, monospace" font-size="11" fill="#2c3e50">%s</text>' % (bar_x - 8, y + 10, _svg_text(f.get("name"), 28)))
        out.append('<rect x="%d" y="%d" width="%d" height="13" rx="3" fill="%s"/>' % (bar_x, y, bw, color))
        out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#5a6b7b">%s B</text>' % (bar_x + bar_max_w + 10, y + 10, size))
    if not ranked:
        out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="12" fill="#8a97a3">No files</text>' % (px + 16, py + 80))

    rx, ry, rw, rh = 600, 164, 296, 334
    out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="8" fill="#ffffff" stroke="#d9e2ec"/>' % (rx, ry, rw, rh))
    out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="14" font-weight="700" fill="#1f4e79">Pre-submit checklist</text>' % (rx + 16, ry + 26))
    total_chk = max(1, n_ok + n_warn + n_fail)
    bar_x2, bar_y2, bar_w2 = rx + 16, ry + 42, rw - 32
    ok_w = int(round(bar_w2 * n_ok / total_chk))
    warn_w = int(round(bar_w2 * n_warn / total_chk))
    out.append('<rect x="%d" y="%d" width="%d" height="16" rx="4" fill="#e8eef4"/>' % (bar_x2, bar_y2, bar_w2))
    if ok_w:
        out.append('<rect x="%d" y="%d" width="%d" height="16" rx="4" fill="#2e8b57"/>' % (bar_x2, bar_y2, ok_w))
    if warn_w:
        out.append('<rect x="%d" y="%d" width="%d" height="16" fill="#d68910"/>' % (bar_x2 + ok_w, bar_y2, warn_w))
    fail_w = max(0, bar_w2 - ok_w - warn_w)
    if n_fail and fail_w:
        out.append('<rect x="%d" y="%d" width="%d" height="16" rx="4" fill="#c0392b"/>' % (bar_x2 + ok_w + warn_w, bar_y2, fail_w))
    legend = [("ok", n_ok, "#2e8b57"), ("warn", n_warn, "#d68910"), ("fail", n_fail, "#c0392b")]
    for i, (label, n, color) in enumerate(legend):
        lx = rx + 16 + i * 90
        out.append('<rect x="%d" y="%d" width="10" height="10" rx="2" fill="%s"/>' % (lx, ry + 72, color))
        out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#2c3e50">%s %d</text>' % (lx + 15, ry + 81, label, n))
    out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#e3e8ee"/>' % (rx + 16, ry + 98, rx + rw - 16, ry + 98))
    rows = [
        ("table2asn", t2a),
        ("val errors", str(len(val_errors))),
        ("val warnings", str(len(val_warnings))),
        ("input mode", str(manifest.get("input_mode") or "—")),
        ("genome type", str(manifest.get("genome_type") or "—")),
        ("source kind", str(manifest.get("source_kind") or "—")),
    ]
    for i, (k, v) in enumerate(rows):
        y = ry + 120 + i * 26
        out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" fill="#5a6b7b">%s</text>' % (rx + 16, y, _svg_text(k)))
        out.append('<text x="%d" y="%d" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="#1f4e79">%s</text>' % (rx + rw - 16, y, _svg_text(v, 24)))
    out.append('<text x="%d" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#8a97a3">Status: %s</text>' % (rx + 16, ry + 300, _svg_text("PASS" if not n_fail and not val_errors else "CHECK", 16)))

    out.append('<text x="24" y="%d" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#8a97a3">Generated by ncbisub · /package/%s/summary.svg</text>' % (H - 16, _svg_text(pkg_id, 80)))
    out.append('</svg>')
    return "\n".join(out) + "\n"


def _render_package(pkg_id: str, pdir: str = None, rebuild: dict = None):
    pdir = pdir or _package_dir_or_404(pkg_id)
    manifest = _load_manifest(pdir)
    checklist = _checklist_for_package(pdir, pkg_id)
    try:
        rows = bs.rows_from_package(pdir)
        file_level = bs.package_file_level(pdir)
        edit_error = ""
    except Exception as exc:  # pragma: no cover - 编辑区失败不阻断页面
        rows, file_level, edit_error = [], {}, "读取编辑数据失败: %s" % exc
    try:
        ledger_entry = ledger.get(pkg_id)
    except Exception as exc:  # pragma: no cover - 台账失败不阻断页面
        app.logger.warning("ledger read failed for %s: %s", pkg_id, exc)
        ledger_entry = None
    return render_template(
        "package.html", manifest=manifest, files=_package_files(pdir),
        pkg_id=pkg_id, prefix=_prefix(), checklist=checklist,
        ttl_hours=_ttl_hours(), ttl_label=_ttl_label(), rebuild=rebuild,
        rows=rows, file_level=file_level, error=edit_error,
        ledger_entry=ledger_entry,
        fields=bs.SEQUENCE_FIELDS)


@app.get("/package/<pkg_id>")
def package_page(pkg_id):
    return _render_package(pkg_id)


# ---------------------------------------------------------------------------
# 编辑 → 重建（特性 2）
# ---------------------------------------------------------------------------
def _form_file_level(data: dict) -> dict:
    """编辑表单/JSON 里的文件级字段（submission + cmt 可选项）。"""
    keys = ("project_name", "submitter_name", "submitter_email",
            "affiliation", "authors", "genome_type", "source_kind", "seq_meth",
            "sequencing_technology", "assembly_method", "assembly_version",
            "assembly_parameters", "assembly_software", "vir_ident_software",
            "feat_pred", "sim_search_meth", "ref_db", "samp_taxon_id",
            "investigation_type", "pred_genome_struc", "annotation_provider",
            "annotation_software", "annotation_software_version",
            "annotation_parameters", "genome_coverage",
            # 发表状态 / 引用 / DOI / 电话 / 延迟公开
            "pub_status", "ref_title", "ref_journal", "ref_year", "doi",
            "submitter_phone", "hold_until")
    out = {k: _clean(data.get(k)) for k in keys if _clean(data.get(k))}
    return out


def _rows_from_form(form) -> list:
    try:
        count = int(form.get("row_count", "0"))
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        raise bs.BuildError("编辑表单没有数据行（row_count=0）")
    rows = []
    for i in range(count):
        row = {}
        for field in bs.SEQUENCE_FIELDS:
            row[field] = _clean(form.get("row_%d_%s" % (i, field)))
        rows.append(row)
    return rows


def _parse_rebuild_payload() -> tuple:
    """返回 (rows, file_level, mode)。"""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            raise bs.BuildError("JSON 请求体必须是对象")
        file_level = _form_file_level(
            data.get("file_level") if isinstance(data.get("file_level"), dict)
            else data)
        rows = data.get("rows")
        if rows is not None:
            if not isinstance(rows, list):
                raise bs.BuildError("rows 必须是数组")
            return rows, file_level, "json"
        text = (data.get("csv_text") or data.get("metadata_csv_text") or "")
        if str(text).strip():
            rows, _w = bs.parse_edit_table(str(text), "json csv_text")
            return rows, file_level, "csv"
        raise bs.BuildError("缺少编辑内容：请提供 rows 数组或 csv_text")

    file_level = _form_file_level(request.form)
    upload = (request.files.get("metadata_file")
              or request.files.get("metadata_csv")
              or request.files.get("metadata_upload"))
    if upload is not None and upload.filename:
        text = upload.read().decode("utf-8-sig", "replace")
        if not text.strip():
            raise bs.BuildError("上传的 CSV/TSV 为空")
        rows, _w = bs.parse_edit_table(text, upload.filename)
        return rows, file_level, "csv"
    return _rows_from_form(request.form), file_level, "form"


@app.get("/package/<pkg_id>/edit")
def package_edit(pkg_id):
    pdir = _package_dir_or_404(pkg_id)
    try:
        rows = bs.rows_from_package(pdir)
        file_level = bs.package_file_level(pdir)
        error = ""
    except bs.BuildError as exc:
        rows, file_level, error = [], {}, str(exc)
    return render_template(
        "edit.html", pkg_id=pkg_id, prefix=_prefix(),
        manifest=_load_manifest(pdir), rows=rows, file_level=file_level,
        fields=bs.SEQUENCE_FIELDS, error=error, ttl_label=_ttl_label())


@app.post("/package/<pkg_id>/rebuild")
def package_rebuild(pkg_id):
    pdir = _package_dir_or_404(pkg_id)
    try:
        rows, file_level, mode = _parse_rebuild_payload()
        result = bs.apply_edits(pdir, rows, file_level, mode=mode)
    except bs.BuildError as exc:
        if request.is_json:
            return jsonify({"error": str(exc)}), 400
        try:
            current_rows = bs.rows_from_package(pdir)
            current_level = bs.package_file_level(pdir)
        except Exception:  # pragma: no cover - 防御
            current_rows, current_level = [], {}
        return render_template(
            "edit.html", pkg_id=pkg_id, prefix=_prefix(),
            manifest=_load_manifest(pdir), rows=current_rows,
            file_level=current_level, fields=bs.SEQUENCE_FIELDS,
            error=str(exc), ttl_label=_ttl_label()), 400
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.exception("rebuild failed")
        if request.is_json:
            return jsonify({"error": "内部错误: %s" % exc}), 500
        return "内部错误: %s" % exc, 500

    # 特性 D：重建成功 -> 台账更新 revisions / organisms / val_errors
    _record_ledger(_load_manifest(pdir))

    if request.is_json:
        return jsonify({
            "package_id": result["package_id"],
            "revisions": result["revisions"],
            "revision": result["revision"],
            "engine": result["engine"],
            "table2asn": result["table2asn"],
            "val": result["val"],
            "grade": result["grade"],
            "source_kind": result.get("source_kind"),
            "cmt_type": result.get("cmt_type"),
            "warnings": result["warnings"],
            "counts": result["counts"],
            "package_url": u("package_page", pkg_id=pkg_id),
            "edit_url": u("package_edit", pkg_id=pkg_id),
        })
    return _render_package(pkg_id, pdir, rebuild=result)


def _safe_filename(fname: str) -> str:
    if (not fname or fname in (".", "..") or ".." in fname or "/" in fname
            or "\\" in fname or "\x00" in fname):
        abort(404)
    safe = secure_filename(fname)
    if not safe or safe != fname:
        abort(404)
    return safe


@app.get("/package/<pkg_id>/download/<fname>")
def package_download(pkg_id, fname):
    pdir = _package_dir_or_404(pkg_id)
    safe = _safe_filename(fname)
    path = os.path.abspath(os.path.join(pdir, safe))
    if os.path.dirname(path) != pdir or not os.path.isfile(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=safe)


@app.get("/package/<pkg_id>/zip")
def package_zip(pkg_id):
    pdir = _package_dir_or_404(pkg_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(pdir)):
            if name.startswith(".") or name.endswith(".zip"):
                continue
            path = os.path.join(pdir, name)
            if os.path.isfile(path):
                zf.write(path, name)
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name="%s.zip" % pkg_id)


@app.get("/package/<pkg_id>/result.json")
def package_result_json(pkg_id):
    """结果 JSON 导出（manifest + checklist + files），附件下载。"""
    pdir = _package_dir_or_404(pkg_id)
    payload = _package_result_payload(pkg_id, pdir)
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return send_file(io.BytesIO(data), mimetype="application/json",
                     as_attachment=True,
                     download_name="%s.result.json" % pkg_id)


@app.get("/package/<pkg_id>/summary.svg")
def package_summary_svg(pkg_id):
    """包摘要可视化 SVG；?download=1 时作为附件下载。"""
    pdir = _package_dir_or_404(pkg_id)
    manifest = _load_manifest(pdir)
    checklist = _checklist_for_package(pdir, pkg_id)
    svg = _package_summary_svg(pkg_id, manifest, _package_files(pdir),
                               checklist)
    data = svg.encode("utf-8")
    as_attachment = (request.args.get("download") or "").lower() in (
        "1", "true", "yes")
    return send_file(io.BytesIO(data), mimetype="image/svg+xml",
                     as_attachment=as_attachment,
                     download_name="%s.summary.svg" % pkg_id)


@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": "上传内容超过 50 MB 限制"}), 413


# 特性 1：启动时清一次 + 常驻守护线程（测试可用 NCBISUB_NO_SWEEP=1 关闭）
if os.environ.get("NCBISUB_NO_SWEEP") != "1":
    try:
        _sweep_expired_packages(force=True)
    except Exception as exc:  # pragma: no cover - 启动清理不能拖垮服务
        app.logger.warning("启动时 TTL 清理失败: %s", exc)
    _start_sweeper()


if __name__ == "__main__":  # pragma: no cover - 本地启动
    port = int(os.environ.get("PORT", "8170"))
    host = os.environ.get("HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False, threaded=True)
