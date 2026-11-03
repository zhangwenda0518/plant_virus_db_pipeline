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
GET  /package/<pkg_id>                     状态页（含核对清单）
GET  /package/<pkg_id>/edit                编辑页（表格 + CSV 替换）
POST /package/<pkg_id>/rebuild             保存编辑并重跑引擎
GET  /package/<pkg_id>/download/<fname>    单文件下载（防穿越）
GET  /package/<pkg_id>/zip                 整包 zip
POST /api/gbk2tbl                          GenBank (.gbk/.gb/.gbf) -> .tbl 下载

环境变量
--------
ORFANN_BASE      默认 http://127.0.0.1:8160
METABULI_BASE    默认 http://127.0.0.1:5004
TABLE2ASN_BIN    table2asn 可执行文件（未配置则跳过 .sqn）
PACKAGE_TTL_HOURS  包保留小时数（默认 2；到期由后台线程删除）
NCBISUB_NO_SWEEP   设为 1 时不启动 TTL 清理线程（测试用）
NCBISUB_PACKAGES_DIR  包输出目录（默认 模块目录/packages）
NCBISUB_PREFIX   可选挂载前缀（nginx 也会用 X-Forwarded-Prefix 注入）
PORT             仅 __main__ 使用，默认 8170

SUVTK_BIN 已弃用：comments/table2asn 改为仓库内 vendor_suvtk 进程内调用，
本服务不再读取该变量。vendor 代码需要服务端 python 安装 pandas + biopython。
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from flask import (Flask, abort, jsonify, render_template, request,
                   send_file, url_for)
from werkzeug.utils import secure_filename

import build_submission as bs

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__,
            template_folder=os.path.join(MODULE_DIR, "templates"),
            static_folder=None)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024 + 65536
app.config["TEMPLATES_AUTO_RELOAD"] = True

PKG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

#: /api/gbk2tbl 接受的 GenBank 扩展名（小写比较）
GBK_EXTS = (".gbk", ".gb", ".gbf", ".genbank")


# ---------------------------------------------------------------------------
# 挂载前缀（与 24.orf_annotation 相同的约定）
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


# ---------------------------------------------------------------------------
# 配置读取（请求时读取，测试/部署可动态设置 env）
# ---------------------------------------------------------------------------
def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).rstrip("/")


def _orfann_base() -> str:
    return _env("ORFANN_BASE", "http://127.0.0.1:8160")


def _metabuli_base() -> str:
    return _env("METABULI_BASE", "http://127.0.0.1:5004")


def _packages_dir() -> str:
    p = _env("NCBISUB_PACKAGES_DIR") or os.path.join(MODULE_DIR, "packages")
    os.makedirs(p, exist_ok=True)
    return p


def _t2a_bin():
    p = os.environ.get("TABLE2ASN_BIN", "").strip()
    return p or None


# ---------------------------------------------------------------------------
# 包 TTL（特性 1）：启动清一次 + 后台守护线程每 10 分钟 + 每次 build 前懒清
# ---------------------------------------------------------------------------
_SWEEP = {"ts": 0.0}
SWEEP_INTERVAL_SEC = 600
_sweep_thread = None


def _ttl_hours() -> float:
    raw = os.environ.get("PACKAGE_TTL_HOURS", "2").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 2.0
    return value if value >= 0 else 2.0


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
    try:
        entries = os.listdir(root)
    except OSError as exc:
        app.logger.warning("TTL sweep: 无法列出 %s: %s", root, exc)
        return []
    for name in entries:
        path = os.path.join(root, name)
        # 只删 packages 根下的真实目录；符号链接不碰。
        if os.path.islink(path) or not os.path.isdir(path):
            continue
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
    if not JOB_ID_RE.match(job_id or ""):
        raise bs.BuildError("非法 orfann_job: %r" % job_id)
    url = "%s/ncbi_export/%s" % (_orfann_base(),
                                 urllib.parse.quote(job_id, safe=""))
    req = urllib.request.Request(url, headers={"Accept": "application/zip"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            ctype = resp.headers.get("Content-Type", "")
            data = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read()[:800].decode("utf-8", "replace")
        except Exception:
            pass
        raise bs.BuildError(
            "orfann 导出失败 HTTP %s: %s%s"
            % (exc.code, url, (" — " + body) if body else "")) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise bs.BuildError("连不上 orfann（%s）: %s" % (url, exc)) from exc
    if status != 200:
        raise bs.BuildError("orfann 导出返回 HTTP %s: %s" % (status, url))
    if not data:
        raise bs.BuildError("orfann 导出为空: %s" % url)
    if "zip" not in ctype.lower() and not data.startswith(b"PK"):
        raise bs.BuildError("orfann 导出不是 zip（Content-Type=%s）: %s"
                            % (ctype, url))
    return data


def _fetch_metabuli_export(job_id: str):
    """成功 -> (dict, None)；失败 -> (None, warning)。"""
    if not JOB_ID_RE.match(job_id or ""):
        return None, "非法 metabuli_job: %r，已忽略" % job_id
    url = "%s/metabuli/submission_export/%s" % (
        _metabuli_base(), urllib.parse.quote(job_id, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            if getattr(resp, "status", 200) != 200:
                return None, ("metabuli 导出返回 HTTP %s，已降级为无 taxonomy"
                              % resp.status)
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        return None, ("metabuli 导出失败 HTTP %s（job=%s），已降级为无 taxonomy"
                      % (exc.code, job_id))
    except (urllib.error.URLError, OSError) as exc:
        return None, ("连不上 metabuli（%s），已降级为无 taxonomy: %s"
                      % (url, exc))
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        return None, "metabuli 导出不是合法 JSON，已降级: %s" % exc
    if not isinstance(data, dict):
        return None, "metabuli 导出结构不是对象，已降级"
    return data, None


def _job_inputs(data: dict) -> dict:
    job = _clean(data.get("orfann_job"))
    common = _common_inputs(data)
    warnings = []

    blob = _fetch_orfann_zip(job)
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise bs.BuildError("orfann 导出的 zip 无法解析: %s" % exc) from exc
    names = set(zf.namelist())
    for required in ("submit.fsa", "submit.tbl"):
        if required not in names:
            raise bs.BuildError(
                "orfann zip 缺少 %s（实际成员: %s）"
                % (required, ", ".join(sorted(names)) or "(空)"))
    fsa_text = zf.read("submit.fsa").decode("utf-8-sig", "replace")
    tbl_text = zf.read("submit.tbl").decode("utf-8-sig", "replace")
    if not tbl_text.strip():
        raise bs.BuildError("orfann zip 的 submit.tbl 为空")
    records = bs.parse_fasta(fsa_text, "orfann submit.fsa")

    contigs = {}
    mjob = _clean(data.get("metabuli_job"))
    if mjob:
        export, warn = _fetch_metabuli_export(mjob)
        if warn:
            warnings.append(warn)
        if export:
            for contig in export.get("contigs") or []:
                name = bs.sanitize_seqid(contig.get("contig", ""))
                if name:
                    contigs[name] = contig
            if not contigs:
                warnings.append("metabuli 导出没有 contigs，organism 使用占位")
    else:
        warnings.append("未提供 metabuli_job：organism 使用占位，提交前需替换")

    genomes, meta_rows = {}, []
    for name, _desc, seq in records:
        seqid = bs.sanitize_seqid(name)
        if seqid in genomes:
            warnings.append("orfann fsa 中 seqid %r 重复，只保留首条" % seqid)
            continue
        genomes[seqid] = seq
        c = contigs.get(seqid) or {}
        organism = _clean(c.get("ncbi_name") or c.get("organism_proposed")
                          or c.get("taxon") or "")
        if bs.is_placeholder_organism(organism):
            # 缺 organism 时用 metabuli 的 genus 生成确定性占位种名
            # （{genus} sp. ct{md5(seqid)[:4]}，rebuild 不变）
            organism, warn = bs.placeholder_organism_name(
                seqid, c.get("genus"))
            warnings.append(warn)
        note_bits = []
        if c.get("taxid"):
            note_bits.append("metabuli taxid=%s" % c.get("taxid"))
        if c.get("submission_route"):
            note_bits.append("route=%s" % c.get("submission_route"))
        if c.get("completeness_ratio"):
            note_bits.append("completeness=%s" % c.get("completeness_ratio"))
        meta_rows.append({
            "sequence_name": seqid,
            "organism": organism,
            "isolate": "",
            "strain": "",
            "mol_type": bs.MOL_TYPE.get(common["genome_type"], "genomic RNA"),
            "host": "",
            "collection_date": "",
            "country": "",
            "geo_loc_name": "",
            "lat_lon": "",
            "note": "; ".join(note_bits),
        })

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
    root = _packages_dir()
    items = []
    try:
        entries = [e for e in os.listdir(root)
                   if os.path.isdir(os.path.join(root, e))]
    except OSError:
        return []
    for name in entries:
        path = os.path.join(root, name, "package.json")
        if not os.path.isfile(path):
            continue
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
        inputs["out_root"] = _packages_dir()
        manifest = bs.build_package(inputs)
    except bs.BuildError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # pragma: no cover - 防御
        app.logger.exception("build failed")
        return jsonify({"error": "内部错误: %s" % exc}), 500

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


def _package_dir_or_404(pkg_id: str) -> str:
    if not PKG_ID_RE.match(pkg_id or ""):
        abort(404)
    pdir = os.path.abspath(os.path.join(_packages_dir(), pkg_id))
    if os.path.dirname(pdir) != os.path.abspath(_packages_dir()):
        abort(404)
    if not os.path.isfile(os.path.join(pdir, "package.json")):
        abort(404)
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


def _render_package(pkg_id: str, pdir: str = None, rebuild: dict = None):
    pdir = pdir or _package_dir_or_404(pkg_id)
    manifest = _load_manifest(pdir)
    try:
        checklist = bs.pre_submit_checklist(pdir)
    except Exception as exc:  # pragma: no cover - 清单失败不阻断页面
        app.logger.warning("checklist failed for %s: %s", pkg_id, exc)
        checklist = [{"key": "checklist", "item": "提交前核对清单",
                      "status": "warn", "detail": "清单生成失败: %s" % exc}]
    try:
        rows = bs.rows_from_package(pdir)
        file_level = bs.package_file_level(pdir)
        edit_error = ""
    except Exception as exc:  # pragma: no cover - 编辑区失败不阻断页面
        rows, file_level, edit_error = [], {}, "读取编辑数据失败: %s" % exc
    return render_template(
        "package.html", manifest=manifest, files=_package_files(pdir),
        pkg_id=pkg_id, prefix=_prefix(), checklist=checklist,
        ttl_hours=_ttl_hours(), ttl_label=_ttl_label(), rebuild=rebuild,
        rows=rows, file_level=file_level, error=edit_error,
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
