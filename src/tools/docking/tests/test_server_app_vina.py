"""Regression tests for the online docking server (src/tools/docking/server_deploy/app.py).

Covers the 2026-12-18 failure mode: a Vina child killed by SIGTERM during a
service restart used to surface only the truncated ASCII banner, and jobs stuck
in non-terminal states were recovered as "done".  Most tests mock subprocess;
the final test runs the real local Vina + Open Babel binaries when available.
"""
import contextlib
import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2].parent.parent
APP_PATH = REPO_ROOT / 'src/tools/docking' / 'server_deploy' / 'app.py'
DEMO_DIR = REPO_ROOT / 'src/web/site' / 'docking' / 'demo'
LOCAL_VINA = REPO_ROOT / 'src/tools/docking' / 'venv' / 'Scripts' / 'vina.exe'
LOCAL_OBABEL = REPO_ROOT / 'src/tools/docking' / 'venv' / 'Scripts' / 'obabel.exe'
LOCAL_BABEL_DATA = (REPO_ROOT / 'src/tools/docking' / 'venv' / 'Lib' / 'site-packages'
                    / 'openbabel' / 'share' / 'openbabel' / '3.1.0')
LOCAL_BABEL_LIB = (REPO_ROOT / 'src/tools/docking' / 'venv' / 'Lib' / 'site-packages'
                   / 'openbabel' / 'lib' / 'openbabel' / '3.1.0')


def _fake_modules():
    sso = types.ModuleType('pvdb_sso')
    sso.GUEST_COOKIE = 'pvdb_guest'
    sso.current_user = lambda request: None
    sso.owner_dir_name = lambda owner: owner or '_anonymous'
    sso.can_access_job = lambda request, owner, uid: True
    sso.quota_consume = lambda *a, **k: (True, 0)
    sso.job_lease = lambda *a, **k: contextlib.nullcontext()
    jobs = types.ModuleType('pvdb_jobs')
    jobs.register_job = lambda *a, **k: None
    jobs.update_job = lambda *a, **k: None
    jobs.remove_job = lambda *a, **k: None
    return {'pvdb_sso': sso, 'pvdb_jobs': jobs}


def _load_app(tmp_path, monkeypatch, vina=None, obabel=None,
              babel_data=None, babel_lib=None):
    root = tmp_path / 'root'
    (root / 'jobs').mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv('DOCKING_ROOT', str(root))
    monkeypatch.setenv('DOCKING_VINA', str(vina or (root / 'bin' / 'vina')))
    monkeypatch.setenv('DOCKING_OBABEL', str(obabel or (root / 'bin' / 'obabel')))
    if babel_data:
        monkeypatch.setenv('DOCKING_BABEL_DATADIR', str(babel_data))
    if babel_lib:
        monkeypatch.setenv('DOCKING_BABEL_LIBDIR', str(babel_lib))
    for name, mod in _fake_modules().items():
        monkeypatch.setitem(sys.modules, name, mod)
    spec = importlib.util.spec_from_file_location(
        'docking_app_under_test_%d' % id(tmp_path), APP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_prepare(job):
    job['box'] = {'center': [0.0, 0.0, 0.0], 'size': [22.0, 22.0, 22.0]}
    return {}


def _make_job(mod, jid='job0000001', owner=''):
    d = mod._job_dir(jid, owner)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'receptor.pdbqt').write_text('RECEPTOR\n', encoding='utf-8')
    (d / 'ligand.pdbqt').write_text('LIGAND\n', encoding='utf-8')
    return dict(id=jid, kind='dock', status='running', created=time.time(),
                started=time.time(), steps=[], scores=[], files={}, box=None,
                error='', receptor='receptor_7XCD.pdb', ligand='F27.sdf',
                user_id='', owner=owner), d


BANNER = ('AutoDock Vina v1.2.7\n'
          '#################################################################\n'
          '# If you used AutoDock Vina in your work, please cite:          #\n'
          '# Please see https://github.com/ccsb-scripps/AutoDock-Vina for  #\n'
          '#################################################################\n\n')
VINA_TAIL = (
    'Scoring function : vina\n'
    'Rigid receptor: /tmp/receptor.pdbqt\n'
    'Ligand: /tmp/ligand.pdbqt\n'
    'Exhaustiveness: 8\n'
    'CPU: 1\n'
    'Computing Vina grid ... done.\n'
    'Performing docking (random seed: 42) ... \n'
    '0%   10   20   30   40   50   60   70   80   90   100%\n'
    '***\n')


def test_sigterm_error_mentions_signal_and_keeps_full_log(tmp_path, monkeypatch):
    mod = _load_app(tmp_path, monkeypatch)
    job, d = _make_job(mod)
    calls = []

    def fake_run_proc(cmd, cwd, timeout=300):
        calls.append(list(cmd))
        return dict(cmd=[str(c) for c in cmd], returncode=-15,
                    stdout=BANNER + VINA_TAIL, stderr='', output=BANNER + VINA_TAIL,
                    elapsed=8.8)

    monkeypatch.setattr(mod, '_prepare', _fake_prepare)
    monkeypatch.setattr(mod, '_run_proc', fake_run_proc)
    with pytest.raises(RuntimeError) as ei:
        mod._dock(job)
    msg = str(ei.value)
    assert 'SIGTERM' in msg
    assert '被信号终止' in msg
    assert '服务重启' in msg
    assert 'Exhaustiveness' in msg or 'Vina grid' in msg
    assert '####' not in msg                       # citation banner stripped
    assert len(msg) <= 600                         # fits old API limit too
    log = (d / 'vina.log').read_text(encoding='utf-8')
    assert log.startswith('AutoDock Vina v1.2.7')  # full raw output preserved
    meta = json.loads((d / 'vina_meta.json').read_text(encoding='utf-8'))
    assert meta['returncode'] == -15 and meta['signal'] == 'SIGTERM'
    assert meta['elapsed'] == 8.8
    err = (d / 'error.txt').read_text(encoding='utf-8')
    assert 'SIGTERM' in err and 'full output' in err and 'Performing docking' in err
    # exact Vina CLI args
    vcmd = calls[0]
    for flag, val in (('--exhaustiveness', '8'), ('--num_modes', '9'),
                      ('--seed', '42'), ('--cpu', str(mod.VINA_CPU))):
        assert vcmd[vcmd.index(flag) + 1] == val
    assert '--out' in vcmd and '--receptor' in vcmd and '--ligand' in vcmd


def test_nonzero_rc_shows_real_tail_not_banner(tmp_path, monkeypatch):
    mod = _load_app(tmp_path, monkeypatch)
    job, d = _make_job(mod, 'job0000002')
    tail_err = 'terminate called after throwing an instance of std::bad_alloc\n'
    out = BANNER + VINA_TAIL

    def fake_run_proc(cmd, cwd, timeout=300):
        return dict(cmd=[str(c) for c in cmd], returncode=134,
                    stdout=out, stderr=tail_err, output=out + tail_err, elapsed=1.2)

    monkeypatch.setattr(mod, '_prepare', _fake_prepare)
    monkeypatch.setattr(mod, '_run_proc', fake_run_proc)
    with pytest.raises(RuntimeError) as ei:
        mod._dock(job)
    msg = str(ei.value)
    assert msg.startswith('Vina 对接失败(rc=134)')
    assert 'std::bad_alloc' in msg
    assert '####' not in msg
    assert len(msg) <= 600
    assert 'std::bad_alloc' in (d / 'vina.log').read_text(encoding='utf-8')


def test_successful_dock_parses_scores_and_invokes_vina(tmp_path, monkeypatch):
    mod = _load_app(tmp_path, monkeypatch)
    job, d = _make_job(mod, 'job0000003')
    seen = {}

    def fake_run_proc(cmd, cwd, timeout=300):
        seen['cmd'] = [str(c) for c in cmd]
        if str(cmd[0]) == str(mod.VINA):
            (d / 'poses.pdbqt').write_text('MODEL 1\nENDMDL\n', encoding='utf-8')
            output = (BANNER + VINA_TAIL +
                      '\nmode |   affinity | dist from best mode\n'
                      '   1       -8.250          0          0\n'
                      '   2       -7.900      1.234      2.345\n')
            return dict(cmd=seen['cmd'], returncode=0, stdout=output, stderr='',
                        output=output, elapsed=12.0)
        return dict(cmd=seen['cmd'], returncode=0, stdout='', stderr='', output='', elapsed=0.1)

    def fake_run(cmd, cwd, timeout=300):
        if str(cmd[0]) == str(mod.OBABEL):
            (d / 'poses.sdf').write_text('lig\n  x\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n$$$$\n',
                                         encoding='utf-8')
        return 0, ''

    monkeypatch.setattr(mod, '_prepare', _fake_prepare)
    monkeypatch.setattr(mod, '_run_proc', fake_run_proc)
    monkeypatch.setattr(mod, '_run', fake_run)
    scores = mod._dock(job)
    assert len(scores) == 2 and scores[0]['affinity'] == -8.25
    assert job['files']['poses_sdf'] == 'poses.sdf'
    assert seen['cmd'][seen['cmd'].index('--exhaustiveness') + 1] == '8'


def test_load_history_marks_interrupted_jobs_failed_not_done(tmp_path, monkeypatch):
    mod = _load_app(tmp_path, monkeypatch)
    jobs_dir = tmp_path / 'history_jobs'
    jobs_dir.mkdir(parents=True, exist_ok=True)
    mod.JOBS = jobs_dir
    mod._jobs.clear()
    d = jobs_dir / 'running01'
    d.mkdir()
    (d / 'result.json').write_text(json.dumps({
        'id': 'running01', 'kind': 'dock', 'status': 'running',
        'created': time.time(), 'owner': ''}), encoding='utf-8')
    (d / 'steps.json').write_text(json.dumps(['step1']), encoding='utf-8')
    d2 = jobs_dir / 'queued01'
    d2.mkdir()
    (d2 / 'result.json').write_text(json.dumps({
        'id': 'queued01', 'kind': 'dock', 'status': 'queued',
        'created': time.time(), 'owner': ''}), encoding='utf-8')
    d3 = jobs_dir / 'done01'
    d3.mkdir()
    (d3 / 'result.json').write_text(json.dumps({
        'id': 'done01', 'kind': 'dock', 'status': 'done',
        'created': time.time(), 'finished': time.time(), 'scores': [], 'owner': ''}),
        encoding='utf-8')
    mod._load_history()
    assert mod._jobs['running01']['status'] == 'failed'
    assert '服务重启' in mod._jobs['running01']['error']
    assert mod._jobs['queued01']['status'] == 'failed'
    assert mod._jobs['done01']['status'] == 'done'
    saved = json.loads((d / 'result.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'failed' and '服务重启' in saved['error']


def test_vina_error_helper_compacts_banner():
    # helper is pure; load module once with minimal env
    import os
    os.environ.setdefault('DOCKING_ROOT', str(Path(os.environ.get('TEMP', '/tmp')) / 'dock_test_root'))
    for name, m in _fake_modules().items():
        sys.modules.setdefault(name, m)
    spec = importlib.util.spec_from_file_location('docking_app_helper_test', APP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    msg = mod._vina_error_message(-9, BANNER + VINA_TAIL, '', BANNER + VINA_TAIL)
    assert 'SIGKILL' in msg and '内存' in msg and '####' not in msg
    msg2 = mod._vina_error_message(0, BANNER + VINA_TAIL, '', BANNER + VINA_TAIL)
    assert 'poses.pdbqt' in msg2 and '####' not in msg2


@pytest.mark.skipif(not (LOCAL_VINA.exists() and LOCAL_OBABEL.exists()),
                    reason='local Vina/Open Babel binaries unavailable')
def test_real_demo_dock_e2e(tmp_path, monkeypatch):
    """Real server code path on demo 7XCD + F27 using local Vina/Open Babel."""
    mod = _load_app(tmp_path, monkeypatch, vina=LOCAL_VINA, obabel=LOCAL_OBABEL,
                    babel_data=LOCAL_BABEL_DATA, babel_lib=LOCAL_BABEL_LIB)
    mod._prepare = mod._prepare  # keep original
    jid = 'e2edemo001'
    d = mod._job_dir(jid, '')
    d.mkdir(parents=True, exist_ok=True)
    (d / 'receptor.pdb').write_bytes((DEMO_DIR / 'receptor_7XCD.pdb').read_bytes())
    (d / 'ligand.sdf').write_bytes((DEMO_DIR / 'F27.sdf').read_bytes())
    job = dict(id=jid, kind='dock', status='running', created=time.time(),
               started=time.time(), steps=[], scores=[], files={}, box=None,
               error='', receptor='receptor_7XCD.pdb', ligand='F27.sdf',
               user_id='', owner='')
    scores = mod._dock(job)
    assert len(scores) == 9
    assert scores[0]['affinity'] < -5.0
    assert (d / 'poses.pdbqt').stat().st_size > 1000
    assert (d / 'vina.log').exists() and (d / 'vina_meta.json').exists()
    meta = json.loads((d / 'vina_meta.json').read_text(encoding='utf-8'))
    assert meta['returncode'] == 0
