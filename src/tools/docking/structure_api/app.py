#!/usr/bin/env python3
"""Plant Virus DB — Structure Prediction API (protein homology modeling).

Standalone service, split out of docking-api:
    amino-acid sequence -> RCSB template search -> MODELLER -> DOPE -> model.pdb

Deployment
----------
/opt/structure/app.py                 this file
/opt/structure/homology_model.py      MODELLER subprocess
/opt/structure/jobs/                  per-owner job dirs
systemd: structure-api.service        uvicorn 127.0.0.1:8701
nginx:   /structure-api/              -> 127.0.0.1:8701/
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

sys.path.insert(0, '/opt/plant_virus_db')
import pvdb_sso  # noqa: E402
try:
    import pvdb_jobs  # noqa: E402
except Exception:  # pragma: no cover - Task Center is optional
    pvdb_jobs = None

ROOT = Path(os.environ.get('STRUCTURE_ROOT', '/opt/structure'))
JOBS = ROOT / 'jobs'
MODELLER_PY = os.environ.get('MODELLER_PY', '/opt/miniconda3/envs/modeller/bin/python')
HOMOLOGY_MODEL = str(ROOT / 'homology_model.py')

MIN_AA = 30
MAX_AA = 3000
JOB_TIMEOUT = int(os.environ.get('STRUCTURE_JOB_TIMEOUT', '1800'))
MAX_TEMPLATE_BYTES = 80 * 1024 * 1024
JOB_TTL = int(os.environ.get('STRUCTURE_JOB_TTL_SEC', str(3 * 86400)))
MAX_KEEP = int(os.environ.get('STRUCTURE_MAX_KEEP', '300'))
SSO_QUOTA_DB = str(JOBS / '_sso.sqlite')
SSO_DAILY_JOBS = int(os.environ.get('PVDB_STRUCTURE_DAILY_JOBS', '20'))

_AA = set('ACDEFGHIKLMNPQRSTVWY')
_DNA = set('ACGTUN')

_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_pending: list[str] = []
_wake = threading.Event()


# ── identity / ownership ────────────────────────────────────────────────────
def _sso_user(request: Request):
    try:
        return pvdb_sso.current_user(request)
    except Exception:
        return None


def _sso_uid(request: Request) -> str:
    user = _sso_user(request)
    return (user or {}).get('uid') or ''


def _owner(request: Request) -> str:
    uid = _sso_uid(request)
    if uid:
        return uid
    try:
        return request.cookies.get(pvdb_sso.GUEST_COOKIE) or ''
    except Exception:
        return ''


def _can_read_job(request: Request, job: dict) -> bool:
    if not job:
        return False
    return pvdb_sso.can_access_job(
        request, job.get('owner') or '', job.get('user_id') or '')


def _owner_component(owner: str) -> str:
    try:
        return pvdb_sso.owner_dir_name(owner)
    except Exception:
        safe = re.sub(r'[^A-Za-z0-9._-]', '_', (owner or '').strip())
        return safe or '_anonymous'


def _job_dir(job_id: str, owner: str = '') -> Path:
    if owner:
        return JOBS / _owner_component(owner) / job_id
    return JOBS / job_id


def _job_dir_for(job: dict) -> Path:
    return _job_dir(job['id'], job.get('owner') or '')


def _find_job_dir(job_id: str) -> Path | None:
    if not re.fullmatch(r'[0-9a-f]{10}', job_id or ''):
        return None
    direct = JOBS / job_id
    if direct.is_dir():
        return direct
    for p in JOBS.glob('*/' + job_id):
        if p.is_dir():
            return p
    return None


def _resolve_job_dir(job_id: str) -> Path:
    p = _find_job_dir(job_id)
    return p if p else JOBS / job_id


# ── small helpers ───────────────────────────────────────────────────────────
def _now() -> str:
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return default


def _write_json(path: Path, value) -> None:
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)


def _clean_sequence(raw: str) -> str:
    s = ''.join((raw or '').split())
    s = re.sub(r'[^A-Za-z]', '', s)
    return s.upper()


def _env() -> dict:
    return os.environ.copy()


def _pos(job_id: str) -> int:
    with _lock:
        try:
            return _pending.index(job_id) + 1
        except ValueError:
            return 0


# ── disk persistence / restart recovery ─────────────────────────────────────
def _iter_job_dirs():
    if not JOBS.is_dir():
        return
    for p in JOBS.iterdir():
        if not p.is_dir() or p.name.startswith('_'):
            continue
        if (p / 'target.json').exists() or (p / 'result.json').exists():
            yield p
            continue
        for q in p.iterdir():
            if q.is_dir() and ((q / 'target.json').exists() or (q / 'result.json').exists()):
                yield q


def _job_from_dir(jid: str, d: Path) -> dict | None:
    result = _read_json(d / 'result.json', None)
    if not isinstance(result, dict):
        return None
    if result.get('kind') != 'homology' and 'homology' not in result:
        return None
    target = _read_json(d / 'target.json', {}) or {}
    job = dict(result)
    job['id'] = jid
    job.setdefault('kind', 'homology')
    job.setdefault('receptor', (target.get('name') or 'target') + ' (同源建模)')
    job['length'] = job.get('length') or target.get('length')
    job['steps'] = _read_json(d / 'steps.json', []) or job.get('steps') or []
    job.setdefault('files', {})
    if job.get('status') in ('queued', 'running'):
        job['status'] = 'failed'
        job['error'] = '服务重启，任务中断，请重新提交'
    return job


def _load_job(job_id: str) -> dict | None:
    cached = _jobs.get(job_id)
    if cached:
        return cached
    d = _find_job_dir(job_id)
    if not d:
        return None
    job = _job_from_dir(job_id, d)
    if job:
        _jobs.setdefault(job_id, job)
    return job


def _load_existing() -> None:
    for d in _iter_job_dirs():
        jid = d.name
        if not re.fullmatch(r'[0-9a-f]{10}', jid):
            continue
        job = _job_from_dir(jid, d)
        if job:
            _jobs[jid] = job


def _persist(job: dict) -> None:
    d = _job_dir_for(job)
    d.mkdir(parents=True, exist_ok=True)
    _write_json(d / 'result.json', {k: v for k, v in job.items() if k != 'steps'})
    _write_json(d / 'steps.json', job.get('steps', []))


def _step(job: dict, msg: str) -> None:
    job.setdefault('steps', []).append('%s  %s' % (_now(), msg))
    try:
        _write_json(_job_dir_for(job) / 'steps.json', job['steps'])
    except Exception:
        pass


# ── Task Center registry (optional) ─────────────────────────────────────────
def _register_job(request: Request, job: dict) -> None:
    if pvdb_jobs is None:
        return
    try:
        pvdb_jobs.register_job(
            'structure', job['id'], owner=_owner(request), user_uid=_sso_uid(request),
            title='homology · ' + (job.get('receptor') or job['id']),
            status=job.get('status') or 'queued',
            message=job.get('error') or '', url='/virus-structure/?job=%s#protein' % job['id'],
            public=False, meta={'kind': 'homology', 'length': job.get('length')})
    except Exception:
        pass


def _update_job(job: dict) -> None:
    if pvdb_jobs is None:
        return
    try:
        pvdb_jobs.update_job('structure', job['id'], status=job.get('status'),
                             message=job.get('error') or '')
    except Exception:
        pass


def _quota_gate(request: Request):
    user = _sso_user(request)
    if not user:
        return None
    ok, used = pvdb_sso.quota_consume(
        SSO_QUOTA_DB, 'structure', user['uid'], SSO_DAILY_JOBS)
    if not ok:
        return JSONResponse(
            {'error': 'daily structure job limit reached for this account',
             'used': used, 'limit': SSO_DAILY_JOBS}, status_code=429)
    return None


# ── RCSB template search ────────────────────────────────────────────────────
def _rcsb_search(seq: str) -> list[dict]:
    def _query(cut: float):
        body = {
            'query': {'type': 'terminal', 'service': 'sequence', 'parameters': {
                'evalue_cutoff': 0.1, 'identity_cutoff': cut,
                'sequence_type': 'protein', 'value': seq}},
            'request_options': {'paginate': {'start': 0, 'rows': 10},
                                'results_content_type': ['experimental'],
                                'scoring_strategy': 'sequence',
                                'results_verbosity': 'verbose'},
            'return_type': 'polymer_entity',
        }
        req = urllib.request.Request(
            'https://search.rcsb.org/rcsbsearch/v2/query',
            data=json.dumps(body).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=45) as r:
            return json.load(r)

    try:
        data = _query(0.3)
    except Exception:
        data = _query(0.2)

    hits = []
    for h in data.get('result_set', []):
        ident = None
        for svc in h.get('services', []) or []:
            for node in svc.get('nodes', []) or []:
                for mc in node.get('match_context', []) or []:
                    v = mc.get('sequence_identity')
                    if v is not None and (ident is None or v > ident):
                        ident = v
        pdb, _, ent = h['identifier'].partition('_')
        hits.append(dict(pdb=pdb.upper(), entity=ent or '1', identity=ident))
    return hits


# ── MODELLER job ────────────────────────────────────────────────────────────
def _homology(job: dict) -> dict:
    d = _job_dir_for(job)
    seq = (d / 'seq.fa').read_text(encoding='utf-8').split('\n', 1)[1].replace('\n', '')

    _step(job, 'RCSB 序列搜索模板 (%d aa)' % len(seq))
    try:
        hits = _rcsb_search(seq)
    except Exception as e:
        raise RuntimeError('RCSB 检索失败: %s' % str(e)[:200])
    if not hits:
        raise RuntimeError('PDB 中未找到一致性 >= 20% 的同源模板')
    _step(job, '命中 %d 个候选，逐个尝试' % len(hits))

    errors = []
    for hit in hits[:3]:
        pdb_id, entity = hit['pdb'], hit['entity']
        _step(job, '下载模板 %s (entity %s)' % (pdb_id, entity))
        cif = d / 'template.cif'
        try:
            req = urllib.request.Request(
                'https://files.rcsb.org/download/%s.cif' % pdb_id,
                headers={'User-Agent': 'pvdb-structure/1.0'})
            with urllib.request.urlopen(req, timeout=120) as r, open(cif, 'wb') as f:
                clen = int(r.headers.get('Content-Length') or 0)
                if clen > MAX_TEMPLATE_BYTES:
                    raise RuntimeError('模板文件过大 (%.0f MB)' % (clen / 1e6))
                f.write(r.read())
        except Exception as e:
            errors.append('%s: %s' % (pdb_id, str(e)[:120]))
            continue

        _step(job, 'MODELLER 建模 (模板 %s)' % pdb_id)
        try:
            proc = subprocess.run(
                [MODELLER_PY, HOMOLOGY_MODEL, str(d), entity],
                capture_output=True, text=True, errors='replace',
                timeout=JOB_TIMEOUT, env=_env())
            log = (proc.stdout or '') + (proc.stderr or '')
            (d / 'homology.log').write_text(log[-60000:], encoding='utf-8', errors='replace')
            if proc.returncode != 0 or not (d / 'model.pdb').exists():
                raise RuntimeError(log[-400:])
        except subprocess.TimeoutExpired:
            errors.append('%s: 建模超时' % pdb_id)
            continue
        except Exception as e:
            errors.append('%s: %s' % (pdb_id, str(e)[:200]))
            continue

        job['homology'] = dict(
            template=pdb_id, entity=entity, identity=hit.get('identity'),
            dope=float((d / 'dope.txt').read_text().strip()),
            chain=(d / 'template.info').read_text().strip())
        job['files'] = dict(model_pdb='model.pdb', template_pdb='template.pdb',
                            alignment='seq.ali', log='homology.log')
        _step(job, '完成: 模板 %s_%s 链%s 一致性 %s%%, DOPE %.0f' % (
            pdb_id, entity, job['homology']['chain'],
            ('%.1f' % (job['homology']['identity'] * 100)) if job['homology']['identity'] else '?',
            job['homology']['dope']))
        return job['homology']

    raise RuntimeError('建模失败: ' + ' | '.join(errors)[:500])


def _worker() -> None:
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
            _homology(job)
            job['status'] = 'done'
        except subprocess.TimeoutExpired:
            job['status'] = 'failed'
            job['error'] = '建模超时(>%ds)' % JOB_TIMEOUT
        except Exception as e:
            job['status'] = 'failed'
            job['error'] = str(e)[:600]
        job['finished'] = time.time()
        try:
            _persist(job)
        except Exception:
            pass
        _update_job(job)
        _trim()
        _wake.set()


# ── retention ───────────────────────────────────────────────────────────────
def _cleanup_expired() -> None:
    cutoff = time.time() - JOB_TTL
    for d in list(_iter_job_dirs()):
        jid = d.name
        active = _jobs.get(jid, {}).get('status') in ('queued', 'running')
        if active:
            continue
        try:
            newest = max((p.stat().st_mtime for p in d.iterdir()), default=d.stat().st_mtime)
        except Exception:
            newest = 0
        if newest >= cutoff:
            continue
        shutil.rmtree(d, ignore_errors=True)
        _jobs.pop(jid, None)
        if pvdb_jobs is not None:
            try:
                pvdb_jobs.remove_job('structure', jid)
            except Exception:
                pass
    # drop empty owner dirs
    try:
        for p in JOBS.iterdir():
            if p.is_dir() and not p.name.startswith('_'):
                try:
                    if not any(p.iterdir()):
                        p.rmdir()
                except Exception:
                    pass
    except Exception:
        pass


def _trim() -> None:
    with _lock:
        done = sorted(
            [j for j in _jobs.values() if j.get('status') in ('done', 'failed', 'cancelled')],
            key=lambda x: x.get('finished') or 0)
        while len(_jobs) > MAX_KEEP and done:
            old = done.pop(0)
            _jobs.pop(old.get('id'), None)


def _janitor() -> None:
    while True:
        time.sleep(3600)
        try:
            _cleanup_expired()
        except Exception:
            pass


def _startup() -> None:
    JOBS.mkdir(parents=True, exist_ok=True)
    _load_existing()
    _cleanup_expired()
    threading.Thread(target=_worker, daemon=True, name='structure-worker').start()
    threading.Thread(target=_janitor, daemon=True, name='structure-janitor').start()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _startup()
    yield


app = FastAPI(title='Plant Virus DB - Structure Prediction', lifespan=_lifespan)


# ── API ─────────────────────────────────────────────────────────────────────
@app.get('/')
async def root():
    return {'service': 'structure', 'api': '/structure-api',
            'endpoints': ['POST /api/homology', 'GET /api/job/{id}',
                          'GET /api/job/{id}/model.pdb', 'GET /api/health']}


@app.get('/api/health')
async def health():
    return {'ok': True, 'service': 'structure',
            'modeller': os.path.exists(MODELLER_PY),
            'script': os.path.exists(HOMOLOGY_MODEL),
            'jobs': len(_jobs), 'queued': len(_pending), 'time': _now()}


@app.post('/api/homology')
async def homology_submit(request: Request, body: dict):
    """Sequence -> queued MODELLER job -> model.pdb."""
    denied = _quota_gate(request)
    if denied:
        return denied

    name = (body.get('name') or '').strip()[:40] or 'target'
    seq = _clean_sequence(body.get('sequence') or '')
    if len(seq) < MIN_AA:
        return JSONResponse({'error': '序列太短(清洗后 %d aa, 需 >= %d aa)。'
                                      '请粘贴氨基酸序列(FASTA 或纯序列均可)' % (len(seq), MIN_AA)},
                            status_code=400)
    if len(seq) > MAX_AA:
        return JSONResponse({'error': '序列太长(%d aa, 上限 %d)' % (len(seq), MAX_AA)},
                            status_code=400)
    if set(seq) <= _DNA:
        return JSONResponse({'error': '看起来是核酸序列(仅 ACGTUN)——同源建模需要氨基酸序列'},
                            status_code=400)
    if set(seq) - _AA:
        bad = sorted(set(seq) - _AA)[:8]
        return JSONResponse({'error': '含非标准氨基酸字符: %s' % ' '.join(bad)},
                            status_code=400)

    jid = uuid.uuid4().hex[:10]
    d = _job_dir(jid, _owner(request))
    d.mkdir(parents=True, exist_ok=True)
    (d / 'seq.fa').write_text('>seq\n' + seq + '\n', encoding='utf-8')
    _write_json(d / 'target.json', dict(name=name, length=len(seq)))

    job = dict(id=jid, kind='homology', status='queued', created=time.time(),
               steps=[], files={}, error='', length=len(seq),
               receptor=name + ' (同源建模)',
               user_id=_sso_uid(request), owner=_owner(request))
    with _lock:
        _jobs[jid] = job
        _pending.append(jid)
    _register_job(request, job)
    _wake.set()
    return {'job_id': jid, 'queue_position': _pos(jid), 'length': len(seq),
            'service': 'structure'}


@app.get('/api/job/{jid}')
async def job_status(jid: str, request: Request):
    job = _load_job(jid)
    if not job or not _can_read_job(request, job):
        return JSONResponse({'error': 'job not found'}, status_code=404)
    out = {k: v for k, v in job.items() if k not in ('owner', 'user_id')}
    out['queue_position'] = _pos(jid)
    out['service'] = 'structure'
    return out


@app.get('/api/job/{jid}/{fname}')
async def job_file(jid: str, fname: str, request: Request):
    job = _load_job(jid)
    if not job or not _can_read_job(request, job):
        return JSONResponse({'error': 'job not found'}, status_code=404)
    allowed = {'model.pdb', 'template.pdb', 'seq.ali', 'homology.log'}
    if fname not in allowed:
        return JSONResponse({'error': 'not allowed'}, status_code=403)
    p = _resolve_job_dir(jid) / fname
    if not p.exists():
        return JSONResponse({'error': 'no such file'}, status_code=404)
    media = 'chemical/x-pdb' if fname.endswith('.pdb') else None
    return FileResponse(str(p), filename=fname, media_type=media)
