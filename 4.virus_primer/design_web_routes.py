#!/usr/bin/env python3
"""
Design web routes — pluggable into the Flask app in step5_web_server.py.
Import and call register_design_routes(app) to add all design endpoints.
"""

import io
import os
import re
import json
import sys
import time
import threading
from datetime import datetime
from urllib.parse import unquote

from Bio import SeqIO
from flask import request, jsonify, render_template_string, redirect

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso

from primer_design_service import DesignJobManager

SSO_QUOTA_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sso.sqlite")
SSO_DAILY_DESIGNS = int(os.environ.get("PVDB_PRIMER_DAILY_JOBS", "30"))


def _sso_uid():
    user = pvdb_sso.current_user(request)
    return user.get("uid") if user else ""


def _sso_owner():
    """SSO uid when signed in, otherwise the shared pvdb_guest cookie."""
    uid = _sso_uid()
    if uid:
        return uid
    return request.cookies.get(pvdb_sso.GUEST_COOKIE) or ""


def _can_read_status(status):
    """Primer jobs are private to the submitting browser/account."""
    if not status:
        return False
    return pvdb_sso.can_access_job(
        request, status.get("owner") or "", status.get("user_id") or "")


def _sso_quota_gate():
    user = pvdb_sso.current_user(request)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "primer",
                                      user["uid"], SSO_DAILY_DESIGNS)
    if not ok:
        return jsonify({"error": "daily design limit reached for this account",
                        "used": used, "limit": SSO_DAILY_DESIGNS}), 429
    return None

# ── GenBank CDS 注释（引物落点判断）──────────────────────────────────────────
# 设计用的 per-species FASTA header 就是 GenBank accession（如 NC_010314.1）。
# 这里按 accession 取 GenBank flatfile，解析 CDS 特征（区间/链/基因/产物），
# 结果缓存到 cds_cache/，进程内命中直接返回。
import requests as _requests

_CDS_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cds_cache")
_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
_EFETCH_LOCK = threading.Lock()
_EFETCH_LAST = [0.0]


def _parse_cds_features(text):
    """从 GenBank flatfile 文本解析 CDS 特征（轻量解析，无 Biopython 依赖）。
    GenBank 特征表缩进规则：feature 头 = 5 空格缩进，qualifier = 21 空格缩进。
    只取 CDS 的坐标/链 + /gene、/product、/locus_tag；qualifier 折行拼到最近字段。"""
    cds = []
    cur = None
    last_key = None
    for line in text.splitlines():
        m = re.match(r"^ {5}(\S+)\s+(.*)$", line)
        if m:  # feature 头行（source/CDS/gene/…）——非 CDS 即结束当前 CDS 的 qualifier 收集
            key, loc = m.group(1), m.group(2)
            if key == "CDS":
                mm = re.search(r"(\d+)\.\.(\d+)", loc)
                if mm:
                    cur = {"start": int(mm.group(1)), "end": int(mm.group(2)),
                           "strand": -1 if "complement" in loc else 1,
                           "gene": "", "product": "", "locus_tag": ""}
                    cds.append(cur)
                else:
                    cur = None
            else:
                cur = None
            last_key = None
            continue
        q = re.match(r'^ {21}/(\w+)="?(.*?)"?\s*$', line)
        if q and cur is not None:  # qualifier 行
            key, val = q.group(1), q.group(2)
            if key in ("gene", "product", "locus_tag") and not cur.get(key):
                cur[key] = val
            last_key = key
            continue
        cont = re.match(r"^ {21}([^/\s])", line)
        if cont and cur is not None and last_key in ("gene", "product", "locus_tag"):
            cur[last_key] += line[21:].rstrip()
    return cds


def _fetch_cds(accession):
    """拉取并解析一个 accession 的 CDS；带 24h 内存缓存 + 磁盘缓存。"""
    acc = (accession or "").strip()
    if not re.match(r"^[A-Za-z]{1,2}_?[A-Za-z0-9]{2,}\.[0-9]+", acc):
        return None, "invalid accession"
    os.makedirs(_CDS_CACHE_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", acc)
    cache_file = os.path.join(_CDS_CACHE_DIR, safe + ".json")

    # 磁盘缓存（永久：GenBank 注释基本不变；带 length 以便画图定标）
    if os.path.exists(cache_file):
        try:
            with open(cache_file, encoding="utf-8") as fh:
                return json.load(fh), None
        except Exception:
            pass

    # 简单限速：两次 efetch 间隔 >= 0.4s（NCBI 建议不超过 3 req/s）
    with _EFETCH_LOCK:
        wait = 0.4 - (time.time() - _EFETCH_LAST[0])
        if wait > 0:
            time.sleep(wait)
        resp = _requests.get(_EFETCH, params={
            "db": "nuccore", "id": acc, "rettype": "gb", "retmode": "text",
        }, timeout=20)
        _EFETCH_LAST[0] = time.time()
    if resp.status_code != 200:
        return None, "NCBI returned HTTP %s" % resp.status_code
    text = resp.text
    if "LOCUS" not in text[:200]:
        return None, "NCBI returned no flatfile"

    length = 0
    m = re.search(r"^LOCUS\s+\S+\s+(\d+) bp", text, re.M)
    if m:
        length = int(m.group(1))
    cds = _parse_cds_features(text)

    data = {"accession": acc, "length": length, "cds": cds, "source": "NCBI efetch"}
    tmp = cache_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, cache_file)
    return data, None


def _looks_like_accession(s):
    """排除 seq_0/upload 之类的合成 id，粗判 GenBank accession。"""
    s = (s or "").strip()
    if not s or len(s) < 6:
        return False
    if s.lower().startswith(("seq_", "query", "upload", "sequence", "sample", "contig", "test_")):
        return False
    return bool(re.match(r"^[A-Za-z0-9_.]+$", s)) and any(ch.isdigit() for ch in s)


# split_species 参考序列目录（header 即 GenBank accession）
_SPECIES_FASTA_DIRS = (
    "/opt/plant_virus_db/primer_design_server/split_species/species",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "split_species", "species"),
    os.path.join("split_species", "species"),
)


def _species_to_accession(species):
    """物种名 → 参考 accession（split_species/species/<物种>.fasta 第一条 header）。
    上传序列/未收录物种返回 None。"""
    sp = (species or "").strip()
    if not sp:
        return None
    for base in _SPECIES_FASTA_DIRS:
        p = os.path.join(base, sp + ".fasta")
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if line.startswith(">"):
                            head = line[1:].strip().split()[0] if line[1:].strip() else ""
                            return head if _looks_like_accession(head) else None
            except Exception:
                return None
    return None


def _job_accession(mgr, job_id):
    """解析本次设计用的参考 accession：
    1) job 的 species_name → split_species/species/<物种>.fasta 第一条 header
       （known_species 模式设计用的就是这条序列，header 即 GenBank accession）；
    2) 兜底读 input.fasta 第一条 header（须形似 accession，seq_0 之类的合成 id 不算）。"""
    sp = ""
    try:
        status = mgr.status(job_id) if mgr else None
        sp = ((status or {}).get("species_name") or "").strip()
    except Exception:
        sp = ""
    if sp:
        cands = []
        sdir = getattr(mgr, "species_dir", None)
        if sdir:
            cands.append(os.path.join(str(sdir), sp + ".fasta"))
        cands.append(os.path.join("split_species", "species", sp + ".fasta"))
        cands.append(os.path.join("/opt/plant_virus_db/primer_design_server/split_species/species", sp + ".fasta"))
        for p in cands:
            try:
                if os.path.exists(p):
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        for line in fh:
                            if line.startswith(">"):
                                head = line[1:].strip().split()[0] if line[1:].strip() else ""
                                if _looks_like_accession(head):
                                    return head, None
                                break
            except Exception:
                continue
    try:
        job_dir = mgr.job_dir(job_id) if hasattr(mgr, "job_dir") else None
    except Exception:
        job_dir = None
    candidates = []
    if job_dir:
        candidates.append(os.path.join(job_dir, "input.fasta"))
    candidates.append(os.path.join("design_jobs", job_id, "input.fasta"))
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if line.startswith(">"):
                            head = line[1:].strip().split()[0] if line[1:].strip() else ""
                            if _looks_like_accession(head):
                                return head, None
                            return None, "input header is not an accession (%s)" % head
            except Exception:
                continue
    return None, "input fasta not found"


def _safe_species_name(name):
    """Reject path-traversal payloads in species identifiers (2026-11-23 review).

    species_name is joined into fasta paths (species/<name>.fasta) by both the
    design service and _job_accession, so path separators and ".." must never
    reach them.  Legitimate names (letters, digits, spaces, dots, dashes,
    brackets) all pass.
    """
    if not name or len(name) > 200:
        return False
    if name.startswith(("/", "\\")) or ".." in name:
        return False
    return not any(sep in name for sep in ("/", "\\", "\x00"))


def _build_results_html(results):
    """Build an HTML table from design results list (kept for potential server-side use)."""
    if not results:
        return '<div class="alert alert-warning">暂无结果</div>'

    # LAMP 六引物组（结果里有 Primers 列表）
    if results and results[0].get('Primers'):
        lines = ['<div class="table-responsive"><table class="table table-sm">',
                 '<thead class="table-dark"><tr><th>#</th><th>Score</th>'
                 '<th>F3</th><th>B3</th><th>FIP</th><th>BIP</th>'
                 '<th>LF</th><th>LB</th><th>产物</th></tr></thead><tbody>']
        for i, r in enumerate(results, 1):
            lines.append(
                '<tr><td>%d</td><td>%.2f</td><td>%s</td><td>%s</td>'
                '<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%sbp</td></tr>'
                % (i, float(r.get('Score') or 0) / 10.0,
                   r.get('F3', ''), r.get('B3', ''),
                   r.get('FIP', ''), r.get('BIP', ''),
                   r.get('LF', ''), r.get('LB', ''),
                   r.get('Product', '')))
        lines.append('</tbody></table></div>')
        return ''.join(lines)

    lines = [
        '<div class="table-responsive"><table class="table table-hover table-sm">',
        '<thead class="table-dark"><tr><th>#</th><th>正向引物 (5\'→3\')</th>',
        '<th>反向引物 (5\'→3\')</th><th>产物</th><th>Tm(F/R)</th>',
        '<th>GC%(F/R)</th><th>方法</th><th>评分</th></tr></thead><tbody>'
    ]
    for i, r in enumerate(results):
        fwd = r.get('Fwd_Seq', '')
        rev = r.get('Rev_Seq', '')
        prod = r.get('Product', '')
        tm_f = round(float(r.get('Fwd_Tm', 0)), 1)
        tm_r = round(float(r.get('Rev_Tm', 0)), 1)
        gc_f = round(float(r.get('GC_Fwd', 0)), 1)
        gc_r = round(float(r.get('GC_Rev', 0)), 1)
        method = r.get('Method', '')
        penalty = r.get('Penalty', '')
        probe = r.get('Probe_Seq', '')
        fwd_start = r.get('Fwd_Start', 0)
        rev_start = r.get('Rev_Start', 0)

        lines.append(
            '<tr>'
            '<td>{}</td>'
            '<td><span class="primer-seq">{}</span></td>'
            '<td><span class="primer-seq">{}</span></td>'
            '<td>{}bp</td><td>{}/{}&deg;C</td>'
            '<td>{}/{}%</td><td>{}</td>'
            '<td>{}</td>'
            '</tr>'.format(
                i + 1, fwd, rev, prod, tm_f, tm_r,
                gc_f, gc_r, method, penalty
            )
        )
        if probe:
            lines.append(
                '<tr><td></td><td colspan="7">'
                '<span class="probe-seq">探针: {}</span></td></tr>'.format(probe)
            )
    lines.append('</tbody></table></div>')
    return ''.join(lines)


def register_design_routes(app):
    """Register all design-related routes on the Flask app."""

    # ── Design page ──
    @app.route('/design')
    def design_page():
        mgr = app.config.get('design_mgr')
        jobs = [j for j in (mgr.list_jobs(limit=100) if mgr else [])
                if _can_read_status(j)][:20]
        return render_template_string(
            app.config.get('DESIGN_TEMPLATE', 'Design template not loaded'),
            jobs=jobs, year=datetime.now().year
        )

    # ── Standalone VHIRPrimerLab consensus entry (full app at /vhir) ──
    @app.route('/consensus')
    def consensus_page():
        # Relative redirect keeps the /primers/ proxy prefix.
        return redirect('vhir')

    # ── Design results page (redirects to design page for inline display) ──
    @app.route('/design/results/<job_id>')
    def design_results(job_id):
        # Redirect to the design page with job_id as query param.
        # The design page JS auto-loads results inline when ?job_id= is present.
        return redirect('/primers/design?job_id={}'.format(job_id))

    # ── API: upload FASTA ──
    @app.route('/api/design/upload', methods=['POST'])
    def api_design_upload():
        denied = _sso_quota_gate()
        if denied:
            return denied
        mgr = app.config.get('design_mgr')
        if not mgr:
            return jsonify({"error": "Design service not available"}), 503

        if 'fasta' not in request.files:
            return jsonify({"error": "No FASTA file provided"}), 400

        fasta_file = request.files['fasta']
        if fasta_file.filename == '':
            return jsonify({"error": "Empty filename"}), 400

        try:
            content_bytes = fasta_file.read()
            content_text = content_bytes.decode('utf-8', errors='replace')
        except Exception as e:
            return jsonify({"error": "Failed to read file: {}".format(e)}), 400

        sequences = []
        try:
            for record in SeqIO.parse(io.StringIO(content_text), "fasta"):
                sequences.append(str(record.seq).upper().replace('U', 'T'))
        except Exception as e:
            return jsonify({"error": "Invalid FASTA format: {}".format(e)}), 400

        if not sequences:
            return jsonify({"error": "No sequences found in FASTA file"}), 400

        species_name = request.form.get('species_name', '').strip()
        if not species_name:
            try:
                first = next(SeqIO.parse(io.StringIO(content_text), "fasta"))
                species_name = first.description.split('[')[0].strip()[:50] or first.id[:50]
            except Exception:
                species_name = "custom_input"
        if not _safe_species_name(species_name):
            return jsonify({"error": "invalid species_name"}), 400

        mode = request.form.get('mode', 'PCR').strip()
        num_pairs = int(request.form.get('num_pairs', 5))
        prod_min = int(request.form.get('prod_min', 250))
        prod_max = int(request.form.get('prod_max', 1000))

        try:
            job_id = mgr.submit(
                sequences=sequences,
                species_name=species_name,
                design_mode=mode,
                num_pairs=num_pairs,
                prod_min=prod_min,
                prod_max=prod_max,
                user_id=_sso_uid(),
                owner=_sso_owner()
            )
            return jsonify({"job_id": job_id, "status": "submitted"})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── API: design for known species ──
    @app.route('/api/design/species/<path:species>', methods=['POST'])
    def api_design_species(species):
        denied = _sso_quota_gate()
        if denied:
            return denied
        species = unquote(species)
        if not _safe_species_name(species):
            return jsonify({"error": "invalid species name"}), 400
        mgr = app.config.get('design_mgr')
        if not mgr:
            return jsonify({"error": "Design service not available"}), 503

        data = request.get_json(silent=True) or {}
        mode = data.get('mode', 'PCR').strip()
        num_pairs = int(data.get('num_pairs', 5))
        prod_min = int(data.get('prod_min', 250))
        prod_max = int(data.get('prod_max', 1000))

        try:
            job_id = mgr.submit(
                species_name=species,
                design_mode=mode,
                num_pairs=num_pairs,
                prod_min=prod_min,
                prod_max=prod_max,
                user_id=_sso_uid(),
                owner=_sso_owner()
            )
            return jsonify({"job_id": job_id, "status": "submitted"})
        except FileNotFoundError as e:
            return jsonify({"error": str(e)}), 404
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── API: job status ──
    @app.route('/api/design/status/<job_id>')
    def api_design_status(job_id):
        mgr = app.config.get('design_mgr')
        if not mgr:
            return jsonify({"error": "Design service not available"}), 503
        status = mgr.status(job_id)
        if not status:
            return jsonify({"error": "Job not found"}), 404
        if not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        return jsonify(status)

    # ── API: get results ──
    @app.route('/api/design/results/<job_id>')
    def api_design_results(job_id):
        mgr = app.config.get('design_mgr')
        if not mgr:
            return jsonify({"error": "Design service not available"}), 503

        fmt = request.args.get('format', 'json')
        status = mgr.status(job_id)
        if not status:
            return jsonify({"error": "Job not found"}), 404
        if not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        if status['status'] != 'completed':
            return jsonify({"error": "Job not completed", "status": status['status']}), 400

        if fmt == 'tsv':
            tsv = mgr.results_tsv(job_id)
            return tsv, 200, {'Content-Type': 'text/plain; charset=utf-8'}

        results = mgr.results(job_id)
        if fmt == 'fasta':
            lines = []
            sp = status.get('species_name', 'unknown')
            mode = status.get('design_mode', '')
            for i, r in enumerate(results or []):
                lines.append(">{}|{}|{}|FWD".format(sp, mode, i + 1))
                lines.append(r.get('Fwd_Seq', ''))
                lines.append(">{}|{}|{}|REV".format(sp, mode, i + 1))
                lines.append(r.get('Rev_Seq', ''))
            return '\n'.join(lines), 200, {'Content-Type': 'text/plain; charset=utf-8'}

        return jsonify(results or [])

    # ── API: job 元信息（本次设计用的 accession / 序列长度）────────────────
    # 前端画 CDS 轨道前先拿 accession；不改动 results 的既有响应结构。
    @app.route('/api/design/job-meta/<job_id>')
    def api_design_job_meta(job_id):
        mgr = app.config.get('design_mgr')
        status = mgr.status(job_id) if mgr else None
        if status and not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        acc, err = _job_accession(mgr, job_id)
        if err:
            return jsonify({"error": err}), 404
        return jsonify({"accession": acc})

    # ── API: GenBank CDS 注释（引物落点判断）────────────────────────────
    # NCBI efetch + cds_cache/ 磁盘缓存；失败给 404，前端优雅降级为不画轨道。
    @app.route('/api/cds/<accession>')
    def api_cds(accession):
        data, err = _fetch_cds(accession)
        if err:
            return jsonify({"error": err}), 404
        return jsonify(data)

    # ── API: list known species ──
    @app.route('/api/design/species-list')
    def api_design_species_list():
        mgr = app.config.get('design_mgr')
        if not mgr:
            return jsonify({"species": [], "error": "Design service not available"})
        query = request.args.get('q', '').strip()
        species = mgr.list_known_species(query=query, limit=100)
        return jsonify({"species": species, "count": len(species)})
