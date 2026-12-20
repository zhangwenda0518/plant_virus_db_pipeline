"""Local privacy contracts only: temporary SQLite, fabricated task metadata, no workers."""
from pathlib import Path
import ast
import importlib.util
import sys

from flask import Flask, Response, request
import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'src/web/tools'
VGV = TOOLS / 'vgv_jobs'
_MISSING = object()


def _load_module(name, path, aliases=None):
    """Load a module by path under a unique name without global collisions."""
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    saved = {}
    for alias, target in (aliases or {}).items():
        saved[alias] = sys.modules.get(alias, _MISSING)
        sys.modules[alias] = target
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    finally:
        for alias, previous in saved.items():
            if previous is _MISSING:
                sys.modules.pop(alias, None)
            else:
                sys.modules[alias] = previous
    return module


registry = _load_module('_pvdb_test_publication_pvdb_jobs', TOOLS / 'pvdb_jobs.py')
identity = _load_module('_pvdb_test_publication_pvdb_sso', TOOLS / 'pvdb_sso.py')
policy = _load_module('_pvdb_test_publication_job_privacy', VGV / 'job_privacy.py')
ui = _load_module('_pvdb_test_publication_ui', VGV / 'ui.py')
store = _load_module(
    '_pvdb_test_publication_store', VGV / 'store.py',
    aliases={'pvdb_jobs': registry},
)
center = _load_module(
    '_pvdb_test_publication_task_center', VGV / 'task_center.py',
    aliases={'pvdb_jobs': registry, 'pvdb_sso': identity, 'ui': ui},
)

GUEST = 'g_' + 'a'*32
PERSON = 'test-account'
JOB = 'vgv_20250101_120000_aa11bb22'


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv('PVDB_JOB_REGISTRY', str(tmp_path/'test-registry.sqlite'))
    monkeypatch.setattr(store, 'DB_PATH', str(tmp_path/'test-records.sqlite'))
    monkeypatch.setattr(store, 'pvdb_jobs', registry)
    store.init_db()
    return tmp_path


def test_guest_defaults_private_without_an_email(local):
    store.insert_job(JOB, GUEST, '', 'sample', {})
    row = store.get_job(JOB)
    assert row['published'] == 0 and row['publication_approved_at'] is None
    assert policy.authorized(row, guest=GUEST)
    assert policy.authorized(row)  # capability-link read
    assert not policy.authorized(row, read_only=False)
    assert policy.authorized(row, administrator=True)
    assert not registry.get_job('evolution', JOB)['public']
    assert not store.set_publication(JOB, True, confirmed=True)
    with pytest.raises(ValueError):
        store.set_state(JOB, 'done', published=True)


def test_migration_is_repeatable_and_does_not_infer_permission(local):
    store.insert_job(JOB, GUEST, '', 'preserve', {})
    with store.conn() as c:
        c.execute('ALTER TABLE jobs DROP COLUMN publication_approved_at')
        c.execute("UPDATE jobs SET state='done', published=1")
    store.init_db()
    store.init_db()
    row = store.get_job(JOB)
    assert row['title'] == 'preserve' and row['published'] == 1
    assert not policy.approved(row)
    assert policy.authorized(row)  # capability-link read regardless of approval
    assert policy.authorized(row, guest=GUEST)


def test_explicit_read_permission_is_reversible(local):
    store.insert_job(JOB, GUEST, '', 'sample', {}, user_id=PERSON)
    store.set_state(JOB, 'done')
    assert policy.authorized(store.get_job(JOB), guest=GUEST)
    assert not store.set_publication(JOB, True)
    assert store.set_publication(JOB, True, confirmed=True)
    row = store.get_job(JOB)
    assert policy.approved(row) and policy.authorized(row)
    assert not policy.authorized(row, read_only=False)
    assert policy.authorized(row, uid=PERSON, read_only=False)
    assert not registry.get_job('evolution', JOB)['public']
    assert store.set_publication(JOB, False)
    assert policy.authorized(store.get_job(JOB))
    assert store.set_publication(JOB, True, confirmed=True)
    store.set_state(JOB, 'queued')
    store.set_state(JOB, 'done')
    assert not policy.approved(store.get_job(JOB))


def test_account_claim_supersedes_browser(local):
    store.insert_job(JOB, GUEST, '', 'sample', {})
    store.set_state(JOB, 'done')
    assert store.set_publication(JOB, True, confirmed=True)
    assert store.claim_guest_jobs(PERSON, GUEST) == 1
    row = store.get_job(JOB)
    assert policy.authorized(row, guest=GUEST)  # reads stay capability-open
    assert not policy.authorized(row, guest=GUEST, read_only=False)
    assert policy.authorized(row, uid=PERSON)
    assert not policy.approved(row)
    assert not registry.list_jobs(owners=[GUEST])
    assert [r['job_id'] for r in registry.list_jobs(user_uid=PERSON)] == [JOB]


def test_default_first_party_session_lifetime(monkeypatch):
    monkeypatch.setattr(identity, 'sign_session', lambda *a, **kw: 'test-fixture')
    for setter, args in ((identity.set_guest_cookie, (GUEST,)), (identity.set_sso_cookie, (PERSON,))):
        header = setter(Response(), *args).headers['Set-Cookie']
        assert all(x in header for x in ('SameSite=Lax', 'Secure', 'HttpOnly', 'Path=/'))
        assert all(x not in header for x in ('Domain=', 'Expires=', 'Max-Age='))
        assert 'Max-Age=60' in setter(Response(), *args, max_age=60).headers['Set-Cookie']


def test_anonymous_task_ownership(monkeypatch):
    app = Flask('isolated-access-policy')
    with app.test_request_context('/', headers={'Cookie': 'pvdb_guest='+GUEST}):
        assert identity.matches_private_task(request, GUEST)
        assert not identity.matches_private_task(request, '')
        assert not identity.matches_private_task(request, GUEST, claimed_by=PERSON)
        monkeypatch.setattr(identity, 'current_user', lambda req: {'uid': PERSON})
        assert identity.matches_private_task(request, GUEST, claimed_by=PERSON)
        assert identity.matches_private_task(request, PERSON, account=PERSON)
        assert not identity.matches_private_task(request, GUEST, account=PERSON, claimed_by='unrelated')


@pytest.mark.parametrize('service', ['evolution', 'analyze'])
def test_registry_legacy_flags_and_personal_history(local, service):
    registry.register_job(service, JOB, owner=GUEST, public=True, title='fixture-title')
    row = registry.get_job(service, JOB)
    assert center._can_view_job(row, [], '')  # Job ID lookup is open
    assert center._can_view_job(row, [GUEST], '')
    assert center._job_payload(row)['public']
    assert registry.claim_jobs(GUEST, PERSON) == 1
    assert not registry.list_jobs(owners=[GUEST])
    assert center._can_view_job(registry.get_job(service, JOB), [GUEST], '')
    app = Flask('isolated-history')
    app.register_blueprint(center.make_task_center_blueprint({}))
    resp = app.test_client().get('/task-center/api/jobs')
    assert resp.get_json()['jobs'] == []
    assert resp.cache_control.private and resp.cache_control.no_store
    assert resp.headers['Referrer-Policy'] == 'no-referrer'
    assert 'Cookie' in resp.vary


def test_only_detached_archive_is_an_example(tmp_path):
    assert not policy.authorized(None, administrator=True)
    assert not policy.archived_example(tmp_path, JOB, tmp_path)
    example = tmp_path/'src/web/site/tools/evolution/examples'/JOB
    folder, files = example/'job', example/'results'
    folder.mkdir(parents=True)
    files.mkdir()
    result = files/'example.txt'
    result.write_text('Example metadata', encoding='utf-8')
    assert policy.archived_example(tmp_path, JOB, folder, result)
    assert not policy.archived_example(tmp_path, JOB, folder, folder/'record.txt')
    assert not policy.archived_example(tmp_path, JOB, tmp_path, result)


def test_no_unneeded_identity_fields():
    row = {'owner':GUEST, 'user_id':PERSON, 'IP':'test', 'status':'done',
           'nested':[{'email':'test', 'cookie':'test', 'label':'sample'}], 'payload':{}}
    assert policy.visible_status(row) == {'status':'done', 'nested':[{'label':'sample'}]}
    assert row['owner'] == GUEST


def test_controller_contracts_do_not_start_a_service():
    # Verify each registration statically. No service import, work queue or user data.
    for folder, guard in [('vgv_jobs', '_guard_private_jobs'), ('analyze_jobs', '_private_tasks')]:
        code = (ROOT/'src/web/tools'/folder/'app.py').read_text(encoding='utf-8-sig')
        tree = ast.parse(code)
        functions = {n.name:n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        assert any(ast.unparse(x)=='app.before_request' for x in functions[guard].decorator_list)
        for fun in functions.values():
            for dec in fun.decorator_list:
                if isinstance(dec, ast.Call) and ast.unparse(dec.func) == 'app.route':
                    route = ast.literal_eval(dec.args[0])
                    if route.startswith('/jobs/<'):
                        assert route.startswith('/jobs/<job_id>')
        if folder == 'analyze_jobs':
            assert 'public=False' in ast.unparse(functions['_register_job'])
            assert 'job_id' in ast.unparse(functions[guard])
        else:
            assert '_can_access_job' in ast.unparse(functions['evolution_result_file'])
            assert 'visible_status' in ast.unparse(functions['job_status'])


def _privacy_only_module(relative, allowed, bindings):
    """Load the named response guards only, never a service module or worker."""
    tree = ast.parse((ROOT/relative).read_text(encoding='utf-8-sig'))
    chosen = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in allowed]
    assert {n.name for n in chosen} == set(allowed)
    ctx = dict(bindings)
    exec(compile(ast.Module(body=chosen, type_ignores=[]), str(relative), 'exec'), ctx)
    return ctx


def test_private_history_on_isolated_http_shell(local):
    from flask import request, g, session, abort, jsonify, send_file
    import re, os
    app=Flask('synthetic-evolution-metadata')
    store.insert_job(JOB, GUEST, '', 'Example only', {})
    store.set_state(JOB, 'done')
    # Bind the production guards to an isolated application containing no
    # analysis logic. The file below is a short non-scientific text fixture.
    bindings={'app':app,'request':request,'g':g,'session':session,'abort':abort,
              'jsonify':jsonify,'send_file':send_file,'store':store,'job_privacy':policy,
              'pvdb_sso':identity,'GUEST_COOKIE':identity.GUEST_COOKIE,'ROOT':str(local),
              'job_dir':lambda job_id:local/'dummy','re':re,'os':os,'OUT':str(local),
              'artifact_flags':lambda job_id:{},'read_status':lambda job_id:{'state':'done','owner':GUEST}}
    names={'cors','_job_account','_can_access_job','_guard_private_jobs','job_status','evolution_result_file'}
    _privacy_only_module('src/web/tools/vgv_jobs/app.py', names, bindings)
    (local/(JOB+'.txt')).write_text('local test document',encoding='utf-8')
    status='/jobs/'+JOB
    result='/evolution/json/mul/'+JOB+'.txt'
    owner=app.test_client();owner.set_cookie(identity.GUEST_COOKIE,GUEST)
    anonymous=app.test_client()
    assert owner.get(status).get_json()['state']=='done'
    assert 'owner' not in owner.get(status).get_json()
    for url in (status,result):
        with owner.get(url) as own:
            assert own.status_code == 200
            assert own.cache_control.private and own.cache_control.no_store
            assert 'Cookie' in own.vary and own.headers['Referrer-Policy']=='no-referrer'
        assert anonymous.get(url).status_code == 200
    assert store.set_publication(JOB, True, confirmed=True)
    assert anonymous.get(status).status_code==200
    assert store.set_publication(JOB, False)
    assert anonymous.get(status).status_code==200


def test_private_analyze_receipts_in_synthetic_http_shell(local):
    from flask import g, request, jsonify
    import re
    app=Flask('synthetic-analyze-metadata')
    identity.install_identity(app)
    sample='meta_test'
    row={'job_id':sample,'owner':GUEST,'user_uid':''}
    registry.register_job('analyze',sample,owner=GUEST,title='Not public',public=False)
    bindings={'app':app,'request':request,'runtime':None,'_pvdb_sso':identity,'g':g,
              '_request_owner':lambda:g.pvdb_owner,'_registry_enabled':lambda:True,
              '_registry_module':lambda:registry,'_load_state':lambda _,jid:row,
              '_json_response':lambda obj,status:(jsonify(obj),status),'JOB_ID_RE':re.compile('meta_test')}
    _privacy_only_module('src/web/tools/analyze_jobs/app.py',{'_private_tasks','_private_headers'},bindings)

    @app.route('/jobs/<job_id>')
    def fixture(job_id):
        return jsonify({'visible':True})

    owner=app.test_client();owner.set_cookie(identity.GUEST_COOKIE,GUEST)
    url='/jobs/'+sample
    assert app.test_client().get(url).status_code==200
    response=owner.get(url)
    assert response.status_code==200 and response.cache_control.no_store
    assert response.cache_control.private and 'Cookie' in response.vary
    registry.claim_jobs(GUEST,PERSON)
    assert owner.get(url).status_code==200  # capability-link reads stay open
