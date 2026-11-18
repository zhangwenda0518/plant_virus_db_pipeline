#!/usr/bin/env python3
"""在线对接服务(iDock 式上传 → 对接 → 结果): FastAPI + obabel + Vina CLI.

部署: /opt/docking/app.py
运行: /opt/miniconda3/envs/dock/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8700
"""
import hashlib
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
    jid = uuid.uuid4().hex[:10]
    d = JOBS / jid
    d.mkdir(parents=True, exist_ok=True)
    ok, err = _norm_receptor(rdata, d)
    if not ok:
        return JSONResponse({'error': err}, status_code=400)
    lpath, err = _norm_ligand(ldata, ligand.filename or 'ligand.sdf', d, 'ligand')
    if lpath is None:
        return JSONResponse({'error': err}, status_code=400)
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

    jobs = []
    for label, ldata in items:
        jid = uuid.uuid4().hex[:10]
        d = JOBS / jid
        d.mkdir(parents=True, exist_ok=True)
        (d / 'receptor.pdb').write_bytes(rec_pdb)
        (d / 'ligand.sdf').write_bytes(ldata)
        job = dict(id=jid, status='queued', created=time.time(), steps=[],
                   scores=[], files={}, box=None, error='',
                   receptor=receptor.filename, ligand=label + '.sdf')
        with _lock:
            _jobs[jid] = job
            _pending.append(jid)
        jobs.append({'label': label, 'job_id': jid})
    _wake.set()
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return {'count': len(jobs), 'jobs': jobs}


REPO_DIR = Path('/opt/plant_virus_db/plant_virus_db_pipeline')
STRUCT_DIR = REPO_DIR / '15.uniprot_plant_virus_structures'
CHEM_JSON = REPO_DIR / 'docs' / 'data' / 'compound_chem.json'

_catalog_cache = {'receptors': None, 'ligands': None}


def _build_receptor_catalog():
    """扫描三个结构目录 + structures_index.tsv, 生成可选受体目录."""
    import csv as _csv
    idx_path = STRUCT_DIR / 'structures_index.tsv'
    by_pdb, by_acc, by_prot = {}, {}, {}
    if idx_path.exists():
        for r in _csv.DictReader(open(idx_path, encoding='utf-8'), delimiter='	'):
            org = (r.get('organism') or '').strip()
            entry = (r.get('entry') or '').strip()
            for p in [x.strip() for x in (r.get('pdb_ids') or '').split(',') if x.strip()]:
                by_pdb[p.upper()] = (entry, org)
            acc = (r.get('accession') or '').strip()
            if acc:
                by_acc[acc] = (entry, org)
            for pid in [x.strip() for x in (r.get('protein_ids') or '').split(',') if x.strip()]:
                by_prot[pid] = (entry, org)
    out = []
    pdb_dir = STRUCT_DIR / 'structures_pdb'
    if pdb_dir.exists():
        for f in sorted(pdb_dir.glob('*.cif')) + sorted(pdb_dir.glob('*.pdb')):
            pid = f.stem.upper()
            entry, org = by_pdb.get(pid, ('', ''))
            out.append(dict(id=pid, source='pdb', file=f.name,
                            label=(org or 'unannotated') + ' · ' + pid,
                            organism=org, entry=entry))
    af_dir = STRUCT_DIR / 'structures_alphafold'
    if af_dir.exists():
        for f in sorted(af_dir.glob('*.cif')):
            acc = f.name.replace('AF-', '').split('-')[0]
            entry, org = by_acc.get(acc, ('', ''))
            out.append(dict(id=acc, source='afdb', file=f.name,
                            label=(org or 'unannotated') + ' · AFDB ' + acc,
                            organism=org, entry=entry))
    hom_dir = STRUCT_DIR / 'structures_homology'
    if hom_dir.exists():
        for f in sorted(hom_dir.glob('*.pdb')):
            pid = f.name.split('_1.')[0]
            entry, org = by_prot.get(pid, ('', ''))
            out.append(dict(id=pid, source='homology', file=f.name,
                            label=(org or 'unannotated') + ' · 同源模型',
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
                 if q in x['id'].lower() or q in x['organism'].lower() or q in x['entry'].lower()]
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
async def batch_chart(body: dict):
    """批量任务 Top 分数条形图(服务端 matplotlib 生成, 按 job 组合缓存)."""
    ids = [x for x in body.get('job_ids', []) if x in _jobs]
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
