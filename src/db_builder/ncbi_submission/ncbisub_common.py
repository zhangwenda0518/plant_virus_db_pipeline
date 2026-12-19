#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ncbisub_common.py -- orfann / identify 上游调用 + organism 合并（单一实现）。

``/api/build``（job 模式）与 ``/api/pipeline``（一键全链）都从这里取
上游数据并合并 metadata，禁止各自再写一份：

* :func:`fetch_orfann_zip` / :func:`load_orfann_bundle`
  —— 拉取 ``/ncbi_export/<job>`` zip 并解析 ``submit.fsa`` + ``submit.tbl``
* :func:`fetch_identify_export` —— 拉取 ``/identify/submission_export/<id>``
* :func:`contigs_from_export` —— 导出 JSON -> ``{seqid: contig_row}``
* :func:`annotate_records` —— orfann 序列 + identify contig -> genomes /
  meta_rows（含 ``{genus} sp. ct{md5[:4]}`` 确定性占位命名）
* :func:`submit_orfann` / :func:`run_identify` —— 只在 pipeline 里用：
  POST 上游任务 + （identify）轮询状态 + 取导出

服务端 Python 3.8；不要用 3.9+ 语法。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

import build_submission as bs

#: 上游 job id 白名单（与 ncbisub_api.JOB_ID_RE 同一口径）
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

#: /identify/classify 只接受这些扩展名，别的会被当成 JSON 请求体
IDENTIFY_EXTS = (".fasta", ".fa", ".fna", ".faa")

#: identify 轮询间隔（秒）与终态集合
IDENTIFY_POLL_SEC = 3.0
IDENTIFY_TERMINAL = ("done", "no_result", "failed", "timeout")

#: 单次 HTTP 读超时
HTTP_TIMEOUT = 30


def _clean(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def replace_with_retry(src: str, dst: str, attempts: int = 60,
                       delay: float = 0.02) -> None:
    """``os.replace`` with short retries for transient Windows sharing locks.

    Status polling can read ``state.json`` / ledger files while a worker thread
    atomically replaces them; on Windows that occasionally raises WinError 5/32
    (PermissionError).  Retrying briefly makes the atomic swap reliable.
    """
    last = None
    for i in range(max(1, int(attempts))):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if (not isinstance(exc, PermissionError)
                    and winerr not in (5, 32, 33)):
                raise
            last = exc
            if i + 1 < attempts:
                time.sleep(min(0.25, delay * (1 + i * 0.15)))
    if last is not None:
        raise last


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).rstrip("/")


def orfann_base() -> str:
    return _env("ORFANN_BASE", "http://127.0.0.1:8160")


def identify_base() -> str:
    return _env("IDENTIFY_BASE") or _env("METABULI_BASE", "http://127.0.0.1:5004")


def _body_text(exc, limit: int = 800) -> str:
    try:
        return exc.read()[:limit].decode("utf-8", "replace")
    except Exception:  # pragma: no cover - 上游读失败不影响报错
        return ""


def _json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def safe_identify_filename(name) -> str:
    """identify 只收 .fasta/.fa/.fna/.faa；其余名字补成 .fna。"""
    base = os.path.basename(str(name or "").strip()) or "input.fna"
    if base.lower().endswith(IDENTIFY_EXTS):
        return base
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "input"
    return stem + ".fna"


# ---------------------------------------------------------------------------
# orfann
# ---------------------------------------------------------------------------
def fetch_orfann_zip(job_id: str, base: str = None) -> bytes:
    """GET ``/ncbi_export/<job>`` -> zip 字节；失败抛 BuildError。"""
    if not JOB_ID_RE.match(job_id or ""):
        raise bs.BuildError("非法 orfann_job: %r" % job_id)
    url = "%s/ncbi_export/%s" % (
        (base or orfann_base()).rstrip("/"),
        urllib.parse.quote(job_id, safe=""))
    req = urllib.request.Request(url, headers={"Accept": "application/zip"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            ctype = resp.headers.get("Content-Type", "")
            data = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        body = _body_text(exc)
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


def load_orfann_bundle(blob: bytes):
    """zip 字节 -> ``(records, tbl_text)``；records 同 ``bs.parse_fasta``。"""
    import io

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
    if not records:
        raise bs.BuildError("orfann zip 的 submit.fsa 没有序列")
    return records, tbl_text


def _wait_orfann_job(job: str, base: str, timeout: float,
                     interval: float = 1.5) -> bool:
    """兜底轮询 ``GET /job/<id>``（200/3xx 视为任务已落盘）。"""
    url = "%s/job/%s" % (base, urllib.parse.quote(job, safe=""))
    deadline = time.time() + max(0.0, timeout)
    while True:
        try:
            with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as resp:
                if int(getattr(resp, "status", 200)) < 400:
                    return True
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                return False
        except (urllib.error.URLError, OSError):
            pass
        if time.time() >= deadline:
            return False
        time.sleep(interval)


def submit_orfann(fasta_text: str, filename: str = "", base: str = None,
                  mode: str = "fast", wait_timeout: float = 600.0) -> dict:
    """POST ``/api/submit``（同步 201）-> ``{job, genomes, n_orfs}``。

    201 响应缺 ``genomes`` 时兜底轮询 ``/job/<id>``，仍拿不到就报错。
    上游错误（4xx/5xx）把响应原文带进 BuildError。
    """
    base = (base or orfann_base()).rstrip("/")
    url = base + "/api/submit"
    payload = {"fasta": fasta_text,
               "filename": filename or "input.fna",
               "mode": mode or "fast"}
    req = urllib.request.Request(
        url, data=_json_bytes(payload), method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=max(60.0, wait_timeout)) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", 201))
    except urllib.error.HTTPError as exc:
        detail = _body_text(exc)
        raise bs.BuildError(
            "orfann /api/submit 失败 HTTP %s: %s"
            % (exc.code, detail or url)) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise bs.BuildError("连不上 orfann（%s）: %s" % (url, exc)) from exc
    if status >= 300:
        raise bs.BuildError("orfann /api/submit 返回 HTTP %s: %s"
                            % (status, raw[:400].decode("utf-8", "replace")))
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise bs.BuildError("orfann /api/submit 返回不是合法 JSON: %s（%s）"
                            % (exc, raw[:300].decode("utf-8", "replace"))) from exc
    if not isinstance(data, dict):
        raise bs.BuildError("orfann /api/submit 返回结构不是对象")
    job = _clean(data.get("job"))
    if not job:
        raise bs.BuildError("orfann /api/submit 响应缺少 job: %s"
                            % json.dumps(data, ensure_ascii=False)[:400])
    if not JOB_ID_RE.match(job):
        raise bs.BuildError("orfann 返回的 job id 非法: %r" % job)
    genomes = data.get("genomes")
    if not isinstance(genomes, list) or not genomes:
        # 兜底：单元 HTML 页只证明任务落盘；真正的序列来自 /ncbi_export。
        ok = _wait_orfann_job(
            job, base, timeout=min(15.0, max(1.0, float(wait_timeout))))
        if not ok:
            raise bs.BuildError(
                "orfann job %s 未就绪（响应缺 genomes，/job/<id> 轮询超时）"
                % job)
        genomes = []
    try:
        n_orfs = int(data.get("n_orfs") or 0)
    except (TypeError, ValueError):
        n_orfs = 0
    return {"job": job, "genomes": genomes, "n_orfs": n_orfs}


# ---------------------------------------------------------------------------
# identify
# ---------------------------------------------------------------------------
def fetch_identify_export(job_id: str, base: str = None):
    """成功 -> (dict, None)；失败 -> (None, warning)。"""
    if not JOB_ID_RE.match(job_id or ""):
        return None, "非法 identify_job: %r，已忽略" % job_id
    url = "%s/identify/submission_export/%s" % (
        (base or identify_base()).rstrip("/"),
        urllib.parse.quote(job_id, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as resp:
            if getattr(resp, "status", 200) != 200:
                return None, ("identify 导出返回 HTTP %s，已降级为无 taxonomy"
                              % resp.status)
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        return None, ("identify 导出失败 HTTP %s（job=%s），已降级为无 taxonomy"
                      % (exc.code, job_id))
    except (urllib.error.URLError, OSError) as exc:
        return None, ("连不上 identify（%s），已降级为无 taxonomy: %s"
                      % (url, exc))
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        return None, "identify 导出不是合法 JSON，已降级: %s" % exc
    if not isinstance(data, dict):
        return None, "identify 导出结构不是对象，已降级"
    return data, None


def _multipart(field: str, filename: str, data: bytes,
               content_type: str = "text/plain") -> tuple:
    """手写 multipart（urllib 无 requests 依赖）-> (body, content_type)。"""
    boundary = "----ncbisub%s" % uuid.uuid4().hex
    chunks = [
        ("--" + boundary).encode("ascii"),
        ('Content-Disposition: form-data; name="%s"; filename="%s"'
         % (field, filename)).encode("utf-8"),
        ("Content-Type: " + content_type).encode("ascii"),
        b"",
        data,
        ("--" + boundary + "--").encode("ascii"),
        b"",
    ]
    return b"\r\n".join(chunks), "multipart/form-data; boundary=" + boundary


def _identify_status(job_id: str, base: str):
    """-> (status, warning)。404 视为任务不存在。"""
    url = "%s/identify/status/%s" % (base, urllib.parse.quote(job_id, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        return None, ("identify 状态查询失败 HTTP %s（job=%s）"
                      % (exc.code, job_id))
    except (urllib.error.URLError, OSError) as exc:
        return None, "连不上 identify（%s）: %s" % (url, exc)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        return None, "identify 状态不是合法 JSON: %s" % exc
    if not isinstance(data, dict):
        return None, "identify 状态结构不是对象"
    return _clean(data.get("status")).lower(), None


def run_identify(fasta_text: str, filename: str = "", base: str = None,
                 wait_timeout: float = 600.0,
                 poll_interval: float = IDENTIFY_POLL_SEC) -> dict:
    """提交 + 轮询 + 取导出。

    返回 ``{job_id, status, export, warnings}``；提交阶段就失败（不可达 /
    4xx）抛 :class:`bs.BuildError`，由调用方降级。轮询超时 / no_result /
    failed 只记 warning，管道继续。
    """
    base = (base or identify_base()).rstrip("/")
    warnings = []
    name = safe_identify_filename(filename)
    body, ctype = _multipart("file", name, fasta_text.encode("utf-8"),
                             "text/plain")
    url = base + "/identify/classify"
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": ctype,
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=max(60.0, wait_timeout)) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = _body_text(exc)
        raise bs.BuildError(
            "identify /identify/classify 失败 HTTP %s: %s"
            % (exc.code, detail or url)) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise bs.BuildError("连不上 identify（%s）: %s" % (url, exc)) from exc
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise bs.BuildError("identify /identify/classify 返回不是合法 JSON: %s"
                            % exc) from exc
    job_id = _clean((data or {}).get("job_id")) if isinstance(data, dict) else ""
    if not job_id:
        raise bs.BuildError("identify /identify/classify 响应缺少 job_id: %s"
                            % raw[:300].decode("utf-8", "replace"))
    if not JOB_ID_RE.match(job_id):
        raise bs.BuildError("identify 返回的 job_id 非法: %r" % job_id)

    deadline = time.time() + max(0.0, float(wait_timeout))
    status, export = _clean((data or {}).get("status")).lower(), None
    while True:
        status, warn = _identify_status(job_id, base)
        if warn:
            warnings.append(warn + "，已降级为无 taxonomy")
            return {"job_id": job_id, "status": "status_error",
                    "export": None, "warnings": warnings}
        if status in IDENTIFY_TERMINAL:
            break
        if time.time() >= deadline:
            warnings.append("identify 轮询超时（%ss，job=%s），已降级为无 taxonomy"
                            % (int(float(wait_timeout)), job_id))
            return {"job_id": job_id, "status": "timeout", "export": None,
                    "warnings": warnings}
        time.sleep(max(0.0, float(poll_interval)))
    if status in ("failed", "timeout"):
        warnings.append("identify 任务 %s 状态 %s，已降级为无 taxonomy"
                        % (job_id, status))
        return {"job_id": job_id, "status": status, "export": None,
                "warnings": warnings}
    if status == "no_result":
        warnings.append("identify 任务 %s 没有病毒命中（no_result），"
                        "organism 使用占位" % job_id)
    export, warn = fetch_identify_export(job_id, base)
    if warn:
        warnings.append(warn)
    return {"job_id": job_id, "status": status or "done", "export": export,
            "warnings": warnings}


# ---------------------------------------------------------------------------
# 合并：identify 导出 -> contigs -> genomes/meta_rows
# ---------------------------------------------------------------------------
def contigs_from_export(export: dict) -> tuple:
    """导出 JSON -> ``(contigs, warnings)``。"""
    contigs, warnings = {}, []
    for contig in (export or {}).get("contigs") or []:
        name = bs.sanitize_seqid((contig or {}).get("contig", ""))
        if name:
            contigs[name] = contig
    if not contigs:
        warnings.append("identify 导出没有 contigs，organism 使用占位")
    return contigs, warnings


def annotate_records(records, contigs: dict, genome_type: str) -> tuple:
    """orfann 序列 + identify contig -> ``(genomes, meta_rows, warnings)``。

    这是 job 模式与 pipeline 唯一的 organism 合并实现：organism 取
    ``ncbi_name`` > ``organism_proposed`` > ``taxon``；缺失/占位时用
    ``{genus} sp. ct{md5(seqid)[:4]}``（确定性，rebuild 不变）。
    """
    mol_type = bs.MOL_TYPE.get(str(genome_type or "RNA").upper(), "genomic RNA")
    genomes, meta_rows, warnings = {}, [], []
    for name, _desc, seq in records or []:
        seqid = bs.sanitize_seqid(name)
        if not seqid:
            warnings.append("orfann fsa 中有空 seqid，已跳过")
            continue
        if seqid in genomes:
            warnings.append("orfann fsa 中 seqid %r 重复，只保留首条" % seqid)
            continue
        genomes[seqid] = seq
        c = (contigs or {}).get(seqid) or {}
        organism = _clean(c.get("ncbi_name") or c.get("organism_proposed")
                          or c.get("taxon") or "")
        if bs.is_placeholder_organism(organism):
            organism, warn = bs.placeholder_organism_name(seqid, c.get("genus"))
            warnings.append(warn)
        note_bits = []
        if c.get("taxid"):
            note_bits.append("identify taxid=%s" % c.get("taxid"))
        if c.get("submission_route"):
            note_bits.append("route=%s" % c.get("submission_route"))
        if c.get("completeness_ratio"):
            note_bits.append("completeness=%s" % c.get("completeness_ratio"))
        meta_rows.append({
            "sequence_name": seqid,
            "organism": organism,
            "isolate": "",
            "strain": "",
            "mol_type": mol_type,
            "host": "",
            "collection_date": "",
            "country": "",
            "geo_loc_name": "",
            "lat_lon": "",
            "note": "; ".join(note_bits),
        })
    if not genomes:
        raise bs.BuildError("orfann 导出没有可用序列（genomes 为空）")
    return genomes, meta_rows, warnings


def overlay_metadata(meta_rows, meta_tsv_text: str, source: str = "metadata") -> tuple:
    """把用户上传的 metadata TSV 覆盖到 pipeline 生成的行上。

    只覆盖非空字段（organism/isolate/strain/host/collection_date/country/
    geo_loc_name/lat_lon/note/mol_type）；TSV 里多出来的 seqid 追加为新行。
    返回 ``(rows, warnings)``。
    """
    rows, warnings = [], []
    if not str(meta_tsv_text or "").strip():
        return list(meta_rows or []), warnings
    user_rows, warns = bs.parse_metadata_text(meta_tsv_text, source)
    warnings += warns
    by_seqid = {}
    for r in user_rows:
        by_seqid[r["seqid"]] = r
    used = set()
    for base_row in meta_rows or []:
        row = dict(base_row)
        seqid = bs.sanitize_seqid(row.get("seqid") or row.get("sequence_name"))
        overlay = by_seqid.get(seqid)
        if overlay:
            used.add(seqid)
            for field in ("organism", "isolate", "strain", "host",
                          "collection_date", "country", "geo_loc_name",
                          "lat_lon", "note", "mol_type"):
                val = _clean(overlay.get(field))
                if val:
                    row[field] = val
            row["organism"] = _clean(row.get("organism"))
        rows.append(row)
    for seqid, overlay in by_seqid.items():
        if seqid in used:
            continue
        warnings.append("metadata 行 %s 没有对应序列，已跳过" % seqid)
    return rows, warnings


# ---------------------------------------------------------------------------
# gbk2tbl（/api/gbk2tbl 与 /api/reference_scaffold 共用唯一实现）
# ---------------------------------------------------------------------------
class Gbk2tblError(bs.BuildError):
    """.gbk -> .tbl 转换失败；``unavailable`` 表示 vendor 依赖缺失（500）。"""

    def __init__(self, message: str, unavailable: bool = False):
        super().__init__(message)
        self.unavailable = bool(unavailable)


def convert_gbk_to_tbl(gbk_data, mincontigsize=0, ext: str = ".gbk") -> tuple:
    """GenBank 内容（bytes/str）-> ``(tbl_bytes, stats)``。

    ``/api/gbk2tbl``（上传文件）与 ``/api/reference_scaffold``（NCBI
    参考基因组）共用这一份实现，避免复制 vendor_suvtk 调用链。
    """
    try:
        mincontigsize = int(mincontigsize or 0)
    except (TypeError, ValueError):
        raise Gbk2tblError("mincontigsize 必须是整数: %r" % (mincontigsize,))
    if mincontigsize < 0:
        raise Gbk2tblError("mincontigsize 不能为负数: %r" % (mincontigsize,))
    if isinstance(gbk_data, str):
        data = gbk_data.encode("utf-8", "replace")
    else:
        data = bytes(gbk_data or b"")
    if not data.strip():
        raise Gbk2tblError("GenBank 内容为空")
    try:
        from vendor_suvtk import gbk2tbl as v_gbk2tbl
    except Exception as exc:  # pragma: no cover - 依赖环境问题
        raise Gbk2tblError("vendor_suvtk 不可用: %s" % exc,
                           unavailable=True) from exc

    ext = ext if ext.startswith(".") else ("." + ext if ext else ".gbk")
    tmpdir = tempfile.mkdtemp(prefix="ncbisub_gbk2tbl_")
    try:
        src = os.path.join(tmpdir, "input" + ext)
        with open(src, "wb") as fh:
            fh.write(data)
        prefix = os.path.join(tmpdir, "featuretable")
        try:
            stats = v_gbk2tbl.gbk2tbl(src, mincontigsize, prefix)
        except Exception as exc:
            raise Gbk2tblError("GenBank 解析失败: %s" % exc) from exc
        tbl_path = prefix + ".tbl"
        if not os.path.isfile(tbl_path):
            raise Gbk2tblError("转换未生成 .tbl")
        with open(tbl_path, "rb") as fh:
            payload = fh.read()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if not stats.get("records_total"):
        raise Gbk2tblError("没有可解析的 GenBank 记录")
    if not stats.get("contigs_written"):
        raise Gbk2tblError("所有 contig 都小于 mincontigsize=%d"
                           % mincontigsize)
    return payload, stats


def public_gbk_stats(stats: dict, tbl_bytes: int = 0,
                     input_name: str = "") -> dict:
    """vendor stats -> 可进 HTTP 头的公开摘要（不含临时目录绝对路径）。"""
    stats = stats or {}
    out = {}
    if input_name:
        out["input_name"] = input_name
    for key in ("records_total", "contigs_written", "contigs_skipped",
                "feature_counts", "cds", "mincontigsize"):
        default = {} if key == "feature_counts" else 0
        out[key] = stats.get(key, default)
    out["tbl_bytes"] = stats.get("tbl_path_bytes", tbl_bytes)
    out["fsa_bytes"] = stats.get("fsa_path_bytes", 0)
    return out


# ── Backward-compatible aliases (older callers/tests) ──
metabuli_base = identify_base
safe_metabuli_filename = safe_identify_filename
fetch_metabuli_export = fetch_identify_export
run_metabuli = run_identify
METABULI_EXTS = IDENTIFY_EXTS
METABULI_POLL_SEC = IDENTIFY_POLL_SEC
METABULI_TERMINAL = IDENTIFY_TERMINAL
