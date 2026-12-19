#!/usr/bin/env python3
"""在线对接服务(iDock 式上传 → 对接 → 结果): FastAPI + obabel + Vina CLI.

部署: /opt/docking/app.py
运行: /opt/miniconda3/envs/dock/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8700
"""
import asyncio
import csv
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from fastapi import FastAPI, File, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse

sys.path.insert(0, '/opt/plant_virus_db')
import pvdb_sso
try:
    import pvdb_jobs
except Exception:  # pragma: no cover
    pvdb_jobs = None

# 路径可用环境变量覆盖(本地测试/回归用); 生产环境不设时保持 /opt 默认值。
ROOT = Path(os.environ.get('DOCKING_ROOT', '/opt/docking'))
JOBS = ROOT / 'jobs'
VINA = os.environ.get('DOCKING_VINA', str(ROOT / 'bin' / 'vina'))
OBABEL = os.environ.get(
    'DOCKING_OBABEL',
    '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/bin/obabel')
BABEL_DATA = os.environ.get(
    'DOCKING_BABEL_DATADIR',
    '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/share/openbabel/3.1.0')
BABEL_LIB = os.environ.get(
    'DOCKING_BABEL_LIBDIR',
    '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/lib/openbabel/3.1.0')
MAX_BYTES = 20 * 1024 * 1024
JOB_TIMEOUT = 900
# Vina 线程数: 4 核小机器上默认 2, 给 uvicorn/nginx 留出核心避免整站卡顿
VINA_CPU = max(1, int(os.environ.get('VINA_CPU', '2')))
MAX_KEEP = 30
# 结果统一保留 3 天；内存只保留最近 MAX_KEEP 条，磁盘目录到期由本进程/统一清理器删除。
JOB_TTL = int(os.environ.get('DOCKING_JOB_TTL_SEC', str(3 * 86400)))
MAX_KEEP_HARD = 300     # 高并发时的内存保护上限（磁盘结果仍保留到 JOB_TTL）
MAX_ERROR_CHARS = 1200   # API/前端展示的错误信息上限(完整输出始终写入 job 目录)

app = FastAPI(title='Plant Virus DB - Online Docking')

_lock = threading.Lock()
_jobs = {}
_pending = []
_wake = threading.Event()

# ── Platform SSO: ownership + daily quota (accounts only) ──
SSO_QUOTA_DB = str(JOBS / '_sso.sqlite')
SSO_DAILY_JOBS = int(os.environ.get('PVDB_DOCKING_DAILY_JOBS', '20'))


def _sso_user(request):
    try:
        return pvdb_sso.current_user(request)
    except Exception:
        return None


def _sso_uid(request):
    user = _sso_user(request)
    return user.get('uid') if user else ''


def _owner(request):
    """SSO uid when signed in, otherwise the shared pvdb_guest cookie."""
    uid = _sso_uid(request)
    if uid:
        return uid
    try:
        return request.cookies.get(pvdb_sso.GUEST_COOKIE) or ''
    except Exception:
        return ''


def _can_read_job(request, job):
    """Docking results are private to the submitting browser/account."""
    if not job:
        return False
    return pvdb_sso.can_access_job(
        request, job.get('owner') or '', job.get('user_id') or '')


def _owner_component(owner):
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r'[^A-Za-z0-9._-]', '_', (owner or '').strip())
        return safe or '_anonymous'


def _job_dir(job_id, owner=''):
    """Per-user layout: JOBS/<owner>/<job_id>."""
    if owner:
        return JOBS / _owner_component(owner) / job_id
    return JOBS / job_id


def _job_dir_for(job):
    return _job_dir(job['id'], job.get('owner') or '')


def _resolve_job_dir(job_id):
    job = _jobs.get(job_id) or {}
    nested = _job_dir(job_id, job.get('owner') or '')
    if nested.exists():
        return nested
    legacy = JOBS / job_id
    if legacy.exists():
        return legacy
    return nested


def _job_title(job):
    kind = job.get('kind') or 'dock'
    receptor = job.get('receptor') or ''
    ligand = job.get('ligand') or ''
    if receptor or ligand:
        return '%s · %s%s' % (kind, receptor, (' + ' + ligand) if ligand else '')
    return '%s %s' % (kind, job.get('id'))


def _register_job(request, job):
    if pvdb_jobs is None or not job:
        return
    try:
        pvdb_jobs.register_job(
            'docking', job['id'], owner=_owner(request), user_uid=_sso_uid(request),
            title=_job_title(job), status=job.get('status') or 'queued',
            message=job.get('error') or '', url='/docking/?job=%s' % job['id'], public=False,
            meta={'kind': job.get('kind'), 'receptor': job.get('receptor'),
                  'ligand': job.get('ligand')})
    except Exception:
        pass


def _update_job(job):
    if pvdb_jobs is None or not job:
        return
    try:
        pvdb_jobs.update_job('docking', job['id'], status=job.get('status'),
                             message=job.get('error') or '')
    except Exception:
        pass


def _quota_gate(request, cost=1):
    user = _sso_user(request)
    if not user:
        return None
    for _ in range(max(1, int(cost))):
        ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, 'docking',
                                          user['uid'], SSO_DAILY_JOBS)
        if not ok:
            return JSONResponse({'error': 'daily job limit reached for this account',
                                 'used': used, 'limit': SSO_DAILY_JOBS}, status_code=429)
    return None

def _now():
    return time.strftime('%Y-%m-%d %H:%M:%S')

def _env():
    e = os.environ.copy()
    e['BABEL_DATADIR'] = BABEL_DATA
    e['BABEL_LIBDIR'] = BABEL_LIB
    return e

def _run_proc(cmd, cwd, timeout=300):
    """Run a subprocess, keeping stdout/stderr separate plus rc and elapsed time."""
    t0 = time.time()
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       errors='replace', timeout=timeout, env=_env())
    stdout = r.stdout or ''
    stderr = r.stderr or ''
    return dict(cmd=[str(c) for c in cmd], returncode=r.returncode,
                stdout=stdout, stderr=stderr, output=stdout + stderr,
                elapsed=round(time.time() - t0, 2))

def _run(cmd, cwd, timeout=300):
    r = _run_proc(cmd, cwd, timeout)
    return r['returncode'], r['output']

_SIGNAL_FALLBACK = {1: 'SIGHUP', 2: 'SIGINT', 9: 'SIGKILL', 15: 'SIGTERM'}

def _signal_name(rc):
    """Return a signal name for a negative Python returncode, else ''."""
    if rc is None or rc >= 0:
        return ''
    try:
        return signal.Signals(-rc).name
    except Exception:
        return _SIGNAL_FALLBACK.get(-rc, 'signal %d' % (-rc))

def _strip_vina_banner(text):
    """Drop AutoDock Vina's ASCII citation box so the real error tail is visible."""
    lines, in_box = [], False
    for ln in (text or '').splitlines():
        s = ln.strip()
        if s.startswith('####'):
            in_box = not in_box
            continue
        if in_box:
            continue
        if s.startswith('AutoDock Vina v'):
            continue
        lines.append(ln)
    return '\n'.join(lines).strip()

def _vina_error_message(rc, stdout, stderr, output):
    """Compact Vina failure message: rc/signal + real output tail (banner removed)."""
    raw = output or ''
    clean_out = _strip_vina_banner(raw)
    detail = _strip_vina_banner(stderr or '')
    if detail and clean_out and detail not in clean_out:
        detail = (detail + '\n' + clean_out)[-420:]
    else:
        detail = (detail or clean_out or raw).strip()[-420:]
    if rc is not None and rc < 0:
        name = _signal_name(rc)
        msg = 'Vina 被信号终止(%s, rc=%d)' % (name, rc)
        if name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGKILL'):
            msg += '：通常是服务重启/停止或进程被外部终止，任务中断，可重新提交'
        else:
            msg += '：Vina 进程异常退出，详见 vina.log'
        if name == 'SIGKILL':
            msg += '（亦可能是内存不足被系统终止）'
    elif rc:
        msg = 'Vina 对接失败(rc=%d)' % rc
    else:
        msg = 'Vina 未生成 poses.pdbqt(rc=0)'
    if detail:
        msg += '；输出末尾: ' + detail
    return msg.strip()[:550]

def _err_text(exc):
    return str(exc).strip()[:MAX_ERROR_CHARS]

def _persist_job(job):
    """Atomically write result.json + steps.json (also used as running checkpoint)."""
    try:
        d = _job_dir_for(job)
        d.mkdir(parents=True, exist_ok=True)
        data = json.dumps({k: v for k, v in job.items() if k != 'steps'}, ensure_ascii=False)
        tmp = d / 'result.json.tmp'
        tmp.write_text(data, encoding='utf-8')
        os.replace(tmp, d / 'result.json')
        tmp2 = d / 'steps.json.tmp'
        tmp2.write_text(json.dumps(job.get('steps', []), ensure_ascii=False), encoding='utf-8')
        os.replace(tmp2, d / 'steps.json')
    except Exception:
        pass

def _write_error_file(job, exc):
    """Write full traceback (not truncated) next to the job for diagnostics."""
    try:
        d = _job_dir_for(job)
        p = d / 'error.txt'
        if p.exists():
            p = d / 'error_traceback.txt'   # keep richer Vina error.txt intact
        p.write_text(
            '%s\n%s: %s\n\n%s' % (
                _now(), type(exc).__name__, exc,
                traceback.format_exc()),
            encoding='utf-8')
    except Exception:
        pass

def _centroid_pdb(path):
    xs, ys, zs = [], [], []
    for ln in open(path, encoding='utf-8', errors='replace'):
        if ln.startswith(('ATOM', 'HETATM')):
            try:
                xs.append(float(ln[30:38])); ys.append(float(ln[38:46])); zs.append(float(ln[46:54]))
            except ValueError:
                continue
    if not xs:
        return None
    n = len(xs)
    return (sum(xs) / n, sum(ys) / n, sum(zs) / n), (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))

def _looks_cif(text):
    head = text[:4000]
    return ('_atom_site' in head) or head.lstrip().startswith('data_')


def _is_pdb_text(text):
    """严格判断是否为 PDB: 原子行需有固定列坐标且可解析."""
    for ln in text.splitlines()[:4000]:
        if ln.startswith(('ATOM  ', 'HETATM')):
            try:
                float(ln[30:38]); float(ln[38:46]); float(ln[46:54])
                return True
            except (ValueError, IndexError):
                return False
    return False


def _norm_receptor(data, d):
    """任意常见结构格式 -> receptor.pdb; 返回 (ok, err)."""
    text = data.decode('utf-8', errors='replace')
    is_cif = _looks_cif(text)
    src = d / ('receptor_upload.cif' if is_cif else 'receptor_upload.pdb')
    src.write_bytes(data)

    if is_cif:
        # mmCIF: gemmi 转换 + 只保留标准氨基酸(MSE 等含 Se 残基会让 obabel 电荷失败)
        out = d / 'receptor.pdb'
        try:
            import gemmi
            block = gemmi.cif.read(str(src)).sole_block()
            st = gemmi.make_structure_from_block(block)
            st.setup_entities()
            STD = {'ALA','ARG','ASN','ASP','CYS','GLN','GLU','GLY','HIS','ILE',
                   'LEU','LYS','MET','PHE','PRO','SER','THR','TRP','TYR','VAL'}
            kept = []
            for ln in st.make_pdb_string().splitlines(keepends=True):
                tag = ln[:6].strip()
                if tag in ('ATOM', 'HETATM'):
                    if ln[17:20].strip().upper() in STD:
                        kept.append(ln)
                elif tag in ('TER', 'END'):
                    kept.append(ln)
            out.write_text(''.join(kept), encoding='utf-8')
            if _is_pdb_text(out.read_text(encoding='utf-8', errors='replace')):
                return True, ''
        except Exception:
            pass
        rc, log = _run([OBABEL, '-icif', str(src), '-O', str(out), '-f', '1', '-l', '1'], d, 300)
        if _is_pdb_text(out.read_text(encoding='utf-8', errors='replace')):
            return True, ''
        return False, 'mmCIF 转换失败: ' + str(log)[-300:]

    if _is_pdb_text(text):
        (d / 'receptor.pdb').write_bytes(data)
        return True, ''

    # 其它格式(mol2 等)交给 obabel
    out = d / 'receptor.pdb'
    ext = (Path(getattr(d, 'name', '')) and '') or ''
    fmt = 'mol2' if text.lstrip().lower().startswith('@<tripos>') else None
    if fmt is None:
        return False, '无法识别受体格式：请上传 PDB 或 mmCIF 文件'
    rc, log = _run([OBABEL, '-i' + fmt, str(src), '-O', str(out), '-f', '1', '-l', '1'], d, 300)
    if _is_pdb_text(out.read_text(encoding='utf-8', errors='replace')):
        return True, ''
    return False, '受体格式转换失败(%s): %s' % (fmt, str(log)[-300:])


def _norm_ligand(data, fname, d, tag='ligand'):
    """SDF/MOL/MOL2/PDB/SMILES -> <tag>.sdf(单记录); 返回 (path, err)."""
    text = data.decode('utf-8', errors='replace')
    src = d / (tag + '_upload' + (Path(fname).suffix or '.txt'))
    src.write_bytes(data)
    if 'V2000' in text[:4000] or 'V3000' in text[:4000]:
        out = d / (tag + '.sdf')
        out.write_bytes(data)
        return out, ''
    ext = Path(fname).suffix.lower().lstrip('.')
    fmt = {'mol': 'sdf', 'sdf': 'sdf', 'mol2': 'mol2', 'pdb': 'pdb',
           'smi': 'smi', 'smiles': 'smi', 'txt': 'smi'}.get(ext)
    if fmt is None:
        fmt = 'smi' if len(text.strip().splitlines()) <= 3 and ' ' in text.strip() else None
    if fmt is None:
        return None, '无法识别配体格式(%s)：请上传 SDF/MOL/MOL2/SMILES' % (ext or '未知')
    out = d / (tag + '.sdf')
    rc, log = _run([OBABEL, '-i' + fmt, str(src), '-O', str(out), '--gen3d'], d, 240)
    if rc != 0 or not out.exists() or out.stat().st_size < 50:
        return None, '配体格式转换失败(%s): %s' % (fmt, log[-300:])
    return out, ''


def _split_sdf(text, max_n=10):
    """把一个多记录 SDF 拆成若干单记录 SDF 文本; 返回 [text, ...]."""
    blocks = [b.strip() for b in text.split('$$$$') if b.strip()]
    out = []
    for b in blocks:
        lines = b.splitlines()
        if len(lines) < 4:
            continue
        try:
            natoms = int(lines[3][:3])
        except Exception:
            continue
        if natoms <= 0:
            continue
        out.append(b + chr(10) + '$$$$' + chr(10))
        if len(out) >= max_n:
            break
    return out


def _pdb_bbox(path):
    xs, ys, zs = [], [], []
    for ln in open(path, encoding='utf-8', errors='replace'):
        if ln.startswith(('ATOM', 'HETATM')):
            try:
                xs.append(float(ln[30:38])); ys.append(float(ln[38:46])); zs.append(float(ln[46:54]))
            except ValueError:
                continue
    if not xs:
        return None
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

def _ligand_has_3d(sdf):
    zs = []
    lines = open(sdf, encoding='utf-8', errors='replace').read().splitlines()
    try:
        natoms = int(lines[3][:3])
    except Exception:
        return False
    for ln in lines[4:4 + natoms]:
        try:
            zs.append(float(ln[20:30]))
        except Exception:
            return False
    return (max(zs) - min(zs)) > 0.2 if zs else False

def _sdf_centroid(sdf):
    """读 SDF 原子坐标 -> (center, extent); 失败返回 None."""
    lines = open(sdf, encoding='utf-8', errors='replace').read().splitlines()
    if len(lines) < 4:
        return None
    try:
        natoms = int(lines[3][:3])
    except Exception:
        return None
    xs, ys, zs = [], [], []
    for ln in lines[4:4 + natoms]:
        try:
            xs.append(float(ln[0:10])); ys.append(float(ln[10:20])); zs.append(float(ln[20:30]))
        except Exception:
            continue
    if not xs:
        return None
    n = len(xs)
    center = (sum(xs) / n, sum(ys) / n, sum(zs) / n)
    extent = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    return center, extent

def _prepare(job):
    """受体/配体 → PDBQT + 对接盒(不含 Vina); /api/dock 与 /api/prep 共用."""
    d = _job_dir_for(job)
    rec_pdb = str(d / 'receptor.pdb')
    lig_sdf = str(d / 'ligand.sdf')
    steps = job['steps']
    def step(msg):
        steps.append('%s  %s' % (_now(), msg))

    # 1. 受体 → PDBQT
    step('准备受体(加氢 → PDBQT)')
    rc, out = _run([OBABEL, rec_pdb, '-O', str(d / 'rec_h.pdb'), '-h'], d)
    if rc != 0 or not (d / 'rec_h.pdb').exists():
        raise RuntimeError('受体加氢失败: ' + out[-500:])
    rc, out = _run([OBABEL, str(d / 'rec_h.pdb'), '-O', str(d / 'receptor.pdbqt'),
                    '-xr', '--partialcharge', 'gasteiger'], d)
    if rc != 0 or not (d / 'receptor.pdbqt').exists() or (d / 'receptor.pdbqt').stat().st_size < 100:
        raise RuntimeError('受体 PDBQT 转换失败: ' + out[-500:])

    # 2. 配体 → PDBQT(2D 则生成 3D)
    step('准备配体')
    src = lig_sdf
    if not _ligand_has_3d(lig_sdf):
        step('配体为 2D，生成 3D 构象')
        rc, out = _run([OBABEL, lig_sdf, '-O', str(d / 'lig_3d.sdf'), '--gen3d'], d, 180)
        if rc != 0 or not (d / 'lig_3d.sdf').exists():
            raise RuntimeError('配体 3D 生成失败: ' + out[-500:])
        src = str(d / 'lig_3d.sdf')
    rc, out = _run([OBABEL, src, '-O', str(d / 'ligand.pdbqt'),
                    '--partialcharge', 'gasteiger', '-h'], d)
    if rc != 0 or not (d / 'ligand.pdbqt').exists() or (d / 'ligand.pdbqt').stat().st_size < 50:
        raise RuntimeError('配体 PDBQT 转换失败: ' + out[-500:])

    # 3. 盒子: 配体中心 ± 12 Å(至少 22 Å)
    lig_c = _sdf_centroid(src)
    if lig_c is None:
        raise RuntimeError('无法读取配体坐标')
    center, extent = lig_c

    # 兜底: 配体若不在受体包围盒内(常见于配体来自别的蛋白), 改用受体盲盒
    rec_bbox = _pdb_bbox(rec_pdb)
    if rec_bbox is not None:
        (x0, y0, z0), (x1, y1, z1) = rec_bbox
        inside = (x0 - 5 <= center[0] <= x1 + 5 and
                  y0 - 5 <= center[1] <= y1 + 5 and
                  z0 - 5 <= center[2] <= z1 + 5)
        if not inside:
            center = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            extent = (x1 - x0, y1 - y0, z1 - z0)
            step('配体坐标在受体之外，改用受体盲盒')
            size = [min(40.0, max(22.0, round(extent[i] + 8.0, 1))) for i in range(3)]
        else:
            size = [max(22.0, round(extent[i] + 16.0, 1)) for i in range(3)]
    else:
        size = [max(22.0, round(extent[i] + 16.0, 1)) for i in range(3)]
    job['box'] = dict(center=[round(v, 2) for v in center], size=size)
    step('对接盒 center=(%.1f, %.1f, %.1f) size=%s' % (center[0], center[1], center[2], size))
    return dict(receptor_pdb=rec_pdb, ligand_pdbqt=str(d / 'ligand.pdbqt'),
                ligand_sdf=src, box=job['box'])


def _dock(job):
    _prepare(job)
    d = _job_dir_for(job)
    center = job['box']['center']
    size = job['box']['size']
    steps = job['steps']
    def step(msg):
        steps.append('%s  %s' % (_now(), msg))

    # 4. Vina 对接
    step('开始 Vina 对接(exhaustiveness=8, 9 poses)')
    cmd = [VINA,
           '--receptor', str(d / 'receptor.pdbqt'),
           '--ligand', str(d / 'ligand.pdbqt'),
           '--center_x', '%.2f' % center[0],
           '--center_y', '%.2f' % center[1],
           '--center_z', '%.2f' % center[2],
           '--size_x', '%.1f' % size[0],
           '--size_y', '%.1f' % size[1],
           '--size_z', '%.1f' % size[2],
           '--exhaustiveness', '8',
           '--num_modes', '9',
           '--seed', '42',
           '--cpu', str(VINA_CPU),
           '--out', str(d / 'poses.pdbqt')]
    try:
        res = _run_proc(cmd, d, JOB_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        # Keep whatever output was captured before the timeout (may be bytes).
        try:
            partial = ''
            for chunk in (exc.stdout or '', exc.stderr or ''):
                if isinstance(chunk, bytes):
                    chunk = chunk.decode('utf-8', errors='replace')
                partial += chunk
            (d / 'vina.log').write_text(partial, encoding='utf-8', errors='replace')
        except Exception:
            pass
        raise
    out = res['output']
    (d / 'vina.log').write_text(out, encoding='utf-8', errors='replace')
    meta = dict(cmd=res['cmd'], returncode=res['returncode'],
                signal=_signal_name(res['returncode']), elapsed=res['elapsed'],
                stdout_bytes=len(res['stdout'].encode('utf-8', 'replace')),
                stderr_bytes=len(res['stderr'].encode('utf-8', 'replace')),
                output_bytes=len(out.encode('utf-8', 'replace')))
    try:
        (d / 'vina_meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                          encoding='utf-8')
    except Exception:
        pass
    poses = d / 'poses.pdbqt'
    if res['returncode'] != 0 or not poses.exists() or poses.stat().st_size == 0:
        msg = _vina_error_message(res['returncode'], res['stdout'], res['stderr'], out)
        try:
            (d / 'error.txt').write_text(
                'message: %s\ncmd: %s\nrc: %s\nsignal: %s\nelapsed: %ss\n\n--- full output ---\n%s' % (
                    msg, ' '.join(res['cmd']), res['returncode'],
                    _signal_name(res['returncode']), res['elapsed'], out),
                encoding='utf-8', errors='replace')
        except Exception:
            pass
        raise RuntimeError(msg)

    # 5. 解析分数
    scores = []
    pat = re.compile(r'^\s*(\d+)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*$')
    for ln in out.splitlines():
        m = pat.match(ln)
        if m:
            scores.append(dict(pose=int(m.group(1)), affinity=float(m.group(2)),
                               rmsd_lb=float(m.group(3)), rmsd_ub=float(m.group(4))))
    if not scores:
        raise RuntimeError('未能解析 Vina 分数表')
    job['scores'] = scores

    # 6. pose → SDF(供 3Dmol 查看)
    step('导出 poses')
    rc, out = _run([OBABEL, str(d / 'poses.pdbqt'), '-O', str(d / 'poses.sdf')], d, 120)
    job['files'] = dict(poses_sdf='poses.sdf', receptor_pdb='receptor.pdb', log='vina.log')
    step('完成: top1 = %.2f kcal/mol' % scores[0]['affinity'])
    return scores


_prep_sem = threading.Semaphore(2)


def _prep_sync(job):
    """同步执行 PDBQT 准备(在线程池中跑, 不阻塞事件循环)."""
    with _prep_sem:
        _persist_job(job)   # running checkpoint
        try:
            _prepare(job)
            job['files'] = dict(receptor_pdbqt='receptor.pdbqt',
                                ligand_pdbqt='ligand.pdbqt',
                                receptor_pdb='receptor.pdb')
            job['status'] = 'done'
        except Exception as e:
            job['status'] = 'failed'
            job['error'] = _err_text(e)
            _write_error_file(job, e)
        job['finished'] = time.time()
        _update_job(job)
        _persist_job(job)


def _worker():
    while True:
        jid = None
        with _lock:
            if _pending:
                jid = _pending.pop(0)
                _jobs[jid]['status'] = 'running'
                _jobs[jid]['started'] = time.time()
        if not jid:
            _wake.wait(2.0)
            _wake.clear()
            continue
        job = _jobs[jid]
        _persist_job(job)   # running checkpoint: lets restart recovery mark it interrupted
        try:
            with pvdb_sso.job_lease('docking', job.get('user_id') or ''):
                _dock(job)
            job['status'] = 'done'
        except subprocess.TimeoutExpired:
            job['status'] = 'failed'
            job['error'] = '对接超时(>%ds)' % JOB_TIMEOUT
            try:
                d = _job_dir_for(job)
                (d / 'error.txt').write_text('对接超时(>%ds)\n' % JOB_TIMEOUT, encoding='utf-8')
            except Exception:
                pass
        except Exception as e:
            job['status'] = 'failed'
            job['error'] = _err_text(e)
            _write_error_file(job, e)
        job['finished'] = time.time()
        _update_job(job)
        _persist_job(job)
        _trim()
        _wake.set()

def _trim():
    with _lock:
        done = sorted([j for j in _jobs.values() if j['status'] in ('done', 'failed', 'cancelled')],
                      key=lambda x: x.get('finished') or 0)
        now = time.time()
        while len(_jobs) > MAX_KEEP and done:
            old = done.pop(0)
            young = (now - (old.get('finished') or 0)) < JOB_TTL
            if young and len(_jobs) <= MAX_KEEP_HARD:
                break          # 3 天内的任务号一律保留(超出硬上限才让位)
            _jobs.pop(old['id'], None)
            if young:
                continue       # 只释放内存，磁盘结果保留到 JOB_TTL
            if pvdb_jobs is not None:
                try:
                    pvdb_jobs.remove_job('docking', old['id'])
                except Exception:
                    pass
            shutil.rmtree(_job_dir_for(old), ignore_errors=True)

@app.post('/api/dock')
async def dock(request: Request, receptor: UploadFile = File(...), ligand: UploadFile = File(...)):
    denied = _quota_gate(request, 1)
    if denied:
        return denied
    rdata = await receptor.read()
    ldata = await ligand.read()
    if len(rdata) > MAX_BYTES or len(ldata) > MAX_BYTES:
        return JSONResponse({'error': '文件超过 20MB 上限'}, status_code=400)
    jid = uuid.uuid4().hex[:10]
    d = _job_dir(jid, _owner(request))
    d.mkdir(parents=True, exist_ok=True)
    ok, err = _norm_receptor(rdata, d)
    if not ok:
        return JSONResponse({'error': err}, status_code=400)
    lpath, err = _norm_ligand(ldata, ligand.filename or 'ligand.sdf', d, 'ligand')
    if lpath is None:
        return JSONResponse({'error': err}, status_code=400)
    job = dict(id=jid, kind='dock', status='queued', created=time.time(), steps=[],
               scores=[], files={}, box=None, error='',
               receptor=receptor.filename, ligand=ligand.filename,
               user_id=_sso_uid(request), owner=_owner(request))
    with _lock:
        _jobs[jid] = job
        _pending.append(jid)
    _persist_job(job)
    _register_job(request, job)
    _wake.set()
    return {'job_id': jid, 'queue_position': _pos(jid)}

def _pos(jid):
    with _lock:
        if jid in _pending:
            return _pending.index(jid) + 1
    return 0


@app.post('/api/prep')
async def prep(request: Request, receptor: UploadFile = File(...), ligand: UploadFile = File(...)):
    """WASM 模式: 只做受体/配体 → PDBQT + 盒子, 浏览器取文件后本地跑 Vina."""
    denied = _quota_gate(request, 1)
    if denied:
        return denied
    rdata = await receptor.read()
    ldata = await ligand.read()
    if len(rdata) > MAX_BYTES or len(ldata) > MAX_BYTES:
        return JSONResponse({'error': '文件超过 20MB 上限'}, status_code=400)
    jid = uuid.uuid4().hex[:10]
    d = _job_dir(jid, _owner(request))
    d.mkdir(parents=True, exist_ok=True)
    ok, err = _norm_receptor(rdata, d)
    if not ok:
        shutil.rmtree(d, ignore_errors=True)
        return JSONResponse({'error': err}, status_code=400)
    lpath, err = _norm_ligand(ldata, ligand.filename or 'ligand.sdf', d, 'ligand')
    if lpath is None:
        shutil.rmtree(d, ignore_errors=True)
        return JSONResponse({'error': err}, status_code=400)

    job = dict(id=jid, kind='prep', status='running', created=time.time(),
               started=time.time(), steps=[], scores=[], files={}, box=None,
               error='', receptor=receptor.filename, ligand=ligand.filename,
               user_id=_sso_uid(request), owner=_owner(request))
    _jobs[jid] = job
    _register_job(request, job)
    await asyncio.to_thread(_prep_sync, job)
    _update_job(job)
    if job['status'] != 'done':
        return JSONResponse({'error': job.get('error') or '准备失败'}, status_code=500)
    return {'job_id': jid, 'box': job['box'], 'files': job['files'],
            'steps': job['steps'], 'engine': 'wasm-vina-1.2.7-single'}

@app.get('/api/job/{jid}')
async def job_status(jid: str, request: Request):
    j = _jobs.get(jid)
    if not j or not _can_read_job(request, j):
        return JSONResponse({'error': 'job not found'}, status_code=404)
    return dict(id=j['id'], kind=j.get('kind', 'dock'), status=j['status'], steps=j['steps'],
                scores=j['scores'], box=j['box'], files=j['files'], error=j['error'],
                queue_position=_pos(jid),
                elapsed=round((j.get('finished') or time.time()) - j.get('started', j['created']), 1),
                receptor=j.get('receptor'), ligand=j.get('ligand'),
                homology=j.get('homology'))

def _ensure_complex(jid):
    """后处理: 受体 + Top pose 合成复合物 PDB(配体为 HETATM/LIG), 缓存."""
    d = _resolve_job_dir(jid)
    if not (d / 'poses.sdf').exists() or not (d / 'receptor.pdb').exists():
        return None, 'job 尚未完成或结果已清理'
    out = d / 'complex.pdb'
    if out.exists():
        return out, None
    lig_pdb = d / '_lig_top.pdb'
    rc, log = _run([OBABEL, str(d / 'poses.sdf'), '-O', str(lig_pdb), '-f', '1', '-l', '1'], d, 120)
    if rc != 0 or not lig_pdb.exists():
        return None, '配体转 PDB 失败: ' + log[-300:]
    lines = []
    for ln in open(d / 'receptor.pdb', encoding='utf-8', errors='replace'):
        if ln.startswith(('ATOM', 'HETATM')):
            lines.append(ln if ln.startswith('ATOM') else 'ATOM' + ln[4:])
    lines.append('TER\n')
    for ln in open(lig_pdb, encoding='utf-8', errors='replace'):
        if ln.startswith(('ATOM', 'HETATM')):
            new = 'HETATM' + ln[6:]
            new = new[:17] + 'LIG' + new[20:]
            new = new[:21] + 'L' + new[22:]
            lines.append(new)
    lines.append('END\n')
    out.write_text(''.join(lines), encoding='utf-8')
    return out, None


def _ensure_diagram(jid):
    """后处理: 生成 2D 相互作用图(PNG, 缓存); 返回 (path, error)."""
    d = _resolve_job_dir(jid)
    if not (d / 'poses.sdf').exists() or not (d / 'receptor.pdb').exists():
        return None, 'job 尚未完成或结果已清理'
    out = d / 'diagram2d.png'
    if out.exists():
        return out, None
    import sys
    title = 'Top pose'
    try:
        rj = json.loads((d / 'result.json').read_text(encoding='utf-8'))
        lig = (rj.get('ligand') or '').rsplit('.', 1)[0]
        rec = (rj.get('receptor') or '').rsplit('.', 1)[0]
        if lig or rec:
            title = '%s - %s' % (lig or 'ligand', rec or 'receptor')
    except Exception:
        pass
    cmd = [sys.executable, '/opt/docking/ds2d.py',
           '--receptor', str(d / 'receptor.pdb'),
           '--pose-sdf', str(d / 'poses.sdf'),
           '--out', str(out),
           '--title', title]
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=180)
    if r.returncode != 0 or not out.exists():
        return None, '2D 图生成失败: ' + (r.stderr or r.stdout)[-400:]
    return out, None

_INTER_CACHE = {}
_ARO_RING_ATOMS = {
    'PHE': ('CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'),
    'TYR': ('CG', 'CD1', 'CD2', 'CE1', 'CE2', 'CZ'),
    'TRP': ('CD2', 'CE3', 'CZ2', 'CH2', 'CZ3', 'NE1'),
    'HIS': ('CG', 'ND1', 'CD2', 'CE1', 'NE2'),
}
_POS_ATOMS = {'LYS': ('NZ',), 'ARG': ('NE', 'NH1', 'NH2'), 'HIS': ('ND1', 'NE2')}
_NEG_ATOMS = {'ASP': ('OD1', 'OD2'), 'GLU': ('OE1', 'OE2')}
_DONORS = {'N', 'O', 'S'}
_TYPE_ORDER = ('ionic', 'hbond', 'pi', 'hydrophobic')


def _read_pdb_atoms(path):
    atoms = []
    for ln in open(path, encoding='utf-8', errors='replace'):
        if not ln.startswith(('ATOM  ', 'HETATM')):
            continue
        try:
            xyz = (float(ln[30:38]), float(ln[38:46]), float(ln[46:54]))
        except ValueError:
            continue
        elem = ln[76:78].strip().upper() or ln[12:16].strip()[:1].upper()
        atoms.append(dict(elem=elem, name=ln[12:16].strip(), resname=ln[17:20].strip(),
                          chain=(ln[21].strip() or 'A'), resid=ln[22:26].strip(), xyz=xyz))
    return atoms


def _centroid(pts):
    n = len(pts) or 1
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n)


def _dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _interactions_for_pose(jid, pose=0):
    """受体–配体残基互作: 氢键/疏水/π堆积/离子, 供 3D 虚线与残基表使用."""
    from rdkit import Chem
    d = _resolve_job_dir(jid)
    mols = [m for m in Chem.SDMolSupplier(str(d / 'poses.sdf'), removeHs=False, sanitize=False)
            if m is not None]
    if not mols:
        raise ValueError('无法读取对接构象')
    pose = max(0, min(int(pose), len(mols) - 1))
    mol = mols[pose]
    try:
        Chem.SanitizeMol(mol, catchErrors=True)
        mol = Chem.RemoveHs(mol, sanitize=False)
        Chem.SanitizeMol(mol, catchErrors=True)
    except Exception:
        pass
    conf = mol.GetConformer()
    lig = []
    for i in range(mol.GetNumAtoms()):
        a = mol.GetAtomWithIdx(i)
        if a.GetSymbol().upper() == 'H':
            continue
        p = conf.GetAtomPosition(i)
        lig.append((a.GetSymbol().upper(), i, (p.x, p.y, p.z)))
    if not lig:
        raise ValueError('配体没有重原子')
    lig_center = _centroid([x[2] for x in lig])
    lig_rings = []
    try:
        for ring in mol.GetRingInfo().AtomRings():
            if len(ring) >= 5 and all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
                pts = [conf.GetAtomPosition(i) for i in ring]
                lig_rings.append(_centroid([(p.x, p.y, p.z) for p in pts]))
    except Exception:
        lig_rings = []
    STD_AA = {'ALA', 'ARG', 'ASN', 'ASP', 'CYS', 'GLN', 'GLU', 'GLY', 'HIS', 'ILE',
              'LEU', 'LYS', 'MET', 'PHE', 'PRO', 'SER', 'THR', 'TRP', 'TYR', 'VAL'}
    rec = [a for a in _read_pdb_atoms(d / 'receptor.pdb')
           if a['resname'].upper() in STD_AA and a['elem'] != 'H']
    if not rec:
        raise ValueError('受体没有标准氨基酸原子')
    residues = {}
    for a in rec:
        key = (a['chain'], a['resid'], a['resname'])
        e = residues.setdefault(key, dict(atoms=[], byname={}))
        e['atoms'].append(a)
        e['byname'].setdefault(a['name'], a['xyz'])
    rec_rings = {}
    for key, e in residues.items():
        names = _ARO_RING_ATOMS.get(key[2])
        if names and all(n in e['byname'] for n in names):
            rec_rings[key] = _centroid([e['byname'][n] for n in names])
    ca = {k: (e['byname'].get('CA') or e['atoms'][0]['xyz']) for k, e in residues.items()}
    contacts = []
    for key, e in residues.items():
        chain, resid, resname = key
        best = {}
        charged = _POS_ATOMS.get(resname, ()) + _NEG_ATOMS.get(resname, ())
        for le, li, lp in lig:
            for ra in e['atoms']:
                dd = _dist(lp, ra['xyz'])
                if dd > 4.6:
                    continue
                typ = None
                if le in _DONORS and dd <= 4.0 and ra['name'] in charged:
                    typ = 'ionic'
                elif le in _DONORS and ra['elem'] in _DONORS and dd <= 3.5:
                    typ = 'hbond'
                elif le == 'C' and ra['elem'] == 'C' and dd <= 4.2:
                    typ = 'hydrophobic'
                if typ and (typ not in best or dd < best[typ][0]):
                    best[typ] = (dd, ra['name'], li, lp, ra['xyz'])
        if key in rec_rings:
            for lr in lig_rings:
                dd = _dist(rec_rings[key], lr)
                if dd <= 5.5 and ('pi' not in best or dd < best['pi'][0]):
                    best['pi'] = (dd, 'ring', -1, lr, rec_rings[key])
        for typ, (dd, an, li, lp, rp) in best.items():
            contacts.append(dict(resname=resname, chain=chain, resid=resid, type=typ,
                                 distance=round(dd, 2), rec_atom=an, lig_atom=li,
                                 rec_xyz=[round(v, 2) for v in rp],
                                 lig_xyz=[round(v, 2) for v in lp],
                                 ca_xyz=[round(v, 2) for v in ca[key]]))
    order = {t: i for i, t in enumerate(_TYPE_ORDER)}
    grouped = {}
    for c in contacts:
        grouped.setdefault((c['chain'], c['resid'], c['resname']), []).append(c)
    res_out = []
    for key, cs in grouped.items():
        res_out.append(dict(resname=key[2], chain=key[0], resid=key[1],
                            types=sorted({c['type'] for c in cs}, key=order.get),
                            min_distance=min(c['distance'] for c in cs),
                            ca_xyz=[round(v, 2) for v in ca[key]]))
    res_out.sort(key=lambda r: r['min_distance'])
    counts = {t: sum(1 for c in contacts if c['type'] == t) for t in _TYPE_ORDER}
    return dict(pose_index=pose, ligand_center=[round(v, 2) for v in lig_center],
                contacts=contacts, residues=res_out, counts=counts,
                n_residues=len(res_out))


@app.get('/api/job/{jid}/interactions')
async def job_interactions(jid: str, request: Request, pose: int = 0):
    j = _jobs.get(jid)
    if not j or not _can_read_job(request, j):
        return JSONResponse({'error': 'job not found'}, status_code=404)
    if not (_resolve_job_dir(jid) / 'poses.sdf').exists():
        return JSONResponse({'error': 'job 尚未完成或结果已清理'}, status_code=404)
    key = (jid, int(pose))
    if key not in _INTER_CACHE:
        try:
            _INTER_CACHE[key] = _interactions_for_pose(jid, pose)
        except Exception as e:
            return JSONResponse({'error': '互作计算失败: %s' % str(e)[:300]}, status_code=500)
        if len(_INTER_CACHE) > 240:
            for k in list(_INTER_CACHE)[:60]:
                _INTER_CACHE.pop(k, None)
    return _INTER_CACHE[key]


@app.get('/api/job/{jid}/{fname}')
async def job_file(jid: str, fname: str, request: Request):
    j = _jobs.get(jid)
    if not j or not _can_read_job(request, j):
        return JSONResponse({'error': 'job not found'}, status_code=404)
    if fname == 'diagram2d':
        out, err = _ensure_diagram(jid)
        if err:
            return JSONResponse({'error': err}, status_code=404 if '尚未完成' in err else 500)
        return FileResponse(str(out), media_type='image/png', filename='diagram2d.png')
    if fname == 'complex.pdb':
        out, err = _ensure_complex(jid)
        if err:
            return JSONResponse({'error': err}, status_code=404 if '尚未完成' in err else 500)
        return FileResponse(str(out), media_type='chemical/x-pdb', filename='complex.pdb')
    allowed = {'poses.sdf', 'receptor.pdb', 'vina.log', 'vina_meta.json', 'error.txt',
               'error_traceback.txt', 'ligand.sdf', 'poses.pdbqt',
               'receptor.pdbqt', 'ligand.pdbqt'}
    if fname not in allowed:
        return JSONResponse({'error': 'not allowed'}, status_code=403)
    p = _resolve_job_dir(jid) / fname
    if not p.exists():
        return JSONResponse({'error': 'no such file'}, status_code=404)
    return FileResponse(str(p), filename=fname)

@app.post('/api/dock_batch')
async def dock_batch(request: Request, receptor: UploadFile = File(...), ligands: list[UploadFile] = File(...)):
    """一个受体 + 多个配体(可多文件/多记录 SDF, 总计 ≤10), 各自排队出分."""
    rdata = await receptor.read()
    if len(rdata) > MAX_BYTES:
        return JSONResponse({'error': '受体文件超过 20MB 上限'}, status_code=400)
    tmp_dir = JOBS / ('_batch_' + uuid.uuid4().hex[:8])
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ok, err = _norm_receptor(rdata, tmp_dir)
    if not ok:
        return JSONResponse({'error': err}, status_code=400)
    rec_pdb = (tmp_dir / 'receptor.pdb').read_bytes()

    items = []
    for f in ligands:
        data = await f.read()
        if len(data) > MAX_BYTES:
            continue
        lpath, err = _norm_ligand(data, f.filename or 'ligand.sdf', tmp_dir, 'lig')
        if lpath is None:
            continue
        txt = lpath.read_text(encoding='utf-8', errors='replace')
        parts = _split_sdf(txt, max_n=10)
        stem = (f.filename or 'ligand').rsplit('.', 1)[0]
        for i, part in enumerate(parts, 1):
            label = stem if len(parts) == 1 else '%s_%d' % (stem, i)
            items.append((label, part.encode('utf-8')))
    if not items:
        return JSONResponse({'error': '未找到可用配体（需 SDF/MOL 格式）'}, status_code=400)
    if len(items) > 10:
        items = items[:10]

    denied = _quota_gate(request, len(items))
    if denied:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return denied

    jobs = []
    for label, ldata in items:
        jid = uuid.uuid4().hex[:10]
        d = _job_dir(jid, _owner(request))
        d.mkdir(parents=True, exist_ok=True)
        (d / 'receptor.pdb').write_bytes(rec_pdb)
        (d / 'ligand.sdf').write_bytes(ldata)
        job = dict(id=jid, kind='dock', status='queued', created=time.time(), steps=[],
                   scores=[], files={}, box=None, error='',
                   receptor=receptor.filename, ligand=label + '.sdf',
                   user_id=_sso_uid(request), owner=_owner(request))
        with _lock:
            _jobs[jid] = job
            _pending.append(jid)
        _persist_job(job)
        _register_job(request, job)
        jobs.append({'label': label, 'job_id': jid})
    _wake.set()
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return {'count': len(jobs), 'jobs': jobs}


@app.post('/api/depict')
async def depict(body: dict):
    """SMILES -> 2D 结构 SVG + 分子式/分子量(校验 SMILES 合法性)."""
    smi = (body.get('smiles') or '').strip()
    name = (body.get('name') or '').strip()[:40] or 'ligand'
    if not smi or len(smi) > 2000:
        return JSONResponse({'error': 'SMILES 为空或过长'}, status_code=400)
    tmp = JOBS / ('_depict_' + uuid.uuid4().hex[:8])
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        (tmp / 'lig.smi').write_text('%s\t%s\n' % (smi, name), encoding='utf-8')
        rc, log = _run([OBABEL, '-ismi', str(tmp / 'lig.smi'), '-O', str(tmp / 'lig.svg'),
                        '--gen2d'], tmp, 60)
        svg = ''
        if (tmp / 'lig.svg').exists():
            svg = (tmp / 'lig.svg').read_text(encoding='utf-8', errors='replace')
        rc2, log2 = _run([OBABEL, '-ismi', str(tmp / 'lig.smi'), '-osmi',
                          '--append', 'formula MW'], tmp, 60)
        parts = ''
        for ln in (log2 or '').splitlines():
            if '\t' in ln:
                parts = ln
                break
        if not parts:
            return JSONResponse({'error': 'SMILES 无法解析: ' + (log or log2)[-300:]}, status_code=400)
        cols = parts.split('\t')
        canon = cols[0].strip()
        desc = (cols[1] if len(cols) > 1 else '').split()
        # 输出形如 "SMILES\t<title> <formula> <MW>"，固定取最后两个 token
        mw = desc[-1] if len(desc) >= 2 else ''
        formula = desc[-2] if len(desc) >= 2 else ''
        return dict(ok=True, smiles=canon, formula=formula, mw=mw, svg=svg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


REPO_DIR = Path('/opt/plant_virus_db/plant_virus_db_pipeline')
STRUCT_DIR = REPO_DIR / 'src/tools/uniprot_structures'
CHEM_JSON = REPO_DIR / 'data' / 'site' / 'compound_chem.json'
BEST_JSON = REPO_DIR / 'src/tools/rvpsd_structures' / 'webapp' / 'data' / 'structures_best.json'
SPECIES_JSON = REPO_DIR / 'src/tools/rvpsd_structures' / 'webapp' / 'data' / 'structures_index.json'
PROTEIN_NAMES = STRUCT_DIR / 'protein_names.tsv'

_catalog_cache = {'receptors': None, 'ligands': None}
_best_cache = {'map': None}
_species_cache = {'map': None}
_index_cache = {'maps': None}
_protname_cache = {'map': None}
_struct_meta_cache = {}

# ── Research Tools (PVDCDB /tools reproduction) ──────────────────────────────
# PVDCDB upstream API used for six-model activity prediction and target search.
# Similarity search runs locally with RDKit against the bundled PVDCDB molecule
# index (24,920 Morgan fingerprints) and falls back to the upstream API.
PVDCDB_API = os.environ.get(
    'PVDCDB_API', 'https://dpai.ccnu.edu.cn/PVDCDB/api').rstrip('/')
TOOLS_TIMEOUT = int(os.environ.get('DOCKING_TOOLS_TIMEOUT', '180'))
TOOLS_CACHE_TTL = int(os.environ.get('DOCKING_TOOLS_CACHE_TTL', '3600'))
_TOOLS_CACHE = {}
_TOOLS_CACHE_MAX = 128
_tools_cache_lock = threading.Lock()

MODEL_META = {
    'rows_used': 3097,
    'unique_viruses': 15,
    'unique_compounds': 1251,
    'holdout_metrics': [
        {'split': 'train', 'roc_auc': 0.9981973349790094, 'mcc': 0.9061194603555814},
        {'split': 'validation', 'roc_auc': 0.8797476586888657, 'mcc': 0.6203319217312161},
        {'split': 'test', 'roc_auc': 0.8525153905348212, 'mcc': 0.48399702248207466},
    ],
}

SUPPORTED_VIRUSES = [
    {'public_id': 'AVD-V00913', 'model_virus_id': 'virus:name:carnation_etched_ring_virus', 'display_name': 'Carnation etched ring virus', 'family': 'Caulimoviridae', 'genus': 'Caulimovirus', 'pair_rows': 4, 'active_rate': 1},
    {'public_id': 'AVD-V00914', 'model_virus_id': 'virus:name:carnation_italian_ringspot_virus', 'display_name': 'Carnation Italian ringspot virus', 'family': 'Tombusviridae', 'genus': 'Tombusvirus', 'pair_rows': 4, 'active_rate': 0.5},
    {'public_id': 'AVD-V00915', 'model_virus_id': 'virus:name:carnation_latent_virus', 'display_name': 'Carnation latent virus', 'family': 'Betaflexiviridae', 'genus': 'Carlavirus', 'pair_rows': 4, 'active_rate': 0.5},
    {'public_id': 'AVD-V00916', 'model_virus_id': 'virus:name:carnation_mottle_virus', 'display_name': 'Carnation mottle virus', 'family': 'Tombusviridae', 'genus': 'Alphacarmovirus', 'pair_rows': 4, 'active_rate': 0.5},
    {'public_id': 'AVD-V00919', 'model_virus_id': 'virus:name:carnation_ringspot_virus', 'display_name': 'Carnation ringspot virus', 'family': 'Tombusviridae', 'genus': 'Dianthovirus', 'pair_rows': 4, 'active_rate': 0.5},
    {'public_id': 'AVD-V00921', 'model_virus_id': 'virus:name:carnation_vein_mottle_virus', 'display_name': 'Carnation vein mottle virus', 'family': 'Potyviridae', 'genus': 'Potyvirus', 'pair_rows': 4, 'active_rate': 1},
    {'public_id': 'AVD-V01729', 'model_virus_id': 'virus:name:emaravirus_fici', 'display_name': 'Emaravirus fici', 'family': 'Fimoviridae', 'genus': 'Emaravirus', 'pair_rows': 2, 'active_rate': 0},
    {'public_id': 'AVD-V02551', 'model_virus_id': 'virus:name:maize_chlorotic_mottle_virus', 'display_name': 'Maize chlorotic mottle virus', 'family': 'Tombusviridae', 'genus': 'Machlomovirus', 'pair_rows': 6, 'active_rate': 0.3333333333333333},
    {'public_id': 'AVD-V03523', 'model_virus_id': 'virus:name:potato_virus_x', 'display_name': 'Potato virus X', 'family': 'Alphaflexiviridae', 'genus': 'Potexvirus', 'pair_rows': 22, 'active_rate': 0.36363636363636365},
    {'public_id': 'AVD-V04234', 'model_virus_id': 'virus:name:tenuivirus_oryzaclavatae', 'display_name': 'Tenuivirus oryzaclavatae', 'family': 'Phenuiviridae', 'genus': 'Tenuivirus', 'pair_rows': 38, 'active_rate': 0.02631578947368421},
    {'public_id': 'AVD-V04297', 'model_virus_id': 'virus:name:tobacco_mosaic_virus', 'display_name': 'Tobacco mosaic virus', 'family': 'Virgaviridae', 'genus': 'Tobamovirus', 'pair_rows': 1181, 'active_rate': 0.17527519051651144},
    {'public_id': 'AVD-V04298', 'model_virus_id': 'virus:name:tobacco_mosaic_virus_strain_06', 'display_name': 'Tobacco mosaic virus strain 06', 'family': 'Virgaviridae', 'genus': 'Tobamovirus', 'pair_rows': 456, 'active_rate': 0.40789473684210525},
    {'public_id': 'AVD-V04301', 'model_virus_id': 'virus:name:tobacco_mosaic_virus_strain_er', 'display_name': 'Tobacco mosaic virus strain ER', 'family': 'Virgaviridae', 'genus': 'Tobamovirus', 'pair_rows': 456, 'active_rate': 0.40789473684210525},
    {'public_id': 'AVD-V04302', 'model_virus_id': 'virus:name:tobacco_mosaic_virus_strain_hr', 'display_name': 'Tobacco mosaic virus strain HR', 'family': 'Virgaviridae', 'genus': 'Tobamovirus', 'pair_rows': 456, 'active_rate': 0.40789473684210525},
    {'public_id': 'AVD-V04306', 'model_virus_id': 'virus:name:tobacco_mosaic_virus_strain_om', 'display_name': 'Tobacco mosaic virus strain OM', 'family': 'Virgaviridae', 'genus': 'Tobamovirus', 'pair_rows': 456, 'active_rate': 0.40789473684210525},
]

PVDCDB_DATA_DIR = Path(os.environ.get(
    'DOCKING_PVDCDB_DATA', str(REPO_DIR / 'data' / 'site')))
_sim_state = {
    'lock': threading.Lock(), 'attempted': False, 'ready': False,
    'error': '', 'gen': None, 'fps': [], 'recs': [],
}


def _tools_cache_get(key):
    with _tools_cache_lock:
        item = _TOOLS_CACHE.get(key)
        if not item:
            return None
        ts, val = item
        if time.time() - ts > TOOLS_CACHE_TTL:
            _TOOLS_CACHE.pop(key, None)
            return None
        return val


def _tools_cache_put(key, val):
    with _tools_cache_lock:
        _TOOLS_CACHE[key] = (time.time(), val)
        if len(_TOOLS_CACHE) > _TOOLS_CACHE_MAX:
            for k in list(_TOOLS_CACHE)[:len(_TOOLS_CACHE) - _TOOLS_CACHE_MAX]:
                _TOOLS_CACHE.pop(k, None)


def _http_json(url, payload=None, timeout=60):
    headers = {'Accept': 'application/json',
               'User-Agent': 'PlantVirusDB-ResearchTools/1.0'}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(
        url, data=data, headers=headers,
        method='POST' if payload is not None else 'GET')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _upstream_post(path, payload, timeout=None):
    return _http_json(PVDCDB_API + path, payload,
                      timeout=timeout or TOOLS_TIMEOUT)


def _cached_upstream_post(path, payload, timeout=None):
    key = hashlib.md5((
        path + '|' + json.dumps(payload, sort_keys=True, ensure_ascii=False)
    ).encode('utf-8')).hexdigest()
    hit = _tools_cache_get(key)
    if hit is not None:
        return hit
    data = _upstream_post(path, payload, timeout=timeout)
    if isinstance(data, dict) and data.get('success', True):
        _tools_cache_put(key, data)
    return data


def _tools_err_text(exc):
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode('utf-8', errors='replace')[:300]
        except Exception:
            body = ''
        return 'upstream HTTP %s%s' % (exc.code, (': ' + body) if body else '')
    if isinstance(exc, urllib.error.URLError):
        return 'upstream unreachable: %s' % (exc.reason,)
    return (str(exc) or exc.__class__.__name__)[:300]


def _build_sim_index():
    from rdkit import Chem
    from rdkit.Chem import rdFingerprintGenerator
    meta = json.loads(
        (PVDCDB_DATA_DIR / 'pvdcdb_molecules.json').read_text(encoding='utf-8'))
    codes = meta.get('codes') or {}
    scope_codes = codes.get('scope') or {}
    type_codes = codes.get('molecule_type') or {}
    details = {}
    for f in sorted((PVDCDB_DATA_DIR / 'pvdcdb_mol_detail').glob('*.json')):
        try:
            details.update(json.loads(f.read_text(encoding='utf-8')))
        except Exception:
            continue
    gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    fps, recs = [], []
    for row in meta.get('molecules') or []:
        if len(row) < 14:
            continue
        (mid, name, scope, mtype, formula, mw, pubchem, chembl,
         vc, ar, act, tc, _has_str, pub) = row[:14]
        det = details.get(mid) or {}
        smi = det.get('smiles')
        if not smi:
            continue
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            continue
        fps.append(gen.GetFingerprint(mol))
        recs.append({
            'id': mid, 'name': name,
            'scope': scope_codes.get(scope, scope),
            'type': type_codes.get(mtype, mtype),
            'formula': formula, 'mw': mw,
            'pubchem_cid': pubchem, 'chembl_id': chembl,
            'virus_count': vc, 'activity_rows': ar, 'active_rows': act,
            'target_count': tc, 'public_id': pub, 'smiles': smi,
        })
    return gen, fps, recs


def _ensure_sim_index():
    st = _sim_state
    if st['ready']:
        return st
    if st['error']:
        raise RuntimeError(st['error'])
    with st['lock']:
        if st['ready']:
            return st
        if st['error']:
            raise RuntimeError(st['error'])
        try:
            gen, fps, recs = _build_sim_index()
        except Exception as exc:
            st['attempted'] = True
            st['error'] = _tools_err_text(exc)
            raise RuntimeError(st['error'])
        st['gen'], st['fps'], st['recs'] = gen, fps, recs
        st['attempted'] = True
        st['ready'] = True
        return st


def _mol_svg(smiles, w=160, h=110):
    try:
        from rdkit import Chem
        from rdkit.Chem.Draw import rdMolDraw2D
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return ''
        draw = rdMolDraw2D.MolDraw2DSVG(w, h)
        try:
            draw.drawOptions().addStereoAnnotation = False
        except Exception:
            pass
        draw.DrawMolecule(mol)
        draw.FinishDrawing()
        svg = draw.GetDrawingText()
        for head in ("<?xml version='1.0' encoding='iso-8859-1'?>",
                     '<?xml version="1.0" encoding="iso-8859-1"?>'):
            if svg.startswith(head):
                svg = svg[len(head):].lstrip()
        return svg
    except Exception:
        return ''


def _local_similarity(payload):
    from rdkit import Chem, DataStructs
    smiles = str(payload.get('smiles') or '').strip()
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError('Invalid SMILES string')
    st = _ensure_sim_index()
    qfp = st['gen'].GetFingerprint(mol)
    sims = DataStructs.BulkTanimotoSimilarity(qfp, st['fps'])

    def _num(v):
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            return None
        try:
            return float(s)
        except Exception:
            return None

    threshold = _num(payload.get('thresholds'))
    threshold = 0.35 if threshold is None else max(0.0, min(1.0, threshold))
    mw_lo = _num(payload.get('molecular_weight_start'))
    mw_hi = _num(payload.get('molecular_weight_end'))
    min_rows = _num(payload.get('min_activity_rows'))
    require_active = str(payload.get('require_active') or '').lower() in (
        '1', 'true', 'yes', 'on')
    min_active = _num(payload.get('min_active_rows'))
    legacy_active = _num(payload.get('active_rows'))
    if legacy_active is not None and legacy_active > 0:
        min_active = max(min_active or 0, legacy_active)
    if require_active:
        min_active = max(min_active or 0, 1)

    hits = []
    for sim, rec in zip(sims, st['recs']):
        if sim < threshold:
            continue
        mw = rec.get('mw')
        if mw_lo is not None and (mw is None or mw < mw_lo):
            continue
        if mw_hi is not None and (mw is None or mw > mw_hi):
            continue
        if min_rows is not None and (rec.get('activity_rows') or 0) < min_rows:
            continue
        if min_active is not None and (rec.get('active_rows') or 0) < min_active:
            continue
        hits.append((float(sim), rec))
    hits.sort(key=lambda x: (-x[0], x[1].get('name') or ''))

    total = len(hits)
    try:
        page = max(1, int(payload.get('current_page') or 1))
    except Exception:
        page = 1
    try:
        size = int(payload.get('page_size') or 25)
    except Exception:
        size = 25
    size = max(1, min(100, size))
    rows = []
    for sim, rec in hits[(page - 1) * size: page * size]:
        rows.append({
            'uuid': rec['id'],
            'display_name': rec['name'],
            'preferred_name': rec['name'],
            'scope': rec.get('scope') or '',
            'public_id': rec.get('public_id') or '',
            'molecule_public_id': rec['id'],
            'molecular_formula': rec.get('formula'),
            'molecular_weight': rec.get('mw'),
            'molecule_type': rec.get('type') or '',
            'molecule_class': None,
            'data_source_type': '1',
            'virus_count': str(rec.get('virus_count') or 0),
            'activity_rows': str(rec.get('activity_rows') or 0),
            'active_rows': str(rec.get('active_rows') or 0),
            'target_count': str(rec.get('target_count') or 0),
            'best_inhibition_pct': None,
            'structure_image_url': '',
            'structure_svg': _mol_svg(rec['smiles']),
            'portal_detail_url': '',
            'view_count': '0',
            'similarity_score': round(sim, 4),
            'smiles': rec['smiles'],
        })
    return {
        'success': True, 'source': 'local-rdkit',
        'msg': ['Select successfully!'],
        'data': rows, 'total_num': total,
        'current_page': page, 'page_size': size,
    }


@app.post('/api/tools/predict')
async def tools_predict(body: dict):
    smiles = str(body.get('smiles') or '').strip()
    if not smiles:
        return JSONResponse({'success': False, 'msg': 'Enter a SMILES string first.'},
                            status_code=400)
    if len(smiles) > 2000:
        return JSONResponse({'success': False, 'msg': 'SMILES string is too long.'},
                            status_code=400)
    payload = {
        'smiles': smiles,
        'virus_id': str(body.get('virus_id') or ''),
        'novel_only': bool(body.get('novel_only')),
    }
    try:
        data = await asyncio.to_thread(
            _cached_upstream_post, '/tool/predict_six_model_activity', payload)
    except Exception as exc:
        return JSONResponse({'success': False, 'msg': _tools_err_text(exc)},
                            status_code=502)
    return data


@app.post('/api/tools/similarity')
async def tools_similarity(body: dict):
    smiles = str(body.get('smiles') or '').strip()
    if not smiles:
        return JSONResponse({'success': False, 'msg': 'Enter a SMILES string first.'},
                            status_code=400)
    if len(smiles) > 2000:
        return JSONResponse({'success': False, 'msg': 'SMILES string is too long.'},
                            status_code=400)
    payload = {
        'smiles': smiles,
        'thresholds': str(body.get('thresholds') if body.get('thresholds') is not None else 0.35),
        'page_size': str(body.get('page_size') or 25),
        'current_page': str(body.get('current_page') or 1),
        'molecular_weight_start': str(body.get('molecular_weight_start') or ''),
        'molecular_weight_end': str(body.get('molecular_weight_end') or ''),
        'min_activity_rows': str(body.get('min_activity_rows') or ''),
        'min_active_rows': str(body.get('min_active_rows') or ''),
        'active_rows': str(body.get('active_rows') or ''),
        'require_active': bool(body.get('require_active')),
    }
    try:
        data = await asyncio.to_thread(_local_similarity, payload)
    except Exception as exc:
        # Fall back to the upstream similarity endpoint if the local RDKit
        # index is unavailable or the SMILES could not be parsed locally.
        upstream_payload = {
            'smiles': payload['smiles'],
            'thresholds': payload['thresholds'],
            'page_size': payload['page_size'],
            'current_page': payload['current_page'],
            'molecular_weight_start': payload['molecular_weight_start'],
            'molecular_weight_end': payload['molecular_weight_end'],
            'active_rows': payload['active_rows'],
        }
        try:
            data = await asyncio.to_thread(
                _cached_upstream_post, '/tool/similarity_search_plant',
                upstream_payload, TOOLS_TIMEOUT)
        except Exception as exc2:
            return JSONResponse(
                {'success': False,
                 'msg': _tools_err_text(exc2) or _tools_err_text(exc)},
                status_code=502)
    return data


@app.post('/api/tools/targets')
async def tools_targets(body: dict):
    keywords = str(body.get('keywords') or '').strip()
    payload = {
        'current_page': str(body.get('current_page') or 1),
        'page_size': str(body.get('page_size') or 12),
        'order': str(body.get('order') or ''),
        'order_type': body.get('order_type') or 0,
        'keywords': keywords,
        'virus_public_id': str(body.get('virus_public_id') or ''),
        'virus_source_id': str(body.get('virus_source_id') or ''),
        'structure_source': str(body.get('structure_source') or ''),
        'pdb_id': str(body.get('pdb_id') or ''),
        'alphafold_entry_id': str(body.get('alphafold_entry_id') or ''),
        'organism_tax_id': str(body.get('organism_tax_id') or ''),
        'public_id': str(body.get('public_id') or ''),
    }
    try:
        data = await asyncio.to_thread(
            _cached_upstream_post,
            '/integrated_target_structure_full/get_public_data_list', payload)
    except Exception as exc:
        return JSONResponse({'success': False, 'msg': _tools_err_text(exc)},
                            status_code=502)
    return data


def _try_prewarm_sim():
    try:
        _ensure_sim_index()
    except Exception:
        pass


@app.get('/api/tools/status')
async def tools_status():
    if (not _sim_state['ready'] and not _sim_state['attempted']
            and os.environ.get('DOCKING_TOOLS_PREWARM', '1') != '0'):
        threading.Thread(target=_try_prewarm_sim, daemon=True).start()
    return {
        'success': True,
        'online': True,
        'model': MODEL_META,
        'supported_viruses': SUPPORTED_VIRUSES,
        'similarity': {
            'ready': bool(_sim_state['ready']),
            'error': _sim_state['error'],
            'engine': 'RDKit Morgan radius 2 / 2048-bit Tanimoto (local index)',
        },
        'upstream': PVDCDB_API,
    }


def _best_labels():
    """structures_best.json: 文件名 -> (病毒种, 产物名). 覆盖全部最优模型."""
    if _best_cache['map'] is None:
        m = {}
        try:
            data = json.load(open(BEST_JSON, encoding='utf-8'))
            for sp in data.get('species', []):
                name = (sp.get('name') or '').strip()
                if name.endswith(')') and name.count(')') > name.count('('):
                    name = name[:-1].strip()
                for p in sp.get('proteins', []):
                    prod = (p.get('product') or '').strip()
                    for v in (p.get('variants') or [p]):
                        url = v.get('url') or p.get('url') or ''
                        if url:
                            m.setdefault(Path(url).name, (name, prod))
        except Exception:
            pass
        _best_cache['map'] = m
    return _best_cache['map']


def _species_labels():
    """structures_index.json: fas(模型文件名) -> (病毒种, 产物名).

    覆盖 RVPSD/Modeller 同源模型; 与 structures_index.tsv 互补, 特别是
    index 换成新格式后 pdb_ids/protein_ids 列留空的旧条目.
    """
    if _species_cache['map'] is None:
        m = {}
        try:
            data = json.load(open(SPECIES_JSON, encoding='utf-8'))
            for sp in data.get('species', []):
                name = (sp.get('name') or '').strip()
                for p in sp.get('proteins', []):
                    fas = (p.get('fas') or '').strip()
                    if fas:
                        m.setdefault(fas, (name, (p.get('product') or '').strip()))
        except Exception:
            pass
        _species_cache['map'] = m
    return _species_cache['map']


def _index_maps():
    """读 structures_index*.tsv(当前表 + 旧备份/新表) 建立四类映射.

    2026-11 结构目录把 structures_index.tsv 换成了按蛋白一行的新格式:
    pdb_ids / protein_ids 两列留空, 只剩 accession 与各 *_model 文件名列;
    只有旧备份保留了 PDB -> UniProt -> organism 的映射. 两代一起读,
    当前表优先, 备份/新表只补空缺.
    """
    if _index_cache['maps'] is not None:
        return _index_cache['maps']
    by_pdb, by_acc, by_prot, by_stem = {}, {}, {}, {}
    paths = sorted(STRUCT_DIR.glob('structures_index*.tsv*'))
    paths.sort(key=lambda p: (p.name != 'structures_index.tsv', p.name))
    for path in paths:
        try:
            fh = open(path, encoding='utf-8')
        except OSError:
            continue
        with fh:
            for r in csv.DictReader(fh, delimiter='\t'):
                entry = (r.get('entry') or '').strip()
                org = (r.get('organism') or '').strip()
                if not org:
                    continue
                for pid in re.split(r'[;,]', r.get('pdb_ids') or ''):
                    pid = pid.strip().upper()
                    if pid:
                        by_pdb.setdefault(pid, (entry, org))
                acc = (r.get('accession') or '').strip()
                if acc:
                    by_acc.setdefault(acc, (entry, org))
                for pid in re.split(r'[;,]', r.get('protein_ids') or ''):
                    pid = pid.strip()
                    if pid:
                        by_prot.setdefault(pid, (entry, org))
                for col in ('afdb_model', 'rvpsd_model', 'selffold_model', 'af3_model'):
                    fn = (r.get(col) or '').strip()
                    if not fn:
                        continue
                    base = Path(fn).name
                    for key in (fn, base, Path(base).stem):
                        by_stem.setdefault(key, (entry, org))
    _index_cache['maps'] = (by_pdb, by_acc, by_prot, by_stem)
    return _index_cache['maps']


def _protein_names():
    """protein_names.tsv: PDB / UniProt -> 通俗蛋白名(如 Capsid protein)."""
    if _protname_cache['map'] is None:
        by_pdb, by_acc = {}, {}
        try:
            for r in csv.DictReader(open(PROTEIN_NAMES, encoding='utf-8'), delimiter='\t'):
                name = (r.get('protein_name') or '').strip()
                if not name:
                    continue
                pid = (r.get('pdb_id') or '').strip().upper()
                if pid:
                    by_pdb.setdefault(pid, name)
                acc = (r.get('uniprot') or '').strip()
                if acc:
                    by_acc.setdefault(acc, name)
        except OSError:
            pass
        _protname_cache['map'] = (by_pdb, by_acc)
    return _protname_cache['map']


_ORG_RE = re.compile(
    r"_(?:entity_src_gen\.pdbx_gene_src_scientific_name"
    r"|entity_src_nat\.pdbx_organism_scientific"
    r"|ma_target_ref_db_details\.organism_scientific)\s+'?([^'\r\n]+)")
_DESC_RE = re.compile(r"_entity\.pdbx_description\s+'?([^'\r\n]+)")


def _structure_meta(path):
    """从 mmCIF 头部取 (物种名, 蛋白描述); 实验 PDB / AlphaFold 的兜底."""
    key = str(path)
    if key in _struct_meta_cache:
        return _struct_meta_cache[key]
    org, desc = '', ''
    try:
        with open(path, encoding='utf-8', errors='ignore') as fh:
            head = fh.read(300000)
        m = _ORG_RE.search(head)
        if m:
            org = m.group(1).strip().strip("'").strip()
        m = _DESC_RE.search(head)
        if m:
            desc = m.group(1).strip().strip("'").strip()
    except OSError:
        pass
    _struct_meta_cache[key] = (org, desc)
    return _struct_meta_cache[key]


def _clean_desc(desc, organism):
    """mmCIF 蛋白描述清洗: 去 ECO 标签/下划线, 去开头的病毒名."""
    s = re.sub(r'\{ECO:[^}]*\}', '', desc or '').replace('_', ' ').strip(' ,;')
    low = s.lower()
    if not s or low in ('?', 'null', 'n/a') or 'formula weight' in low or low.startswith('entity.'):
        return ''
    base = re.split(r'[\(\[]', organism or '')[0].strip()
    if base and s.lower().startswith(base.lower()):
        s = s[len(base):].strip(' -,;')
    return s[:160]


def _clean_product(prod, ident):
    p = (prod or '').strip()
    if p.lower().startswith('pdb '):
        return ''
    if p and p.split('_')[0].upper() == (ident or '').upper():
        return ''
    p = re.sub(r'\s*\[Cleaved.*$', '', p).strip()
    if len(p) > 120:
        p = p[:117].rstrip() + '…'
    return p


def _build_receptor_catalog():
    """扫描三个结构目录, 合并 index / 物种表 / CIF 头部标注受体."""
    by_pdb, by_acc, by_prot, by_stem = _index_maps()
    pdb_name, acc_name = _protein_names()
    best = _best_labels()
    species = _species_labels()
    out = []
    pdb_dir = STRUCT_DIR / 'structures_pdb'
    if pdb_dir.exists():
        for f in sorted(pdb_dir.glob('*.cif')) + sorted(pdb_dir.glob('*.pdb')):
            pid = f.stem.upper()
            entry, idx_org = by_pdb.get(pid, ('', ''))
            org, prod = best.get(f.name, ('', ''))
            if not org:
                org, prod = species.get(f.name, ('', ''))
            org = org or idx_org
            prod = prod or pdb_name.get(pid, '')
            if not org or not prod:
                cif_org, cif_desc = _structure_meta(f)
                org = org or cif_org
                prod = prod or _clean_desc(cif_desc, org)
            out.append(dict(id=pid, source='pdb', file=f.name, display_id=pid,
                            product=_clean_product(prod, pid),
                            label=(org or '未注释') + ' · ' + pid,
                            organism=org, entry=entry))
    af_dir = STRUCT_DIR / 'structures_alphafold'
    if af_dir.exists():
        for f in sorted(af_dir.glob('*.cif')):
            acc = f.name.replace('AF-', '').split('-')[0]
            entry, idx_org = by_acc.get(acc, ('', ''))
            org, prod = best.get(f.name, ('', ''))
            if not org:
                org, prod = species.get(f.name, ('', ''))
            org = org or idx_org
            prod = prod or acc_name.get(acc, '')
            if not org or not prod:
                cif_org, cif_desc = _structure_meta(f)
                org = org or cif_org
                prod = prod or _clean_desc(cif_desc, org)
            out.append(dict(id=acc, source='afdb', file=f.name, display_id=acc,
                            product=_clean_product(prod, acc),
                            label=(org or '未注释') + ' · AFDB ' + acc,
                            organism=org, entry=entry))
    hom_dir = STRUCT_DIR / 'structures_homology'
    if hom_dir.exists():
        for f in sorted(hom_dir.glob('*.pdb')):
            mt = re.match(r'^.+?_prot_([^_]+)_\d+\.pdb$', f.name)
            disp = mt.group(1) if mt else f.stem
            org, prod = best.get(f.name, ('', ''))
            if not org:
                org, prod = species.get(f.stem, ('', ''))
            if not org:
                org, prod = species.get(f.name, ('', ''))
            entry = ''
            if not org:
                entry, org = by_stem.get(f.name, ('', ''))
            if not org:
                entry, org = by_stem.get(f.stem, ('', ''))
            if not org:
                entry, org = by_prot.get(disp, ('', ''))
            out.append(dict(id=f.stem, source='homology', file=f.name, display_id=disp,
                            product=_clean_product(prod, disp),
                            label=(org or '未注释') + ' · 同源模型 ' + disp,
                            organism=org, entry=entry))
    return out


def _build_ligand_catalog():
    import json as _json
    if not CHEM_JSON.exists():
        return []
    chem = _json.load(open(CHEM_JSON, encoding='utf-8')).get('compounds', {})
    out = []
    for name, info in chem.items():
        if info.get('status') != 'ok' or not info.get('smiles'):
            continue
        out.append(dict(name=name, cid=info.get('pubchem_cid') or '',
                        smiles=info['smiles'], mw=info.get('mw') or 0,
                        formula=info.get('formula') or ''))
    out.sort(key=lambda x: x['name'].lower())
    return out


def _catalog(kind):
    if _catalog_cache[kind] is None:
        _catalog_cache[kind] = _build_receptor_catalog() if kind == 'receptors' else _build_ligand_catalog()
    return _catalog_cache[kind]


@app.get('/api/catalog/receptors')
async def catalog_receptors(q: str = '', source: str = '', limit: int = 40):
    items = _catalog('receptors')
    q = q.strip().lower()
    if source in ('pdb', 'afdb', 'homology'):
        items = [x for x in items if x['source'] == source]
    if q:
        items = [x for x in items
                 if q in x['id'].lower() or q in x.get('display_id', '').lower()
                 or q in x['organism'].lower() or q in x['entry'].lower()
                 or q in x.get('product', '').lower()]
    return dict(total=len(items), items=items[:max(1, min(limit, 100))])


@app.get('/api/catalog/ligands')
async def catalog_ligands(q: str = '', limit: int = 40):
    items = _catalog('ligands')
    q = q.strip().lower()
    if q:
        items = [x for x in items
                 if q in x['name'].lower() or q in str(x['cid']) or q in x['formula'].lower()]
    return dict(total=len(items), items=items[:max(1, min(limit, 100))])


@app.get('/api/receptor_file')
async def receptor_file(src: str, id: str):
    items = _catalog('receptors')
    hit = next((x for x in items if x['source'] == src and x['id'] == id), None)
    if not hit:
        return JSONResponse({'error': '结构不存在'}, status_code=404)
    p = STRUCT_DIR / ('structures_pdb' if src == 'pdb' else
                      'structures_alphafold' if src == 'afdb' else 'structures_homology') / hit['file']
    if not p.exists():
        return JSONResponse({'error': '文件不存在'}, status_code=404)
    return FileResponse(str(p), filename=hit['file'])

@app.post('/api/batch_chart')
async def batch_chart(body: dict, request: Request):
    """批量任务 Top 分数条形图(服务端 matplotlib 生成, 按 job 组合缓存)."""
    ids = [x for x in body.get('job_ids', [])
           if x in _jobs and _can_read_job(request, _jobs[x])]
    labels, values = [], []
    for jid in ids:
        j = _jobs[jid]
        if j.get('scores'):
            lig = (j.get('ligand') or jid).rsplit('.', 1)[0]
            labels.append(lig[:24])
            values.append(float(j['scores'][0]['affinity']))
    if not labels:
        return JSONResponse({'error': '没有可用分数(任务未完成或已清理)'}, status_code=400)
    key = hashlib.md5('|'.join(ids).encode()).hexdigest()[:10]
    out = JOBS / ('_batch_%s.png' % key)
    if not out.exists():
        try:
            import matplotlib
            matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(figsize=(max(4.2, 0.75 * len(labels) + 2.4), 3.4), dpi=160)
            colors = ['#c0392b' if v <= -6 else '#e67e22' if v <= -5 else '#95a5a6' for v in values]
            ax.barh(labels, values, color=colors)
            ax.invert_yaxis()
            ax.axvline(-6, ls=':', color='#c0392b', lw=1)
            ax.set_xlabel('Vina affinity (kcal/mol)')
            ax.set_title('Batch docking scores')
            fig.tight_layout()
            fig.savefig(out)
            plt.close(fig)
        except Exception as e:
            return JSONResponse({'error': '图表生成失败: ' + str(e)[:300]}, status_code=500)
    return FileResponse(str(out), media_type='image/png', filename='batch_scores.png')

@app.get('/api/health')
async def health():
    running = sum(1 for j in _jobs.values() if j.get('status') == 'running')
    return dict(ok=True, vina=Path(VINA).exists(), jobs=len(_jobs),
                queued=len(_pending), running=running, time=_now())


@app.get('/whoami')
async def whoami(request: Request):
    user = _sso_user(request)
    return {"logged_in": bool(user),
            "uid": (user or {}).get('uid'),
            "email": (user or {}).get('email') or ""}

def _load_history():
    """服务重启后恢复磁盘上仍保留的任务(结果可继续下载/后处理)."""
    if not JOBS.exists():
        return
    for entry in sorted(JOBS.iterdir()):
        if not entry.is_dir():
            continue
        if (entry / 'result.json').exists():
            candidates = [entry]
        else:
            try:
                candidates = [d for d in entry.iterdir()
                              if d.is_dir() and (d / 'result.json').exists()]
            except OSError:
                continue
        for d in candidates:
            rj = d / 'result.json'
            try:
                j = json.loads(rj.read_text(encoding='utf-8'))
                sj = d / 'steps.json'
                j['steps'] = json.loads(sj.read_text(encoding='utf-8')) if sj.exists() else []
                j.setdefault('id', d.name)
                j.setdefault('kind', 'dock')
                if j.get('status') not in ('done', 'failed', 'cancelled'):
                    # Job was queued/running when the service stopped/restarted:
                    # never report it as done; mark it interrupted with a clear reason.
                    old_status = j.get('status') or 'running'
                    j['status'] = 'failed'
                    j['error'] = ('服务重启或停止导致任务中断（原状态: %s），请重新提交'
                                  % old_status)
                    j['finished'] = j.get('finished') or rj.stat().st_mtime or time.time()
                    try:
                        rj.write_text(json.dumps(
                            {k: v for k, v in j.items() if k != 'steps'}, ensure_ascii=False),
                            encoding='utf-8')
                    except Exception:
                        pass
                finished = j.get('finished') or j.get('created') or 0
                if finished and time.time() - float(finished) > JOB_TTL:
                    shutil.rmtree(d, ignore_errors=True)
                    if d.parent != JOBS:
                        try:
                            if not any(d.parent.iterdir()):
                                d.parent.rmdir()
                        except OSError:
                            pass
                    continue
                # 2026-12-07: homology moved to structure-api. Ignore any old
                # homology job dirs still lying under /opt/docking/jobs.
                if j.get('kind') == 'homology' or 'homology' in j:
                    continue
                _jobs[d.name] = j
            except Exception:
                continue

_load_history()
threading.Thread(target=_worker, daemon=True).start()
