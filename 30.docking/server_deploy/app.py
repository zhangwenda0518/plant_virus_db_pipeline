#!/usr/bin/env python3
"""在线对接服务(iDock 式上传 → 对接 → 结果): FastAPI + obabel + Vina CLI.

部署: /opt/docking/app.py
运行: /opt/miniconda3/envs/dock/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8700
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse

ROOT = Path('/opt/docking')
JOBS = ROOT / 'jobs'
VINA = str(ROOT / 'bin' / 'vina')
OBABEL = '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/bin/obabel'
BABEL_DATA = '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/share/openbabel/3.1.0'
MAX_BYTES = 20 * 1024 * 1024
JOB_TIMEOUT = 900
MAX_KEEP = 30

app = FastAPI(title='Plant Virus DB - Online Docking')

_lock = threading.Lock()
_jobs = {}
_pending = []
_wake = threading.Event()

def _now():
    return time.strftime('%Y-%m-%d %H:%M:%S')

BABEL_LIB = '/opt/miniconda3/envs/dock/lib/python3.11/site-packages/openbabel/lib/openbabel/3.1.0'

def _env():
    e = os.environ.copy()
    e['BABEL_DATADIR'] = BABEL_DATA
    e['BABEL_LIBDIR'] = BABEL_LIB
    return e

def _run(cmd, cwd, timeout=300):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       errors='replace', timeout=timeout, env=_env())
    return r.returncode, (r.stdout or '') + (r.stderr or '')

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

def _dock(job):
    d = JOBS / job['id']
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
           '--out', str(d / 'poses.pdbqt')]
    rc, out = _run(cmd, d, JOB_TIMEOUT)
    (d / 'vina.log').write_text(out, encoding='utf-8', errors='replace')
    if rc != 0 or not (d / 'poses.pdbqt').exists():
        raise RuntimeError('Vina 对接失败: ' + out[-800:])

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
        try:
            _dock(job)
            job['status'] = 'done'
        except subprocess.TimeoutExpired:
            job['status'] = 'failed'
            job['error'] = '对接超时(>%ds)' % JOB_TIMEOUT
        except Exception as e:
            job['status'] = 'failed'
            job['error'] = str(e)[:600]
        job['finished'] = time.time()
        try:
            (JOBS / jid / 'result.json').write_text(
                json.dumps({k: v for k, v in job.items() if k != 'steps'}, ensure_ascii=False),
                encoding='utf-8')
            (JOBS / jid / 'steps.json').write_text(
                json.dumps(job.get('steps', []), ensure_ascii=False), encoding='utf-8')
        except Exception:
            pass
        _trim()
        _wake.set()

def _trim():
    with _lock:
        done = sorted([j for j in _jobs.values() if j['status'] in ('done', 'failed', 'cancelled')],
                      key=lambda x: x.get('finished') or 0)
        while len(_jobs) > MAX_KEEP and done:
            old = done.pop(0)
            _jobs.pop(old['id'], None)
            shutil.rmtree(JOBS / old['id'], ignore_errors=True)

@app.post('/api/dock')
async def dock(receptor: UploadFile = File(...), ligand: UploadFile = File(...)):
    rdata = await receptor.read()
    ldata = await ligand.read()
    if len(rdata) > MAX_BYTES or len(ldata) > MAX_BYTES:
        return JSONResponse({'error': '文件超过 20MB 上限'}, status_code=400)
    rtext = rdata.decode('utf-8', errors='replace')
    if not any(l.startswith(('ATOM', 'HETATM')) for l in rtext.splitlines()):
        return JSONResponse({'error': '受体文件不含 ATOM/HETATM 记录，请上传 PDB'}, status_code=400)
    ltext = ldata.decode('utf-8', errors='replace')
    if 'V2000' not in ltext[:2000] and 'V3000' not in ltext[:2000] and '$$$$' not in ltext:
        return JSONResponse({'error': '配体文件不是 SDF(MOL) 格式'}, status_code=400)

    jid = uuid.uuid4().hex[:10]
    d = JOBS / jid
    d.mkdir(parents=True, exist_ok=True)
    (d / 'receptor.pdb').write_bytes(rdata)
    (d / 'ligand.sdf').write_bytes(ldata)
    job = dict(id=jid, status='queued', created=time.time(), steps=[],
               scores=[], files={}, box=None, error='',
               receptor=receptor.filename, ligand=ligand.filename)
    with _lock:
        _jobs[jid] = job
        _pending.append(jid)
    _wake.set()
    return {'job_id': jid, 'queue_position': _pos(jid)}

def _pos(jid):
    with _lock:
        if jid in _pending:
            return _pending.index(jid) + 1
    return 0

@app.get('/api/job/{jid}')
async def job_status(jid: str):
    j = _jobs.get(jid)
    if not j:
        return JSONResponse({'error': 'job not found'}, status_code=404)
    return dict(id=j['id'], status=j['status'], steps=j['steps'], scores=j['scores'],
                box=j['box'], files=j['files'], error=j['error'],
                queue_position=_pos(jid),
                elapsed=round((j.get('finished') or time.time()) - j.get('started', j['created']), 1),
                receptor=j.get('receptor'), ligand=j.get('ligand'))

def _ensure_complex(jid):
    """后处理: 受体 + Top pose 合成复合物 PDB(配体为 HETATM/LIG), 缓存."""
    d = JOBS / jid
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
    d = JOBS / jid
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

@app.get('/api/job/{jid}/{fname}')
async def job_file(jid: str, fname: str):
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
    allowed = {'poses.sdf', 'receptor.pdb', 'vina.log', 'ligand.sdf', 'poses.pdbqt'}
    if fname not in allowed:
        return JSONResponse({'error': 'not allowed'}, status_code=403)
    p = JOBS / jid / fname
    if not p.exists():
        return JSONResponse({'error': 'no such file'}, status_code=404)
    return FileResponse(str(p), filename=fname)

@app.post('/api/dock_batch')
async def dock_batch(receptor: UploadFile = File(...), ligands: list[UploadFile] = File(...)):
    """一个受体 + 多个配体(可多文件/多记录 SDF, 总计 ≤10), 各自排队出分."""
    rdata = await receptor.read()
    if len(rdata) > MAX_BYTES:
        return JSONResponse({'error': '受体文件超过 20MB 上限'}, status_code=400)
    rtext = rdata.decode('utf-8', errors='replace')
    if not any(l.startswith(('ATOM', 'HETATM')) for l in rtext.splitlines()):
        return JSONResponse({'error': '受体文件不含 ATOM/HETATM 记录，请上传 PDB'}, status_code=400)

    items = []
    for f in ligands:
        data = await f.read()
        if len(data) > MAX_BYTES:
            continue
        txt = data.decode('utf-8', errors='replace')
        if 'V2000' not in txt[:2000] and 'V3000' not in txt[:2000] and '$$$$' not in txt:
            continue
        parts = _split_sdf(txt, max_n=10)
        stem = (f.filename or 'ligand').rsplit('.', 1)[0]
        for i, part in enumerate(parts, 1):
            label = stem if len(parts) == 1 else '%s_%d' % (stem, i)
            items.append((label, part.encode('utf-8')))
    if not items:
        return JSONResponse({'error': '未找到可用配体（需 SDF/MOL 格式）'}, status_code=400)
    if len(items) > 10:
        items = items[:10]

    jobs = []
    for label, ldata in items:
        jid = uuid.uuid4().hex[:10]
        d = JOBS / jid
        d.mkdir(parents=True, exist_ok=True)
        (d / 'receptor.pdb').write_bytes(rdata)
        (d / 'ligand.sdf').write_bytes(ldata)
        job = dict(id=jid, status='queued', created=time.time(), steps=[],
                   scores=[], files={}, box=None, error='',
                   receptor=receptor.filename, ligand=label + '.sdf')
        with _lock:
            _jobs[jid] = job
            _pending.append(jid)
        jobs.append({'label': label, 'job_id': jid})
    _wake.set()
    return {'count': len(jobs), 'jobs': jobs}


@app.get('/api/health')
async def health():
    return dict(ok=True, vina=Path(VINA).exists(), jobs=len(_jobs),
                queued=len(_pending), time=_now())

def _load_history():
    """服务重启后恢复磁盘上仍保留的任务(结果可继续下载/后处理)."""
    if not JOBS.exists():
        return
    for d in sorted(JOBS.iterdir()):
        if not d.is_dir():
            continue
        rj = d / 'result.json'
        if not rj.exists():
            continue
        try:
            j = json.loads(rj.read_text(encoding='utf-8'))
            sj = d / 'steps.json'
            j['steps'] = json.loads(sj.read_text(encoding='utf-8')) if sj.exists() else []
            j.setdefault('id', d.name)
            if j.get('status') not in ('done', 'failed', 'cancelled'):
                j['status'] = 'done'
            _jobs[d.name] = j
        except Exception:
            continue

_load_history()
threading.Thread(target=_worker, daemon=True).start()
