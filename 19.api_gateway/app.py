# -*- coding: utf-8 -*-
"""Plant Virus DB — 全站统一只读 REST API（/api/v1/）。

设计：所有端点只读 GET；通用数据集路由 + 文档透传 + 少量手写端点。
数据清单与说明见 registry.py；接口目录 GET /api/v1，机器规范 openapi.json。
"""
import hashlib
import json
import os
import threading
import time

from flask import Flask, Response, jsonify, make_response, request

from openapi import build_openapi
from registry import CUSTOM_ROUTES, DATASETS, MODULE_LABELS, PASSTHROUGH, _compounds, datasets_by_module
from store import DatasetStore, canon, q_terms, _VIRUS_NAMES

ROOT = os.path.abspath(os.environ.get('PVDB_ROOT', os.path.join(os.path.dirname(__file__), '..')))
CACHE_DIR = os.environ.get('PVDB_API_CACHE', os.path.join(os.path.dirname(__file__), 'cache'))

app = Flask('pvdb_api')
app.url_map.strict_slashes = False
app.config['JSON_SORT_KEYS'] = False

STORE = DatasetStore(ROOT, CACHE_DIR)

_DS_INDEX = {ds['id']: ds for ds in DATASETS}
_PT_INDEX = {'%s.%s' % (m, n): {'path': p, 'description': d}
             for m, docs in PASSTHROUGH.items() for n, (p, d) in docs.items()}


# ---------------------------------------------------------------------------
# 小文件 RAM 缓存（自定义端点用；mtime 失效）
# ---------------------------------------------------------------------------

_file_cache = {}
_cache_lock = threading.Lock()


def load_json(path, root_relative=True):
    full = path if os.path.isabs(path) else os.path.join(ROOT, path)
    mtime = os.path.getmtime(full)
    with _cache_lock:
        hit = _file_cache.get(full)
        if hit and hit[0] == mtime:
            return hit[1]
    with open(full, encoding='utf-8') as fh:
        data = json.load(fh)
    with _cache_lock:
        _file_cache[full] = (mtime, data)
    return data


# ---------------------------------------------------------------------------
# 响应工具
# ---------------------------------------------------------------------------

def _json(payload, status=200, headers=None):
    resp = make_response(json.dumps(payload, ensure_ascii=False,
                                    default=str, indent=None, separators=(',', ':')),
                         status)
    resp.headers['Content-Type'] = 'application/json; charset=utf-8'
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


def _err(status, message, **kw):
    body = {'error': {'status': status, 'message': message}}
    body['error'].update(kw)
    return _json(body, status)


@app.after_request
def _cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Max-Age'] = '600'
    if request.path.startswith('/api/v1'):
        resp.headers.setdefault('Cache-Control', 'public, max-age=300')
    return resp


@app.errorhandler(404)
def _nf(_e):
    return _err(404, 'not found. GET /api/v1 for the endpoint catalog.')


@app.errorhandler(405)
def _mna(_e):
    return _err(405, 'method not allowed; this API is read-only GET.')


@app.errorhandler(500)
def _ise(_e):
    return _err(500, 'internal error; see service logs.')


# ---------------------------------------------------------------------------
# 目录 / 健康 / OpenAPI
# ---------------------------------------------------------------------------

def _catalog():
    modules = {}
    for module, dss in datasets_by_module().items():
        items = []
        for ds in dss:
            name = ds['id'].split('.', 1)[1]
            meta = STORE.meta(ds)
            items.append({
                'endpoint': '/api/v1/%s/%s' % (module, name),
                'detail': ('/api/v1/%s/%s/{%s}' % (module, name, canon(ds['pk']))) if ds.get('pk') else None,
                'description': ds.get('description'),
                'count': meta['count'],
                'columns': meta['columns'],
                'filter': ds.get('filter', []),
                'search': ds.get('search', []),
                'pk': ds.get('pk'),
            })
        modules.setdefault(module, {'label': MODULE_LABELS.get(module, module), 'datasets': items})
    for module, docs in PASSTHROUGH.items():
        m = modules.setdefault(module, {'label': MODULE_LABELS.get(module, module), 'datasets': []})
        for name, (path, desc) in docs.items():
            m['datasets'].append({
                'endpoint': '/api/v1/%s/%s' % (module, name),
                'detail': None, 'description': desc, 'count': None,
                'columns': None, 'filter': [], 'search': [], 'pk': None,
                'type': 'document',
            })
    return {
        'name': 'Plant Virus Database Platform — REST API v1',
        'version': '1.0',
        'base_url': request.host_url.rstrip('/') + '/api/v1',
        'license': 'MIT',
        'docs': '/help/api.html',
        'openapi': '/api/v1/openapi.json',
        'conventions': {
            'pagination': 'page (1-based), page_size (default 50, max 1000); meta.total gives full count',
            'filtering': 'exact match via ?column=value (canonical column names from each dataset listing)',
            'search': '?q= fuzzy search over the dataset search columns',
            'sorting': '?sort=column&order=asc|desc',
            'fields': '?fields=col1,col2 subsets columns; ?exclude=col1 drops columns',
            'cors': 'enabled for all origins on GET',
            'rate_limit': 'nginx: 120 req/min per IP (HTTP 429 beyond)',
        },
        'modules': modules,
        'custom_endpoints': [{'endpoint': r[0], 'method': r[1], 'description': r[2]}
                             for r in CUSTOM_ROUTES],
    }


@app.route('/api/v1')
def catalog():
    return _json(_catalog())


@app.route('/api/v1/openapi.json')
def openapi_json():
    return _json(build_openapi(ROOT))


@app.route('/api/v1/health')
def health():
    return _json({'status': 'ok', 'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                  'datasets': len(DATASETS), 'documents': sum(len(v) for v in PASSTHROUGH.values())})


# ---------------------------------------------------------------------------
# 手写端点
# ---------------------------------------------------------------------------

@app.route('/api/v1/search')
def global_search():
    q = (request.args.get('q') or '').strip().lower()
    if not q:
        return _err(400, 'missing required param: q')
    dtype = request.args.get('type')
    try:
        limit = min(500, max(1, int(request.args.get('limit', 50))))
    except ValueError:
        return _err(400, 'limit must be an integer')
    doc = load_json('docs/data/global_search_index.json')
    # ICTV/NCBI 互查 + 拼写容错：别名索引把查询扩展到同一物种的其它写法
    terms = [t.lower() for t in q_terms(q)]
    idx = getattr(_VIRUS_NAMES, 'names', None) if _VIRUS_NAMES is not None else None
    hits = []
    for rec in doc.get('records', []):
        if dtype and rec.get('t') != dtype:
            continue
        hay = ' '.join(str(rec.get(k, '')) for k in ('n', 's', 'x', 'a', 'c')).lower()
        hit = any(t in hay for t in terms)
        if not hit and idx is not None and idx.ready and rec.get('t') in (None, 'virus'):
            names = [rec.get('n') or ''] + [a for a in (rec.get('a') or [])]
            hit = any(n and idx.matches(q, n) for n in names)
        if hit:
            hits.append(rec)
            if len(hits) >= limit:
                break
    return _json({'meta': {'total_index': doc.get('meta', {}).get('total'),
                           'returned': len(hits), 'q': q, 'type': dtype},
                  'data': hits})


@app.route('/api/v1/compounds')
def compounds_list():
    doc = load_json('docs/data/antivirals.json')
    rows = list(_compounds(ROOT))
    q = (request.args.get('q') or '').strip().lower()
    if q:
        rows = [r for r in rows if q in str(r['name']).lower()]
    sort = request.args.get('sort', 'name')
    order = -1 if request.args.get('order', 'asc').lower() == 'desc' else 1
    if sort in ('n_viruses', 'n_pairs', 'n_papers'):
        rows.sort(key=lambda r: (r.get(sort) or 0), reverse=(order < 0))
    else:
        rows.sort(key=lambda r: str(r.get('name', '')).lower(), reverse=(order < 0))
    total = len(rows)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(1000, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'compounds', 'dataset': 'compounds', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/compounds/<path:name>')
def compound_detail(name):
    doc = load_json('docs/data/antivirals.json')
    for c in doc.get('compounds') or []:
        if str(c.get('name', '')).lower() == name.lower():
            return _json({'meta': {'generated': doc.get('generated')},
                          'data': c})
    return _err(404, 'compound not found: %s' % name)


@app.route('/api/v1/pamir/genomes/<path:acc>')
def pamir_genome(acc):
    doc = load_json('12.pamirdb/data/virus_genomes/viruses_full_annotated.json')
    g = doc.get(acc)
    if g is None:
        return _err(404, 'genome not found: %s' % acc)
    return _json({'data': {'accession': acc, **g}})


@app.route('/api/v1/structures/rvpsd/species/<path:name>')
def rvpsd_species_detail(name):
    doc = load_json('14.rvpsd_structures/webapp/data/structures_index.json')
    for sp in doc.get('species', []):
        if sp.get('name') == name:
            return _json({'data': sp})
    return _err(404, 'species not found: %s' % name)


@app.route('/api/v1/structures/vad/species/<path:key>')
def vad_species_detail(key):
    doc = load_json('14.rvpsd_structures/webapp/data/vad_index.json')
    for sp in doc.get('species', []):
        if str(sp.get('key')) == key:
            return _json({'data': sp})
    return _err(404, 'species not found: %s' % key)


@app.route('/api/v1/phylo/molecular/<path:family>')
def phylo_family(family):
    doc = load_json('docs/phylo/molecular_trees.json')
    fams = doc.get('families') or []
    for fam in fams:
        if fam.get('family') == family:
            return _json({'meta': {'generated': doc.get('meta', {}).get('generated'),
                                   'n_trees': len(fam.get('trees') or [])},
                          'data': fam})
    matches = [f.get('family') for f in fams if family.lower() in str(f.get('family', '')).lower()]
    return _err(404, 'family not found: %s' % family, suggestions=matches[:10])


@app.route('/api/v1/literature/years/<int:year>')
def literature_year(year):
    path = os.path.join(ROOT, '7.literature_tracker/web/data/%d.json' % year)
    if not os.path.exists(path):
        avail = [y.get('year') for y in load_json('7.literature_tracker/web/data/index.json')]
        return _err(404, 'no curated file for year %d' % year, available_years=avail)
    with open(path, encoding='utf-8') as fh:
        return _json(json.load(fh))


# ---------------------------------------------------------------------------
# 通用数据集路由 + 文档透传
# ---------------------------------------------------------------------------

def _dataset_or_404(module, name):
    ds = _DS_INDEX.get('%s.%s' % (module, name))
    if ds:
        return ds, None
    pt = _PT_INDEX.get('%s.%s' % (module, name))
    if pt:
        return None, pt
    return None, None


@app.route('/api/v1/<module>/<name>')
def dataset_or_doc(module, name):
    ds, pt = _dataset_or_404(module, name)
    if ds is None and pt is None:
        known = sorted({i.split('.', 1) for i in list(_DS_INDEX) + list(_PT_INDEX)
                        if i.split('.', 1)[0] == module and '.' in i}, key=lambda t: t[1])
        return _err(404, 'unknown endpoint: /api/v1/%s/%s' % (module, name),
                    module_endpoints=[n for _m, n in known] or None)
    if ds is not None:
        args = {canon(k): v for k, v in request.args.lists()}
        try:
            rows, total, columns, notes, page, page_size = STORE.query(ds, args)
        except FileNotFoundError as e:
            return _err(404, str(e))
        except ValueError as e:
            return _err(400, 'bad parameter: %s' % e)
        meta = {'module': module, 'dataset': ds['id'], 'total': total, 'page': page,
                'page_size': page_size, 'pages': max(1, -(-total // page_size))}
        if notes:
            meta['notes'] = notes
        return _json({'meta': meta, 'data': rows},
                     headers={'X-Total-Count': str(total)})
    # passthrough 文档
    full = os.path.join(ROOT, pt['path'])
    if not os.path.exists(full):
        return _err(404, 'document not built yet: %s' % pt['path'])
    with open(full, 'rb') as fh:
        raw = fh.read()
    etag = '"%s"' % hashlib.md5(raw).hexdigest()
    if request.headers.get('If-None-Match') == etag:
        return make_response('', 304)
    if request.args.get('pretty'):
        body = json.dumps(json.loads(raw.decode('utf-8')), ensure_ascii=False, indent=2)
    else:
        body = raw.decode('utf-8')
    resp = make_response(body, 200)
    resp.headers['Content-Type'] = 'application/json; charset=utf-8'
    resp.headers['ETag'] = etag
    resp.headers['Cache-Control'] = 'public, max-age=600'
    return resp


@app.route('/api/v1/<module>/<name>/<path:key>')
def dataset_detail(module, name, key):
    ds, _pt = _dataset_or_404(module, name)
    if ds is None:
        return _err(404, 'unknown dataset: /api/v1/%s/%s' % (module, name))
    if not ds.get('pk'):
        return _err(400, 'dataset %s has no single-record key; use filters on the list endpoint' % ds['id'])
    row, _columns = STORE.get_by_pk(ds, key)
    if row is None:
        return _err(404, 'record not found: %s' % key)
    # 详情返回完整记录（含列表页 default_exclude 的大字段，如 abstract）
    return _json({'meta': {'module': module, 'dataset': ds['id']}, 'data': row})


# ---------------------------------------------------------------------------
# 化学层：化合物 + PubChem 字段 + 显式活性（29.chemistry）
# ---------------------------------------------------------------------------

def _chem_doc():
    return load_json('docs/data/compound_index.json')


@app.route('/api/v1/chem/stats')
def chem_stats():
    doc = _chem_doc()
    return _json({'meta': {'generated': doc.get('generated'),
                           'sources': doc.get('sources')},
                  'data': doc.get('stats') or {}})


@app.route('/api/v1/chem/compounds')
def chem_compounds():
    doc = _chem_doc()
    rows = list(doc.get('compounds') or [])
    q = (request.args.get('q') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip()
    kind = (request.args.get('kind') or '').strip().lower()
    if kind == 'immunity_inducer':
        rows = [r for r in rows if (r.get('entry_kind') or 'chemical') == 'immunity_inducer']
    elif kind == 'chemical':
        rows = [r for r in rows if (r.get('entry_kind') or 'chemical') != 'immunity_inducer']
    if q:
        rows = [r for r in rows if q in ' '.join(str(r.get(k) or '') for k in
                ('name', 'formula', 'smiles', 'pubchem_cid', 'inchikey')).lower()
                or any(q in str(v.get('virus') or '').lower() for v in r.get('viruses') or [])]
    if virus:
        rows = [r for r in rows if any(v.get('virus') == virus for v in r.get('viruses') or [])]
    for flag, test in (
        ('has_smiles', lambda r: bool(r.get('smiles'))),
        ('has_activity', lambda r: bool(r.get('activities'))),
        ('mapped', lambda r: bool(r.get('pubchem_cid'))),
    ):
        if request.args.get(flag, '').lower() in ('1', 'true', 'yes'):
            rows = [r for r in rows if test(r)]

    sort = request.args.get('sort', 'name')
    order = -1 if request.args.get('order', 'asc').lower() == 'desc' else 1
    if sort in ('mw', 'n_viruses', 'n_pairs', 'n_papers'):
        rows.sort(key=lambda r: (r.get(sort) is not None, r.get(sort) or 0), reverse=(order < 0))
    elif sort == 'n_activities':
        rows.sort(key=lambda r: len(r.get('activities') or []), reverse=(order < 0))
    else:
        rows.sort(key=lambda r: str(r.get('name') or '').lower(), reverse=(order < 0))

    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'compounds', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/compounds/<path:key>')
def chem_compound_detail(key):
    doc = _chem_doc()
    low = key.lower()
    for c in doc.get('compounds') or []:
        if str(c.get('compound_id') or '').lower() == low or \
           str(c.get('name') or '').lower() == low:
            return _json({'meta': {'generated': doc.get('generated'),
                                   'id_scheme': doc.get('id_scheme')},
                          'data': c})
    return _err(404, 'compound not found: %s' % key)


@app.route('/api/v1/chem/targets')
def chem_targets():
    """Target entities (PVDB-T) merged from UniProt atlas + RVPSD models."""
    doc = load_json('docs/data/target_index.json')
    rows = list(doc.get('targets') or [])
    q = (request.args.get('q') or '').strip().lower()
    kind = (request.args.get('kind') or '').strip().lower()
    source = (request.args.get('source') or '').strip().upper()
    virus = (request.args.get('virus') or '').strip()
    if q:
        rows = [r for r in rows if q in ' '.join(str(r.get(k) or '') for k in
                ('uniprot', 'entry_name', 'virus')).lower()]
    if kind:
        rows = [r for r in rows if (r.get('protein_kind') or '').lower() == kind]
    if source:
        rows = [r for r in rows if source in (r.get('structure_sources') or [])]
    if virus:
        rows = [r for r in rows if virus.lower() in str(r.get('virus') or '').lower()]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'targets', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/targets/<path:target_id>')
def chem_target_detail(target_id):
    doc = load_json('docs/data/target_index.json')
    low = target_id.lower()
    for r in doc.get('targets') or []:
        if str(r.get('target_id') or '').lower() == low or \
           str(r.get('uniprot') or '').lower() == low:
            return _json({'meta': {'id_scheme': doc.get('id_scheme')}, 'data': r})
    return _err(404, 'target not found: %s' % target_id)


@app.route('/api/v1/chem/inducers')
def chem_inducers():
    """Immunity inducers (PVDB-I): cleaned & merged from the in-house Excel."""
    doc = load_json('docs/data/inducer_index.json')
    rows = list(doc.get('inducers') or [])
    q = (request.args.get('q') or '').strip().lower()
    itype = (request.args.get('type') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip()
    if q:
        rows = [r for r in rows if q in ' '.join(str(r.get(k) or '') for k in
                ('name_zh', 'name_latin', 'inducer_id')).lower()
                or any(q in str(v.get('canonical') or '').lower() for v in r.get('viruses') or [])]
    if itype:
        rows = [r for r in rows if (r.get('type') or '').lower() == itype]
    if virus:
        rows = [r for r in rows if any(virus.lower() in str(v.get('canonical') or '').lower()
                                       for v in r.get('viruses') or [])]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 100))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'inducers', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'vocabulary': doc.get('vocabulary'),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/inducers/<path:inducer_id>')
def chem_inducer_detail(inducer_id):
    doc = load_json('docs/data/inducer_index.json')
    low = inducer_id.lower()
    for r in doc.get('inducers') or []:
        if str(r.get('inducer_id') or '').lower() == low:
            return _json({'meta': {'generated': doc.get('generated')}, 'data': r})
    return _err(404, 'inducer not found: %s' % inducer_id)


@app.route('/api/v1/chem/literature')
def chem_literature():
    """Compound x virus x activity co-occurrence harvest over the tracked corpus."""
    doc = load_json('docs/data/compound_literature.json')
    rows = list(doc.get('papers') or [])
    q = (request.args.get('q') or '').strip().lower()
    compound = (request.args.get('compound') or '').strip()
    virus = (request.args.get('virus') or '').strip()
    year = request.args.get('year') or ''
    if compound:
        rows = [r for r in rows if any(compound.lower() in str(c.get('name') or '').lower()
                                       for c in r.get('compounds') or [])]
    if virus:
        rows = [r for r in rows if any(virus.lower() in str(v.get('name') or '').lower()
                                       for v in r.get('viruses') or [])]
    if year:
        rows = [r for r in rows if str(r.get('year') or '') == year]
    if q:
        rows = [r for r in rows if q in str(r.get('title') or '').lower()]
    if request.args.get('has_activity', '').lower() in ('1', 'true', 'yes'):
        rows = [r for r in rows if r.get('activity_hits')]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(200, max(1, int(request.args.get('page_size', 20))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'literature', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'corpus': doc.get('corpus'), 'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/compound-targets')
def chem_compound_targets():
    """ChEMBL-imported compound-target relations (plant-virus subset filterable)."""
    doc = load_json('docs/data/compound_target.json')
    rows = list(doc.get('relations') or [])
    scope = (request.args.get('organism_scope') or '').strip().lower()
    if scope == 'plant':
        ti = load_json('docs/data/target_index.json')
        virus_names = {str(v.get('virus') or '').strip().lower()
                       for v in ti.get('targets') or [] if v.get('virus')}
        rows = [r for r in rows if str(r.get('target_organism') or '').strip().lower() in virus_names]
    compound = (request.args.get('compound') or '').strip()
    organism = (request.args.get('organism') or '').strip()
    stype = (request.args.get('standard_type') or '').strip().upper()
    q = (request.args.get('q') or '').strip().lower()
    if compound:
        rows = [r for r in rows if compound.lower() in str(r.get('compound_name') or '').lower()
                or compound.lower() == str(r.get('compound_id') or '').lower()]
    if organism:
        rows = [r for r in rows if organism.lower() in str(r.get('target_organism') or '').lower()]
    if stype:
        rows = [r for r in rows if str(r.get('standard_type') or '').upper() == stype]
    if q:
        rows = [r for r in rows if q in ' '.join(str(r.get(k) or '') for k in
                ('compound_name', 'target_pref_name', 'target_organism')).lower()]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'compound_targets', 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/similar', methods=['GET', 'POST'])
def chem_similar():
    """Tanimoto search over the pre-computed Morgan fingerprints."""
    from rdkit import Chem, DataStructs
    from rdkit.Chem import AllChem

    body = request.get_json(silent=True) or {}
    smiles = (body.get('smiles') if isinstance(body, dict) else None) or request.args.get('smiles')
    if not smiles:
        return _err(400, 'smiles is required (query parameter or JSON body)')
    try:
        top = min(100, max(1, int(body.get('top') or request.args.get('top', 20))))
        threshold = float(body.get('threshold') or request.args.get('threshold', 0.0))
    except (TypeError, ValueError):
        return _err(400, 'top/threshold must be numeric')
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return _err(400, 'invalid SMILES')
    qfp = AllChem.GetMorganFingerprintAsBitVect(mol, 2, 2048)
    doc = load_json('docs/data/compound_fp.json')
    hits = []
    for row in doc.get('compounds') or []:
        try:
            fp = DataStructs.CreateFromBitString(row['fp_bits'])
        except Exception:
            continue
        sim = DataStructs.TanimotoSimilarity(qfp, fp)
        if sim >= threshold:
            hits.append({
                'compound_id': row.get('compound_id'),
                'name': row.get('name'),
                'pubchem_cid': row.get('pubchem_cid'),
                'formula': row.get('formula'),
                'mw': row.get('mw'),
                'n_viruses': row.get('n_viruses'),
                'similarity': round(sim, 4),
            })
    hits.sort(key=lambda r: r['similarity'], reverse=True)
    return _json({'meta': {'query_smiles': smiles, 'method': doc.get('method'),
                           'threshold': threshold, 'total_hits': len(hits),
                           'returned': min(top, len(hits))},
                  'data': hits[:top]})


# ---------------------------------------------------------------------------
# 病害层：病害实体 + 病毒共现链接（31.disease_entities）
# 数据源优先级（读时探测）：curated > validated > scoped > raw。
# curated = 364 条 supported/candidate 逐条人工复核后通过的 207 条链接；
# validated = 规则门控层（171 supported / 193 candidate / 10,466 rejected）；
# 缺失证据层时证据参数被忽略，链接一律 unverified。
# ---------------------------------------------------------------------------

_DISEASE_DATA_FILES = (
    ('docs/data/disease_index_curated_v3.json', 'disease_index_curated_v3.json'),
    ('docs/data/disease_index_curated_v2.json', 'disease_index_curated_v2.json'),
    ('docs/data/disease_index_curated.json', 'disease_index_curated.json'),
    ('docs/data/disease_index_validated.json', 'disease_index_validated.json'),
    ('docs/data/disease_index_scoped.json', 'disease_index_scoped.json'),
    ('docs/data/disease_index.json', 'disease_index.json'),
)
_DISEASE_AUDIT_FILE = 'docs/data/disease_audit.json'
_CURATION_AUDIT_FILE = 'docs/data/disease_curation_audit.json'
_EVIDENCE_MODES = {
    'supported': ('supported', 'curated'),
    'candidate': ('supported', 'curated', 'candidate'),   # full reviewed pool
    'all': None,                                          # no link-level filtering
}


def _disease_doc():
    """Pick curated > validated > scoped > raw; normalise curated tier markers."""
    for rel, label in _DISEASE_DATA_FILES:
        if os.path.exists(os.path.join(ROOT, rel)):
            doc = load_json(rel)
            if 'disease_index_curated' in label:
                for d in doc.get('diseases') or []:
                    for v in d.get('viruses') or []:
                        if isinstance(v, dict):
                            v['evidence_status'] = 'curated'
            return doc, rel, label
    raise FileNotFoundError('disease index not built yet: docs/data/disease_index.json')


def _disease_has_evidence(doc):
    """True when at least one link carries an evidence_status field."""
    for d in doc.get('diseases') or []:
        for v in d.get('viruses') or []:
            if isinstance(v, dict) and v.get('evidence_status'):
                return True
    return False


def _evidence_counts(doc):
    """Whole-index link counts by evidence_status."""
    counts = {'supported': 0, 'curated': 0, 'candidate': 0, 'rejected': 0, 'unverified': 0}
    for d in doc.get('diseases') or []:
        for v in d.get('viruses') or []:
            st = str((v or {}).get('evidence_status') or 'unverified').lower()
            counts[st] = counts.get(st, 0) + 1
    return counts


def _link_evidence(v):
    """Copy a link with a normalised evidence_status (unverified when absent)."""
    if not isinstance(v, dict):
        return v
    st = v.get('evidence_status')
    if st is None:
        out = dict(v)
        out['evidence_status'] = 'unverified'
        return out
    if not isinstance(st, str):
        out = dict(v)
        out['evidence_status'] = str(st)
        return out
    return v


def _disease_audit():
    """Audit summary from disease_audit.json; null fields when the file/keys are absent."""
    path = os.path.join(ROOT, _DISEASE_AUDIT_FILE)
    if not os.path.exists(path):
        return None
    try:
        doc = load_json(_DISEASE_AUDIT_FILE)
    except (OSError, ValueError):
        return None
    st = doc.get('stats') or {}
    return {
        'generated': doc.get('generated'),
        'links_sampled': st.get('links_sampled'),
        'supported': st.get('supported'),
        'weak': st.get('weak'),
        'wrong': st.get('wrong'),
        'no_snippet': st.get('no_snippet'),
        'precision_point': st.get('precision_point'),
        'strict_precision': st.get('strict_precision'),
        'strict_precision_ci95': st.get('strict_precision_ci95'),
        'lenient_precision': st.get('lenient_precision'),
        'estimated_supported_links': st.get('estimated_supported_links'),
    }


def _disease_curation_audit():
    """Manual-review summary from disease_curation_audit.json."""
    if not os.path.exists(os.path.join(ROOT, _CURATION_AUDIT_FILE)):
        return None
    try:
        doc = load_json(_CURATION_AUDIT_FILE)
    except (OSError, ValueError):
        return None
    v = doc.get('verdicts') or {}
    curated = sum((v.get(k) or {}).get('true', 0) for k in ('supported', 'candidate'))
    return {
        'generated': doc.get('generated'),
        'reviewed': doc.get('reviewed'),
        'verdicts': v,
        'precision_supported': doc.get('precision_supported'),
        'precision_candidate': doc.get('precision_candidate'),
        'curated_links': curated,
    }


def _disease_eppo():
    rel = 'docs/data/disease_eppo.json'
    if not os.path.exists(os.path.join(ROOT, rel)):
        return None
    return load_json(rel)


def _disease_sources(d):
    """Source labels attached to one disease: link-level sources + first_seen + EPPO."""
    out = []
    for v in d.get('viruses') or []:
        s = v.get('source')
        if s and s not in out:
            out.append(s)
    fs = (d.get('first_seen') or {}).get('source')
    if fs and fs not in out:
        out.append(fs)
    if d.get('eppo_code') and 'EPPO' not in out:
        out.append('EPPO')
    return out


def _disease_matches(d, q, virus, source, confidence, scope):
    links = d.get('viruses') or []
    if confidence and str(d.get('confidence') or '').lower() != confidence:
        return False
    if source:
        if source not in {str(s).lower() for s in _disease_sources(d)}:
            return False
    if scope and not any(str(v.get('virus_scope') or '').lower() == scope for v in links):
        return False
    if virus:
        vl = virus.lower()
        if not any(vl in str(v.get('virus') or '').lower() for v in links):
            return False
    if q:
        hay = [d.get('name'), d.get('disease_id')]
        hay.extend(v.get('virus') for v in links)
        if q not in ' '.join(str(x or '') for x in hay).lower():
            return False
    return True


@app.route('/api/v1/diseases')
def diseases_list():
    """Disease entities PVDB-D with their virus co-occurrence links.

    Data is passed through unchanged; ``meta.data_source`` names the file in use.
    Params: q, virus, source, confidence, scope, evidence, sort, order, page, page_size.
    ``evidence`` is supported (default) | candidate (supported+candidate) | all and is
    ignored when the validated layer (link-level evidence_status) is not built.
    """
    try:
        doc, rel, _label = _disease_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    evidence_arg = (request.args.get('evidence') or 'supported').strip().lower()
    if evidence_arg not in _EVIDENCE_MODES:
        return _err(400, "evidence must be one of: supported, candidate, all")
    has_evidence = _disease_has_evidence(doc)
    allowed = _EVIDENCE_MODES[evidence_arg] if has_evidence else None
    ev_effective = evidence_arg if has_evidence else 'all'
    ev_note = None if has_evidence else (
        'validated layer not built: no link-level evidence_status; '
        'the evidence parameter is ignored and every link is unverified')

    rows = list(doc.get('diseases') or [])
    if allowed is not None:
        kept = []
        for r in rows:
            links = [v for v in (r.get('viruses') or [])
                     if str(v.get('evidence_status') or '').lower() in allowed]
            if links:
                row = dict(r)
                row['viruses'] = links
                kept.append(row)
        rows = kept

    q = (request.args.get('q') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip()
    source = (request.args.get('source') or '').strip().lower()
    confidence = (request.args.get('confidence') or '').strip().lower()
    scope = (request.args.get('scope') or '').strip().lower()
    if q or virus or source or confidence or scope:
        rows = [r for r in rows if _disease_matches(r, q, virus, source, confidence, scope)]

    sort = (request.args.get('sort') or 'name').strip()
    order = -1 if (request.args.get('order') or 'asc').lower() == 'desc' else 1
    if sort in ('n_viruses', 'viruses', 'links'):
        rows.sort(key=lambda r: len(r.get('viruses') or []), reverse=(order < 0))
    elif sort == 'disease_id':
        rows.sort(key=lambda r: str(r.get('disease_id') or ''), reverse=(order < 0))
    else:
        rows.sort(key=lambda r: str(r.get('name') or '').lower(), reverse=(order < 0))

    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = []
    for r in rows[start:start + page_size]:
        row = dict(r)
        row['viruses'] = [_link_evidence(v) for v in (r.get('viruses') or [])]
        page_rows.append(row)
    return _json({'meta': {'module': 'diseases', 'dataset': 'diseases',
                           'data_source': rel, 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'sources': doc.get('sources'),
                           'stats': doc.get('stats'),
                           'evidence': evidence_arg,
                           'evidence_effective': ev_effective,
                           'evidence_applied': has_evidence,
                           'evidence_note': ev_note,
                           'evidence_counts': _evidence_counts(doc) if has_evidence else None},
                  'data': page_rows},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/diseases/stats')
def diseases_stats():
    """Disease layer counts, validated-layer stats and the 150-link audit summary."""
    try:
        doc, rel, _label = _disease_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    eppo = _disease_eppo()
    has_evidence = _disease_has_evidence(doc)
    stats = dict(doc.get('stats') or {})
    stats['validated_stats'] = doc.get('stats') if rel.endswith('disease_index_validated.json') else None
    stats['curated_stats'] = doc.get('stats') if 'disease_index_curated' in rel else None
    stats['evidence_counts'] = _evidence_counts(doc) if has_evidence else None
    stats['audit'] = _disease_audit()
    stats['curation_audit'] = _disease_curation_audit()
    return _json({'meta': {'module': 'diseases', 'dataset': 'stats',
                           'data_source': rel,
                           'generated': doc.get('generated'),
                           'sources': doc.get('sources'),
                           'evidence_available': has_evidence,
                           'audit_source': _DISEASE_AUDIT_FILE if stats['audit'] else None,
                           'eppo_file': 'docs/data/disease_eppo.json' if eppo else None,
                           'eppo_stats': (eppo or {}).get('stats'),
                           'eppo_generated': (eppo or {}).get('generated')},
                  'data': stats})


@app.route('/api/v1/diseases/<path:disease_id>')
def disease_detail(disease_id):
    """One disease by PVDB-D id or exact name (case-insensitive).

    Every link is returned with its evidence_status (unverified when the validated
    layer is not built) plus gate_reasons when the audit stored them.
    """
    try:
        doc, rel, _label = _disease_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    has_evidence = _disease_has_evidence(doc)
    low = disease_id.strip().lower()
    for r in doc.get('diseases') or []:
        if str(r.get('disease_id') or '').lower() == low or \
           str(r.get('name') or '').lower() == low:
            row = dict(r)
            row['viruses'] = [_link_evidence(v) for v in (r.get('viruses') or [])]
            return _json({'meta': {'module': 'diseases', 'dataset': 'diseases',
                                   'data_source': rel,
                                   'generated': doc.get('generated'),
                                   'evidence_available': has_evidence},
                          'data': row})
    return _err(404, 'disease not found: %s' % disease_id)


# ---------------------------------------------------------------------------
# 防控/检测层：管理措施 + 检测方法（30.control_detection）
# 数据源优先级（读时探测）：control_index_v2.json（EPPO datasheet 合并层）>
# control_index.json（基线层）。meta.data_source 如实给出实际读取的文件；
# datasheet 文件缺失时 v2 仍存在，meta.datasheet.status = missing。
# 定位：防控/检测（检疫/认证/检验/取样/途径风险控制 + PCR/ELISA/血清学/测序/
# 目检/媒介控制），不是药物或抗病毒治疗。
# ---------------------------------------------------------------------------

_CONTROL_DATA_FILES = (
    ('docs/data/control_index_v2.json', 'control_index_v2.json (EPPO datasheet merge)'),
    ('docs/data/control_index.json', 'control_index.json (base layer)'),
)
_CONTROL_DATASHEET_FILE = 'docs/data/control_eppo_datasheet.json'
_CONTROL_CATEGORIES = (
    ('quarantine', 'Quarantine', '检疫'),
    ('certification', 'Certification', '认证'),
    ('inspection', 'Inspection', '检验'),
    ('diagnostic_protocol', 'Diagnostic protocol', '诊断协议'),
    ('pcr_rt_pcr', 'PCR / RT-PCR', 'PCR/RT-PCR'),
    ('elisa', 'ELISA', 'ELISA'),
    ('serology', 'Serology', '血清学'),
    ('visual_inspection', 'Visual inspection', '目视检查'),
    ('sampling', 'Sampling', '取样'),
    ('sequencing', 'Sequencing', '测序'),
    ('vector_control', 'Vector control', '媒介控制'),
    ('pathway_risk_control', 'Pathway risk control', '途径风险控制'),
)
_CONTROL_CATEGORY_KEYS = tuple(k for k, _en, _zh in _CONTROL_CATEGORIES)
_CONTROL_COVERAGE_RANK = {
    'none': 0, 'design_only': 1, 'literature_fragment': 2,
    'literature_keyword': 3, 'review_text': 4, 'datasheet_quote': 5,
    'official_status': 6,
}
_CONTROL_EVIDENCE_KEYS = ('official_status', 'sentence_quote', 'datasheet_quote',
                          'review_text', 'in_silico_design', 'keyword')


def _control_doc():
    """Pick the merged datasheet layer, falling back to the base layer."""
    for rel, label in _CONTROL_DATA_FILES:
        if os.path.exists(os.path.join(ROOT, rel)):
            return load_json(rel), rel, label
    raise FileNotFoundError(
        'control index not built yet: docs/data/control_index.json')


def _control_evidence_match(rec, wanted):
    """True when a record falls in any requested evidence bucket."""
    if not wanted:
        return True
    cls = str(rec.get('evidence_class') or '').lower()
    conf = str(rec.get('confidence') or '').lower()
    hit = set()
    if cls == 'official_status' or conf == 'official_status':
        hit.add('official_status')
    if conf == 'sentence_quote':
        hit.add('sentence_quote')
    if cls == 'datasheet_quote':
        hit.add('datasheet_quote')
    if conf == 'review_text':
        hit.add('review_text')
    if cls == 'in_silico_design':
        hit.add('in_silico_design')
    if cls in ('literature_title_keyword', 'literature_fragment'):
        hit.add('keyword')
    return bool(hit & wanted)


def _control_vocabulary(doc):
    """The 12 fixed categories, hydrating counts from stats.by_category."""
    by_cat = (doc.get('stats') or {}).get('by_category') or {}
    present = {str(v.get('key')): v for v in (doc.get('vocabulary') or [])
               if isinstance(v, dict)}
    out = []
    for key, label_en, label_zh in _CONTROL_CATEGORIES:
        src = dict(present.get(key) or {})
        row = dict(by_cat.get(key) or {})
        merged = {
            'key': key,
            'label_en': src.get('label_en') or label_en,
            'label_zh': src.get('label_zh') or label_zh,
            'records': row.get('records', src.get('records', 0)),
            'viruses': row.get('viruses', src.get('viruses', 0)),
            'coverage_level': row.get('coverage_level',
                                      src.get('coverage_level', 'none')),
            'datasheet_records': row.get('datasheet_records',
                                         src.get('datasheet_records', 0)),
            'records_design_only': row.get('records_design_only',
                                           src.get('records_design_only', 0)),
            'records_quote_supported': row.get('records_quote_supported',
                                               src.get('records_quote_supported', 0)),
            'evidence_classes': row.get('evidence_classes',
                                        src.get('evidence_classes') or []),
        }
        merged['covered'] = bool(merged['records'])
        merged['coverage_rank'] = _CONTROL_COVERAGE_RANK.get(
            merged['coverage_level'], 0)
        out.append(merged)
    return out


def _control_datasheet_meta(doc):
    stats = doc.get('stats') or {}
    merge = doc.get('datasheet_merge') or {}
    present = os.path.exists(os.path.join(ROOT, _CONTROL_DATASHEET_FILE))
    status = (stats.get('datasheet_file_status') or merge.get('datasheet_status')
              or ('merged' if present else 'missing'))
    return {
        'file': _CONTROL_DATASHEET_FILE,
        'present': present,
        'status': status,
        'records': stats.get('datasheet_records', 0),
        'records_in_file': stats.get('datasheet_records_in_file', 0),
        'by_category': stats.get('by_datasheet_category') or {},
        'merge': merge or None,
    }


@app.route('/api/v1/control/stats')
def control_stats():
    """Control & detection layer stats: the 12 categories plus datasheet counts.

    Records come from docs/data/control_index_v2.json (EPPO datasheet merge)
    when built, else the base control_index.json; ``meta.data_source`` names the
    file actually read. The layer covers management measures and detection
    methods, not drugs or antiviral treatment.
    """
    try:
        doc, rel, label = _control_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    stats = dict(doc.get('stats') or {})
    vocabulary = _control_vocabulary(doc)
    ds = _control_datasheet_meta(doc)
    data = {
        'vocabulary': vocabulary,
        'by_category': stats.get('by_category') or {},
        'stats': stats,
        'datasheet': ds,
        'positioning': {
            'layer': 'control_and_detection',
            'covers': 'management measures + detection methods',
            'not': 'drugs / antiviral treatment',
            'sources': ['primer design layer (docs/data/primers/primer_reference.tsv)',
                        'DPV review prose', 'EPPO datasheet',
                        'literature title/abstract keywords'],
            'evidence_legend': {
                'official_status': 'EPPO official regulatory status (highest tier)',
                'datasheet_quote': 'verbatim sentence from the EPPO datasheet',
                'sentence_quote': 'datasheet sentence-level quote confidence',
                'review_text': 'DPV review prose, no protocol implied',
                'in_silico_design': 'primer/probe design output; not wet-lab validated',
                'keyword': 'method token found in a paper title/abstract or fragment',
            },
        },
    }
    return _json({'meta': {'module': 'control', 'dataset': 'stats',
                           'data_source': rel, 'data_source_kind': label,
                           'generated': doc.get('generated'),
                           'base_generated': doc.get('base_generated'),
                           'categories_total': len(_CONTROL_CATEGORIES),
                           'categories_covered': sum(
                               1 for v in vocabulary if v['records']),
                           'datasheet_file': ds['file'],
                           'datasheet_status': ds['status'],
                           'datasheet_present': ds['present'],
                           'sources': doc.get('sources'),
                           'source_file_present': True},
                  'data': data},
                 headers={'X-Total-Count': str(stats.get('rows', 0))})


@app.route('/api/v1/control/records')
def control_records():
    """Filtered, paginated control/detection records (PVDB-M).

    Params:
      category   one of the 12 vocabulary keys (exact)
      q          fuzzy over action_text / virus / method_label (case-insensitive)
      virus      exact virus name (case-insensitive)
      evidence   comma-separated any of: official_status, sentence_quote,
                 datasheet_quote, review_text, in_silico_design, keyword
      page, page_size (default 50, max 500)
    """
    try:
        doc, rel, label = _control_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))

    category = (request.args.get('category') or '').strip()
    if category and category not in _CONTROL_CATEGORY_KEYS:
        return _err(400, 'unknown category: %s' % category,
                    allowed=list(_CONTROL_CATEGORY_KEYS))
    q = (request.args.get('q') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip().lower()
    evidence_arg = (request.args.get('evidence') or '').strip().lower()
    wanted = set()
    if evidence_arg:
        for token in evidence_arg.split(','):
            token = token.strip()
            if not token:
                continue
            if token not in _CONTROL_EVIDENCE_KEYS:
                return _err(400, 'unknown evidence: %s' % token,
                            allowed=list(_CONTROL_EVIDENCE_KEYS))
            wanted.add(token)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')

    rows = list(doc.get('records') or [])
    if category:
        rows = [r for r in rows if r.get('method_category') == category]
    if virus:
        rows = [r for r in rows
                if str(r.get('virus') or '').strip().lower() == virus]
    if q:
        rows = [r for r in rows
                if q in str(r.get('action_text') or '').lower()
                or q in str(r.get('virus') or '').lower()
                or q in str(r.get('method_label') or '').lower()]
    if wanted:
        rows = [r for r in rows if _control_evidence_match(r, wanted)]

    rows.sort(key=lambda r: (str(r.get('record_id') or ''),))
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    ds = _control_datasheet_meta(doc)
    return _json({'meta': {'module': 'control', 'dataset': 'records',
                           'data_source': rel, 'data_source_kind': label,
                           'generated': doc.get('generated'),
                           'base_generated': doc.get('base_generated'),
                           'total': total, 'page': page,
                           'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'category': category or None,
                           'q': q or None,
                           'virus': virus or None,
                           'evidence': sorted(wanted) or None,
                           'evidence_allowed': list(_CONTROL_EVIDENCE_KEYS),
                           'datasheet_file': ds['file'],
                           'datasheet_status': ds['status'],
                           'datasheet_present': ds['present']},
                  'data': page_rows},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/control/categories')
def control_categories():
    """The 12 control/detection categories with record, virus and coverage counts."""
    try:
        doc, rel, label = _control_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    vocabulary = _control_vocabulary(doc)
    ds = _control_datasheet_meta(doc)
    return _json({'meta': {'module': 'control', 'dataset': 'categories',
                           'data_source': rel, 'data_source_kind': label,
                           'generated': doc.get('generated'),
                           'total': len(vocabulary),
                           'covered': sum(1 for v in vocabulary if v['records']),
                           'datasheet_file': ds['file'],
                           'datasheet_status': ds['status'],
                           'datasheet_present': ds['present'],
                           'coverage_rank': _CONTROL_COVERAGE_RANK},
                  'data': vocabulary},
                 headers={'X-Total-Count': str(len(vocabulary))})


# ---------------------------------------------------------------------------
# miRNA 靶标层（33.mirna_targets）：宿主 miRNA → 病毒基因组/转录本预测
# 数据源：docs/data/mirna_target_index.json（边 + 统计）、
#         docs/data/mirna_host_chain.json（宿主-病毒链聚合）。
# 定位：PAmiRDB 三算法共识（miRanda + psRNATarget + RNAhybrid）的计算预测，
# 不是实验验证；PVDB-T 挂接按基因名称推断，也不是实验证据。
# 文件缺失时返回 404 + "layer building, check 33.mirna_targets" 提示；
# meta.data_source 如实给出实际读取的文件。
# ---------------------------------------------------------------------------

_MIRNA_TARGET_FILE = 'docs/data/mirna_target_index.json'
_MIRNA_CHAIN_FILE = 'docs/data/mirna_host_chain.json'
_MIRNA_MISSING_HINT = 'layer building, check 33.mirna_targets'


def _mirna_missing(rel, what):
    return _err(404, 'miRNA %s layer not built yet: %s (%s)'
                % (what, rel, _MIRNA_MISSING_HINT),
                data_source=rel, hint=_MIRNA_MISSING_HINT,
                build='33.mirna_targets')


def _mirna_num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _mirna_seed_true(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or '').strip().lower() in ('true', '1', 'yes', 'y')


def _mirna_consensus_counts(edges):
    out = {}
    for e in edges:
        key = str((e or {}).get('consensus_level') or '').upper()
        out[key] = out.get(key, 0) + 1
    return out


def _mirna_status_counts(edges):
    out = {}
    for e in edges:
        key = str((e or {}).get('status') or 'unknown')
        out[key] = out.get(key, 0) + 1
    return out


def _mirna_target_stats(doc):
    """Stats from the file, with counts derived from edges/mirnas when absent."""
    edges = doc.get('edges') or []
    mirnas = doc.get('mirnas') or []
    stats = dict(doc.get('stats') or {})
    consensus = dict(stats.get('by_consensus') or {})
    for key, val in _mirna_consensus_counts(edges).items():
        if _mirna_num(consensus.get(key)) is None:
            consensus[key] = val
    for key in ('MEDIUM', 'HIGH', 'LOW'):
        consensus.setdefault(key, 0)
    status = dict(stats.get('by_status') or {}) or _mirna_status_counts(edges)
    n_edges = _mirna_num(stats.get('edges'))
    if n_edges is None:
        n_edges = len(edges)
    n_mirnas = _mirna_num(stats.get('mirnas'))
    if n_mirnas is None:
        n_mirnas = len(mirnas)
    n_viruses = _mirna_num(stats.get('viruses'))
    if n_viruses is None:
        n_viruses = len({e.get('virus_acc') or e.get('virus_name')
                         for e in edges
                         if e.get('virus_acc') or e.get('virus_name')})
    n_hosts = _mirna_num(stats.get('host_species'))
    if n_hosts is None:
        n_hosts = len({e.get('host_species') for e in edges if e.get('host_species')})
    n_pvdb = _mirna_num(stats.get('linked_pvdb_targets'))
    if n_pvdb is None:
        n_pvdb = len({e.get('pvdb_target_id') for e in edges if e.get('pvdb_target_id')})
    medium = _mirna_num(consensus.get('MEDIUM')) or 0
    return {
        'stats': {
            'mirnas': n_mirnas,
            'viruses': n_viruses,
            'edges': n_edges,
            'by_consensus': consensus,
            'by_status': status,
            'linked_pvdb_targets': n_pvdb,
            'host_species': n_hosts,
            'by_family_top10': stats.get('by_family_top10') or [],
            'medium_share': round(medium / n_edges, 4) if n_edges else None,
        },
        'medium': medium,
        'edges': edges,
    }


def _mirna_positioning():
    return {
        'layer': 'mirna_targets',
        'direction': 'host miRNA -> viral genome/transcript',
        'consensus': 'PAmiRDB three-algorithm consensus',
        'algorithms': ['miRanda', 'psRNATarget', 'RNAhybrid'],
        'evidence_level': 'computational prediction',
        'not': 'experimental validation',
        'pvdb_target_link': 'name-based inference, not experimental evidence',
        'caveat': 'Predicted binding sites do not establish cleavage or '
                  'translational repression; confirm experimentally.',
    }


@app.route('/api/v1/mirna/stats')
def mirna_stats():
    """miRNA target layer stats: edges, miRNAs, viruses, consensus and hosts.

    Reads docs/data/mirna_target_index.json. ``meta.data_source`` names the file
    actually read; a missing file returns 404 with the build hint
    ``layer building, check 33.mirna_targets``. Counts fall back to the edges /
    mirnas arrays when ``stats`` omits them.
    """
    if not os.path.exists(os.path.join(ROOT, _MIRNA_TARGET_FILE)):
        return _mirna_missing(_MIRNA_TARGET_FILE, 'target index')
    doc = load_json(_MIRNA_TARGET_FILE)
    derived = _mirna_target_stats(doc)
    stats = derived['stats']
    chain_present = os.path.exists(os.path.join(ROOT, _MIRNA_CHAIN_FILE))
    data = {
        'stats': stats,
        'positioning': _mirna_positioning(),
        'files': {
            'target_index': {'path': _MIRNA_TARGET_FILE, 'present': True},
            'host_chain': {'path': _MIRNA_CHAIN_FILE, 'present': chain_present},
        },
    }
    return _json({'meta': {'module': 'mirna', 'dataset': 'stats',
                           'data_source': _MIRNA_TARGET_FILE,
                           'data_source_kind': 'mirna_target_index.json',
                           'generated': doc.get('generated'),
                           'consensus_levels': sorted(
                               k for k in (stats.get('by_consensus') or {})
                               if k not in ('HIGH', 'MEDIUM', 'LOW')),
                           'medium_share': stats['medium_share'],
                           'files': data['files'],
                           'layer': 'mirna_targets',
                           'evidence_level': 'computational prediction'},
                  'data': data},
                 headers={'X-Total-Count': str(stats['edges'])})


@app.route('/api/v1/mirna/edges')
def mirna_edges():
    """Filtered, paginated predicted miRNA–virus target edges.

    Data: docs/data/mirna_target_index.json (passed through unchanged;
    ``meta.data_source`` names the file). Params:
      q             fuzzy over edge_id / miRNA id+name / virus name+acc+family /
                    gene / product / host species (case-insensitive)
      consensus     exact consensus_level (HIGH / MEDIUM / LOW, case-insensitive)
      status        exact status (case-insensitive)
      seed_perfect  true|false|1|0|yes|no
      host          exact host_species (case-insensitive)
      virus         case-insensitive substring of virus name or accession
      gene          case-insensitive substring of the target gene
      page, page_size (default 50, max 500)
    Rows are predictions, not experimental validation.
    """
    if not os.path.exists(os.path.join(ROOT, _MIRNA_TARGET_FILE)):
        return _mirna_missing(_MIRNA_TARGET_FILE, 'target index')
    doc = load_json(_MIRNA_TARGET_FILE)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except (TypeError, ValueError):
        return _err(400, 'page/page_size must be integers')

    seed_arg = (request.args.get('seed_perfect') or '').strip().lower()
    seed_want = None
    if seed_arg:
        if seed_arg in ('true', '1', 'yes', 'y'):
            seed_want = True
        elif seed_arg in ('false', '0', 'no', 'n'):
            seed_want = False
        else:
            return _err(400, 'seed_perfect must be one of: true, false, 1, 0, yes, no')

    q = (request.args.get('q') or '').strip().lower()
    consensus = (request.args.get('consensus') or '').strip()
    status = (request.args.get('status') or '').strip()
    host = (request.args.get('host') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip().lower()
    gene = (request.args.get('gene') or '').strip().lower()

    mir_by_id = {m.get('mirna_id'): m
                 for m in (doc.get('mirnas') or []) if isinstance(m, dict)}
    rows = list(doc.get('edges') or [])

    def hay(e):
        m = mir_by_id.get(e.get('mirna_id')) or {}
        return ' '.join(str(x or '') for x in (
            e.get('edge_id'), e.get('mirna_id'), m.get('name'),
            e.get('virus_name'), e.get('virus_acc'), e.get('virus_family'),
            e.get('gene'), e.get('product'), e.get('host_species'))).lower()

    if consensus:
        want = consensus.lower()
        rows = [e for e in rows
                if str(e.get('consensus_level') or '').lower() == want]
    if status:
        want = status.lower()
        rows = [e for e in rows if str(e.get('status') or '').lower() == want]
    if seed_want is not None:
        rows = [e for e in rows
                if _mirna_seed_true(e.get('seed_perfect')) == seed_want]
    if host:
        rows = [e for e in rows
                if str(e.get('host_species') or '').strip().lower() == host]
    if virus:
        rows = [e for e in rows
                if virus in (str(e.get('virus_name') or '') + ' ' +
                             str(e.get('virus_acc') or '')).lower()]
    if gene:
        rows = [e for e in rows
                if gene in str(e.get('gene') or '').lower()]
    if q:
        rows = [e for e in rows if q in hay(e)]

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    return _json({'meta': {'module': 'mirna', 'dataset': 'edges',
                           'data_source': _MIRNA_TARGET_FILE,
                           'data_source_kind': 'mirna_target_index.json',
                           'generated': doc.get('generated'),
                           'total': total, 'page': page,
                           'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'filters': {
                               'q': q or None,
                               'consensus': consensus or None,
                               'status': status or None,
                               'seed_perfect': seed_want,
                               'host': host or None,
                               'virus': virus or None,
                               'gene': gene or None,
                           },
                           'layer': 'mirna_targets',
                           'evidence_level': 'computational prediction',
                           'pvdb_target_link': 'name-based inference, '
                                               'not experimental evidence'},
                  'data': page_rows},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/mirna/chain')
def mirna_chain():
    """Host–virus miRNA chain aggregates from docs/data/mirna_host_chain.json.

    Params: host (exact host_species, case-insensitive), virus (case-insensitive
    substring of virus name/accession), page, page_size (default 50, max 500).
    ``stats`` and ``loops`` are returned alongside the paginated ``data`` pairs;
    ``meta.data_source`` names the file actually read. Pairs are aggregated
    predictions, not validated host–virus interactions.
    """
    if not os.path.exists(os.path.join(ROOT, _MIRNA_CHAIN_FILE)):
        return _mirna_missing(_MIRNA_CHAIN_FILE, 'host chain')
    doc = load_json(_MIRNA_CHAIN_FILE)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except (TypeError, ValueError):
        return _err(400, 'page/page_size must be integers')
    host = (request.args.get('host') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip().lower()

    rows = list(doc.get('pairs') or [])
    if host:
        rows = [p for p in rows
                if str(p.get('host_species') or '').strip().lower() == host]
    if virus:
        rows = [p for p in rows
                if virus in (str(p.get('virus_name') or '') + ' ' +
                             str(p.get('virus_acc') or '')).lower()]

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    loops = doc.get('loops') or []
    stats = doc.get('stats') or {}
    include_loops = (request.args.get('include_loops') or '').strip().lower() in (
        '1', 'true', 'yes')
    payload = {'meta': {'module': 'mirna', 'dataset': 'chain',
                        'data_source': _MIRNA_CHAIN_FILE,
                        'data_source_kind': 'mirna_host_chain.json',
                        'generated': doc.get('generated'),
                        'total': total, 'page': page,
                        'page_size': page_size,
                        'pages': max(1, -(-total // page_size)),
                        'filters': {'host': host or None,
                                    'virus': virus or None},
                        'loops_total': len(loops),
                        'hosts_with_self_loop': stats.get('hosts_with_self_loop'),
                        'include_loops': include_loops,
                        'layer': 'mirna_host_chain',
                        'evidence_level': 'aggregated predictions, '
                                          'not validated interactions'},
               'stats': stats,
               'data': page_rows}
    if include_loops:
        payload['loops'] = loops
    return _json(payload, headers={'X-Total-Count': str(total)})


# ---------------------------------------------------------------------------
# 文献挖掘层（33,325 篇句级抽取，各自带人工审计）：媒介/宿主/影响/抗性
# 每层证据分级 supported/candidate；审计在 docs/data/literature_mining_audit.json
# ---------------------------------------------------------------------------

_LITMIN_LAYERS = {
    'vector': ('docs/data/vector_literature.json', 'edges'),
    'host': ('docs/data/host_literature.json', 'edges'),
    'impact': ('docs/data/impact_literature.json', 'claims'),
    'resistance': ('docs/data/resistance_literature.json', 'claims'),
}


def _litmin_doc(layer):
    rel, _key = _LITMIN_LAYERS[layer]
    return load_json(rel)


@app.route('/api/v1/litmin/stats')
def litmin_stats():
    out = {}
    for layer, (rel, _key) in _LITMIN_LAYERS.items():
        try:
            doc = load_json(rel)
            st = dict(doc.get('stats') or {})
            audit_rel = 'docs/data/literature_mining_audit.json'
            out[layer] = {'stats': st, 'data_source': rel,
                          'audit': (load_json(audit_rel).get('layers') or {}).get(
                              os.path.basename(rel)) if os.path.exists(
                              os.path.join(ROOT, audit_rel)) else None}
        except (OSError, ValueError):
            out[layer] = {'stats': None, 'data_source': rel, 'audit': None}
    return _json({'meta': {'module': 'litmin', 'dataset': 'stats'}, 'data': out})


def _litmin_list(layer):
    rel, key = _LITMIN_LAYERS[layer]
    doc = _litmin_doc(layer)
    rows = list(doc.get(key) or [])
    q = (request.args.get('q') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip()
    ev = (request.args.get('evidence') or '').strip().lower()
    if q:
        rows = [r for r in rows if q in ' '.join(str(r.get(k) or '') for k in
                ('virus', 'vector_term', 'host_common', 'host_latin', 'gene',
                 'value_raw', 'claim_type', 'source_note', 'sentence')).lower()]
    if virus:
        rows = [r for r in rows if virus.lower() in str(r.get('virus') or '').lower()]
    if ev in ('supported', 'candidate'):
        rows = [r for r in rows if (r.get('evidence_status') or '').lower() == ev]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'litmin', 'dataset': layer, 'total': total,
                           'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'stats': doc.get('stats')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/litmin/vector')
def litmin_vector():
    return _litmin_list('vector')


@app.route('/api/v1/litmin/host')
def litmin_host():
    return _litmin_list('host')


@app.route('/api/v1/litmin/impact')
def litmin_impact():
    return _litmin_list('impact')


@app.route('/api/v1/litmin/resistance')
def litmin_resistance():
    return _litmin_list('resistance')


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    port = int(os.environ.get('PVDB_API_PORT', '5010'))
    app.run(host='127.0.0.1', port=port, threaded=True)
