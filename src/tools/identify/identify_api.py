#!/usr/bin/env python3
"""Identify Contig Classification API."""

import os, json, uuid, time, subprocess, threading, shutil, re, urllib.request, urllib.parse, urllib.error, base64
import bz2
import csv
import gzip
import hmac
import io
import lzma
import tempfile
import zipfile
import queue as _queue
from pathlib import Path
from datetime import datetime
from flask import Flask, request, jsonify, send_file, render_template_string, Response, g
import sys as _sys; _sys.path.insert(0, str(Path(__file__).parent / 'primer_design'))
_sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None

app = Flask(__name__)
pvdb_sso.install_identity(app, whoami_path="/identify/whoami")

IDENTIFY_ENGINE_BIN = (os.environ.get("IDENTIFY_ENGINE_BIN") or os.environ.get("METABULI_BIN") or "/usr/local/bin/metabuli")
IDENTIFY_ENGINE_DB = (os.environ.get("IDENTIFY_ENGINE_DB") or os.environ.get("METABULI_DB") or "/opt/plant_virus_db/ref.virus.build.metabuli_db")
IDENTIFY_ENGINE_DB_VERSION = (os.environ.get("IDENTIFY_ENGINE_DB_VERSION") or os.environ.get("IDENTIFY_ENGINE_DB_VERSION", "")).strip()
KUNPENG_BIN = "/opt/kunpeng/kp_centos7"
KUNPENG_DB = "/opt/kunpeng/kp_db"
JOBS_DIR = Path(os.environ.get("IDENTIFY_JOBS_DIR") or os.environ.get("METABULI_JOBS_DIR") or "/opt/plant_virus_db/identify_jobs")
MAX_SIZE = 100 * 1024 * 1024
# 2026-11-23 review fix: enforce the 100MB cap at the framework level so
# oversized uploads are rejected (413) BEFORE any handler reads them into
# memory — previously /cdd and /primer_design read the whole body first.
app.config["MAX_CONTENT_LENGTH"] = MAX_SIZE
os.makedirs(JOBS_DIR, exist_ok=True)
jobs = {}

# ── Platform SSO: per-account ownership + daily submit quota ──
SSO_QUOTA_DB = str(JOBS_DIR / "_sso.sqlite")
SSO_DAILY_JOBS = int(os.environ.get("PVDB_IDENTIFY_DAILY_JOBS") or os.environ.get("PVDB_METABULI_DAILY_JOBS") or "30")


def _sso_owner():
    return getattr(g, "pvdb_owner", "") or ""


def _sso_uid():
    user = getattr(g, "pvdb_user", None)
    return user.get("uid") if user else ""


def _sso_identity():
    return {"owner": _sso_owner(), "user_id": _sso_uid()}


# job_id -> per-user work dir; kept for cleanup after the in-memory entry dies.
JOB_PATHS = {}


def _owner_component(owner):
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", (owner or "").strip())
        return safe or "_anonymous"


def _job_path(job_id, owner=""):
    """Per-user layout: JOBS_DIR/<owner>/<job_id>."""
    if owner:
        return JOBS_DIR / _owner_component(owner) / job_id
    return JOBS_DIR / job_id


def _remember_job_path(job_id, owner):
    path = _job_path(job_id, owner)
    JOB_PATHS[job_id] = path
    return path


def _resolve_job_path(job_id):
    path = JOB_PATHS.get(job_id)
    if path is not None:
        return path
    job = jobs.get(job_id) or {}
    owner = job.get("owner") or ""
    if owner:
        nested = _job_path(job_id, owner)
        if nested.exists():
            return nested
    legacy = JOBS_DIR / job_id
    if legacy.exists():
        return legacy
    return _job_path(job_id, owner)


def _can_read_job(job):
    """Job dicts carry owner/user_id; guests and accounts only see their own.

    Internal service-to-service calls (ncbisub / primer / agent runtime) connect
    directly to 127.0.0.1:5004 without nginx's X-Real-IP / X-Forwarded-For
    headers; all public requests arrive through nginx with those headers set.
    """
    if not job:
        return False
    if not (request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For")):
        if request.remote_addr in ("127.0.0.1", "::1", "localhost"):
            return True
    return pvdb_sso.can_access_job(
        request, job.get("owner") or "", job.get("user_id") or "")


def _quota_gate():
    """Only registered accounts are quota-limited; guests keep current behaviour."""
    user = getattr(g, "pvdb_user", None)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "identify",
                                      user["uid"], SSO_DAILY_JOBS)
    if not ok:
        return jsonify({"error": "daily job limit reached for this account",
                        "used": used, "limit": SSO_DAILY_JOBS}), 429
    return None

# ── Admin gate (administrator management endpoints) ──
# 任务中心的取消 / 清空 / 全量历史 / 详情属于管理操作：必须在服务环境里设置
# PVDB_ADMIN_TOKEN，并在请求头带 X-PVDB-Admin（或 Authorization: Bearer）。
# 未配置 token 时一律 403 —— 不做“本机放行”，因为经 nginx 反代后所有请求的
# remote_addr 都是 127.0.0.1，按来源放行等于公开。
def _admin_token():
    return (os.environ.get("PVDB_ADMIN_TOKEN") or "").strip()


def _admin_gate():
    """通过返回 None；失败返回 (json, status)。"""
    expected = _admin_token()
    if not expected:
        return jsonify({
            "error": "Admin API disabled: set PVDB_ADMIN_TOKEN in the identify service environment."
        }), 403
    got = (request.headers.get("X-PVDB-Admin") or "").strip()
    if not got:
        auth = (request.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            got = auth[7:].strip()
    if not got or not hmac.compare_digest(got.encode("utf-8"), expected.encode("utf-8")):
        return jsonify({"error": "Invalid admin token."}), 401
    return None


@app.route("/identify/admin/verify", methods=["GET", "POST"])
def admin_verify():
    """管理员 API 令牌校验（保留旧客户端兼容路由）。

    令牌即 PVDB_ADMIN_TOKEN：只做比对，不写入 cookie / localStorage。
    成功 200 {"ok": true}；令牌错 401；服务端未配置 403。
    """
    denied = _admin_gate()
    if denied:
        return denied
    return jsonify({"ok": True, "scope": "admin"})


@app.errorhandler(413)
def _too_large(_e):
    """框架层 100MB 限制也返回 JSON，否则前端拿到 HTML 只会显示 “Error”。"""
    return jsonify({"error": "Upload >100MB (compressed size limit). Split the file and retry."}), 413


# ── Upload decompression (gzip / bgzip / zstd / bzip2 / xz) ──
# 前端允许直接选 .gz/.bgz/.zst/.bz2/.xz；这里按 magic bytes 识别并流式解压，
# 解压后仍强制 100MB 上限（防压缩炸弹），失败时返回可读错误而不是 500。
_FASTA_EXTS = (".fasta", ".fa", ".fna", ".faa", ".fas", ".ffn", ".txt")
_COMPRESS_EXTS = (".gz", ".gzip", ".bgz", ".bgzf", ".zst", ".zstd", ".bz2", ".xz")
_GZIP_MAGIC = b"\x1f\x8b"
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_BZ2_MAGIC = b"BZh"
_XZ_MAGIC = b"\xfd7zXZ\x00"


def _strip_compress_ext(name):
    low = (name or "").lower()
    for ext in _COMPRESS_EXTS:
        if low.endswith(ext):
            return low[:-len(ext)]
    return low


def _is_fasta_name(name):
    """FASTA 文件名判断；允许外面再套一层 .gz/.bgz/.zst/.zstd。"""
    return _strip_compress_ext(name).endswith(_FASTA_EXTS)


def _read_capped(stream, cap=MAX_SIZE):
    buf, total = io.BytesIO(), 0
    while True:
        chunk = stream.read(1 << 20)
        if not chunk:
            break
        total += len(chunk)
        if total > cap:
            raise ValueError("Decompressed input >100MB — please split the file")
        buf.write(chunk)
    return buf.getvalue()


def _zstd_decompress(data):
    try:
        import zstandard
        with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)) as r:
            return _read_capped(r)
    except ImportError:
        pass
    try:  # Python 3.14+ stdlib
        from compression import zstd as _zstd
        return _read_capped(io.BytesIO(_zstd.decompress(data)))
    except ImportError:
        pass
    for _bin in ("unzstd", "zstd", "pzstd"):
        exe = shutil.which(_bin)
        if not exe:
            continue
        proc = subprocess.Popen([exe, "-dc"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def _feed():
            try:
                proc.stdin.write(data)
                proc.stdin.close()
            except Exception:
                pass
        threading.Thread(target=_feed, daemon=True).start()
        out = bytearray()
        try:
            while True:
                chunk = proc.stdout.read(1 << 20)
                if not chunk:
                    break
                out += chunk
                if len(out) > MAX_SIZE:
                    proc.kill()
                    raise ValueError("Decompressed input >100MB — please split the file")
            proc.wait(timeout=300)
        finally:
            if proc.poll() is None:
                proc.kill()
        if proc.returncode not in (0, None) and not out:
            raise ValueError("zstd 解压失败")
        return bytes(out)
    raise ValueError("服务器未安装 zstd 支持（python-zstandard / zstd CLI）")


def _decompress_bytes(data, filename=""):
    """gzip/bgzip/zstd/bzip2/xz → 原始 FASTA 字节；普通文件原样返回。

    magic bytes 优先（后缀写错的压缩文件也能读），后缀只用于在
    “后缀说是压缩、内容其实不是”时给出明确错误。
    """
    if data[:2] == _GZIP_MAGIC:
        try:
            return _read_capped(gzip.GzipFile(fileobj=io.BytesIO(data)))
        except (OSError, EOFError) as e:
            raise ValueError("gzip 解压失败（文件可能损坏）: %s" % e)
    if data[:4] == _ZSTD_MAGIC:
        try:
            return _zstd_decompress(data)
        except ValueError:
            raise
        except Exception as e:
            raise ValueError("zstd 解压失败（文件可能损坏）: %s" % e)
    if data[:3] == _BZ2_MAGIC:
        try:
            return _read_capped(bz2.BZ2File(io.BytesIO(data)))
        except (OSError, EOFError) as e:
            raise ValueError("bzip2 解压失败（文件可能损坏）: %s" % e)
    if data[:6] == _XZ_MAGIC:
        try:
            return _read_capped(lzma.LZMAFile(io.BytesIO(data)))
        except (lzma.LZMAError, EOFError) as e:
            raise ValueError("xz 解压失败（文件可能损坏）: %s" % e)
    low = (filename or "").lower()
    if low.endswith((".gz", ".gzip", ".bgz", ".bgzf")):
        raise ValueError("文件后缀是 .gz 但内容不是 gzip 格式")
    if low.endswith((".zst", ".zstd")):
        raise ValueError("文件后缀是 .zst 但内容不是 zstd 格式")
    if low.endswith(".bz2"):
        raise ValueError("文件后缀是 .bz2 但内容不是 bzip2 格式")
    if low.endswith(".xz"):
        raise ValueError("文件后缀是 .xz 但内容不是 xz 格式")
    return data


def _read_upload(f):
    """request.files['file'] → (解压后字节, 原始文件名, 上传字节数)。"""
    raw = f.read()
    return _decompress_bytes(raw, f.filename), (f.filename or ""), len(raw)


# ── Task queue & history (task center) ──
# Identify classification is CPU/RAM heavy → strictly one at a time, rest queue up.
CLASSIFY_QUEUE = _queue.Queue()
CLASSIFY_CURRENT = {"id": None}
HISTORY_FILE = JOBS_DIR / "task_history.jsonl"
HISTORY_WINDOW_SEC = 3600  # task center keeps the last hour
JOB_TTL_SEC = int(os.environ.get("IDENTIFY_JOB_TTL_SEC") or os.environ.get("METABULI_JOB_TTL_SEC") or str(3 * 86400))
# job 目录/内存条目默认保留 3 天（成功与失败/超时一致；统一保留策略，可用环境变量覆盖）
HISTORY_LOCK = threading.Lock()  # 追加 / 清空的互斥：避免 clear 与 finish 记录互相覆盖


def _cleanup_job_after(job_id, delay=JOB_TTL_SEC):
    """延迟回收：删除 job 目录并把 job 移出内存表（daemon 线程，进程退出即随之结束）。

    成功、失败、超时三条路径都必须调用，否则超时/失败的 job 目录与 jobs 条目
    永不回收（磁盘/内存无界增长，审计 S5）。
    """
    path = _resolve_job_path(job_id)

    def _c():
        time.sleep(delay)
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
        if path.parent != JOBS_DIR:
            try:
                if not os.listdir(path.parent):
                    os.rmdir(path.parent)
            except OSError:
                pass
        jobs.pop(job_id, None)
        JOB_PATHS.pop(job_id, None)
    threading.Thread(target=_c, daemon=True).start()


def _discard_input(fasta_path):
    """失败/超时后立即删除输入 FASTA（输出目录留给用户查看，2h 后统一回收）。"""
    try:
        if fasta_path is not None and Path(fasta_path).exists():
            Path(fasta_path).unlink()
    except Exception:
        pass


def _hist_append(rec):
    try:
        with HISTORY_LOCK:
            with open(HISTORY_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _hist_record(job, event):
    _hist_append({
        "id": job.get("id", ""), "tool": job.get("tool", "identify"),
        "filename": job.get("filename", ""), "size": job.get("size", 0),
        "status": job.get("status", ""), "event": event,
        "error": (job.get("error") or "")[:200],
        "owner": job.get("owner", ""), "user_id": job.get("user_id", ""),
        "ts": datetime.now().isoformat(timespec="seconds"),
    })
    if pvdb_jobs is not None and job.get("id"):
        try:
            if event == "submit":
                tool = job.get("tool") or "identify"
                tab = "blastn" if tool == "local_blast" else tool
                if tab not in ("identify", "cdd", "blastn", "blastx", "primer"):
                    tab = "identify"
                pvdb_jobs.register_job(
                    "identify", job["id"], owner=job.get("owner", ""),
                    user_uid=job.get("user_id", ""),
                    title=job.get("filename") or job.get("tool") or "Virus-Identify",
                    status=job.get("status") or "queued",
                    url="/identify/?job=%s&tab=%s" % (
                        urllib.parse.quote(str(job["id"]), safe=""),
                        urllib.parse.quote(tab, safe="")),
                    public=False,
                    meta={"tool": job.get("tool"), "filename": job.get("filename"),
                          "size": job.get("size")})
            else:
                pvdb_jobs.update_job(
                    "identify", job["id"], status=job.get("status"),
                    message=job.get("error") or "")
        except Exception:
            pass


def _queue_snapshot():
    """当前排队中的任务 id 列表（按顺序；已取消的条目跳过）。"""
    try:
        out = []
        for x in list(CLASSIFY_QUEUE.queue):
            jid = x.get("jid")
            if jid and (jobs.get(jid) or {}).get("status") != "canceled":
                out.append(jid)
        return out
    except Exception:
        return []


def _classify_worker():
    while True:
        item = CLASSIFY_QUEUE.get()
        if item is None:
            return
        jid, fp, kind = item["jid"], item["fp"], item.get("kind", "classify")
        job = jobs.get(jid)
        if job is None or job.get("status") == "canceled":
            # 排队期间被管理员从任务中心取消：直接跳过，不启动计算。
            CLASSIFY_QUEUE.task_done()
            continue
        CLASSIFY_CURRENT["id"] = jid
        job["status"] = "running"
        job["started"] = datetime.now().isoformat(timespec="seconds")
        _hist_record(job, "start")
        try:
            with pvdb_sso.job_lease("identify", job.get("owner") or ""):
                if kind == "local_blast":
                    _local_blast(jid, fp)
                else:
                    _classify(jid, fp)
        finally:
            CLASSIFY_CURRENT["id"] = None
            _hist_record(job, "finish")
            CLASSIFY_QUEUE.task_done()


threading.Thread(target=_classify_worker, daemon=True).start()

# ── NCBI API endpoints & settings ──
NCBI_BLAST_URL  = "https://blast.ncbi.nlm.nih.gov/Blast.cgi"
NCBI_CDD_URL    = "https://www.ncbi.nlm.nih.gov/Structure/bwrpsb/bwrpsb.cgi"
NCBI_BLAST_SLEEP = 10      # seconds between BLAST status polls
NCBI_CDD_SLEEP   = 10      # seconds between CDD status polls
BLAST_TIMEOUT    = 3000    # max wait for BLAST
CDD_TIMEOUT      = 3000    # max wait for CDD
BLAST_HITLIST    = 50      # top hits
BLAST_ENTREZ     = ""  # 不加病毒 Entrez 限定：BLASTN/BLASTX 检索完整 core_nt / nr_cluster_seq 库（与 README 描述一致）

# NCBI 合规：自动化提交必须带 tool 与有效联系邮箱（S2/S5）
NCBI_TOOL        = "PVDB-identify"
NCBI_EMAIL       = os.environ.get("NCBI_EMAIL", "").strip()
_NCBI_EMAIL_WARNED = False


def _warn_missing_ncbi_email():
    """NCBI_EMAIL 未设置时只打一次警告（避免刷屏）。"""
    global _NCBI_EMAIL_WARNED
    if not _NCBI_EMAIL_WARNED:
        print("[WARN] 环境变量 NCBI_EMAIL 未设置：提交给 NCBI 的请求只有 tool=%s、"
              "无联系邮箱；NCBI 政策要求自动化访问提供可联系的 email。" % NCBI_TOOL)
        _NCBI_EMAIL_WARNED = True


if not NCBI_EMAIL:
    _warn_missing_ncbi_email()

# 标准病毒分类 8 级 (域界门纲目科属种)
RANKS = ["realm", "kingdom", "phylum", "class", "order", "family", "genus", "species"]


def _load_taxlin(path):
    """加载 build_taxid_lineage.py 生成的权威 taxid → ICTV 8 级分类表。"""
    tl = {}
    if not path.exists():
        return tl
    with open(path, encoding="utf-8", errors="replace") as f:
        f.readline()  # header: taxid, sciname, realm..species
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            rec = {"sciname": p[1]}
            for i, r in enumerate(RANKS):
                rec[r] = p[2 + i] if 2 + i < len(p) else ""
            tl[p[0]] = rec
    return tl


def _load_genus_lens(path):
    """加载 genus_lens 文件 → {genus_name: avg_length}。"""
    gl = {}
    if not path.exists():
        return gl
    with open(path, encoding="utf-8", errors="replace") as f:
        f.readline()  # header: genus\ttotal
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            # strip g__ prefix
            name = p[0]
            if name.startswith("g__"):
                name = name[3:]
            try:
                gl[name] = float(p[1])
            except ValueError:
                pass
    return gl


TAXLIN = _load_taxlin(Path(__file__).parent / "taxid_lineage.tsv")
GENUS_LENS = _load_genus_lens(Path(__file__).parent / "genus_lens")
GENUS_LENS_LOWER = {k.lower(): v for k, v in GENUS_LENS.items()}
# Build ICTV species → clean NCBI species name (strip strain/isolate suffixes)
_ICTV2NCBI = {}
for _tid, _rec in TAXLIN.items():
    _sp = _rec.get("species", "")
    _sc = _rec.get("sciname", "")
    if not _sp or not _sc:
        continue
    # Prefer the shortest sciname for each ICTV species (species-level, not strain)
    if _sp not in _ICTV2NCBI or len(_sc) < len(_ICTV2NCBI[_sp]):
        _ICTV2NCBI[_sp] = _sc
print(f"Taxid lineage: {len(TAXLIN)} entries")
print(f"Genus lengths: {len(GENUS_LENS)} entries")
print(f"ICTV→NCBI species map: {len(_ICTV2NCBI)} entries")


# ── 病毒宿主类别（ICTV 宿主概率级联） ──
# 与 src/db_builder/host_classify / 植物病毒分析平台 ④宿主预测 同一套方法：按 种 → 属 → 科 → 目
# 逐级查 P(host|taxon) 表，取层级最深、置信度最高者。表文件由 3_host_probability.py
# 生成，默认放在本模块 host_prob/ 下；HOST_PROB_DIR 可覆盖（部署/实验用）。
HOST_PROB_DIR = Path(os.environ.get("HOST_PROB_DIR", str(Path(__file__).parent / "host_prob")))
_HOST_TABLES = None
_HOST_LEVEL_RANK = {"Species": 4, "Genus": 3, "Family": 2, "Order": 1}


def _load_host_prob(path, key_col):
    """加载宿主概率表 → {taxon: {host, confidence_level, integrated_confidence, p_max}}。"""
    table = {}
    if not path.exists():
        return table
    with open(path, encoding="utf-8", errors="replace") as f:
        header = f.readline().rstrip("\n").split("\t")
        if key_col not in header:
            return table
        ki = header.index(key_col)
        hi = header.index("Predicted_Host") if "Predicted_Host" in header else -1
        ci = header.index("Integrated_Confidence") if "Integrated_Confidence" in header else -1
        li = header.index("Confidence_Level") if "Confidence_Level" in header else -1
        pi = header.index("P_Max") if "P_Max" in header else -1

        def cell(p, i):
            return p[i].strip() if 0 <= i < len(p) else ""

        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) <= ki:
                continue
            taxon = p[ki].strip()
            if not taxon:
                continue
            try:
                conf = float(cell(p, ci) or 0)
            except ValueError:
                conf = 0.0
            try:
                pmax = float(cell(p, pi) or 0)
            except ValueError:
                pmax = 0.0
            table[taxon] = {"host": cell(p, hi) or "Unknown",
                            "confidence_level": cell(p, li) or "Unknown",
                            "integrated_confidence": conf, "p_max": pmax}
    return table


def _host_tables():
    """惰性加载四级宿主概率表（首次分类时加载，约 9.6 MB）。"""
    global _HOST_TABLES
    if _HOST_TABLES is None:
        _HOST_TABLES = {
            "Order": _load_host_prob(HOST_PROB_DIR / "order_host_probability.tsv", "Order"),
            "Family": _load_host_prob(HOST_PROB_DIR / "family_host_probability.tsv", "Family"),
            "Genus": _load_host_prob(HOST_PROB_DIR / "genus_host_probability.tsv", "Genus"),
            "Species": _load_host_prob(HOST_PROB_DIR / "species_host_probability.tsv", "Species"),
        }
        print("Host probability tables: " + ", ".join(
            f"{k}={len(v)}" for k, v in _HOST_TABLES.items()))
    return _HOST_TABLES


def _host_cascade(order, family, genus, species):
    """ICTV 宿主概率级联：种 → 属 → 科 → 目。

    返回 host_category / host_confidence_level / host_integrated_confidence /
    host_p_max / host_determination_level。无命中时 category=Unknown。
    """
    tables = _host_tables()
    values = {"Order": (order or "").strip(), "Family": (family or "").strip(),
              "Genus": (genus or "").strip(), "Species": (species or "").strip()}
    candidates = []
    for col_level in ("Species", "Genus", "Family", "Order"):
        value = values[col_level]
        if not value:
            continue
        for real_level in ("Species", "Genus", "Family", "Order"):
            hit = tables[real_level].get(value)
            if hit is not None:
                candidates.append((_HOST_LEVEL_RANK[real_level], real_level,
                                   col_level, hit))
    if not candidates:
        return {"host_category": "Unknown", "host_confidence_level": "Unknown",
                "host_integrated_confidence": 0.0, "host_p_max": 0.0,
                "host_determination_level": "None"}
    candidates.sort(key=lambda x: (x[0], x[3]["integrated_confidence"]), reverse=True)
    _, real_level, col_level, hit = candidates[0]
    determination = (real_level if real_level == col_level
                     else f"{real_level}(via {col_level})")
    return {"host_category": hit["host"],
            "host_confidence_level": hit["confidence_level"],
            "host_integrated_confidence": hit["integrated_confidence"],
            "host_p_max": hit["p_max"],
            "host_determination_level": determination}


def _host_category_counts(rows):
    """按宿主类别汇总 contig 数（降序），供结果页展示。"""
    counts = {}
    for r in rows:
        cat = (r.get("host_category") or "Unknown").strip() or "Unknown"
        counts[cat] = counts.get(cat, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _load_taxid2ncbi(path):
    """Taxid → NCBI 名（取自 Plant_Virus_Ref.Info.tsv 的 Species_NCBI 列）。

    比 _ICTV2NCBI 的「最短 sciname」启发式可靠：后者会因为 ICTV 双名法名恰好更短
    （如 'Tobamovirus tabaci' 17 字 < 'Tobacco mosaic virus' 19 字）而选中双名法名。

    注意：这一列是「该 accession 的 NCBI 名」，株系级 accession 给的就是株系名
    （如 AM183114.1 → taxid 367797 → 'Cucumber mosaic virus (strain Pl-1)'）。
    这是事实而非噪声，且与同行的 taxid 列自洽。

    实测 Taxid→Species_NCBI 唯一（6,503 个 taxid 零冲突），故无需票选。
    """
    m = {}
    if not path.exists():
        return m
    with open(path, encoding="utf-8", errors="replace") as f:
        header = f.readline().rstrip("\n").split("\t")
        try:
            it = header.index("Taxid")
            inb = header.index("Species_NCBI")
        except ValueError:
            return m
        need = max(it, inb)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) <= need:
                continue
            t, n = p[it].strip(), p[inb].strip()
            if t and n and t not in m:   # 唯一，先到先得即可（有冲突时行为仍是确定的）
                m[t] = n
    return m


REF_INFO_TSV = Path("/opt/plant_virus_db/plant_virus_db_pipeline/data/site/Plant_Virus_Ref.Info.tsv")
TAXID2NCBI = _load_taxid2ncbi(REF_INFO_TSV)
print(f"Taxid→NCBI species map: {len(TAXID2NCBI)} entries")


def _ncbi_name_for(taxid, fallback=""):
    """该 contig 的 NCBI 名：
       ① Ref 表里该 taxid 的 Species_NCBI（精选，优先）；
       ② 退化到 taxid_lineage.tsv 的 sciname（该 taxid 在 NCBI 的学名原文）。
    """
    return TAXID2NCBI.get(str(taxid), "") or fallback


def _load_genus_lens(path, taxdir=None):
    """加载 genus_lens 表，通过 NCBI taxonomy 建立属名→ICTV 属名→平均长度的映射。
    
    策略：
    1. 加载 genus_lens (NCBI 属名 → avg_len)
    2. 如果提供 taxdir，加载 names.dmp 全部名称（含 synonym），
       反向查找每个 genus 的 taxid，再通过 TAXLIN 拿到 ICTV 属名
    3. 最终输出 {ictv_genus_lower: avg_len} 的精确映射
    """
    if not path.exists():
        return {}, {}
    
    # Step 1: 解析 genus_lens → {ncbi_name: avg_len}
    ncbi_avg = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        f.readline()  # header
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            name = p[0]
            if name.startswith("g__"):
                name = name[3:]
            try:
                ncbi_avg[name] = float(p[1])
            except ValueError:
                ncbi_avg[name] = p[1]
    
    # Step 2: 如果有 taxonomy，建立 NCBI 名 → ICTV 属名 的映射
    nchi_to_ictv = {}  # ncbi_lower → ictv_genus
    if taxdir:
        names_dmp = Path(taxdir) / "names.dmp"
        if names_dmp.exists():
            # 加载 names.dmp 全部名称 → taxid (反向索引)
            name_to_taxids = {}
            with open(names_dmp, encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = [x.strip() for x in line.split("\t|\t")]
                    if len(p) >= 2:
                        tid = p[0]
                        nm = p[1].lower()
                        name_to_taxids.setdefault(nm, []).append(tid)
            
            # 对每个 genus_lens 名，找到它在 TAXLIN 中的 ICTV genus
            for ncbi_name in ncbi_avg:
                tids = name_to_taxids.get(ncbi_name.lower(), [])
                for tid in tids:
                    info = TAXLIN.get(tid, {})
                    ictv_genus = info.get("genus", "")
                    if ictv_genus:
                        nchi_to_ictv[ncbi_name.lower()] = ictv_genus
                        break  # 找到第一个有 ICTV genus 的 taxid 就停
    
    # Step 3: 构建最终映射 {ictv_genus_lower: avg_len}
    gl_exact = {}
    gl_lower = {}
    for ncbi_name, avg in ncbi_avg.items():
        # 通过 taxonomy 映射找 ICTV 名；找不到则保留原名
        ictv = nchi_to_ictv.get(ncbi_name.lower(), ncbi_name)
        gl_exact[ictv] = avg
        gl_lower[ictv.lower()] = avg
    
    return gl_exact, gl_lower


GENUS_LENS, GENUS_LENS_LOWER = _load_genus_lens(
    Path(__file__).parent / "genus_lens",
    taxdir="/opt/plant_virus_db/taxonomy"
)
print(f"Genus lens: {len(GENUS_LENS)} entries")


def _lookup_genus_avg_len(genus_ictv):
    """根据 ICTV 属名查找属平均长度。先精确匹配，再忽略大小写匹配（处理 ICTV/NCBI 命名不一致）。"""
    if not genus_ictv:
        return ""
    # 1) 精确匹配
    v = GENUS_LENS.get(genus_ictv)
    if v is not None:
        return v
    # 2) 忽略大小写
    v = GENUS_LENS_LOWER.get(genus_ictv.lower())
    if v is not None:
        return v
    return ""


def _parse_fasta(path):
    """纯 Python 解析 FASTA，键为 header 首个空白前的 token（与 Identify contig 名一致）。"""
    seqs, name, buf = {}, None, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith(">"):
                if name is not None:
                    seqs[name] = "".join(buf)
                name = line[1:].strip().split()[0] if line[1:].strip() else ""
                buf = []
            else:
                buf.append(line.strip())
    if name is not None:
        seqs[name] = "".join(buf)
    return seqs


def _wrap(seq, w=70):
    return "\n".join(seq[i:i + w] for i in range(0, len(seq), w))


# ── Sequence-type detection ──
def _is_protein(seq):
    """Heuristic: if >80% of letters are amino-acid-like (not just ACGTU), treat as protein."""
    nuc = set("ACGTRYSWKMBDHVNacgtryswkmbdhvn")
    clean = "".join(c for c in seq if c.isalpha())
    if not clean:
        return False
    non_nuc = sum(1 for c in clean if c not in nuc)
    return (non_nuc / len(clean)) > 0.2


# ── Simple 6-frame translation ──
_CODON = {
    "TTT":"F","TTC":"F","TTA":"L","TTG":"L","TCT":"S","TCC":"S","TCA":"S","TCG":"S",
    "TAT":"Y","TAC":"Y","TAA":"*","TAG":"*","TGT":"C","TGC":"C","TGA":"*","TGG":"W",
    "CTT":"L","CTC":"L","CTA":"L","CTG":"L","CCT":"P","CCC":"P","CCA":"P","CCG":"P",
    "CAT":"H","CAC":"H","CAA":"Q","CAG":"Q","CGT":"R","CGC":"R","CGA":"R","CGG":"R",
    "ATT":"I","ATC":"I","ATA":"I","ATG":"M","ACT":"T","ACC":"T","ACA":"T","ACG":"T",
    "AAT":"N","AAC":"N","AAA":"K","AAG":"K","AGT":"S","AGC":"S","AGA":"R","AGG":"R",
    "GTT":"V","GTC":"V","GTA":"V","GTG":"V","GCT":"A","GCC":"A","GCA":"A","GCG":"A",
    "GAT":"D","GAC":"D","GAA":"E","GAG":"E","GGT":"G","GGC":"G","GGA":"G","GGG":"G",
}

def _translate_dna(dna):
    """6-frame translation → list of (frame_label, protein_seq)."""
    dna = dna.upper().replace("U", "T")
    rc = {"A":"T","T":"A","C":"G","G":"C","R":"Y","Y":"R","S":"S","W":"W","K":"M",
          "M":"K","B":"V","V":"B","D":"H","H":"D","N":"N"}
    def _rc(s):
        return "".join(rc.get(c, "N") for c in reversed(s))
    rev = _rc(dna)
    frames = []
    for strand, label_s, seq in [("+", "forward", dna), ("-", "reverse", rev)]:
        for offset in range(3):
            prot = []
            for i in range(offset, len(seq) - 2, 3):
                codon = seq[i:i+3]
                prot.append(_CODON.get(codon, "X"))
            frames.append((f"{label_s} frame {offset+1}", "".join(prot)))
    return frames


def _longest_orf(frames):
    """From 6-frame translations, pick the longest stretch between * and *."""
    best_label, best_seq = frames[0]
    best_len = 0
    for label, prot in frames:
        parts = prot.split("*")
        for part in parts:
            if len(part) > best_len:
                best_len = len(part)
                best_label = label
                best_seq = part
    return best_label, best_seq


# ── FASTA reader ──
def _read_fasta(path_or_text, is_path=True):
    """Return list of (header, seq) from FASTA file or text."""
    text = Path(path_or_text).read_text(encoding="utf-8", errors="replace") if is_path else path_or_text
    seqs = []
    name, buf = None, []
    for line in text.splitlines():
        if line.startswith(">"):
            if name is not None:
                seqs.append((name, "".join(buf)))
            name = line[1:].strip()
            buf = []
        else:
            buf.append(line.strip())
    if name is not None:
        seqs.append((name, "".join(buf)))
    return seqs


# ── NCBI BLAST submit + poll ──
def _submit_blast(program, database, query_fasta, entrez_query=""):
    """Submit BLAST job → (rid, rtoe). rtoe is estimated seconds.

    NCBI 合规：必须携带 tool；email 取自环境变量 NCBI_EMAIL，未设置则省略并告警。
    """
    params = {
        "CMD": "Put",
        "PROGRAM": program,
        "DATABASE": database,
        "QUERY": query_fasta,
        "FORMAT_TYPE": "JSON2_S",
        "HITLIST_SIZE": str(BLAST_HITLIST),
        "ALIGNMENTS": str(BLAST_HITLIST),
        "DESCRIPTIONS": str(BLAST_HITLIST),
        "tool": NCBI_TOOL,
    }
    if NCBI_EMAIL:
        params["email"] = NCBI_EMAIL
    else:
        _warn_missing_ncbi_email()
    if entrez_query:
        params["ENTREZ_QUERY"] = entrez_query
    if program == "blastn":
        params["MEGABLAST"] = "on"
    data = urllib.parse.urlencode(params).encode("ascii")
    req = urllib.request.Request(NCBI_BLAST_URL, data=data)
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode("utf-8")
    # Parse QBlastInfo block
    rid_match = re.search(r"QBlastInfoBegin\s+RID\s*=\s*(\S+)", body)
    rtoe_match = re.search(r"QBlastInfoBegin\s+RTOE\s*=\s*(\d+)", body)
    if not rid_match:
        # Check for error
        err = re.search(r"QBlastInfoBegin\s+Error\s*=\s*(.*)", body)
        raise RuntimeError(err.group(1) if err else f"BLAST submission failed:\n{body[:500]}")
    return rid_match.group(1), int(rtoe_match.group(1)) if rtoe_match else 30


def _poll_blast(rid, max_wait=BLAST_TIMEOUT):
    """Poll BLAST job → parsed hits list."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        params = {"CMD": "Get", "RID": rid, "FORMAT_TYPE": "JSON2_S"}
        url = NCBI_BLAST_URL + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
        # Try JSON first (real result)
        try:
            result = json.loads(body)
            return _parse_blast_json(result)
        except (json.JSONDecodeError, ValueError):
            pass
        # Not JSON — check if still running
        if "Status=WAITING" in body or "Status=READY" in body:
            time.sleep(NCBI_BLAST_SLEEP)
            continue
        # Unknown response
        if "QBlastInfo" in body:
            err = re.search(r"Error\s*=\s*(.*)", body)
            raise RuntimeError(f"BLAST error: {err.group(1) if err else body[:200]}")
        time.sleep(NCBI_BLAST_SLEEP)
    raise TimeoutError(f"BLAST job {rid} timed out after {max_wait}s")


def _parse_blast_json(result):
    """Extract hits from BLAST JSON output (BlastOutput2 format)."""
    hits = []
    try:
        outputs = result.get("BlastOutput2", [])
    except Exception:
        return hits
    for output in outputs:
        report = output.get("report", {})
        search = (report.get("results", {}) or {}).get("search", {}) or {}
        query_title = search.get("query_title", "query")
        for hit in search.get("hits", []):
            desc_list = hit.get("description", [])
            desc = desc_list[0] if desc_list else {}
            hsps = hit.get("hsps", [])
            best = hsps[0] if hsps else {}
            align_len = best.get("align_len", 1) or 1
            ident_count = best.get("identity", 0)
            hits.append({
                "query": query_title,
                "accession": desc.get("accession", ""),
                "title": desc.get("title", ""),
                "taxid": desc.get("taxid", ""),
                "sciname": desc.get("sciname", ""),
                "identity": round(ident_count / align_len * 100, 1) if align_len else 0,
                "align_len": align_len,
                "query_from": best.get("query_from", 0),
                "query_to": best.get("query_to", 0),
                "hit_from": best.get("hit_from", 0),
                "hit_to": best.get("hit_to", 0),
                "evalue": best.get("evalue", ""),
                "bit_score": best.get("bit_score", 0),
                "gaps": best.get("gaps", 0),
                "qseq": best.get("qseq", ""),
                "hseq": best.get("hseq", ""),
                "midline": best.get("midline", ""),
            })
    return hits


# ── NCBI Batch CD-Search: submit → cdsid → poll → parse ──
def _submit_cdd(query_fasta):
    """Submit to NCBI Batch CD-Search → (cdsid, status_code)."""
    form = {
        "queries": query_fasta,
        "smode": "auto",
        "db": "cdd",
        "evalue": "0.01",
        "maxhit": "500",
        "useid1": "true",
        "filter": "false",
        "compbasedadj": "1",
        "tdata": "hits",
        "dmode": "rep",
        "qdefl": "true",
        "cddefl": "true",
    }
    data = urllib.parse.urlencode(form).encode("ascii")
    req = urllib.request.Request(NCBI_CDD_URL, data=data)
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    req.add_header("User-Agent", "PlantVirusDB/1.0")
    with urllib.request.urlopen(req, timeout=60) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    cdsid = _read_cdd_tag(text, "cdsid")
    status = _read_cdd_tag(text, "status")
    if not cdsid:
        low = text.lower()
        if "recaptcha" in low or "checking your browser" in low:
            raise RuntimeError(
                "NCBI Batch CD-Search 已启用 reCAPTCHA 人机验证，服务器端无法自动提交"
                "（bwrpsb.cgi 返回验证页，没有 cdsid）。"
                "请安装本地 CDD 库后用 RPS-BLAST 本地检索：bash setup_local_cdd.sh")
        raise RuntimeError(f"CDD did not return Search ID: {text[:200]}")
    return cdsid, (status or "3")


def _poll_cdd(cdsid, max_wait=CDD_TIMEOUT):
    """Poll Batch CD-Search with cdsid → (hits_list, raw_text)."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        form = {
            "cdsid": cdsid,
            "tdata": "hits",
            "dmode": "rep",
            "qdefl": "true",
            "cddefl": "true",
        }
        data = urllib.parse.urlencode(form).encode("ascii")
        req = urllib.request.Request(NCBI_CDD_URL, data=data)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        req.add_header("User-Agent", "PlantVirusDB/1.0")
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        status = (_read_cdd_tag(text, "status") or "").lower()
        if status in ("0", "4", "success"):
            hits = _parse_cdd_hits(text)
            return hits, text
        if status in ("1", "2", "5"):
            raise RuntimeError(f"CDD job {cdsid} failed: status={status}")
        # status=3 (running) → keep polling
        time.sleep(NCBI_CDD_SLEEP)
    raise TimeoutError(f"CDD job {cdsid} timed out after {max_wait}s")


def _read_cdd_tag(text, tag):
    """Parse '#tag  value' lines from Batch CD-Search response."""
    m = re.search(rf"^#{re.escape(tag)}\s+(\S+)", text, re.MULTILINE)
    return m.group(1) if m else None


def _parse_cdd_hits(text):
    """Parse Batch CD-Search tab-separated hits table → list of dicts.

    实测表头（2026-10，tdata=hits & dmode=rep & qdefl=cddefl=true）：
      Query  Hit type  PSSM-ID  From  To  E-Value  Bitscore  Accession
      Short name  Incomplete  Superfamily  Definition
    注意两处易错字段：
      · 域描述在 Definition 列（由 cddefl=true 追加）；Incomplete 只是 N/C/NC 残缺标记，
        旧代码把 Incomplete 当 description 属字段错配（审计 D4/复审）。
      · bit score 列表头是 "Bitscore"（无空格），旧代码只查 "Bit score" 会恒空。
    """
    hits = []
    lines = text.splitlines()
    # Find the header line "Query\tHit type\t..."
    header_idx = None
    for i, line in enumerate(lines):
        if line.startswith("Query\t") and "Hit type" in line:
            header_idx = i
            break
    if header_idx is None:
        return hits
    headers = lines[header_idx].split("\t")
    n_head = len(headers)
    for line in lines[header_idx + 1:]:
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        row = {}
        for j, h in enumerate(headers):
            name = h.strip()
            if j == n_head - 1:
                # 末列（Definition）是自由文本，若含制表符则并回该列
                row[name] = "\t".join(parts[j:]).strip()
            else:
                row[name] = parts[j].strip() if j < len(parts) else ""
        # Normalize field names for frontend（按实际表头取值，不靠列序）
        hits.append({
            "query": row.get("Query", ""),
            "hit_type": row.get("Hit type", ""),
            "pssm_id": row.get("PSSM-ID", ""),
            "accession": row.get("Accession", ""),
            "short_name": row.get("Short name", ""),
            "description": row.get("Definition", ""),   # 真正的域描述列
            "incomplete": row.get("Incomplete", ""),    # N/C/NC = 残缺命中
            "evalue": row.get("E-Value", ""),
            "bit_score": row.get("Bitscore", "") or row.get("Bit score", ""),
            "query_from": row.get("From", ""),
            "query_to": row.get("To", ""),
            "superfamily": row.get("Superfamily", ""),
        })
    return hits


# ── Local RPS-BLAST fallback (NCBI CDD PSSM database) ──
# 2026-11: NCBI Batch CD-Search 的 CGI 接口（Structure/bwrpsb、Structure/cdd/wrpsb）
# 已被 Google reCAPTCHA 人机验证拦截，服务器端 POST 只能拿到验证页、拿不到 cdsid。
# 因此优先用本地 CDD 库跑 rpsblast；未安装本地库时才回退 NCBI（并给出可操作的报错）。
RPSBLAST_BIN = os.environ.get("RPSBLAST_BIN") or next(
    (p for p in ("/opt/miniconda3/bin/rpsblast", "/usr/local/bin/rpsblast", "/usr/bin/rpsblast")
     if os.path.exists(p)), "rpsblast")
CDD_DB = os.environ.get("CDD_DB", "/opt/plant_virus_db/blast_db/cdd/Cdd")
CDD_ID_TBL = os.environ.get("CDD_ID_TBL", "/opt/plant_virus_db/blast_db/cdd/cddid.tbl")
_CDD_ANNOT = None


def _cdd_db_path():
    """返回 -db 参数应传的路径：优先裸库名，其次 .pal/.nal 别名文件。"""
    if os.path.exists(CDD_DB + ".psq") or os.path.exists(CDD_DB + ".pin"):
        return CDD_DB
    for alias in (CDD_DB + ".pal", CDD_DB + ".nal"):
        if os.path.exists(alias):
            return alias
    if CDD_DB.endswith((".pal", ".nal")) and os.path.exists(CDD_DB):
        return CDD_DB
    return CDD_DB


def _cdd_local_ready():
    """本地 CDD 库是否可用（库文件存在且 rpsblast 可执行）。"""
    db = _cdd_db_path()
    present = os.path.exists(db + ".psq") or os.path.exists(db + ".pin") \
        or (db.endswith((".pal", ".nal")) and os.path.exists(db))
    return present and (shutil.which(RPSBLAST_BIN) is not None)


# ── Local PVDB HMM domain search (pyhmmer, curated Pfam/VOG/vFam subsets) ──
# src/db_builder/orf_annotation/static_data/pvdb/hmm/ 下是探针裁剪后的 PVDB HMM 子集：
#   pvdb-v1.0.pfam.hmm (387) / .vog.hmm (150) / .vfam.hmm (395)
# 本地 CDD PSSM 库（RPS-BLAST）未安装时，用它做 de novo 结构域检索，
# 取代原先的「同源转移自有 CDS 注释」降级路径。E 值按 PVDB 注释口径：
# 阈值 i-E <= 1e-3，Z 钉回全库模型数（默认 6538，与 pvdb_annotate.py 一致）。
PVDB_HMM_DIR = os.environ.get(
    "PVDB_HMM_DIR",
    "/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/orf_annotation/static_data/pvdb/hmm")
PVDB_HMM_LAYERS = ("pfam", "vog", "vfam")
PVDB_HMM_MAX_IE = float(os.environ.get("PVDB_HMM_MAX_IE", "1e-3"))
PVDB_HMM_Z = int(os.environ.get("PVDB_HMM_REF_Z", "6538"))


def _pvdb_hmm_files():
    """返回 [(layer, path)]：实际存在的 PVDB HMM 子集文件。"""
    d = Path(PVDB_HMM_DIR)
    if not d.is_dir():
        alt = Path(__file__).resolve().parent.parent.parent.parent / "src/db_builder/orf_annotation" / "static_data" / "pvdb" / "hmm"
        if alt.is_dir():
            d = alt
    out = []
    for layer in PVDB_HMM_LAYERS:
        hits = sorted(d.glob(f"pvdb-*.{layer}.hmm"))
        if hits:
            out.append((layer, str(hits[0])))
    return out


def _pyhmmer_available():
    try:
        import pyhmmer  # noqa: F401
        return True
    except Exception:
        return False


def _pvdb_hmm_ready():
    """PVDB HMM 子集与 pyhmmer 都可用。"""
    return bool(_pvdb_hmm_files()) and _pyhmmer_available()


def _local_hmm_search(query_fasta, evalue=PVDB_HMM_MAX_IE):
    """pyhmmer hmmscan 扫 PVDB HMM 子集，返回与 CDD 渲染器兼容的 hits 列表。"""
    import pyhmmer
    files = _pvdb_hmm_files()
    if not files:
        return []
    alph = pyhmmer.easel.Alphabet.amino()
    hits = []
    with tempfile.TemporaryDirectory(prefix="hmm_") as td:
        qf = Path(td) / "query.faa"
        qf.write_text(query_fasta, encoding="utf-8")
        with pyhmmer.easel.SequenceFile(str(qf), digital=True, alphabet=alph) as sf:
            targets = sf.read_block()
        if not targets:
            return []
        qnames = [(t.name.decode() if isinstance(t.name, bytes) else t.name) for t in targets]
        for layer, path in files:
            with pyhmmer.plan7.HMMFile(path) as hf:
                hmms = list(hf)
            for qname, top in zip(qnames, pyhmmer.hmmer.hmmscan(
                    targets, hmms, cpus=2, E=evalue, domE=evalue, Z=PVDB_HMM_Z)):
                for hit in top:
                    hname = hit.name.decode() if isinstance(hit.name, bytes) else hit.name
                    hacc = hit.accession
                    if isinstance(hacc, bytes):
                        hacc = hacc.decode()
                    desc = getattr(hit, "description", None)
                    if isinstance(desc, bytes):
                        desc = desc.decode()
                    for dom in hit.domains:
                        if not dom.included:
                            continue
                        ie = float(dom.i_evalue)
                        if ie > evalue:
                            continue
                        hits.append({
                            "query": qname,
                            "hit_type": "specific",
                            "pssm_id": "",
                            "accession": hacc or hname or "",
                            "short_name": hname or hacc or "",
                            "description": desc or "",
                            "incomplete": "",
                            "evalue": "%.2e" % ie,
                            "bit_score": "%.1f" % float(dom.score),
                            "query_from": int(dom.env_from),
                            "query_to": int(dom.env_to),
                            "superfamily": layer,
                            "layer": layer,
                        })
    hits.sort(key=lambda h: float(h.get("evalue") or 1))
    return hits


def _cdd_annotations():
    """PSSM-ID → (accession, short_name, description)，来自 cddid.tbl。"""
    global _CDD_ANNOT
    if _CDD_ANNOT is not None:
        return _CDD_ANNOT
    ann = {}
    try:
        with open(CDD_ID_TBL, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 4:
                    ann[parts[0].strip()] = (parts[1].strip(), parts[2].strip(), parts[3].strip())
    except OSError:
        pass
    _CDD_ANNOT = ann
    return ann


def _local_cdd_search(query_fasta, evalue=0.01):
    """本地 rpsblast 检索 CDD，返回与 NCBI 版一致的 hits 结构。"""
    with tempfile.TemporaryDirectory(prefix="cdd_") as td:
        qf = Path(td) / "query.faa"
        qf.write_text(query_fasta, encoding="utf-8")
        base = [RPSBLAST_BIN, "-query", str(qf), "-db", _cdd_db_path(),
                "-evalue", str(evalue), "-seg", "no", "-comp_based_stats", "1",
                "-max_target_seqs", "500", "-num_threads", "2"]
        cols = "qseqid sseqid pssmid evalue bitscore qstart qend qlen"
        proc = subprocess.run(base + ["-outfmt", "6 " + cols],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=1800, text=True)
        if proc.returncode != 0 and re.search(r"format|specifier", proc.stderr or "", re.I):
            # 旧版 BLAST+ 不一定支持 pssmid 字段，去掉后从 sseqid 里取数字
            cols = "qseqid sseqid evalue bitscore qstart qend qlen"
            proc = subprocess.run(base + ["-outfmt", "6 " + cols],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=1800, text=True)
        if proc.returncode != 0:
            raise RuntimeError("rpsblast 本地检索失败："
                               + (proc.stderr or proc.stdout or "")[:300])
        text = proc.stdout

    ann = _cdd_annotations()
    hits = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 8:      # 带 pssmid 列
            qseqid, sseqid, pssmid, ev, bits, qs, qe, qlen = parts[:8]
        elif len(parts) >= 7:    # 旧版 BLAST+ 回退格式（无 pssmid）
            qseqid, sseqid, ev, bits, qs, qe, qlen = parts[:7]
            pssmid = ""
        else:
            continue
        if not pssmid or pssmid == "N/A":
            m = re.search(r"(\d+)\s*$", sseqid)
            pssmid = m.group(1) if m else ""
        acc, short, desc = ann.get(pssmid, ("", "", ""))
        if not acc:
            acc = sseqid.split("|")[-1]
        if not short:
            short = acc or ("PSSM " + pssmid)
        hits.append({
            "query": qseqid,
            "hit_type": "specific",
            "pssm_id": pssmid,
            "accession": acc,
            "short_name": short,
            "description": desc,
            "incomplete": "",
            "evalue": ev,
            "bit_score": bits,
            "query_from": qs,
            "query_to": qe,
            "superfamily": "",
        })
    def _e(h):
        try:
            return float(h["evalue"])
        except (TypeError, ValueError):
            return 1e9
    hits.sort(key=_e)
    return hits


def _submit_fields(length, genus_avg, taxid, ncbi_name):
    """NCBI 提交视角的 3 个派生字段：(completeness_ratio, submission_route, needs_new_species)。

    ratio = length / genus_avg_len（length 来自 TSV 是字符串，两者都容错）；
    保留 2 位小数，genus_avg_len 无效或 ≤0 时 ratio 为空串。
    路由按保留后的 ratio 判定（保证页面显示值与路由一致）：
      ≥0.9 → genbank_direct；0.5≤ratio<0.9 → review_partial；<0.5 或无法计算 → sra_review。
    taxid 无效（空/0）或 ncbi_name 为空 → needs_new_species=true。
    """
    ratio = None
    try:
        avg = float(genus_avg)
        ln = int(float(length))
        if avg > 0 and ln > 0:
            ratio = round(ln / avg, 2)
    except (TypeError, ValueError, OverflowError):
        ratio = None
    if ratio is None:
        ratio_s = ""
        route = "sra_review"
    else:
        ratio_s = f"{ratio:.2f}"
        if ratio >= 0.9:
            route = "genbank_direct"
        elif ratio >= 0.5:
            route = "review_partial"
        else:
            route = "sra_review"
    tid = "" if taxid is None else str(taxid).strip()
    nname = "" if ncbi_name is None else str(ncbi_name).strip()
    needs = (not tid or tid == "0" or not nname)
    return ratio_s, route, ("true" if needs else "false")


def _extract_virus(job_id, outdir, cls_path, fasta_path):
    """提取被分类(视为病毒)的 contig：输出分类表 TSV + 序列 FASTA。
    分类等级取自权威 taxid_lineage 表(NCBI/ICTV 完整谱系)。
    TSV 末尾 4 列（organism_proposed/completeness_ratio/submission_route/
    needs_new_species）供 NCBI 提交视角使用；其后追加 5 列宿主类别
    （host_category/host_confidence_level/host_integrated_confidence/
    host_p_max/host_determination_level）。旧列名与列序不变。
    返回 (virus_fasta_path, virus_tsv_path, n_virus, n_total, rows)。"""
    contigs, n_total = [], 0
    with open(cls_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 3:
                continue
            n_total += 1
            if p[0] != "1":          # is_classified != 1 → 未分类，跳过
                continue
            contigs.append((p[1], p[2], p[3] if len(p) > 3 else "", p[4] if len(p) > 4 else "", p[5] if len(p) > 5 else ""))
    seqs = _parse_fasta(fasta_path) if fasta_path.exists() else {}
    vtsv = outdir / f"{job_id}_virus_classification.tsv"
    vfa = outdir / f"{job_id}_virus_sequences.fasta"
    rows = []
    with open(vtsv, "w", encoding="utf-8") as ft, open(vfa, "w", encoding="utf-8") as fa:
        ft.write("contig\ttaxid\ttaxon\t" + "\t".join(RANKS) + "\tncbi_name\tlength\tscore\te_value\tgenus_avg_len"
                 "\torganism_proposed\tcompleteness_ratio\tsubmission_route\tneeds_new_species"
                 "\thost_category\thost_confidence_level\thost_integrated_confidence"
                 "\thost_p_max\thost_determination_level\n")
        for name, taxid, length, score, evalue in contigs:
            info = TAXLIN.get(taxid, {})
            host = _host_cascade(info.get("order", ""), info.get("family", ""),
                                 info.get("genus", ""), info.get("species", ""))
            taxon_raw = info.get("sciname", "")
            ictv_species = info.get("species", "")
            # Use species-level NCBI name (strip strain/isolate if available)
            taxon = _ICTV2NCBI.get(ictv_species, taxon_raw) if ictv_species else taxon_raw
            rankvals = [info.get(r, "") for r in RANKS]
            # 该 contig 的 NCBI 名：Ref 表精选 Species_NCBI 优先，退化到 sciname
            ncbi_name = _ncbi_name_for(taxid, taxon_raw)
            genus_name = info.get("genus", "")
            genus_avg = _lookup_genus_avg_len(genus_name)
            # NCBI 提交视角：拟定物种名 / 完整度 / 提交路径 / 是否需申报新种
            organism_proposed = ncbi_name
            completeness_ratio, submission_route, needs_new_species = _submit_fields(
                length, genus_avg, taxid, ncbi_name)
            host_cols = [host["host_category"], host["host_confidence_level"],
                         f'{host["host_integrated_confidence"]:.4f}',
                         f'{host["host_p_max"]:.4f}',
                         host["host_determination_level"]]
            ft.write("\t".join([name, taxid, taxon] + rankvals + [ncbi_name, length, score, evalue, str(genus_avg),
                                                                  organism_proposed, completeness_ratio,
                                                                  submission_route, needs_new_species] + host_cols) + "\n")
            row = {"contig": name, "taxid": taxid, "taxon": taxon, "ncbi_name": ncbi_name,
                   "length": length, "score": score, "e_value": evalue, "genus_avg_len": genus_avg,
                   "organism_proposed": organism_proposed,
                   "completeness_ratio": completeness_ratio,
                   "submission_route": submission_route,
                   "needs_new_species": needs_new_species}
            row.update(host)
            for r in RANKS:
                row[r] = info.get(r, "")
            rows.append(row)
            seq = seqs.get(name)
            if seq:
                lineage = ";".join(v for v in rankvals if v)
                fa.write(f">{name} taxid={taxid} taxon={taxon.replace(' ', '_')} lineage={lineage}\n{_wrap(seq)}\n")
    return str(vfa), str(vtsv), len(contigs), n_total, rows

def _classify_kunpeng(job_id, fasta_path):
    """Kun-Peng 分类引擎（快、低内存；输出转成 Identify 兼容结构）。"""
    job = jobs.get(job_id)
    if not job: return
    jobdir = _resolve_job_path(job_id)
    outdir = jobdir / "output"
    chunk = jobdir / "chunk"
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(chunk, exist_ok=True)
    job["status"] = "running"
    try:
        subprocess.run([KUNPENG_BIN, "classify", "--db", KUNPENG_DB,
                        "--chunk-dir", str(chunk), "--output-dir", str(outdir),
                        "-p", "3", str(fasta_path)],
                       capture_output=True, text=True, timeout=600)
        out_txt = next(iter(sorted(outdir.glob("output_*.txt"))), None)
        krep = next(iter(sorted(outdir.glob("*.kreport2"))), None)
        tsv = outdir / f"{job_id}_classifications.tsv"
        rept = outdir / f"{job_id}_report.tsv"
        # 转 Identify 兼容 classifications.tsv（8列: C, name, taxid, len, score, evalue, rank, lineage）
        n_cls = 0
        with open(tsv, "w", encoding="utf-8") as ft:
            ft.write("# Classification of sequences (kun-peng engine)\n")
            if out_txt:
                for line in open(out_txt, encoding="utf-8", errors="replace"):
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 5:
                        continue
                    classified = "1" if p[0] == "C" else "0"
                    name, taxid, length = p[1], p[2], p[3]
                    info = TAXLIN.get(taxid, {})
                    rank = "species" if taxid != "0" else ""
                    lineage = ";".join(v for v in (info.get(r, "") for r in RANKS) if v)
                    ft.write("\t".join([classified, name, taxid, length, "0", "0", rank, lineage]) + "\n")
                    if classified == "1":
                        n_cls += 1
        # kreport2 -> report.tsv（列序与 Identify report 一致）
        if krep:
            with open(rept, "w", encoding="utf-8") as fr, open(krep, encoding="utf-8", errors="replace") as fk:
                for line in fk:
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 6:
                        fr.write("\t".join(p[:6]) + "\n")
        ok = tsv.exists() or rept.exists()
        job["files"] = {"classifications": str(tsv) if tsv.exists() else None,
            "report": str(rept) if rept.exists() else None,
            "krona": None}
        if rept.exists():
            top = []
            with open(rept) as f:
                for line in f:
                    if line.startswith("#") or not line.strip(): continue
                    p = line.strip().split("\t")
                    if len(p) >= 6: top.append({"proportion":p[0],"count":p[1],"taxon_count":p[2],"rank":p[3],"taxid":p[4],"name":p[5]})
                    if len(top) >= 15: break
            job["summary"] = top
        if tsv.exists():
            try:
                vfa, vtsv, n_virus, n_total, vrows = _extract_virus(job_id, outdir, tsv, fasta_path)
                job["files"]["virus_fasta"] = vfa if n_virus > 0 else None
                job["files"]["virus_tsv"] = vtsv if n_virus > 0 else None
                job["virus_summary"] = {"virus_contigs": n_virus, "total_contigs": n_total,
                                        "host_categories": _host_category_counts(vrows)}
                job["virus_contigs"] = vrows[:5000]
            except Exception as e:
                job["virus_error"] = str(e)
        try:
            if fasta_path.exists():
                job["sequences"] = _parse_fasta(fasta_path)
        except Exception:
            job["sequences"] = {}
        # status/finished 最后再置位：避免页面轮询到 done 时 virus_summary 尚未生成
        job["status"] = "done" if ok else "no_result"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)
        _cleanup_job_after(job_id)          # 成功路径：2h 后回收 job 目录 + 内存条目
    except subprocess.TimeoutExpired:
        job["status"] = "timeout"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)          # 超时：立即删输入，2h 后回收 job 目录（审计 S5）
        _cleanup_job_after(job_id)
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)          # 失败：立即删输入，2h 后回收 job 目录（审计 S5）
        _cleanup_job_after(job_id)


def _classify(job_id, fasta_path):
    engine = os.environ.get("CLASSIFY_ENGINE", "identify")
    if engine == "kunpeng":
        return _classify_kunpeng(job_id, fasta_path)
    job = jobs.get(job_id)
    if not job: return
    outdir = _resolve_job_path(job_id) / "output"
    os.makedirs(outdir, exist_ok=True)
    job["status"] = "running"
    job["parameters"] = {"seq_mode": "3", "threads": 2, "max_ram_gb": 1,
                         "min_score": None, "min_query_cover": None}
    job["database"] = {"path": IDENTIFY_ENGINE_DB, "version": IDENTIFY_ENGINE_DB_VERSION or "unspecified"}
    job["warnings"] = [
        "No score/coverage post-filter is applied; low-abundance or chimeric contigs may be assigned.",
        "The reference DB may contain partial genomes; bind results to the DB version above.",
    ]
    try:
        subprocess.run([IDENTIFY_ENGINE_BIN, "classify", str(fasta_path), IDENTIFY_ENGINE_DB, str(outdir),
            job_id, "--seq-mode","3", "--threads","2", "--max-ram","1"],
            capture_output=True, text=True, timeout=600)
        tsv = outdir / f"{job_id}_classifications.tsv"
        rept = outdir / f"{job_id}_report.tsv"
        kr = outdir / f"{job_id}_krona.html"
        ok = tsv.exists() or rept.exists()
        job["files"] = {"classifications": str(tsv) if tsv.exists() else None,
            "report": str(rept) if rept.exists() else None,
            "krona": str(kr) if kr.exists() else None}
        if rept.exists():
            top = []
            with open(rept) as f:
                for line in f:
                    if line.startswith("#") or not line.strip(): continue
                    p = line.strip().split("\t")
                    if len(p) >= 6: top.append({"proportion":p[0],"count":p[1],"taxon_count":p[2],"rank":p[3],"taxid":p[4],"name":p[5]})
                    if len(top) >= 15: break
            job["summary"] = top
        # 病毒序列分类结果 + 序列提取（在删除输入前完成）
        if tsv.exists():
            try:
                vfa, vtsv, n_virus, n_total, vrows = _extract_virus(job_id, outdir, tsv, fasta_path)
                job["files"]["virus_fasta"] = vfa if n_virus > 0 else None
                job["files"]["virus_tsv"] = vtsv if n_virus > 0 else None
                job["virus_summary"] = {"virus_contigs": n_virus, "total_contigs": n_total,
                                        "host_categories": _host_category_counts(vrows)}
                job["virus_contigs"] = vrows[:5000]
            except Exception as e:
                job["virus_error"] = str(e)
        # 保存所有 contig 序列（用于 CDD/BLAST 一键分析）
        try:
            if fasta_path.exists():
                job["sequences"] = _parse_fasta(fasta_path)
        except Exception:
            job["sequences"] = {}
        # status/finished 最后再置位：避免页面轮询到 done 时 virus_summary 尚未生成
        job["status"] = "done" if ok else "no_result"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)
        _cleanup_job_after(job_id)          # 成功路径：2h 后回收 job 目录 + 内存条目
    except subprocess.TimeoutExpired:
        job["status"] = "timeout"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)          # 超时：立即删输入，2h 后回收 job 目录（审计 S5）
        _cleanup_job_after(job_id)
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        _discard_input(fasta_path)          # 失败：立即删输入，2h 后回收 job 目录（审计 S5）
        _cleanup_job_after(job_id)


# ── BLAST worker (blastn / blastx) ──
def _blast_worker(job_id, query_text, program, database):
    """Run NCBI BLAST asynchronously. Supports multi-FASTA batch."""
    job = jobs.get(job_id)
    if not job:
        return
    job["status"] = "submitting"
    job["started"] = datetime.now().isoformat(timespec="seconds")
    try:
        seqs = _read_fasta(query_text, is_path=False)
        if not seqs:
            raise ValueError("No sequences found")
        job["n_queries"] = len(seqs)

        # Submit all jobs
        tasks = []
        max_rtoe = 30
        for i, (header, seq) in enumerate(seqs):
            fasta = f">{header}\n{seq}\n"
            rid, rtoe = _submit_blast(program, database, fasta, BLAST_ENTREZ)
            tasks.append({"idx": i, "header": header, "rid": rid, "rtoe": rtoe})
            if rtoe > max_rtoe:
                max_rtoe = rtoe
        job["rids"] = [t["rid"] for t in tasks]
        job["status"] = "running"
        job["progress_msg"] = f"Submitted {len(tasks)} job(s), waiting (est. {max_rtoe}s)..."

        # Wait for estimated time before polling (avoids wasted API calls & rate limiting)
        wait_time = min(max_rtoe * 0.85, 120)  # cap at 2 min initial wait
        if wait_time > 5:
            time.sleep(wait_time)

        # Single sequence: poll directly. Multi: ThreadPool.
        all_hits = []
        if len(tasks) == 1:
            hits = _poll_blast(tasks[0]["rid"])
            for h in hits:
                h["query"] = tasks[0]["header"]
            all_hits = hits
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            futures = {}
            with ThreadPoolExecutor(max_workers=3) as pool:
                for t in tasks:
                    fut = pool.submit(_poll_blast, t["rid"])
                    futures[fut] = t
                for fut in as_completed(futures, timeout=600):
                    t = futures[fut]
                    try:
                        hits = fut.result()
                        for h in hits:
                            h["query"] = t["header"]
                        all_hits.extend(hits)
                    except Exception as e:
                        all_hits.append({"query": t["header"], "error": str(e), "accession": "", "title": "BLAST failed", "evalue": "", "identity": 0, "align_len": 0, "bit_score": 0})
        all_hits.sort(key=lambda h: float(h.get("evalue") or "999"))
        job["status"] = "done"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        job["hits"] = all_hits
        job["hit_count"] = len(all_hits)
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    finally:
        _hist_record(job, "finish")
        _cleanup_job_after(job_id)


# ── CDD worker ──
def _cdd_worker(job_id, query_text, mode="auto"):
    """Conserved-domain search. Nucleotide input → 6-frame translation.

    mode=local：只用本地 RPS-BLAST；mode=ncbi：只走 NCBI；auto（默认）：
    本地库可用就本地，否则 NCBI。NCBI 的 CGI 现已启用 reCAPTCHA。
    """
    job = jobs.get(job_id)
    if not job:
        return
    job["status"] = "submitting"
    job["started"] = datetime.now().isoformat(timespec="seconds")
    try:
        # If nucleotide, translate to 6-frame protein
        seqs = _read_fasta(query_text, is_path=False)
        cdd_queries = []
        for header, seq in seqs:
            if _is_protein(seq):
                cdd_queries.append(f">{header}\n{seq}")
            else:
                frames = _translate_dna(seq)
                for label, prot in frames:
                    cdd_queries.append(f">{header}|{label}\n{prot}")
        query_text = "\n".join(cdd_queries) + "\n"

        local_rps = _cdd_local_ready()
        local_hmm = _pvdb_hmm_ready()
        local_hom = bool(_blastx_engine())
        if mode == "local" and not (local_rps or local_hmm or local_hom):
            raise RuntimeError("本地 CDD / PVDB HMM 库与蛋白参考库都不可用：请先运行 setup_local_cdd.sh / setup_local_protein.sh")
        if local_rps and mode != "ncbi":
            job["cdd_backend"] = "local-rpsblast"
            job["mode"] = "local"
            hits = _local_cdd_search(query_text)
        elif local_hmm and mode != "ncbi":
            # PVDB 自有 HMM 子集（Pfam/VOG/vFam），pyhmmer 做 de novo 结构域检索
            job["cdd_backend"] = "pvdb-hmm"
            job["mode"] = "local"
            job["hmm_layers"] = [layer for layer, _ in _pvdb_hmm_files()]
            hits = _local_hmm_search(query_text)
        elif local_hom and mode != "ncbi":
            # 没有 CDD 库也没有 HMM 时的最后降级：同源转移自有 CDS 的 domain_architecture
            job["cdd_backend"] = "local-homology"
            job["mode"] = "local"
            hits = _cdd_homology_from_proteins(query_text)
        else:
            job["cdd_backend"] = "ncbi"
            job["mode"] = "ncbi"
            cdsid, _ = _submit_cdd(query_text)
            job["cdsid"] = cdsid
            job["status"] = "running"
            hits, _ = _poll_cdd(cdsid)
        job["status"] = "done"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
        job["hits"] = hits
        job["hit_count"] = len(hits)
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    finally:
        _hist_record(job, "finish")
        _cleanup_job_after(job_id)

def _start(content, fname):
    jid = uuid.uuid4().hex[:12]
    identity = _sso_identity()
    jd = _remember_job_path(jid, identity["owner"]); os.makedirs(jd, exist_ok=True)
    fp = jd / "input.fasta"; fp.write_bytes(content)
    jobs[jid] = {"id":jid, "status":"queued", "created":datetime.now().isoformat(timespec="seconds"),
        "filename":fname, "size":len(content), "files":{}, "tool":"identify",
        **identity}
    _hist_record(jobs[jid], "submit")
    CLASSIFY_QUEUE.put({"jid": jid, "fp": fp, "kind": "classify"})
    return jsonify({"job_id":jid, "status":"queued"})


# ── Local BLAST against the platform reference DB ──
BLASTN_BIN = next((p for p in ("/opt/miniconda3/bin/blastn", "/usr/local/bin/blastn")
                   if os.path.exists(p)), "blastn")
BLAST_DB = "/opt/plant_virus_db/blast_db/plant_virus_ref"
_REF_INFO = None


def _load_ref_info():
    """Accession → 精选元数据（物种/科/属/宿主等），供本地 BLAST 结果增强。"""
    global _REF_INFO
    if _REF_INFO is not None:
        return _REF_INFO
    info = {}
    path = Path("/opt/plant_virus_db/plant_virus_db_pipeline/data/site/Plant_Virus_Ref.Info.tsv")
    cols = {}
    if path.exists():
        with open(path, encoding="utf-8", errors="replace") as f:
            header = f.readline().rstrip("\n").split("\t")
            want = {"Species_ICTV": "species", "Species_NCBI": "species_ncbi",
                    "VMR_Family": "family", "VMR_Genus": "genus", "Host": "host",
                    "Segment": "segment", "Length": "length", "GenBank_Title": "title"}
            cols = {i: want[h] for i, h in enumerate(header) if h in want}
            for line in f:
                p = line.rstrip("\n").split("\t")
                if not p or not p[0]:
                    continue
                info[p[0]] = {name: (p[i] if i < len(p) else "") for i, name in cols.items()}
    _REF_INFO = info
    print(f"Ref info: {len(info)} accessions loaded")
    return info


def _local_blast(job_id, fasta_path):
    """对平台自有参考库跑 blastn（串行队列内执行）。"""
    job = jobs.get(job_id)
    if not job:
        return
    outdir = _resolve_job_path(job_id)
    out_tsv = outdir / f"{job_id}_local_blast.tsv"
    try:
        cmd = [BLASTN_BIN, "-query", str(fasta_path), "-db", BLAST_DB,
               "-outfmt", "6 qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qlen slen",
               "-max_target_seqs", "20", "-evalue", "1e-5",
               "-num_threads", "2", "-out", str(out_tsv)]
        subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        ref_info = _load_ref_info()
        hits = []
        if out_tsv.exists():
            with open(out_tsv, encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 14:
                        continue
                    acc = p[1].split(".")[0]
                    meta = ref_info.get(p[1]) or ref_info.get(acc) or {}
                    qcov = 0
                    try:
                        qcov = round((int(p[7]) - int(p[6]) + 1) / int(p[12]) * 100)
                    except Exception:
                        pass
                    hits.append({
                        "query": p[0], "accession": p[1],
                        "species": meta.get("species", "") or meta.get("species_ncbi", ""),
                        "family": meta.get("family", ""), "genus": meta.get("genus", ""),
                        "host": meta.get("host", ""), "segment": meta.get("segment", ""),
                        "identity": float(p[2]) if p[2] else 0,
                        "align_len": int(p[3]) if p[3] else 0,
                        "evalue": p[10], "bit_score": float(p[11]) if p[11] else 0,
                        "query_cov": qcov, "subject_len": p[13],
                    })
        hits.sort(key=lambda h: (-h["bit_score"], h["evalue"]))
        job["hits"] = hits[:1000]
        job["hit_count"] = len(hits)
        job["files"]["local_blast_tsv"] = str(out_tsv)
        job["status"] = "done"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    except subprocess.TimeoutExpired:
        job["status"] = "timeout"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    finally:
        if fasta_path.exists():
            fasta_path.unlink()
        _cleanup_job_after(job_id)


# ── Local protein reference (refprot) — BLASTX against our viral protein DB ──
# 复用 src/db_builder/orf_annotation 的参考蛋白集（712,070 条：RefSeq viral / Swiss-Prot / RVDB / 自有 CDS），
# 用 DIAMOND（有 .dmnd 时）或 BLAST+ blastx（有预建蛋白库时）本地比对，并用
# refprot.desc.tsv / refprot.source.tsv / cds_annot.tsv 直接给出描述、来源和功能注释。
DIAMOND_BIN = next((p for p in ("/opt/miniconda3/bin/diamond", "/usr/local/bin/diamond", "/usr/bin/diamond")
                    if os.path.exists(p)), "diamond")
BLASTX_BIN = next((p for p in ("/opt/miniconda3/bin/blastx", "/usr/local/bin/blastx")
                   if os.path.exists(p)), "blastx")
BLASTP_BIN = next((p for p in ("/opt/miniconda3/bin/blastp", "/usr/local/bin/blastp")
                   if os.path.exists(p)), "blastp")
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def _pick_path(env_name, *candidates):
    v = os.environ.get(env_name)
    if v:
        return Path(v)
    for c in candidates:
        if c and Path(c).exists():
            return Path(c)
    return Path(candidates[-1]) if candidates else Path("")


REF_DIR = Path(os.environ.get("REF_PROT_DIR") or next(
    (str(p) for p in (Path.home() / "orfann" / "A-refset",
                      Path("/root/orfann/A-refset"),
                      Path("/opt/plant_virus_db/A-refset")) if p.is_dir()),
    str(Path.home() / "orfann" / "A-refset")))
REF_DMND = Path(os.environ.get("REF_PROT_DMND") or REF_DIR / "refprot.dmnd")
REF_FAA = Path(os.environ.get("REF_PROT_FAA") or REF_DIR / "refprot.faa")
REF_DESC = _pick_path("REF_PROT_DESC",
                      REF_DIR / "refprot.desc.tsv",
                      _REPO_ROOT / "src/db_builder/orf_annotation" / "refdata" / "refprot.desc.tsv",
                      Path("/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/orf_annotation/refdata/refprot.desc.tsv"))
REF_SOURCE = _pick_path("REF_PROT_SOURCE",
                        REF_DIR / "refprot.source.tsv",
                        _REPO_ROOT / "src/db_builder/orf_annotation" / "refdata" / "refprot.source.tsv",
                        Path("/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/orf_annotation/refdata/refprot.source.tsv"))
REF_BLAST_DB = Path(os.environ.get("REF_PROT_BLAST_DB", "/opt/plant_virus_db/blast_db/refprot/refprot"))
CDS_ANNOT_TSV = _pick_path("CDS_ANNOT_TSV",
                           _REPO_ROOT / "analysis" / "protein_annotation" / "cds_annot.tsv",
                           Path("/opt/plant_virus_db/plant_virus_db_pipeline/analysis/protein_annotation/cds_annot.tsv"))

_REF_PROT_META = None
_CDS_ANNOT_MAP = None


def _read_id_map(path):
    m = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.rstrip("\n").split("\t", 1)
                if len(p) == 2 and p[0]:
                    m[p[0]] = p[1].strip()
    except OSError:
        pass
    return m


def _lookup_id(mapping, sid):
    """按原始 id、去版本号、取管道末段等几种写法查表。"""
    if not mapping or not sid:
        return None
    parts = sid.split("|")
    cands = [sid, parts[-1], sid.split(".")[0], parts[-1].split(".")[0]]
    if len(parts) > 1:
        cands.append(parts[1])
    # pv_all_cds 的 FASTA 头：lcl|ACC_prot_PROTID_N → 试 protein_id 和 ACC|PROTID
    m = re.match(r"^(?:lcl\|)?(.+?)_prot_(.+)_(\d+)$", sid)
    if m:
        acc, pid = m.group(1), m.group(2)
        cands.extend([pid, pid.split(".")[0], acc + "|" + pid])
    for k in cands:
        if k and k in mapping:
            return mapping[k]
    return None


def _ref_prot_meta():
    global _REF_PROT_META
    if _REF_PROT_META is None:
        _REF_PROT_META = (_read_id_map(REF_DESC), _read_id_map(REF_SOURCE))
    return _REF_PROT_META


def _cds_annot_map():
    """protein_id / accession → 自有 CDS 的功能注释（canonical function、domain、EC）。"""
    global _CDS_ANNOT_MAP
    if _CDS_ANNOT_MAP is not None:
        return _CDS_ANNOT_MAP
    ann = {}
    try:
        with open(CDS_ANNOT_TSV, encoding="utf-8", errors="replace", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                rec = {
                    "function": (row.get("canonical_function") or row.get("verbatim_function") or "").strip(),
                    "domain": (row.get("domain_architecture") or "").strip(),
                    "ec": (row.get("ec") or "").strip(),
                    "family_id": (row.get("family_id") or "").strip(),
                    "tier": (row.get("evidence_tier") or "").strip(),
                }
                for key in (row.get("protein_id"), row.get("accession"), row.get("key")):
                    if key and key.strip():
                        ann.setdefault(key.strip(), rec)
    except (OSError, csv.Error):
        pass
    _CDS_ANNOT_MAP = ann
    return ann


def _blastx_engine():
    """本地蛋白比对引擎：diamond（优先）/ blastx；不可用返回 None。"""
    if REF_DMND.exists() and shutil.which(DIAMOND_BIN):
        return "diamond"
    for ext in (".pin", ".psq", ".pal"):
        if Path(str(REF_BLAST_DB) + ext).exists() and shutil.which(BLASTX_BIN):
            return "blastx"
    return None


def _run_protein_search(fasta_path, out_tsv, program="blastx"):
    """对本地蛋白参考库跑 DIAMOND / BLAST+（program=blastx|blastp），返回引擎名。"""
    engine = _blastx_engine()
    if not engine:
        raise RuntimeError("Local protein reference is not available")
    if engine == "diamond":
        sub = "blastp" if program == "blastp" else "blastx"
        cmd = [DIAMOND_BIN, sub, "-d", str(REF_DMND), "-q", str(fasta_path),
               "-o", str(out_tsv), "-f", "6",
               "qseqid", "sseqid", "pident", "length", "mismatch", "gapopen",
               "qstart", "qend", "sstart", "send", "evalue", "bitscore", "qlen", "slen",
               "--evalue", "1e-5", "-k", "20", "--threads", "2", "--quiet"]
    else:
        bin_ = BLASTP_BIN if program == "blastp" else BLASTX_BIN
        cmd = [bin_, "-query", str(fasta_path), "-db", str(REF_BLAST_DB),
               "-out", str(out_tsv),
               "-outfmt", "6 qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qlen slen",
               "-evalue", "1e-5", "-max_target_seqs", "20", "-num_threads", "2"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
    if proc.returncode != 0 and not out_tsv.exists():
        raise RuntimeError((proc.stderr or proc.stdout or "local protein search failed")[:300])
    return engine


def _parse_protein_hits(out_tsv):
    """解析 DIAMOND/BLAST 6 列输出，并用 refprot 元数据/自有 CDS 注释增强。"""
    desc_map, src_map = _ref_prot_meta()
    annot = _cds_annot_map()
    hits = []
    if not out_tsv.exists():
        return hits
    with open(out_tsv, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 14:
                continue
            sid = p[1]
            desc = _lookup_id(desc_map, sid) or ""
            source = _lookup_id(src_map, sid) or ""
            rec = _lookup_id(annot, sid)
            qcov = 0
            try:
                qcov = round((int(p[7]) - int(p[6]) + 1) / int(p[12]) * 100)
            except (ValueError, ZeroDivisionError):
                pass
            hits.append({
                "query": p[0], "subject_id": sid,
                "accession": sid.split("|")[-1],
                "title": desc,
                "source": source,
                "identity": float(p[2]) if p[2] else 0,
                "align_len": int(p[3]) if p[3] else 0,
                "evalue": p[10],
                "bit_score": float(p[11]) if p[11] else 0,
                "query_from": p[6], "query_to": p[7],
                "hit_from": p[8], "hit_to": p[9],
                "query_cov": qcov, "subject_len": p[13],
                "function": (rec or {}).get("function", ""),
                "domain": (rec or {}).get("domain", ""),
                "ec": (rec or {}).get("ec", ""),
                "family_id": (rec or {}).get("family_id", ""),
            })
    hits.sort(key=lambda h: (-h["bit_score"], float(h["evalue"] or 1)))
    return hits


def _trim_domain(s, n=5):
    parts = [p for p in (s or "").split(";") if p.strip()]
    return ";".join(parts[:n]) + ("…" if len(parts) > n else "")


def _cdd_homology_from_proteins(protein_fasta):
    """无本地 CDD 库时的降级：把最相近自有 CDS 的 domain_architecture 转移到查询上。

    明确不是 de novo CDD 检索——结果里的 accession/名称来自参考 CDS 的注释，
    坐标用 BLASTP 比对区间，evalue/bit score 沿用该命中。
    """
    with tempfile.TemporaryDirectory(prefix="cddhom_") as td:
        qf = Path(td) / "q.faa"
        qf.write_text(protein_fasta, encoding="utf-8")
        out_tsv = Path(td) / "hits.tsv"
        _run_protein_search(qf, out_tsv, program="blastp")
        rows = _parse_protein_hits(out_tsv)

    best = {}
    keep_prefix = ("PF", "CD", "SM", "PS", "PR", "SSF", "G3D", "TIGR", "NCBIfam")
    for h in rows:
        arch = h.get("domain") or ""
        if not arch:
            continue
        for item in arch.split(";"):
            item = item.strip()
            if not item:
                continue
            seg = item.split(":")
            acc = seg[0].strip()
            name = seg[1].strip() if len(seg) > 1 else acc
            if not acc or not acc.startswith(keep_prefix):
                continue
            prev = best.get(acc)
            if prev and prev["_bits"] >= h["bit_score"]:
                continue
            # 有坐标就按 BLASTP 比对区间线性映射到 query；没有就用整段比对区间
            q0, q1 = int(h["query_from"]), int(h["query_to"])
            qf, qt = q0, q1
            try:
                if len(seg) > 2 and "-" in seg[2]:
                    d_from, d_to = (int(x) for x in seg[2].split("-")[:2])
                    s0, s1 = int(h["hit_from"]), int(h["hit_to"])
                    if s1 != s0:
                        qf = round(q0 + (d_from - s0) * (q1 - q0) / (s1 - s0))
                        qt = round(q0 + (d_to - s0) * (q1 - q0) / (s1 - s0))
                        qf = max(q0, min(q1, qf))
                        qt = max(qf + 1, min(q1, qt))
            except (ValueError, ZeroDivisionError):
                qf, qt = q0, q1
            best[acc] = {
                "_bits": h["bit_score"],
                "query": h["query"], "hit_type": "transferred", "pssm_id": "",
                "accession": acc, "short_name": name,
                "description": "transferred from %s (%s, %.1f%% id)"
                               % (h["accession"], h["title"] or h["source"] or "local hit", h["identity"]),
                "incomplete": "", "evalue": h["evalue"],
                "bit_score": "%.1f" % h["bit_score"],
                "query_from": qf, "query_to": qt,
                "superfamily": "",
            }
    hits = sorted(best.values(), key=lambda x: -x["_bits"])[:50]
    for h in hits:
        h.pop("_bits", None)
    return hits


def _local_blastx(job_id, fasta_path):
    """对自建病毒蛋白参考集跑 DIAMOND blastx / BLASTX（本地，无 NCBI 队列）。"""
    job = jobs.get(job_id)
    if not job:
        return
    outdir = _resolve_job_path(job_id)
    out_tsv = outdir / f"{job_id}_local_blastx.tsv"
    engine = _blastx_engine()
    try:
        job["mode"] = "local"
        job["engine"] = engine or ""
        job["database"] = str(REF_DMND) if engine == "diamond" else str(REF_BLAST_DB)
        job["status"] = "running"
        _run_protein_search(fasta_path, out_tsv, program="blastx")
        hits = _parse_protein_hits(out_tsv)
        for h in hits:
            h["domain"] = _trim_domain(h.get("domain", ""))
        job["hits"] = hits[:1000]
        job["hit_count"] = len(hits)
        job["files"]["local_blastx_tsv"] = str(out_tsv)
        job["status"] = "done"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    except subprocess.TimeoutExpired:
        job["status"] = "timeout"
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        job["finished"] = datetime.now().isoformat(timespec="seconds")
    finally:
        if fasta_path.exists():
            fasta_path.unlink()
        _cleanup_job_after(job_id)


@app.route("/identify/capabilities")
def capabilities():
    """前端用它判断每个工具是否有本地库，决定 Local/NCBI 默认值。"""
    engine = _blastx_engine()
    cdd_rps = _cdd_local_ready()
    hmm_files = _pvdb_hmm_files()
    cdd_hmm = bool(hmm_files) and _pyhmmer_available()
    cdd_engine = ("rpsblast" if cdd_rps else
                  ("pvdb-hmm" if cdd_hmm else ("homology-transfer" if engine else "")))
    return jsonify({
        "cdd": {"local": cdd_rps or cdd_hmm or bool(engine), "ncbi": True,
                "engine": cdd_engine,
                "hmm_layers": [layer for layer, _ in hmm_files],
                "hmm_max_ie": PVDB_HMM_MAX_IE},
        "blastn": {"local": os.path.exists(BLAST_DB + ".nhr"), "ncbi": True},
        "blastx": {"local": bool(engine), "ncbi": True, "engine": engine or ""},
        "protein_db": {
            "dir": str(REF_DIR),
            "dmnd": REF_DMND.exists(),
            "faa": REF_FAA.exists(),
            "desc": REF_DESC.exists(),
            "source": REF_SOURCE.exists(),
            "annot": CDS_ANNOT_TSV.exists(),
        },
    })


@app.route("/identify/local_blast", methods=["POST"])
def local_blast():
    denied = _quota_gate()
    if denied:
        return denied
    if not os.path.exists(BLAST_DB + ".nhr"):
        return jsonify({"error": "Local BLAST database is not built yet"}), 503
    f = request.files.get("file")
    if f and f.filename and _is_fasta_name(f.filename):
        try:
            c, fname, raw_n = _read_upload(f)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if len(c) > MAX_SIZE:
            return jsonify({"error": "File >100MB"}), 400
    else:
        fname, raw_n = None, 0
        data = request.get_json(silent=True) or {}
        seq = data.get("sequence", "").strip()
        if not seq:
            return jsonify({"error": "No input"}), 400
        if not seq.startswith(">"):
            return jsonify({"error": "Must start with >"}), 400
        if len(seq) > MAX_SIZE:
            return jsonify({"error": "Input >100MB"}), 400
        c = seq.encode()
    jid = uuid.uuid4().hex[:12]
    jd = _remember_job_path(jid, _sso_owner())
    os.makedirs(jd, exist_ok=True)
    fp = jd / "input.fasta"
    fp.write_bytes(c)
    jobs[jid] = {"id": jid, "status": "queued", "created": datetime.now().isoformat(timespec="seconds"),
                 "filename": (fname or "pasted.fasta"),
                 "size": len(c), "upload_size": raw_n, "files": {}, "tool": "local_blast",
                 **_sso_identity()}
    _hist_record(jobs[jid], "submit")
    CLASSIFY_QUEUE.put({"jid": jid, "fp": fp, "kind": "local_blast"})
    return jsonify({"job_id": jid, "status": "queued", "tool": "local_blast"})

@app.route("/identify/classify", methods=["POST"])
def classify():
    denied = _quota_gate()
    if denied:
        return denied
    f = request.files.get("file")
    if f and f.filename and _is_fasta_name(f.filename):
        try:
            c = _read_upload(f)[0]
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if len(c) > MAX_SIZE: return jsonify({"error":"File >100MB"}), 400
        return _start(c, f.filename)
    data = request.get_json(silent=True) or {}
    seq = data.get("sequence","").strip()
    if seq:
        if not seq.startswith(">"): return jsonify({"error":"Must start with >"}), 400
        if len(seq) > MAX_SIZE: return jsonify({"error":"Input >100MB"}), 400
        return _start(seq.encode(), "pasted.fasta")
    return jsonify({"error":"No input"}), 400

@app.route("/identify/status/<job_id>")
def status(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    if j.get("status") == "queued":
        ids = _queue_snapshot()
        if job_id in ids:
            j["queue_pos"] = ids.index(job_id) + 1
        if CLASSIFY_CURRENT["id"]:
            j["queue_running"] = CLASSIFY_CURRENT["id"]
    return jsonify({k: v for k, v in j.items() if k not in ("owner", "user_id")})

@app.route("/identify/classifications/<job_id>")
def classifications_json(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    p = j.get("files",{}).get("classifications")
    if not p or not os.path.exists(p): return jsonify({"error":"Not found"}), 404
    data = []
    with open(p) as f:
        for line in f:
            if line.startswith("#") or not line.strip(): continue
            parts = line.strip().split("\t")
            if len(parts) >= 8:
                data.append({"classified":parts[0],"name":parts[1],"taxid":parts[2],
                    "length":parts[3],"score":parts[4],"evalue":parts[5],"rank":parts[6],
                    "lineage":parts[7] if len(parts)>7 else ""})
    return jsonify(data)

@app.route("/identify/report/<job_id>")
def report_json(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    p = j.get("files",{}).get("report")
    if not p or not os.path.exists(p): return jsonify({"error":"Not found"}), 404
    data = []
    with open(p) as f:
        for line in f:
            if line.startswith("#") or not line.strip(): continue
            parts = line.strip().split("\t")
            if len(parts) >= 6:
                data.append({"proportion":parts[0],"count":parts[1],"taxon_count":parts[2],
                    "rank":parts[3],"taxid":parts[4],"name":parts[5]})
    return jsonify(data)


@app.route("/identify/virus_contigs/<job_id>")
def virus_contigs_json(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    return jsonify({"summary": j.get("virus_summary", {}), "contigs": j.get("virus_contigs", [])})


@app.route("/identify/submission_export/<job_id>")
def submission_export(job_id):
    """NCBI 提交包导出：按 virus_contigs 的 submission_route / needs_new_species 汇总。"""
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    rows = j.get("virus_contigs") or []
    summary = {"total": len(rows), "genbank_direct": 0, "review_partial": 0,
               "sra_count": 0, "needs_new_species": 0}
    for r in rows:
        route = r.get("submission_route", "")
        if route == "genbank_direct":
            summary["genbank_direct"] += 1
        elif route == "review_partial":
            summary["review_partial"] += 1
        elif route == "sra_review":
            summary["sra_count"] += 1
        if str(r.get("needs_new_species", "")).strip().lower() == "true":
            summary["needs_new_species"] += 1
    return jsonify({"summary": summary, "contigs": rows})


def _strip_unclassified(html):
    """从 Krona HTML 中移除 unclassified 叶节点，并把父节点 'all' 的总量相应减少，
    使 classified 部分占满 100%。找不到则原样返回（安全回退）。"""
    m = re.search(r'<node name="unclassified"><magnitude><val>([\d.]+)</val></magnitude></node>', html)
    if not m:
        return html
    u = float(m.group(1))
    html = html[:m.start()] + html[m.end():]
    am = re.search(r'(<node name="all"><magnitude><val>)([\d.]+)(</val>)', html)
    if am:
        new = float(am.group(2)) - u
        newstr = str(int(new)) if new == int(new) else ("%g" % new)
        html = html[:am.start()] + am.group(1) + newstr + am.group(3) + html[am.end():]
    return html


@app.route("/identify/krona/<job_id>")
def krona_view(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    p = j.get("files", {}).get("krona")
    if not p or not os.path.exists(p):
        return jsonify({"error": "Not found"}), 404
    # 默认隐藏 unclassified；?unclassified=1 时显示原图
    if request.args.get("unclassified") == "1":
        return send_file(p)
    html = Path(p).read_text(encoding="utf-8", errors="replace")
    return Response(_strip_unclassified(html), mimetype="text/html")

# ── Result exports (JSON / CSV / TSV / ZIP / Sankey SVG) ───────────────────
_EXPORT_ALIASES = {
    "json": "json", "result_json": "json", "result": "json",
    "csv": "csv", "result_csv": "csv", "virus_csv": "csv",
    "tsv": "tsv", "result_tsv": "tsv",
    "zip": "zip", "result_zip": "zip", "bundle": "zip",
    "svg": "svg", "sankey": "svg", "sankey_svg": "svg",
}
_SANKEY_COLORS = {
    "root": "#d4d4d4", "Viruses": "#e41a1c", "Riboviria": "#377eb8",
    "Orthornavirae": "#4daf4a", "Kitrinoviricota": "#984ea3",
    "Alsuviricetes": "#ff7f00", "Martellivirales": "#a65628",
    "Virgaviridae": "#f781bf",
}


def _read_identify_classifications(j):
    p = (j.get("files") or {}).get("classifications")
    rows = []
    if not p or not os.path.exists(p):
        return rows
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 8:
                rows.append({"classified": parts[0], "name": parts[1],
                             "taxid": parts[2], "length": parts[3],
                             "score": parts[4], "evalue": parts[5],
                             "rank": parts[6],
                             "lineage": parts[7] if len(parts) > 7 else ""})
    return rows


def _read_identify_report(j):
    p = (j.get("files") or {}).get("report")
    rows = []
    if not p or not os.path.exists(p):
        return rows
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 6:
                rows.append({"proportion": parts[0], "count": parts[1],
                             "taxon_count": parts[2], "rank": parts[3],
                             "taxid": parts[4], "name": parts[5]})
    return rows


def _identify_submission(j):
    rows = j.get("virus_contigs") or []
    summary = {"total": len(rows), "genbank_direct": 0, "review_partial": 0,
               "sra_count": 0, "needs_new_species": 0}
    for r in rows:
        route = r.get("submission_route", "")
        if route == "genbank_direct":
            summary["genbank_direct"] += 1
        elif route == "review_partial":
            summary["review_partial"] += 1
        elif route == "sra_review":
            summary["sra_count"] += 1
        if str(r.get("needs_new_species", "")).strip().lower() == "true":
            summary["needs_new_species"] += 1
    return {"summary": summary, "contigs": rows}


def _identify_payload(job_id, j):
    return {
        "tool": "identify",
        "job_id": job_id,
        "status": j.get("status"),
        "filename": j.get("filename"),
        "created": j.get("created"),
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "summary": j.get("virus_summary") or {},
        "classifications": _read_identify_classifications(j),
        "report": _read_identify_report(j),
        "virus_contigs": j.get("virus_contigs") or [],
        "submission": _identify_submission(j),
    }


def _identify_table_rows(j):
    """Flatten virus contigs (or classifications fallback) into a tabular list."""
    rows = j.get("virus_contigs") or []
    if rows:
        cols = []
        for r in rows:
            for k in r.keys():
                if k not in cols:
                    cols.append(k)
        return cols, [{c: r.get(c, "") for c in cols} for r in rows]
    cls = _read_identify_classifications(j)
    cols = ["classified", "name", "taxid", "length", "score", "evalue",
            "rank", "lineage"]
    return cols, [{c: r.get(c, "") for c in cols} for r in cls]


def _identify_table_text(j, delimiter):
    cols, rows = _identify_table_rows(j)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def _sankey_limit_species(rows, top_n=5):
    parsed = []
    for r in rows:
        raw = r.get("name") or ""
        trimmed = raw.lstrip()
        parsed.append({"row": r, "name": trimmed, "rank": r.get("rank") or "",
                       "count": float(r.get("count") or 0) or 0.0,
                       "depth": len(raw) - len(trimmed)})
    stack, by_genus = [], {}
    for idx, p in enumerate(parsed):
        while stack and stack[-1]["depth"] >= p["depth"]:
            stack.pop()
        if p["rank"] == "species":
            genus = "(no genus)"
            for node in reversed(stack):
                if node["rank"] == "genus":
                    genus = node["name"]
                    break
            by_genus.setdefault(genus, []).append((idx, p["count"]))
        stack.append({"depth": p["depth"], "name": p["name"],
                      "rank": p["rank"]})
    keep = set()
    for items in by_genus.values():
        items.sort(key=lambda x: -x[1])
        for idx, _ in items[:top_n]:
            keep.add(idx)
    out, drop_depth = [], None
    for idx, p in enumerate(parsed):
        if drop_depth is not None:
            if p["depth"] > drop_depth:
                continue
            drop_depth = None
        if p["rank"] == "species":
            if idx in keep:
                out.append(p["row"])
            else:
                drop_depth = p["depth"]
        else:
            out.append(p["row"])
    return out


def _build_sankey_svg(report_rows, top5=True):
    """Server-side Sankey-like taxonomy flow SVG from /identify/report rows."""
    from xml.sax.saxutils import escape as _xe
    src_rows = _sankey_limit_species(report_rows, 5) if top5 else report_rows
    nodes = []
    for r in src_rows:
        raw = r.get("name") or ""
        trimmed = raw.lstrip()
        rank = r.get("rank") or ""
        if rank == "no rank" and raw not in ("root", "unclassified"):
            continue
        try:
            count = float(r.get("count") or 0) or 1.0
        except (TypeError, ValueError):
            count = 1.0
        nodes.append({"name": trimmed, "rank": rank, "count": count,
                      "depth": len(raw) - len(trimmed)})
    labels, srcs, tgts, vals, n2i, stack = [], [], [], [], {}, []
    for n in nodes:
        while stack and stack[-1]["d"] >= n["depth"]:
            stack.pop()
        if n["name"] not in n2i:
            n2i[n["name"]] = len(labels)
            labels.append(n["name"])
        ci = n2i[n["name"]]
        if stack:
            pi = stack[-1]["i"]
            if pi != ci:
                found = False
                for k in range(len(srcs)):
                    if srcs[k] == pi and tgts[k] == ci:
                        vals[k] += n["count"]
                        found = True
                        break
                if not found:
                    srcs.append(pi)
                    tgts.append(ci)
                    vals.append(n["count"])
        stack.append({"d": n["depth"], "i": ci})
    W, H = 1100, 560
    margin_x, margin_y, node_w = 40, 30, 18
    if len(labels) <= 1 or not srcs:
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="80" '
                'viewBox="0 0 600 80"><rect width="600" height="80" fill="#fff"/>'
                '<text x="300" y="44" text-anchor="middle" font-family="Arial" '
                'font-size="14" fill="#777">Insufficient hierarchy levels for '
                'Sankey diagram</text></svg>')
    incoming = {i: [] for i in range(len(labels))}
    outgoing = {i: [] for i in range(len(labels))}
    for s, t, v in zip(srcs, tgts, vals):
        outgoing[s].append((t, v))
        incoming[t].append((s, v))
    indeg = {i: len(incoming[i]) for i in range(len(labels))}
    queue = [i for i in range(len(labels)) if indeg[i] == 0]
    level = {i: 0 for i in queue}
    while queue:
        i = queue.pop(0)
        for t, _v in outgoing[i]:
            level[t] = max(level.get(t, 0), level.get(i, 0) + 1)
            indeg[t] -= 1
            if indeg[t] == 0:
                queue.append(t)
    for i in range(len(labels)):
        level.setdefault(i, 0)
    max_level = max(level.values()) if level else 0
    value = {}
    for i in range(len(labels)):
        value[i] = max([v for _t, v in outgoing[i]]
                       + [v for _s, v in incoming[i]] + [1.0])
    by_level = {}
    for i in range(len(labels)):
        by_level.setdefault(level[i], []).append(i)
    plot_h = H - 2 * margin_y - 40
    total_val = max(sum(value[i] for i in by_level[l])
                    for l in by_level) or 1.0
    pos, gap = {}, 10.0
    for l, ids in by_level.items():
        usable = plot_h - gap * max(0, len(ids) - 1)
        y = margin_y + 20
        for i in ids:
            h = max(14.0, usable * value[i] / total_val)
            pos[i] = y
            y += h + gap
    col_w = (W - 2 * margin_x - node_w) / max(1, max_level)
    x = {i: margin_x + level[i] * col_w for i in range(len(labels))}
    node_h = {}
    for l, ids in by_level.items():
        usable = plot_h - gap * max(0, len(ids) - 1)
        for i in ids:
            node_h[i] = max(14.0, usable * value[i] / total_val)
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
             'viewBox="0 0 %d %d" font-family="Arial,Helvetica,sans-serif">'
             % (W, H, W, H),
             '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H),
             '<text x="%d" y="22" font-size="15" font-weight="700" '
             'fill="#1a5276">Taxonomy Sankey (Identify)</text>' % margin_x,
             '<text x="%d" y="22" text-anchor="end" font-size="11" '
             'fill="#667">nodes: %d · flows: %d</text>'
             % (W - margin_x, len(labels), len(srcs))]
    max_val = max(vals) or 1.0
    for s, t, v in zip(srcs, tgts, vals):
        x1 = x[s] + node_w
        y1 = pos[s] + node_h[s] / 2.0
        x2 = x[t]
        y2 = pos[t] + node_h[t] / 2.0
        mid = (x1 + x2) / 2.0
        sw = max(1.2, 14.0 * v / max_val)
        parts.append(
            '<path d="M %.1f,%.1f C %.1f,%.1f %.1f,%.1f %.1f,%.1f" '
            'fill="none" stroke="#2e86c1" stroke-opacity="0.22" '
            'stroke-width="%.1f"><title>%s → %s (%g)</title></path>'
            % (x1, y1, mid, y1, mid, y2, x2, y2, sw,
               _xe(labels[s]), _xe(labels[t]), v))
    for i, name in enumerate(labels):
        color = _SANKEY_COLORS.get(name, "#2e86c1")
        parts.append(
            '<rect x="%.1f" y="%.1f" width="%d" height="%.1f" rx="3" '
            'fill="%s" stroke="#333" stroke-width="0.4"/>'
            % (x[i], pos[i], node_w, node_h[i], color))
        tx = x[i] + node_w + 6 if level[i] <= max_level / 2 else x[i] - 6
        anchor = "start" if level[i] <= max_level / 2 else "end"
        parts.append(
            '<text x="%.1f" y="%.1f" text-anchor="%s" font-size="10.5" '
            'fill="#1c2733">%s</text>'
            % (tx, pos[i] + node_h[i] / 2.0 + 3.5, anchor, _xe(name)))
    parts.append('</svg>')
    return "".join(parts)


def _identify_export_response(job_id, fmt, j):
    if fmt == "json":
        body = json.dumps(_identify_payload(job_id, j), ensure_ascii=False, indent=2)
        resp = Response(body, mimetype="application/json")
        fname = "identify_%s_result.json" % job_id
    elif fmt in ("csv", "tsv"):
        body = _identify_table_text(j, "," if fmt == "csv" else "\t")
        resp = Response(body, mimetype=("text/csv; charset=utf-8" if fmt == "csv"
                                        else "text/tab-separated-values; charset=utf-8"))
        fname = "identify_%s_result.%s" % (job_id, fmt)
    elif fmt == "zip":
        buf = io.BytesIO()
        files = j.get("files") or {}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("result.json",
                        json.dumps(_identify_payload(job_id, j), ensure_ascii=False, indent=2))
            zf.writestr("submission_export.json",
                        json.dumps(_identify_submission(j), ensure_ascii=False, indent=2))
            zf.writestr("virus_contigs.tsv", _identify_table_text(j, "\t"))
            for key, arc in (("classifications", "classifications.tsv"),
                             ("report", "report.tsv"),
                             ("virus_tsv", "virus_classification.tsv"),
                             ("virus_fasta", "virus_sequences.fasta"),
                             ("krona", "krona.html"),
                             ("local_blast_tsv", "local_blast.tsv"),
                             ("local_blastx_tsv", "local_blastx.tsv")):
                p = files.get(key)
                if p and os.path.exists(p):
                    zf.write(p, arc)
            try:
                zf.writestr("sankey.svg",
                            _build_sankey_svg(_read_identify_report(j), top5=True))
            except Exception:
                pass
        buf.seek(0)
        resp = Response(buf.getvalue(), mimetype="application/zip")
        fname = "identify_%s_results.zip" % job_id
    elif fmt == "svg":
        svg = _build_sankey_svg(_read_identify_report(j),
                                top5=request.args.get("top5") != "0")
        resp = Response(svg, mimetype="image/svg+xml")
        fname = "identify_%s_sankey.svg" % job_id
    else:
        return jsonify({"error": "unsupported format"}), 400
    resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % fname
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/identify/export/<job_id>")
def export_result(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    fmt = (request.args.get("format") or "json").strip().lower()
    fmt = _EXPORT_ALIASES.get(fmt, fmt)
    return _identify_export_response(job_id, fmt, j)


@app.route("/identify/sankey/<job_id>.svg")
@app.route("/identify/sankey/<job_id>")
def sankey_svg(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    return _identify_export_response(job_id, "svg", j)


@app.route("/identify/download/<job_id>/<ftype>")
def download(job_id, ftype):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error":"Not found"}), 404
    p = j.get("files",{}).get(ftype)
    if p and os.path.exists(p):
        return send_file(p, as_attachment=True)
    alias = _EXPORT_ALIASES.get(ftype)
    if alias:
        return _identify_export_response(job_id, alias, j)
    return jsonify({"error":"Not found"}), 404


# ── CDD Domain Search ──
@app.route("/identify/cdd", methods=["POST"])
def cdd_search():
    """Conserved-domain search: local RPS-BLAST (default) or NCBI Batch CD-Search."""
    denied = _quota_gate()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    mode = (request.form.get("mode") or payload.get("mode") or "auto").strip().lower()
    if mode == "local" and not (_cdd_local_ready() or _pvdb_hmm_ready() or _blastx_engine()):
        return jsonify({"error": "Local CDD / PVDB HMM database is not installed and the protein reference DB is unavailable. "
                                 "Run setup_local_cdd.sh or setup_local_protein.sh first."}), 503
    jid = uuid.uuid4().hex[:12]
    jobs[jid] = {"id": jid, "status": "queued", "created": datetime.now().isoformat(timespec="seconds"),
                  "tool": "cdd", "mode": mode, **_sso_identity()}
    _hist_record(jobs[jid], "submit")
    query_text = ""
    f = request.files.get("file")
    if f and f.filename:
        try:
            query_text = _read_upload(f)[0].decode("utf-8", errors="replace")
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
    else:
        query_text = payload.get("sequence", "").strip()
        if not query_text:
            return jsonify({"error": "No sequence provided"}), 400
    if not query_text.startswith(">"):
        query_text = ">query\n" + query_text
    if len(query_text) > MAX_SIZE:
        return jsonify({"error": "Input >100MB"}), 400
    threading.Thread(target=_cdd_worker, args=(jid, query_text, mode), daemon=True).start()
    return jsonify({"job_id": jid, "status": "queued", "tool": "cdd", "mode": mode})


@app.route("/identify/cdd_status/<job_id>")
def cdd_status(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    return jsonify({k: v for k, v in j.items() if k not in ("owner", "user_id")})


# ── BLASTN ──
@app.route("/identify/blastn", methods=["POST"])
def blastn_search():
    """Nucleotide search: local curated plant-virus DB or NCBI core_nt.

    mode=local|ncbi（缺省：本地库存在则 local，否则 ncbi）。
    """
    denied = _quota_gate()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    mode = (request.form.get("mode") or payload.get("mode") or "").strip().lower()
    local_ok = os.path.exists(BLAST_DB + ".nhr")
    if not mode:
        mode = "local" if local_ok else "ncbi"
    if mode == "local" and not local_ok:
        return jsonify({"error": "Local BLASTN database is not built yet"}), 503

    f = request.files.get("file")
    if f and f.filename:
        try:
            content = _read_upload(f)[0]
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if len(content) > MAX_SIZE:
            return jsonify({"error": "File >100MB"}), 400
        query_text = content.decode("utf-8", errors="replace")
        filename = f.filename
    else:
        query_text = payload.get("sequence", "").strip()
        if not query_text:
            return jsonify({"error": "No sequence provided"}), 400
        if len(query_text) > MAX_SIZE:
            return jsonify({"error": "Input >100MB"}), 400
        content = query_text.encode()
        filename = "pasted.fasta"
    if not query_text.startswith(">"):
        query_text = ">query\n" + query_text
        content = query_text.encode()

    jid = uuid.uuid4().hex[:12]
    jobs[jid] = {"id": jid, "status": "queued", "created": datetime.now().isoformat(timespec="seconds"),
                  "filename": filename, "size": len(content), "files": {},
                  "tool": "blastn", "program": "blastn", "mode": mode,
                  "database": "plant_virus_ref" if mode == "local" else "core_nt",
                  **_sso_identity()}
    _hist_record(jobs[jid], "submit")
    if mode == "local":
        fp = _remember_job_path(jid, _sso_owner()) / "input.fasta"
        os.makedirs(fp.parent, exist_ok=True)
        fp.write_bytes(content)
        CLASSIFY_QUEUE.put({"jid": jid, "fp": fp, "kind": "local_blast"})
    else:
        threading.Thread(target=_blast_worker, args=(jid, query_text, "blastn", "core_nt"), daemon=True).start()
    return jsonify({"job_id": jid, "status": "queued", "tool": "blastn", "mode": mode})


# ── BLASTX ──
@app.route("/identify/blastx", methods=["POST"])
def blastx_search():
    """Translated nucleotide search: local refprot protein DB or NCBI nr.

    mode=local|ncbi（缺省：本地蛋白库可用则 local，否则 ncbi）。
    """
    denied = _quota_gate()
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    mode = (request.form.get("mode") or payload.get("mode") or "").strip().lower()
    engine = _blastx_engine()
    if not mode:
        mode = "local" if engine else "ncbi"
    if mode == "local" and not engine:
        return jsonify({"error": "Local protein reference (refprot.dmnd / refprot BLAST DB) is not available"}), 503

    f = request.files.get("file")
    if f and f.filename:
        try:
            content = _read_upload(f)[0]
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if len(content) > MAX_SIZE:
            return jsonify({"error": "File >100MB"}), 400
        query_text = content.decode("utf-8", errors="replace")
        filename = f.filename
    else:
        query_text = payload.get("sequence", "").strip()
        if not query_text:
            return jsonify({"error": "No sequence provided"}), 400
        if len(query_text) > MAX_SIZE:
            return jsonify({"error": "Input >100MB"}), 400
        content = query_text.encode()
        filename = "pasted.fasta"
    if not query_text.startswith(">"):
        query_text = ">query\n" + query_text
        content = query_text.encode()

    jid = uuid.uuid4().hex[:12]
    jobs[jid] = {"id": jid, "status": "queued", "created": datetime.now().isoformat(timespec="seconds"),
                  "filename": filename, "size": len(content), "files": {},
                  "tool": "blastx", "program": "blastx", "mode": mode,
                  "engine": engine or "", "database": "refprot" if mode == "local" else "nr_cluster_seq",
                  **_sso_identity()}
    _hist_record(jobs[jid], "submit")
    if mode == "local":
        fp = _remember_job_path(jid, _sso_owner()) / "input.fasta"
        os.makedirs(fp.parent, exist_ok=True)
        fp.write_bytes(content)
        threading.Thread(target=_local_blastx, args=(jid, fp), daemon=True).start()
    else:
        threading.Thread(target=_blast_worker, args=(jid, query_text, "blastx", "nr_cluster_seq"), daemon=True).start()
    return jsonify({"job_id": jid, "status": "queued", "tool": "blastx", "mode": mode})


@app.route("/identify/blast_status/<job_id>")
def blast_status(job_id):
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    return jsonify({k: v for k, v in j.items() if k not in ("owner", "user_id")})


# ── Task Center ──
def _task_summary(j, pos=None):
    return {"id": j.get("id", ""), "tool": j.get("tool", "identify"),
            "filename": j.get("filename", ""), "size": j.get("size", 0),
            "status": j.get("status", ""), "created": j.get("created", ""),
            "started": j.get("started", ""), "finished": j.get("finished", ""),
            "queue_pos": pos, "error": (j.get("error") or "")[:200]}


def _read_history(cutoff=None, limit=500):
    """读历史文件 → 按 job id 去重（保留最后一条），按时间倒序。

    cutoff=None 表示全量；否则只保留 cutoff 之后的记录。
    limit 只截断返回，不截断读取（避免漏掉同 id 的后续事件）。
    """
    seen = {}
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    try:
                        ts = datetime.fromisoformat(rec["ts"]).timestamp()
                    except Exception:
                        continue
                    if cutoff is not None and ts < cutoff:
                        continue
                    key = rec.get("id") or rec.get("ts")
                    seen[key] = rec
        except Exception:
            pass
    rows = sorted(seen.values(), key=lambda r: r.get("ts", ""), reverse=True)
    return rows[:limit]


@app.route("/identify/tasks")
def tasks_center():
    """任务中心：当前运行 / 排队中 / 历史任务。

    默认（用户模式）只返回近 1 小时；
    ?scope=all 返回全量档案，属管理视图，需要 X-PVDB-Admin。
    """
    scope = (request.args.get("scope") or "").strip().lower()
    if scope == "all":
        denied = _admin_gate()
        if denied:
            return denied
        try:
            limit = min(5000, max(1, int(request.args.get("limit", 2000))))
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400
        history = _read_history(None, limit)
        window = "all"
    else:
        history = _read_history(time.time() - HISTORY_WINDOW_SEC, 500)
        window = "1h"
        owners = {_sso_owner(), (request.cookies.get("pvdb_guest") or "")}
        history = [h for h in history if (h.get("owner") or "") in owners]

    cur_id = CLASSIFY_CURRENT["id"]
    cur = jobs.get(cur_id) if cur_id else None
    owners = {_sso_owner(), (request.cookies.get("pvdb_guest") or "")}
    if cur and (cur.get("owner") or "") not in owners:
        cur = None
    queued = []
    for pos, jid in enumerate(_queue_snapshot(), 1):
        j = jobs.get(jid)
        if j and (j.get("owner") or "") in owners:
            queued.append(_task_summary(j, pos))

    return jsonify({"current": _task_summary(cur) if cur else None,
                    "queue_length": len(queued), "queued": queued,
                    "history": history, "scope": window})


def _history_events(job_id):
    out = []
    if not HISTORY_FILE.exists():
        return out
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("id") == job_id:
                    out.append(rec)
    except Exception:
        pass
    return out


@app.route("/identify/tasks/<job_id>/detail")
def task_detail(job_id):
    """单个任务详情（管理视图，需要 admin token）。"""
    denied = _admin_gate()
    if denied:
        return denied
    j = jobs.get(job_id)
    files = {}
    if j:
        for k, p in (j.get("files") or {}).items():
            files[k] = {"path": p, "exists": bool(p and os.path.exists(p)),
                        "size": os.path.getsize(p) if p and os.path.exists(p) else 0}
    payload = {
        "job": _task_summary(j) if j else None,
        "in_memory": bool(j),
        "files": files,
        "summary": (j or {}).get("summary"),
        "virus_summary": (j or {}).get("virus_summary"),
        "events": _history_events(job_id)[-50:],
    }
    if not j and not payload["events"]:
        return jsonify({"error": "Not found"}), 404
    return jsonify(payload)


@app.route("/identify/tasks/<job_id>/cancel", methods=["POST"])
def task_cancel(job_id):
    """取消排队中的串行任务（管理视图，需要 admin token）。

    只处理 CLASSIFY_QUEUE 中尚未启动的任务；运行中的 subprocess 不支持安全强杀，
    返回 409 由人工处理，避免“标记已取消但计算还在跑”的假状态。
    """
    denied = _admin_gate()
    if denied:
        return denied
    j = jobs.get(job_id)
    if not j:
        return jsonify({"error": "Job not found in memory (finished jobs are recycled after 2h)."}), 404
    if j.get("status") == "canceled":
        return jsonify({"ok": True, "id": job_id, "status": "canceled", "already": True})
    if job_id not in _queue_snapshot():
        if j.get("status") == "running":
            return jsonify({"error": "Job is running; safe cancellation is not supported. "
                                     "Let it finish or stop the worker manually."}), 409
        return jsonify({"error": "Only queued jobs can be canceled (current status: %s)."
                                 % j.get("status", "unknown")}), 409
    j["status"] = "canceled"
    j["finished"] = datetime.now().isoformat(timespec="seconds")
    _hist_record(j, "cancel")
    _discard_input(_resolve_job_path(job_id) / "input.fasta")
    _cleanup_job_after(job_id)
    return jsonify({"ok": True, "id": job_id, "status": "canceled"})


@app.route("/identify/tasks/clear", methods=["POST"])
def task_history_clear():
    """清空任务历史（管理视图，需要 admin token）。

    先在同目录留一份带时间戳的 .bak，再原子截断；清空动作本身写入一条审计记录。
    """
    denied = _admin_gate()
    if denied:
        return denied
    backup = None
    count = 0
    with HISTORY_LOCK:
        try:
            if HISTORY_FILE.exists():
                with open(HISTORY_FILE, encoding="utf-8") as f:
                    count = sum(1 for _ in f)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_path = HISTORY_FILE.parent / (HISTORY_FILE.name + ".bak." + stamp)
                shutil.copy2(HISTORY_FILE, backup_path)
                backup = str(backup_path)
            tmp = HISTORY_FILE.parent / (HISTORY_FILE.name + ".tmp")
            with open(tmp, "w", encoding="utf-8"):
                pass
            os.replace(tmp, HISTORY_FILE)
        except Exception as e:
            return jsonify({"error": "Failed to clear history: %s" % e}), 500
    _hist_append({"id": "", "tool": "system", "filename": "", "size": 0,
                  "status": "cleared", "event": "history_cleared", "error": "",
                  "ts": datetime.now().isoformat(timespec="seconds")})
    return jsonify({"ok": True, "cleared_records": count, "backup": backup})

# Separate HTML file for cleaner maintenance
HTML_FILE = Path(__file__).parent / "identify_page.html"
EXAMPLES_FILE = Path(__file__).parent / "identify_examples.json"


@app.route("/identify/contig_seq/<job_id>/<path:contig_name>")
def contig_seq(job_id, contig_name):
    """返回某条 contig 的 FASTA 序列（用于 CDD/BLAST 一键分析）。"""
    j = jobs.get(job_id)
    if not j or not _can_read_job(j):
        return jsonify({"error": "Not found"}), 404
    seqs = j.get("sequences", {})
    seq = seqs.get(contig_name)
    if not seq:
        # Try virus_fasta file as fallback
        vfa = j.get("files", {}).get("virus_fasta")
        if vfa and os.path.exists(vfa):
            vseqs = _parse_fasta(Path(vfa))
            seq = vseqs.get(contig_name)
    if not seq:
        return jsonify({"error": f"Contig '{contig_name}' not found"}), 404
    fasta_text = f">{contig_name}\n{_wrap(seq)}\n"
    return jsonify({"name": contig_name, "sequence": seq, "fasta": fasta_text})


# ── Primer Design (using primer_design_service) ──
from primer_design_service import DesignJobManager as _DesignJobManager
_primer_mgr = _DesignJobManager(
    jobs_dir=JOBS_DIR / "primer_design",
    species_fasta_dir=Path("/opt/plant_virus_db/primer_design_server/split_species/species")
)
_primer_hist_done = set()

@app.route("/identify/primer_design", methods=["POST"])
def primer_design():
    denied = _quota_gate()
    if denied:
        return denied
    def _clamp_int(raw, default, lo, hi):
        """表单 int 参数：解析失败回落默认值，并夹到 [lo, hi]（审计：参数健壮性）。"""
        try:
            v = int(str(raw).strip())
        except (TypeError, ValueError):
            try:
                v = int(default)
            except (TypeError, ValueError):
                v = lo
        return max(lo, min(hi, v))

    try:
        seqs = None
        species_name = request.form.get("species_name", "").strip()
        mode = request.form.get("mode", "PCR").strip()
        num_pairs = _clamp_int(request.form.get("num_pairs", "5"), 5, 1, 50)
        prod_min = _clamp_int(request.form.get("prod_min", "250"), 250, 50, 20000)
        prod_max = _clamp_int(request.form.get("prod_max", "1000"), 1000, 50, 20000)
        if prod_max <= prod_min:
            prod_max = prod_min + 1
        mode = {"PCR": "PCR", "QPCR": "qPCR",
                "DEGENERATE": "DEGENERATE", "TILED": "TILED"}.get(mode.upper(), "PCR")
        if "file" in request.files:
            f = request.files["file"]
            try:
                raw = _read_upload(f)[0].decode("utf-8", errors="replace")
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            from Bio import SeqIO
            seqs = [str(r.seq).upper().replace("U", "T") for r in SeqIO.parse(io.StringIO(raw), "fasta")]
        elif request.form.get("sequence"):
            raw = request.form["sequence"]
            from Bio import SeqIO
            seqs = [str(r.seq).upper().replace("U", "T") for r in SeqIO.parse(io.StringIO(raw), "fasta")]
        if not seqs:
            return jsonify({"error": "No valid FASTA sequences found"}), 400
        job_id = _primer_mgr.submit(sequences=seqs, species_name=species_name or "custom_input",
                                     design_mode=mode, num_pairs=num_pairs,
                                     prod_min=prod_min, prod_max=prod_max,
                                     user_id=_sso_uid(), owner=_sso_owner())
        _hist_append({"id": job_id, "tool": "primer", "filename": species_name or "custom_input",
                      "size": 0, "status": "queued", "event": "submit", "error": "",
                      "owner": _sso_owner(), "user_id": _sso_uid(),
                      "ts": datetime.now().isoformat(timespec="seconds")})
        return jsonify({"job_id": job_id})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/identify/primer_status/<job_id>")
def primer_status(job_id):
    s = _primer_mgr.status(job_id)
    if not s:
        return jsonify({"status": "not_found"}), 404
    if not pvdb_sso.can_access_job(request, s.get("owner") or "",
                                   s.get("user_id") or ""):
        return jsonify({"status": "not_found"}), 404
    st = s.get("status")
    if job_id not in _primer_hist_done and st in ("completed", "failed"):
        _primer_hist_done.add(job_id)
        _hist_append({"id": job_id, "tool": "primer", "filename": s.get("species_name", ""),
                      "size": 0, "status": "done" if st == "completed" else "failed",
                      "event": "finish", "error": (s.get("error") or "")[:200],
                      "ts": datetime.now().isoformat(timespec="seconds")})
    result = {"status": "done" if s["status"] == "completed" else
                       "running" if s["status"] in ("pending", "running") else
                       "failed",
              "progress_pct": s.get("progress_pct", 0),
              "progress_msg": s.get("progress_msg", ""),
              "error": s.get("error", ""),
              "species_name": s.get("species_name", ""),
              "design_mode": s.get("design_mode", "")}
    return jsonify(result)

@app.route("/identify/primer_results/<job_id>")
def primer_results(job_id):
    fmt = request.args.get("format", "json")
    s = _primer_mgr.status(job_id)
    if not s:
        return jsonify({"error": "Job not found"}), 404
    if not pvdb_sso.can_access_job(request, s.get("owner") or "",
                                   s.get("user_id") or ""):
        return jsonify({"error": "Job not found"}), 404
    if s["status"] != "completed":
        return jsonify({"error": "Job not completed"}), 400
    results = _primer_mgr.results(job_id) or []
    if fmt == "tsv":
        tsv = _primer_mgr.results_tsv(job_id)
        return Response(tsv, mimetype="text/plain; charset=utf-8")
    if fmt == "fasta":
        lines = []
        sp = s.get("species_name", "unknown")
        md = s.get("design_mode", "")
        for i, r in enumerate(results):
            lines.append(f">{sp}|{md}|{i+1}|FWD")
            lines.append(r.get("Fwd_Seq", ""))
            lines.append(f">{sp}|{md}|{i+1}|REV")
            lines.append(r.get("Rev_Seq", ""))
        return Response("\n".join(lines), mimetype="text/plain; charset=utf-8")
    return jsonify({"results": results, "species_name": s.get("species_name",""),
                     "design_mode": s.get("design_mode","")})

@app.route("/identify/primer_ref/<job_id>")
def primer_ref(job_id):
    """引物 job 用的参考 accession（供前端 GenBank CDS 轨道定标与落点判断）。
    species_name → split_species/species/<物种>.fasta 第一条 header（known_species
    模式设计用的就是这条序列，header 即 GenBank accession）。上传序列无参考，
    如实返回 404，前端维持原状。"""
    import re as _re
    s = _primer_mgr.status(job_id)
    if not s:
        return jsonify({"error": "job not found"}), 404
    if not pvdb_sso.can_access_job(request, s.get("owner") or "",
                                   s.get("user_id") or ""):
        return jsonify({"error": "job not found"}), 404
    sp = (s.get("species_name") or "").strip()
    if not sp or sp == "custom_input":
        return jsonify({"error": "uploaded sequence has no reference accession"}), 404
    bases = [
        Path("/opt/plant_virus_db/primer_design_server/split_species/species"),
        Path(__file__).resolve().parent / "split_species" / "species",
        Path("split_species/species"),
    ]
    seen = set()
    for base in bases:
        p = base / (sp + ".fasta")
        rp = p.resolve()
        if rp in seen or not p.exists():
            seen.add(rp)
            continue
        seen.add(rp)
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith(">"):
                    head = line[1:].strip().split()[0] if line[1:].strip() else ""
                    # 排除 seq_0 等合成 id，粗判 GenBank accession
                    if (head and len(head) >= 6 and len(head) <= 32
                            and _re.match(r"^[A-Za-z0-9_.]+$", head)
                            and any(c.isdigit() for c in head)
                            and not head.lower().startswith(("seq_", "query", "upload"))):
                        return jsonify({"accession": head, "species_name": sp})
                    break
    return jsonify({"error": "reference fasta not found for species"}), 404

# Add io import for SeqIO

@app.route("/identify/examples")
def examples():
    if EXAMPLES_FILE.exists():
        with open(EXAMPLES_FILE, encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({})


@app.route("/identify/")
def index():
    if HTML_FILE.exists():
        return render_template_string(HTML_FILE.read_text(encoding="utf-8"))
    return "<h1>Page not found</h1>", 404


# ── GenBank feature extraction ──
GB_CACHE_DIR = Path("/opt/plant_virus_db/genbank_cache")
GB_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _fetch_gb(accession):
    """Fetch GenBank record from NCBI (with local cache). Returns Bio.SeqRecord or None."""
    cache_path = GB_CACHE_DIR / f"{accession}.gb"
    if cache_path.exists():
        from Bio import SeqIO
        with open(cache_path) as f:
            return SeqIO.read(f, "genbank")
    try:
        from Bio import Entrez, SeqIO
        # NCBI 合规：只用真实可联系邮箱（环境变量 NCBI_EMAIL），不再写假邮箱
        Entrez.email = NCBI_EMAIL
        Entrez.tool = NCBI_TOOL
        if not Entrez.email:
            _warn_missing_ncbi_email()
        handle = Entrez.efetch(db="nucleotide", id=accession, rettype="gb", retmode="text")
        record = SeqIO.read(handle, "genbank")
        handle.close()
        with open(cache_path, "w") as f:
            SeqIO.write(record, f, "genbank")
        return record
    except Exception as e:
        print(f"GenBank fetch error for {accession}: {e}")
        return None


def _extract_features(record):
    """Extract CDS/gene/mat_peptide features from GenBank record."""
    features = []
    for feat in record.features:
        ftype = feat.type
        if ftype not in ("CDS", "gene", "mat_peptide", "5'UTR", "3'UTR"):
            continue
        loc = feat.location
        try:
            start = int(loc.start) + 1  # 1-based
            end = int(loc.end)
        except Exception:
            continue
        quals = {}
        for q in ("gene", "product", "note", "locus_tag", "protein_id"):
            if q in feat.qualifiers:
                quals[q] = feat.qualifiers[q][0]
        label = quals.get("gene") or quals.get("product", "")[:30] or ftype
        features.append({
            "type": ftype,
            "start": start,
            "end": end,
            "label": label,
            "product": quals.get("product", ""),
            "gene": quals.get("gene", "")
        })
    return features


@app.route("/identify/genbank/<accession>")
def genbank_features(accession):
    """Return CDS/gene features from GenBank record as JSON."""
    record = _fetch_gb(accession)
    if not record:
        return jsonify({"error": f"Failed to fetch {accession}"}), 404
    features = _extract_features(record)
    return jsonify({
        "accession": accession,
        "length": len(record.seq),
        "organism": record.annotations.get("organism", ""),
        "features": features
    })




# ── Backward-compatible /metabuli/* aliases (old links and API clients) ──
def _register_legacy_metabuli_aliases():
    for rule in list(app.url_map.iter_rules()):
        if not rule.rule.startswith("/identify/"):
            continue
        alias = "/metabuli/" + rule.rule[len("/identify/"):]
        methods = sorted((rule.methods or set()) - {"HEAD", "OPTIONS"})
        ep = "legacy_" + rule.endpoint
        if ep in app.view_functions:
            continue
        app.add_url_rule(
            alias, endpoint=ep,
            view_func=app.view_functions[rule.endpoint],
            methods=methods, defaults=rule.defaults,
            strict_slashes=rule.strict_slashes)


_register_legacy_metabuli_aliases()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5004)), debug=False)
