# -*- coding: utf-8 -*-
"""Plant Virus DB — 全站统一只读 REST API（/api/v1/）。

设计：所有端点只读 GET；通用数据集路由 + 文档透传 + 少量手写端点。
数据清单与说明见 registry.py；接口目录 GET /api/v1，机器规范 openapi.json。
"""
import csv
import hashlib
import json
import os
import re
import threading
import time

from flask import Flask, Response, jsonify, make_response, request

from openapi import build_openapi
from registry import CUSTOM_ROUTES, DATASETS, MODULE_LABELS, PASSTHROUGH, _compounds, datasets_by_module
from sequences import SequenceIndex
from store import DatasetStore, canon, q_terms, _VIRUS_NAMES

ROOT = os.path.abspath(os.environ.get('PVDB_ROOT', os.path.join(os.path.dirname(__file__), "..", "..", '..')))
CACHE_DIR = os.environ.get('PVDB_API_CACHE', os.path.join(os.path.dirname(__file__), 'cache'))

app = Flask('pvdb_api')
app.url_map.strict_slashes = False
app.config['JSON_SORT_KEYS'] = False

STORE = DatasetStore(ROOT, CACHE_DIR)
SEQ = SequenceIndex(ROOT, CACHE_DIR)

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
    resp.headers['Access-Control-Allow-Methods'] = 'GET, POST, HEAD, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type, Accept'
    resp.headers['Access-Control-Expose-Headers'] = 'X-Total-Count, ETag, Retry-After'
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
        'license': 'MIT (code); CC BY 4.0 (original curated data) — see /license.html',
        'docs': '/help/api.html',
        'license_url': '/license.html',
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
    return _json(build_openapi(ROOT, base_url=request.url_root.rstrip('/')))


@app.route('/api/v1/openapi.yaml')
def openapi_yaml():
    import yaml
    spec = build_openapi(ROOT, base_url=request.url_root.rstrip('/'))
    body = yaml.safe_dump(spec, allow_unicode=True, sort_keys=False)
    return Response(body, mimetype='application/yaml')


@app.route('/api/v1/health')
def health():
    return _json({'status': 'ok', 'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                  'datasets': len(DATASETS), 'documents': sum(len(v) for v in PASSTHROUGH.values())})


@app.route('/api/v1/reference/sequence')
@app.route('/api/v1/reference/sequence/<path:accession>')
def reference_sequence(accession=None):
    """Residues for one accession (or ?accessions=A,B,C, max 50).

    ?format=json (default) | fasta; ?source=auto (default) | ref | full.
    FASTA offsets are indexed lazily on first use (ref ~0.5 s, full ~5 s).
    """
    fmt = (request.args.get('format') or 'json').lower()
    source = (request.args.get('source') or 'auto').lower()
    if fmt not in ('json', 'fasta'):
        return _err(400, 'format must be json or fasta')
    if source not in ('auto', 'ref', 'full'):
        return _err(400, 'source must be auto, ref or full')
    if accession:
        wanted = [accession]
    else:
        raw = (request.args.get('accessions') or '').strip()
        wanted = [a for a in raw.replace(' ', '').split(',') if a]
    if not wanted:
        return _err(400, 'provide an accession in the path or ?accessions=A,B')
    if len(wanted) > 50:
        return _err(400, 'at most 50 accessions per request')
    records, missing, bad = [], [], []
    for acc in wanted:
        try:
            rec = SEQ.get(acc, source=source)
        except ValueError:
            bad.append(acc)
            continue
        if rec:
            records.append(rec)
        else:
            missing.append(acc)
    if bad:
        return _err(400, 'invalid accession(s): %s' % ', '.join(bad),
                    hint='expected e.g. MW365399.1 or MW080369.1')
    if not records:
        return _err(404, 'accession not found in the sequence snapshots: %s'
                    % ', '.join(missing),
                    hint='try ?source=full, or check /api/v1/reference/sequences')
    if fmt == 'fasta':
        body = ''.join('>%s\n%s\n' % (r['accession'], r['sequence']) for r in records)
        resp = make_response(body, 200)
        resp.headers['Content-Type'] = 'text/x-fasta; charset=utf-8'
        resp.headers['X-Total-Count'] = str(len(records))
        return resp
    batch = not accession
    payload = {'meta': {'returned': len(records), 'missing': missing,
                        'source': records[0]['source']},
               'data': records if batch else records[0]}
    return _json(payload, headers={'X-Total-Count': str(len(records))})


# ---------------------------------------------------------------------------
# 手写端点
# ---------------------------------------------------------------------------

SEARCH_INDEX_PATHS = ('data/site/global_search_index.json',
                      'data/site/global_search_corpus.json')
CORPUS_TYPES = {'paper', 'gene'}


def _search_docs(dtype=None):
    """核心索引 + 文献/基因分片（分片可能尚未生成，缺失时静默跳过）。

    dtype=paper/gene 时只加载分片；其它已知类型只加载核心，避免每次请求
    都遍历 4 万条记录（KB tool 的 5s 超时主要耗在这里）。
    """
    out = []
    for rel in SEARCH_INDEX_PATHS:
        if dtype:
            is_corpus = rel.endswith('global_search_corpus.json')
            if is_corpus != (dtype in CORPUS_TYPES):
                continue
        try:
            out.append(load_json(rel))
        except (OSError, ValueError):
            continue
    return out


def _search_records(docs=None):
    recs = []
    for doc in (docs if docs is not None else _search_docs()):
        recs.extend(doc.get('records') or [])
    return recs


_SEARCH_POOL = {'stamp': None, 'items': []}

# Bounded result cache for /api/v1/search: identical queries (repeated by the
# RAG evaluation and the agent) return in O(1) until the underlying data files
# change — load_json reloads on mtime change, so the doc object identities in
# the cache key change too.
_SEARCH_RESULT_CACHE = {}
_SEARCH_RESULT_LOCK = threading.Lock()
_SEARCH_RESULT_MAX = 512
_SEARCH_RESULT_STAMP = {'stamp': None}


def _search_fuzzy_limits():
    """Caps for Pass-2 fuzzy matching (env-overridable, deterministic)."""
    try:
        max_checks = int(os.environ.get('PVDB_SEARCH_FUZZY_MAX', '6000') or 6000)
    except ValueError:
        max_checks = 6000
    try:
        budget_s = float(os.environ.get('PVDB_SEARCH_FUZZY_BUDGET_S', '2.0') or 2.0)
    except ValueError:
        budget_s = 2.0
    return max(0, max_checks), max(0.0, budget_s)


def _search_pool(dtype=None):
    """Precomputed (record, haystack) pairs; rebuilt only when the file changes."""
    docs = _search_docs(dtype)
    stamp = tuple(id(d) for d in docs) + (dtype,)
    if _SEARCH_POOL.get('stamp') == stamp:
        return _SEARCH_POOL['items']
    items = []
    for doc in docs:
        for rec in doc.get('records') or []:
            hay = ' '.join(str(rec.get(k, '')) for k in ('n', 's', 'a')).lower()
            items.append((rec, hay))
    _SEARCH_POOL['stamp'] = stamp
    _SEARCH_POOL['items'] = items
    return items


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
    all_docs = _search_docs()
    total_index = sum(int(d.get('meta', {}).get('total') or 0) for d in all_docs)
    docs = _search_docs(dtype) if dtype else all_docs
    docs_stamp = tuple(id(d) for d in all_docs)
    cache_key = (q, dtype or '', limit)
    with _SEARCH_RESULT_LOCK:
        if _SEARCH_RESULT_STAMP['stamp'] != docs_stamp:
            _SEARCH_RESULT_CACHE.clear()
            _SEARCH_RESULT_STAMP['stamp'] = docs_stamp
        cached_hits = _SEARCH_RESULT_CACHE.get(cache_key)
    if cached_hits is not None:
        return _json({'meta': {'total_index': total_index,
                               'returned': len(cached_hits), 'q': q, 'type': dtype},
                      'data': cached_hits})
    # ICTV/NCBI 互查 + 拼写容错：别名索引把查询扩展到同一物种的其它写法
    terms = [t.lower() for t in q_terms(q)]
    idx = getattr(_VIRUS_NAMES, 'names', None) if _VIRUS_NAMES is not None else None
    hits, fuzzy_pool = [], []
    # Pass 1: precomputed substring scan over n/s/a only.
    for rec, hay in _search_pool(dtype):
        if dtype and rec.get('t') != dtype:
            continue
        if any(t in hay for t in terms):
            hits.append(rec)
            if len(hits) >= limit:
                break
        elif idx is not None and idx.ready and rec.get('t') in (None, 'virus'):
            fuzzy_pool.append(rec)
    # Pass 2: fuzzy alias matching only when substring search is short.
    # Bounded in both candidate count and wall-clock budget so a pathological
    # query can never pin a worker thread indefinitely.
    if len(hits) < limit and fuzzy_pool:
        max_checks, budget_s = _search_fuzzy_limits()
        deadline = time.monotonic() + budget_s if budget_s else None
        checked = 0
        for rec in fuzzy_pool:
            if max_checks and checked >= max_checks:
                break
            if deadline is not None and time.monotonic() > deadline:
                break
            checked += 1
            names = [rec.get('n') or ''] + [a for a in (rec.get('a') or [])]
            if any(n and idx.matches(q, n) for n in names):
                hits.append(rec)
                if len(hits) >= limit:
                    break
    with _SEARCH_RESULT_LOCK:
        if len(_SEARCH_RESULT_CACHE) >= _SEARCH_RESULT_MAX:
            _SEARCH_RESULT_CACHE.clear()
        _SEARCH_RESULT_CACHE[cache_key] = list(hits)
    return _json({'meta': {'total_index': total_index,
                           'returned': len(hits), 'q': q, 'type': dtype},
                  'data': hits})


# ---- 启发式补全（as-you-type suggest）---------------------------------------
# 候选池与 /api/v1/search 同源（global_search_index.json），复用 virus_names
# 的别名与模糊索引。分级打分：精确 > 前缀 > 词首 > 子串 > 别名 > 模糊纠错；
# 热度（各模块计数之和，封顶 50）与类型顺序做次级排序。只读、单次 O(N) 扫描，
# 4.2 万条记录毫秒级，供前端防抖后边打字边提示。

_SUGGEST_TYPE_ORDER = {
    'virus': 0, 'family': 1, 'disease': 2, 'host': 3, 'compound': 4,
    'structure': 5, 'outbreak': 6, 'regulation': 7, 'gene': 8, 'pamir': 9,
    'primer': 10, 'photo': 11, 'paper': 12, 'module': 13,
}
_SUGGEST_POP_CAP = 50.0
_SUGGEST_POOL = {'stamp': None, 'items': [], 'by_label': {}}


def _suggest_pool():
    """候选池 + 预归一化 label/alias；核心/分片文件变更时自动重建。"""
    docs = _search_docs()
    stamp = tuple(id(d) for d in docs)
    if _SUGGEST_POOL.get('stamp') == stamp:
        return _SUGGEST_POOL['items'], _SUGGEST_POOL['by_label']
    items, by_label = [], {}
    for rec in _search_records(docs):
        n = str(rec.get('n') or '').strip()
        if not n:
            continue
        lab = n.lower()
        aliases = []
        for a in (rec.get('a') or []):
            ad = str(a).strip()
            if ad:
                al = ad.lower()
                aliases.append((al, al.replace(' ', ''), ad))
        it = {'rec': rec, 'lab': lab, 'nospace': lab.replace(' ', ''),
              'toks': tuple(lab.split()), 'aliases': aliases,
              'sub': str(rec.get('s') or '').lower()}
        items.append(it)
        by_label.setdefault(lab, []).append(it)
    _SUGGEST_POOL['stamp'] = stamp
    _SUGGEST_POOL['items'] = items
    _SUGGEST_POOL['by_label'] = by_label
    return items, by_label


def _suggest_hits(pool, qlow, qns, dtype):
    """主扫描：exact > prefix > word-start > substring > alias 五层启发式。"""
    hits = []
    for it in pool:
        rec = it['rec']
        if dtype and (rec.get('t') or '') != dtype:
            continue
        lab, ns, toks = it['lab'], it['nospace'], it['toks']
        score, via, alias = 0, None, None
        if lab == qlow:
            score, via = 100, 'label'
        elif lab.startswith(qlow):
            score, via = 85, 'label'
        elif any(tok.startswith(qlow) for tok in toks):
            score, via = 75, 'word'
        elif qns in ns:
            score, via = 60, 'label'
        if not score and len(qlow) >= 2:
            for al, ans, ad in it['aliases']:
                if al == qlow:
                    score, via, alias = 88, 'alias', ad
                    break
                if al.startswith(qlow):
                    score, via, alias = 70, 'alias', ad
                    break
                if qns in ans:
                    score, via, alias = 55, 'alias', ad
                    break
        if not score and len(qlow) >= 3 and qlow in it['sub']:
            score, via = 50, 'context'
        if score:
            pop = 0.0
            for v in (rec.get('c') or {}).values():
                if isinstance(v, (int, float)):
                    pop += v
            hits.append((-(score + min(pop, _SUGGEST_POP_CAP) * 0.1),
                         _SUGGEST_TYPE_ORDER.get(rec.get('t'), 10), lab,
                         score, via, alias, it))
    return hits


@app.route('/api/v1/suggest')
def suggest():
    q = (request.args.get('q') or '').strip()
    if not q:
        return _err(400, 'missing required param: q')
    dtype = request.args.get('type') or None
    try:
        limit = min(30, max(1, int(request.args.get('limit', 10))))
    except ValueError:
        return _err(400, 'limit must be an integer')
    t0 = time.time()
    pool, by_label = _suggest_pool()
    qlow = q.lower()
    qns = qlow.replace(' ', '')
    seen = set()
    out = []

    def emit(item, score, via, alias=None):
        key = (item['rec'].get('t') or '', item['lab'])
        if key in seen:
            return
        seen.add(key)
        rec = item['rec']
        entry = {'label': rec.get('n'), 'type': rec.get('t'),
                 'sublabel': rec.get('s'), 'url': rec.get('u'),
                 'counts': rec.get('c'), 'img': rec.get('img'),
                 'matched_via': via, 'score': round(score, 1)}
        if alias:
            entry['alias'] = alias
        out.append(entry)

    # 类型配额：混合补全时每类型至多 max(2, limit//3) 条，防止单一内容型类型
    # （structure/gene/paper 记录数大）刷屏；显式 type= 过滤时不限。
    type_cap = limit if dtype else max(2, limit // 3)
    type_counts = {}
    # Sort key must avoid the trailing dict and None: comparing tuples used to
    # reach `it` (dict) / alias None on ties and raise TypeError -> HTTP 500
    # for common queries ("CTV", "virus").
    ordered = sorted(_suggest_hits(pool, qlow, qns, dtype),
                     key=lambda h: (h[0], h[1], h[2], h[3],
                                    h[4] or '', h[5] or ''))
    for it in ordered:
        if len(out) >= limit:
            break
        t = it[6]['rec'].get('t') or ''
        if type_counts.get(t, 0) >= type_cap:
            continue
        emit(it[6], it[3], it[4], it[5])
        type_counts[t] = type_counts.get(t, 0) + 1

    # 拼写容错兜底：主扫描不足时用 virus_names 模糊索引纠错（"tomato spoted
    # wilt" -> "Tomato spotted wilt virus"）；访问号等含数字查询不纠错。
    idx = getattr(_VIRUS_NAMES, 'names', None) if _VIRUS_NAMES is not None else None
    if len(out) < limit and idx is not None and idx.ready:
        for name in idx.close_terms(q, limit=10):
            if len(out) >= limit:
                break
            for it in by_label.get(name.lower(), ()):
                emit(it, 30, 'fuzzy')
    return _json({'meta': {'q': q, 'returned': len(out),
                           'total_index': sum(int(d.get('meta', {}).get('total') or 0)
                                              for d in _search_docs()),
                           'took_ms': round((time.time() - t0) * 1000, 1)},
                  'data': out})
@app.route('/api/v1/virus360/<name>')
def virus360_profile(name):
    try:
        import virus360
    except Exception as e:
        return _err(500, 'virus360 module unavailable: %s' % str(e)[:80])
    # The cross-module profile is useful without waiting for the slow RAG
    # synthesis; callers such as the in-product Agent pass knowledge=0 and
    # use knowledge_search/knowledge_query separately when needed.
    raw_knowledge = str(request.args.get('knowledge', '1')).strip().lower()
    include_knowledge = raw_knowledge not in ('0', 'false', 'no', 'off')
    kurl = (os.environ.get('KNOWLEDGE360_URL', 'http://127.0.0.1:5002/query')
            if include_knowledge else '')
    prof = virus360.build_profile(
        name, ROOT, getattr(_VIRUS_NAMES, 'names', None),
        knowledge_url=kurl)
    if not prof.get('ok'):
        return _err(404, prof.get('error', 'cannot resolve virus name'))
    return _json(prof)


@app.route('/api/v1/compounds')
def compounds_list():
    doc = load_json('data/site/antivirals.json')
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
    doc = load_json('data/site/antivirals.json')
    for c in doc.get('compounds') or []:
        if str(c.get('name', '')).lower() == name.lower():
            return _json({'meta': {'generated': doc.get('generated')},
                          'data': c})
    return _err(404, 'compound not found: %s' % name)


@app.route('/api/v1/pamir/genomes/<path:acc>')
def pamir_genome(acc):
    doc = load_json('src/tools/pamirdb/data/virus_genomes/viruses_full_annotated.json')
    g = doc.get(acc)
    if g is None:
        return _err(404, 'genome not found: %s' % acc)
    return _json({'data': {'accession': acc, **g}})


_STRUCTURE_INDEX = {"key": None, "species": {}}
_STRUCTURE_INDEX_LOCK = threading.Lock()
_NAME_STOPWORDS = {"virus", "viroid", "satellite", "rna", "dna", "isolate", "strain"}


def _ncanon_name(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _structure_species_index():
    path = os.path.join(ROOT, 'src/tools/uniprot_structures/structures_index.tsv')
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    with _STRUCTURE_INDEX_LOCK:
        if _STRUCTURE_INDEX["key"] == mtime:
            return _STRUCTURE_INDEX["species"]
    species = {}
    try:
        with open(path, encoding='utf-8', errors='replace', newline='') as fh:
            for row in csv.DictReader(fh, delimiter='\t'):
                org = (row.get('organism') or '').strip()
                if not org:
                    continue
                ent = species.get(org)
                if ent is None:
                    ent = species[org] = {"organism": org, "rows": 0, "pdb_ids": set(),
                                          "afdb": 0, "rvpsd": 0, "af3": 0}
                ent["rows"] += 1
                for pid in (row.get('pdb_ids') or '').split(';'):
                    if pid.strip():
                        ent["pdb_ids"].add(pid.strip())
                if (row.get('afdb_model') or '').strip():
                    ent["afdb"] += 1
                if (row.get('rvpsd_model') or '').strip():
                    ent["rvpsd"] += 1
                if (row.get('af3_model') or '').strip():
                    ent["af3"] += 1
    except OSError:
        return {}
    with _STRUCTURE_INDEX_LOCK:
        _STRUCTURE_INDEX["key"] = mtime
        _STRUCTURE_INDEX["species"] = species
    return species


def _structure_aliases(name):
    aliases = set()
    base = _ncanon_name(name)
    if base:
        aliases.add(base)
    names = getattr(_VIRUS_NAMES, 'names', None) if _VIRUS_NAMES is not None else None
    if names is not None and getattr(names, 'ready', False):
        try:
            ids, variants = names.resolve(name)
            ids = [i for i in (ids or []) if isinstance(i, int) and 0 <= i < len(names.canon)]
            for variant in variants or []:
                nv = _ncanon_name(variant)
                if nv:
                    aliases.add(nv)
            for vid in ids:
                nv = _ncanon_name(names.canon[vid])
                if nv:
                    aliases.add(nv)
            idset = set(ids)
            if idset:
                for key, vids in names.alias.items():
                    if idset & set(vids or ()):
                        nk = _ncanon_name(key)
                        if nk:
                            aliases.add(nk)
        except Exception:
            pass
    return {a for a in aliases if len(a) >= 3 and a not in _NAME_STOPWORDS}


def _structure_match(org, aliases):
    nm = _ncanon_name(org)
    base = _ncanon_name(re.split(r"[\(\[]", org)[0])
    acronyms = [a.strip().lower() for a in re.findall(r"\(([^()]+)\)", org)]
    for alias in aliases:
        if base == alias or base.startswith(alias + " ") or nm == alias or nm.startswith(alias + " "):
            return True
        if alias in acronyms:
            return True
    return False


@app.route('/api/v1/structures/uniprot/summary/<path:name>')
def structure_uniprot_summary(name):
    qname = str(name or '').strip()
    if not qname:
        return _err(400, 'name is required')
    species = _structure_species_index()
    aliases = _structure_aliases(qname)
    matched = [(org, ent) for org, ent in species.items() if _structure_match(org, aliases)]
    if not matched:
        return _err(404, 'no structure-index species matched: %s' % qname,
                    query=qname, aliases=sorted(aliases)[:20])
    pdb_ids = set()
    afdb = rvpsd = af3 = rows = 0
    entries = []
    for org, ent in matched:
        rows += ent['rows']
        pdb_ids.update(ent['pdb_ids'])
        afdb += ent['afdb']
        rvpsd += ent['rvpsd']
        af3 += ent['af3']
        entries.append({'organism': org, 'proteins': ent['rows'],
                        'pdb': len(ent['pdb_ids']), 'afdb': ent['afdb'],
                        'rvpsd': ent['rvpsd'], 'af3': ent['af3']})
    entries.sort(key=lambda e: (-e['proteins'], e['organism']))
    counts = {'pdb': len(pdb_ids), 'afdb': afdb, 'rvpsd': rvpsd,
              'total': len(pdb_ids) + afdb + rvpsd, 'af3': af3, 'proteins': rows}
    try:
        snapshot = time.strftime('%Y-%m-%d', time.gmtime(os.path.getmtime(
            os.path.join(ROOT, 'src/tools/uniprot_structures/structures_index.tsv'))))
    except OSError:
        snapshot = ''
    return _json({'meta': {'query': qname,
                           'source': 'src/tools/uniprot_structures/structures_index.tsv',
                           'matched_species': len(entries), 'snapshot': snapshot,
                           'rule': 'unique PDB IDs + protein rows with AlphaFoldDB model '
                                   '+ protein rows with RVPSD model'},
                  'data': {'query': qname, 'aliases': sorted(aliases)[:20],
                           'counts': counts, 'pdb_ids': sorted(pdb_ids),
                           'species': entries[:40], 'proteins': rows}})


@app.route('/api/v1/structures/rvpsd/species/<path:name>')
def rvpsd_species_detail(name):
    doc = load_json('src/tools/rvpsd_structures/webapp/data/structures_index.json')
    for sp in doc.get('species', []):
        if sp.get('name') == name:
            return _json({'data': sp})
    return _err(404, 'species not found: %s' % name)


@app.route('/api/v1/structures/vad/species/<path:key>')
def vad_species_detail(key):
    doc = load_json('src/tools/rvpsd_structures/webapp/data/vad_index.json')
    for sp in doc.get('species', []):
        if str(sp.get('key')) == key:
            return _json({'data': sp})
    return _err(404, 'species not found: %s' % key)


@app.route('/api/v1/phylo/molecular/<path:family>')
def phylo_family(family):
    doc = load_json('src/web/site/phylo/molecular_trees.json')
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
    path = os.path.join(ROOT, 'src/knowledge/literature_tracker/web/data/%d.json' % year)
    if not os.path.exists(path):
        avail = [y.get('year') for y in load_json('src/knowledge/literature_tracker/web/data/index.json')]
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
        known = sorted({i for i in list(_DS_INDEX) + list(_PT_INDEX)
                        if i.split('.', 1)[0] == module and '.' in i}, key=lambda t: t.split('.', 1)[1])
        return _err(404, 'unknown endpoint: /api/v1/%s/%s' % (module, name),
                    module_endpoints=[t.split('.', 1)[1] for t in known] or None)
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


@app.route('/api/v1/<module>/<name>/aggregate')
def dataset_aggregate(module, name):
    ds, _pt = _dataset_or_404(module, name)
    if ds is None:
        return _err(404, 'unknown dataset: /api/v1/%s/%s' % (module, name))
    args = {canon(k): v for k, v in request.args.lists()}
    try:
        rows, total_groups, dims, notes = STORE.aggregate(ds, args)
    except FileNotFoundError as e:
        return _err(404, str(e))
    except ValueError as e:
        return _err(400, 'bad parameter: %s' % e)
    meta = {'module': module, 'dataset': ds['id'], 'group_by': dims,
            'columns': list(dims) + ['count'],
            'total_groups': total_groups, 'returned': len(rows)}
    if notes:
        meta['notes'] = notes
    return _json({'meta': meta, 'data': rows},
                 headers={'X-Total-Groups': str(total_groups)})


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
# 分离物实体层 PVDB-I：/api/v1/isolates 别名 + 成员 accession
# ---------------------------------------------------------------------------

_ISOLATE_ENTITIES = 'isolate.entities'
_ISOLATE_ACCESSIONS = 'isolate.accessions'


@app.route('/api/v1/isolates')
def isolates_list():
    """List PVDB-I isolate entities (alias of /api/v1/isolate/entities)."""
    args = {canon(k): v for k, v in request.args.lists()}
    args.setdefault('sort', ['n_accessions'])
    args.setdefault('order', ['desc'])
    try:
        rows, total, columns, notes, page, page_size = STORE.query(
            _DS_INDEX[_ISOLATE_ENTITIES], args)
    except FileNotFoundError as e:
        return _err(404, str(e))
    except ValueError as e:
        return _err(400, 'bad parameter: %s' % e)
    meta = {'module': 'isolate', 'dataset': _ISOLATE_ENTITIES, 'total': total,
            'page': page, 'page_size': page_size,
            'pages': max(1, -(-total // page_size))}
    if notes:
        meta['notes'] = notes
    return _json({'meta': meta, 'data': rows}, headers={'X-Total-Count': str(total)})


@app.route('/api/v1/isolates/<isolate_id>/accessions')
def isolate_accessions(isolate_id):
    """Member accessions of one isolate entity."""
    entity, _cols = STORE.get_by_pk(_DS_INDEX[_ISOLATE_ENTITIES], isolate_id)
    if entity is None:
        return _err(404, 'isolate entity not found: %s' % isolate_id)
    args = {canon(k): v for k, v in request.args.lists()}
    args['isolate_id'] = [isolate_id]
    args.setdefault('sort', ['accession'])
    try:
        rows, total, columns, notes, page, page_size = STORE.query(
            _DS_INDEX[_ISOLATE_ACCESSIONS], args)
    except ValueError as e:
        return _err(400, 'bad parameter: %s' % e)
    meta = {'module': 'isolate', 'dataset': _ISOLATE_ACCESSIONS, 'isolate_id': isolate_id,
            'total': total, 'page': page, 'page_size': page_size,
            'pages': max(1, -(-total // page_size))}
    if notes:
        meta['notes'] = notes
    return _json({'meta': meta, 'data': rows}, headers={'X-Total-Count': str(total)})


@app.route('/api/v1/isolates/<path:isolate_id>')
def isolate_detail(isolate_id):
    """One isolate entity by ID, including review status."""
    row, _columns = STORE.get_by_pk(_DS_INDEX[_ISOLATE_ENTITIES], isolate_id)
    if row is None:
        return _err(404, 'isolate entity not found: %s' % isolate_id)
    return _json({'meta': {'module': 'isolate', 'dataset': _ISOLATE_ENTITIES}, 'data': row})


# ---------------------------------------------------------------------------
# 化学层：化合物 + PubChem 字段 + 显式活性（src/tools/chemistry）
# ---------------------------------------------------------------------------

def _chem_doc():
    return load_json('data/site/compound_index.json')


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
    doc = load_json('data/site/target_index.json')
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
    doc = load_json('data/site/target_index.json')
    low = target_id.lower()
    for r in doc.get('targets') or []:
        if str(r.get('target_id') or '').lower() == low or \
           str(r.get('uniprot') or '').lower() == low:
            return _json({'meta': {'id_scheme': doc.get('id_scheme')}, 'data': r})
    return _err(404, 'target not found: %s' % target_id)


@app.route('/api/v1/chem/inducers')
def chem_inducers():
    """Immunity inducers (PVDB-I): cleaned & merged from the in-house Excel."""
    doc = load_json('data/site/inducer_index.json')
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
    doc = load_json('data/site/inducer_index.json')
    low = inducer_id.lower()
    for r in doc.get('inducers') or []:
        if str(r.get('inducer_id') or '').lower() == low:
            return _json({'meta': {'generated': doc.get('generated')}, 'data': r})
    return _err(404, 'inducer not found: %s' % inducer_id)


@app.route('/api/v1/chem/literature')
def chem_literature():
    """Compound x virus x activity co-occurrence harvest over the tracked corpus."""
    doc = load_json('data/site/compound_literature.json')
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


# ---------------------------------------------------------------------------
# 化学层：PVDCDB 全量分子层（24,982；src/tools/chemistry/import_pvdcdb_molecules.py）
# ---------------------------------------------------------------------------

_PVD_FIELDS = ['id', 'name', 'scope', 'molecule_type', 'formula', 'mw',
               'pubchem_cid', 'chembl_id', 'virus_count', 'activity_rows',
               'active_rows', 'target_count', 'has_structure', 'pvdcdb_public_id']
_PVD_SCOPE_ALIAS = {'p': 'P', 'plant': 'P', 'plant_virus_direct': 'P',
                    'g': 'G', 'general': 'G',
                    'general_antiviral_background': 'G'}
_PVD_SORT = {'name', 'mw', 'virus_count', 'activity_rows', 'active_rows', 'target_count'}


def _pvd_doc():
    return load_json('data/site/pvdcdb_molecules.json')


def _pvd_row(row):
    return dict(zip(_PVD_FIELDS, row))


@app.route('/api/v1/chem/pvdcdb-stats')
def chem_pvdcdb_stats():
    """PVDCDB molecule-layer stats (24,982 molecules; 24,595 general background)."""
    doc = _pvd_doc()
    return _json({'meta': {'generated': doc.get('generated'),
                           'source': doc.get('source'),
                           'fields': doc.get('fields'),
                           'codes': doc.get('codes'),
                           'detail_layout': doc.get('detail_layout')},
                  'data': doc.get('stats') or {}})


@app.route('/api/v1/chem/pvdcdb-molecules')
def chem_pvdcdb_molecules():
    """PVDCDB molecule layer, one row per molecule (search/filter/sort/paginate)."""
    doc = _pvd_doc()
    rows = [_pvd_row(r) for r in doc.get('molecules') or []]
    q = (request.args.get('q') or '').strip().lower()
    scope = (request.args.get('scope') or '').strip().lower()
    mtype = (request.args.get('type') or '').strip().upper()
    if scope:
        code = _PVD_SCOPE_ALIAS.get(scope, scope.upper())
        rows = [r for r in rows if r['scope'] == code]
    if mtype:
        rows = [r for r in rows if (r['molecule_type'] or '').upper() == mtype]
    if request.args.get('has_activity', '').lower() in ('1', 'true', 'yes'):
        rows = [r for r in rows if r['activity_rows']]
    if request.args.get('has_structure', '').lower() in ('1', 'true', 'yes'):
        rows = [r for r in rows if r['has_structure']]
    if q:
        rows = [r for r in rows if q in ' '.join(
            str(r.get(k) or '') for k in
            ('id', 'name', 'formula', 'pubchem_cid', 'chembl_id', 'pvdcdb_public_id')).lower()]
    sort = (request.args.get('sort') or 'name').strip().lower()
    if sort not in _PVD_SORT:
        return _err(400, 'sort must be one of: %s' % ', '.join(sorted(_PVD_SORT)))
    order = (request.args.get('order') or '').strip().lower()
    reverse = order == 'desc' if order else sort != 'name'
    key = (lambda r: str(r.get('name') or '').lower()) if sort == 'name' \
        else (lambda r: r.get(sort) or 0)
    rows.sort(key=key, reverse=reverse)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'pvdcdb-molecules',
                           'total': total, 'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'stats': doc.get('stats'),
                           'codes': doc.get('codes'),
                           'note': ('Full PVDCDB molecule layer. scope=G rows are '
                                    'general antiviral background, not plant-virus '
                                    'specific evidence.')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


_pvd_lookup = {'stamp': None, 'by_id': {}, 'by_name': {}}


def _pvd_lookup_tables(doc):
    """id / PVDCDB public id / exact-name lookup, rebuilt only when the JSON changes."""
    path = os.path.join(ROOT, 'data/site/pvdcdb_molecules.json')
    stamp = os.path.getmtime(path)
    if _pvd_lookup['stamp'] != stamp:
        by_id, by_name = {}, {}
        for r in doc.get('molecules') or []:
            o = _pvd_row(r)
            by_id[str(o['id']).lower()] = o
            pid = str(o['pvdcdb_public_id'] or '').lower()
            if pid:
                by_id[pid] = o
            for extra in ('chembl_id', 'pubchem_cid'):
                val = str(o.get(extra) or '').lower()
                if val:
                    by_id.setdefault(val, o)
            by_name.setdefault(str(o['name'] or '').lower(), o)
        _pvd_lookup.update(stamp=stamp, by_id=by_id, by_name=by_name)
    return _pvd_lookup


@app.route('/api/v1/chem/pvdcdb-molecules/<path:key>')
def chem_pvdcdb_molecule(key):
    """One PVDCDB molecule by AVD-M / AVD-G / AVD-P public id or exact name."""
    doc = _pvd_doc()
    low = key.strip().lower()
    tables = _pvd_lookup_tables(doc)
    match = tables['by_id'].get(low) or tables['by_name'].get(low)
    if match is None:
        return _err(404, 'PVDCDB molecule not found: %s' % key)
    shards = int((doc.get('detail_layout') or {}).get('shards') or 32)
    digits = ''.join(ch for ch in str(match['id']) if ch.isdigit())
    shard = int(digits or 0) % shards
    detail = load_json('data/site/pvdcdb_mol_detail/%02d.json' % shard)
    out = dict(match)
    out['detail'] = detail.get(match['id'])
    return _json({'meta': {'generated': doc.get('generated'),
                           'source': doc.get('source')},
                  'data': out})


# ---------------------------------------------------------------------------
# 化学层：通用抗病毒化合物（PVDCDB 通用背景 + avMpNp + AVPCD，去重合并）
# ---------------------------------------------------------------------------

_GEN_FIELDS = ['id', 'name', 'sources', 'formula', 'mw', 'pubchem_cid', 'chembl_id',
               'virus_count', 'activity_rows', 'active_rows', 'target_count',
               'has_structure', 'ref']
_GEN_SORT = {'name', 'mw', 'virus_count', 'activity_rows', 'active_rows', 'target_count'}
_gen_lookup = {'stamp': None, 'by_id': {}, 'by_name': {}}


def _gen_doc():
    return load_json('data/site/general_antivirals.json')


def _gen_row(row):
    return dict(zip(_GEN_FIELDS, row))


def _gen_lookup_tables(doc):
    path = os.path.join(ROOT, 'data/site/general_antivirals.json')
    stamp = os.path.getmtime(path)
    if _gen_lookup['stamp'] != stamp:
        by_id, by_name = {}, {}
        for r in doc.get('compounds') or []:
            o = _gen_row(r)
            by_id[str(o['id']).lower()] = o
            if o.get('ref'):
                by_id.setdefault(str(o['ref']).lower(), o)
            by_name.setdefault(str(o['name'] or '').lower(), o)
        _gen_lookup.update(stamp=stamp, by_id=by_id, by_name=by_name)
    return _gen_lookup


@app.route('/api/v1/chem/general-antiviral-stats')
def chem_general_antiviral_stats():
    """Merged general antiviral layer stats (PVDCDB background + avMpNp + AVPCD)."""
    doc = _gen_doc()
    return _json({'meta': {'generated': doc.get('generated'),
                           'source': doc.get('source'),
                           'fields': doc.get('fields'),
                           'codes': doc.get('codes'),
                           'detail_layout': doc.get('detail_layout')},
                  'data': doc.get('stats') or {}})


@app.route('/api/v1/chem/general-antivirals')
def chem_general_antivirals():
    """General antiviral compounds, one row per deduplicated molecule."""
    doc = _gen_doc()
    rows = [_gen_row(r) for r in doc.get('compounds') or []]
    q = (request.args.get('q') or '').strip().lower()
    source = (request.args.get('source') or '').strip().lower()
    if source:
        wanted = {s.strip() for s in source.split(',') if s.strip()}
        rows = [r for r in rows if wanted & set(str(r['sources'] or '').split(','))]
    if request.args.get('has_activity', '').lower() in ('1', 'true', 'yes'):
        rows = [r for r in rows if r['activity_rows']]
    if request.args.get('has_structure', '').lower() in ('1', 'true', 'yes'):
        rows = [r for r in rows if r['has_structure']]
    if q:
        rows = [r for r in rows if q in ' '.join(
            str(r.get(k) or '') for k in
            ('id', 'name', 'formula', 'pubchem_cid', 'chembl_id', 'ref')).lower()]
    sort = (request.args.get('sort') or 'name').strip().lower()
    if sort not in _GEN_SORT:
        return _err(400, 'sort must be one of: %s' % ', '.join(sorted(_GEN_SORT)))
    order = (request.args.get('order') or '').strip().lower()
    reverse = order == 'desc' if order else sort != 'name'
    key = (lambda r: str(r.get('name') or '').lower()) if sort == 'name' \
        else (lambda r: r.get(sort) or 0)
    rows.sort(key=key, reverse=reverse)
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'chem', 'dataset': 'general-antivirals',
                           'total': total, 'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'stats': doc.get('stats'),
                           'codes': doc.get('codes'),
                           'note': ('General antiviral layer (PVDCDB background + '
                                    'avMpNp + AVPCD), deduplicated by InChIKey / CID / '
                                    'name. Not plant-virus-specific evidence.')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/chem/general-antivirals/<path:key>')
def chem_general_antiviral(key):
    """One general antiviral compound by id / source record id / exact name."""
    doc = _gen_doc()
    low = key.strip().lower()
    tables = _gen_lookup_tables(doc)
    match = tables['by_id'].get(low) or tables['by_name'].get(low)
    if match is None:
        return _err(404, 'general antiviral compound not found: %s' % key)
    shards = int((doc.get('detail_layout') or {}).get('shards') or 32)
    digits = ''.join(ch for ch in str(match['id']) if ch.isdigit())
    shard = int(digits or 0) % shards
    detail = load_json('data/site/general_antiviral_detail/%02d.json' % shard)
    out = dict(match)
    out['detail'] = detail.get(match['id'])
    return _json({'meta': {'generated': doc.get('generated'),
                           'source': doc.get('source')},
                  'data': out})


@app.route('/api/v1/chem/compound-targets')
def chem_compound_targets():
    """ChEMBL-imported compound-target relations (plant-virus subset filterable)."""
    doc = load_json('data/site/compound_target.json')
    rows = list(doc.get('relations') or [])
    scope = (request.args.get('organism_scope') or '').strip().lower()
    if scope == 'plant':
        ti = load_json('data/site/target_index.json')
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
    try:
        from rdkit import Chem, DataStructs
        from rdkit.Chem import AllChem
    except ImportError:
        return _err(503, 'RDKit not installed on this server; '
                         '/api/v1/chem/similar requires rdkit')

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
    doc = load_json('data/site/compound_fp.json')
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
# 病害层：病害实体 + 病毒共现链接（src/knowledge/disease_entities）
# 数据源优先级（读时探测）：curated > validated > scoped > raw。
# curated = 364 条 supported/candidate 逐条人工复核后通过的 207 条链接；
# validated = 规则门控层（171 supported / 193 candidate / 10,466 rejected）；
# 缺失证据层时证据参数被忽略，链接一律 unverified。
# ---------------------------------------------------------------------------

_DISEASE_DATA_FILES = (
    ('data/site/disease_index_curated_v5.json', 'disease_index_curated_v5.json'),
    ('data/site/disease_index_curated_v4.json', 'disease_index_curated_v4.json'),
    ('data/site/disease_index_curated_v3.json', 'disease_index_curated_v3.json'),
    ('data/site/disease_index_curated_v2.json', 'disease_index_curated_v2.json'),
    ('data/site/disease_index_curated.json', 'disease_index_curated.json'),
    ('data/site/disease_index_validated.json', 'disease_index_validated.json'),
    ('data/site/disease_index_scoped.json', 'disease_index_scoped.json'),
    ('data/site/disease_index.json', 'disease_index.json'),
)
_DISEASE_AUDIT_FILE = 'data/site/disease_audit.json'
_CURATION_AUDIT_FILE = 'data/site/disease_curation_audit.json'
_PLANTPAD_FILE = 'data/site/plantpad_diseases.json'
_PLANTPAD_MIRROR = 'data/site/plantpad_image_mirror.json'
_PVDCDB_FILE = 'data/site/pvdcdb_symptom_index.json'
_EVIDENCE_MODES = {
    # 'plantpad' links are transcribed by the PlantPAD record itself, not
    # manually curated, but they are explicit, so they stay in the default view.
    'supported': ('supported', 'curated', 'plantpad'),
    'candidate': ('supported', 'curated', 'candidate', 'plantpad'),   # full reviewed pool
    'all': None,                                                      # no link-level filtering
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
                            # keep the PlantPAD tier; curated files carry no
                            # evidence_status of their own
                            v.setdefault('evidence_status', 'curated')
            return doc, rel, label
    raise FileNotFoundError('disease index not built yet: data/site/disease_index.json')


def _disease_has_evidence(doc):
    """True when at least one link carries an evidence_status field."""
    for d in doc.get('diseases') or []:
        for v in d.get('viruses') or []:
            if isinstance(v, dict) and v.get('evidence_status'):
                return True
    return False


def _evidence_counts(doc):
    """Whole-index link counts by evidence_status."""
    counts = {'supported': 0, 'curated': 0, 'candidate': 0, 'rejected': 0,
              'plantpad': 0, 'unverified': 0}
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
    rel = 'data/site/disease_eppo.json'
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
    if d.get('plantpad') and 'PlantPAD' not in out:
        out.append('PlantPAD')
    if d.get('pvdcdb') and 'PVDCDB' not in out:
        out.append('PVDCDB')
    return out


def _pvdcdb_haystack(d):
    """Searchable text from a PVDCDB block (name + symptom labels)."""
    block = d.get('pvdcdb') or {}
    parts = [block.get('name'), block.get('public_id')]
    for s in block.get('symptoms') or []:
        parts.extend([s.get('label_en'), s.get('label_zh'), s.get('key')])
        parts.extend(s.get('std_terms') or [])
    return ' '.join(str(x or '') for x in parts).lower()


def _plantpad_haystack(d):
    """Searchable text from a PlantPAD block (name, host, module bodies)."""
    block = d.get('plantpad') or {}
    parts = [block.get('name'), block.get('slug')]
    parts.append((block.get('host') or {}).get('crop'))
    for m in (block.get('modules') or {}).values():
        parts.append((m or {}).get('text'))
    return ' '.join(str(x or '') for x in parts).lower()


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
        hit = q in ' '.join(str(x or '') for x in hay).lower()
        if not hit and d.get('plantpad'):
            hit = q in _plantpad_haystack(d)
        if not hit and d.get('pvdcdb'):
            hit = q in _pvdcdb_haystack(d)
        if not hit:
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
            if links or r.get('plantpad') or r.get('pvdcdb'):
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
                           'eppo_file': 'data/site/disease_eppo.json' if eppo else None,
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
# PlantPAD 模块层：病害内容（18 个模块 + 图像 + 文献）
# 源：https://plantpad.samlab.cn 公开 JSON API，经 fetch_plantpad.py 抓取、
# build_plantpad.py 清洗（HTML 去标签、引文分离、JSON 数组展开）。
# 46 条记录：8 条并入 PVDB-D 已有实体（v4 索引 plantpad 块），27 条新建实体，
# 11 条 PlantPAD 标为 virus 但正文写明真菌/细菌的记录单独放 plantpad_offscope。
# ---------------------------------------------------------------------------

def _plantpad_doc():
    if not os.path.exists(os.path.join(ROOT, _PLANTPAD_FILE)):
        raise FileNotFoundError(
            'PlantPAD layer not built: data/site/plantpad_diseases.json '
            '(run src/knowledge/disease_entities/fetch_plantpad.py then build_plantpad.py)')
    return load_json(_PLANTPAD_FILE)


def _plantpad_summary(r):
    """List row: identity + module coverage, without the full module bodies."""
    mods = r.get('modules') or {}
    return {
        'plantpad_id': r.get('plantpad_id'),
        'slug': r.get('slug'),
        'name': r.get('name'),
        'plantpad_type': r.get('plantpad_type'),
        'resolved_taxon': (r.get('taxon') or {}).get('resolved'),
        'taxon_confidence': (r.get('taxon') or {}).get('confidence'),
        'host': r.get('host'),
        'disease_type': r.get('disease_type'),
        'module_chars': {k: (m or {}).get('n_chars', 0) for k, m in mods.items()},
        'modules_filled': sum(1 for m in mods.values() if (m or {}).get('text')),
        'image_count': len(r.get('images') or []),
        'reference_count': len(r.get('references') or []),
        'url': (r.get('source') or {}).get('url'),
    }


@app.route('/api/v1/plantpad/stats')
def plantpad_stats():
    """PlantPAD layer counts: records, module fill, images, references, taxon split."""
    try:
        doc = _plantpad_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    return _json({'meta': {'module': 'diseases', 'dataset': 'plantpad_stats',
                           'data_source': _PLANTPAD_FILE,
                           'generated': doc.get('generated'),
                           'sources': doc.get('sources')},
                  'data': doc.get('stats')})


@app.route('/api/v1/plantpad')
def plantpad_list():
    """PlantPAD records (46): module coverage per disease.

    Params: q (name/slug/host), host (exact crop), taxon (resolved group),
    module (only records where that module key has text),
    page, page_size (default 50, max 200). Full module bodies live in
    /api/v1/plantpad/{id} and /api/v1/diseases/{id}.
    """
    try:
        doc = _plantpad_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    rows = list(doc.get('diseases') or [])
    q = (request.args.get('q') or '').strip().lower()
    host = (request.args.get('host') or '').strip().lower()
    taxon = (request.args.get('taxon') or '').strip().lower()
    module = (request.args.get('module') or '').strip()
    if q:
        rows = [r for r in rows
                if q in ' '.join(str(r.get(k) or '') for k in
                                 ('name', 'slug', 'disease_type')).lower()
                or q in str((r.get('host') or {}).get('crop') or '').lower()]
    if host:
        rows = [r for r in rows
                if str((r.get('host') or {}).get('crop') or '').lower() == host]
    if taxon:
        rows = [r for r in rows
                if str((r.get('taxon') or {}).get('resolved') or '').lower() == taxon]
    if module:
        rows = [r for r in rows if (r.get('modules') or {}).get(module, {}).get('text')]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(200, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'diseases', 'dataset': 'plantpad',
                           'data_source': _PLANTPAD_FILE,
                           'total': total, 'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'sources': doc.get('sources'),
                           'stats': doc.get('stats')},
                  'data': [_plantpad_summary(r) for r in rows[start:start + page_size]]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/plantpad/modules/<module_key>')
def plantpad_module_rows(module_key):
    """Every record's body for one module key (18 keys), e.g. chemical_control.

    This is the flat view used to feed the control/detection pages without
    changing the 12-category control vocabulary (which is quarantine/detection
    oriented and intentionally does not contain chemical/physical/cultural
    control).  Params: taxon, host, page, page_size.
    """
    try:
        doc = _plantpad_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    keys = [m.get('key') for m in (doc.get('modules') or [])]
    if module_key not in keys:
        return _err(400, 'module must be one of: %s' % ', '.join(keys))
    taxon = (request.args.get('taxon') or '').strip().lower()
    host = (request.args.get('host') or '').strip().lower()
    rows = []
    for r in doc.get('diseases') or []:
        m = (r.get('modules') or {}).get(module_key) or {}
        if not m.get('text'):
            continue
        if taxon and str((r.get('taxon') or {}).get('resolved') or '').lower() != taxon:
            continue
        if host and str((r.get('host') or {}).get('crop') or '').lower() != host:
            continue
        rows.append({
            'plantpad_id': r.get('plantpad_id'),
            'slug': r.get('slug'),
            'name': r.get('name'),
            'host': r.get('host'),
            'resolved_taxon': (r.get('taxon') or {}).get('resolved'),
            'module_key': module_key,
            'label_en': m.get('label_en'),
            'label_zh': m.get('label_zh'),
            'text': m.get('text'),
            'n_chars': m.get('n_chars'),
            'citations': m.get('citations') or [],
            'source_url': (r.get('source') or {}).get('url'),
        })
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(200, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'diseases', 'dataset': 'plantpad_module',
                           'data_source': _PLANTPAD_FILE,
                           'module_key': module_key,
                           'total': total, 'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/plantpad/<int:plantpad_id>')
def plantpad_detail(plantpad_id):
    """One PlantPAD record with all 18 module bodies, references and phenotype."""
    try:
        doc = _plantpad_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    for r in doc.get('diseases') or []:
        if int(r.get('plantpad_id') or -1) == plantpad_id:
            return _json({'meta': {'module': 'diseases', 'dataset': 'plantpad',
                                   'data_source': _PLANTPAD_FILE,
                                   'generated': doc.get('generated'),
                                   'sources': doc.get('sources')},
                          'data': r})
    return _err(404, 'plantpad record not found: %s' % plantpad_id)


@app.route('/api/v1/plantpad/<int:plantpad_id>/images')
def plantpad_images(plantpad_id):
    """Symptom images of one PlantPAD record with phenotype labels and captions.

    ``local_path`` appears when the optional local mirror exists
    (src/knowledge/disease_entities/mirror_plantpad_images.py); files stay out of git.
    """
    try:
        doc = _plantpad_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    mirror = {}
    if os.path.exists(os.path.join(ROOT, _PLANTPAD_MIRROR)):
        try:
            mirror = load_json(_PLANTPAD_MIRROR).get('images') or {}
        except (OSError, ValueError):
            mirror = {}
    for r in doc.get('diseases') or []:
        if int(r.get('plantpad_id') or -1) == plantpad_id:
            images = []
            for im in r.get('images') or []:
                row = dict(im)
                hit = mirror.get(im.get('url') or '')
                if hit:
                    row['local_path'] = hit.get('local_path')
                images.append(row)
            return _json({'meta': {'module': 'diseases', 'dataset': 'plantpad_images',
                                   'data_source': _PLANTPAD_FILE,
                                   'plantpad_id': plantpad_id,
                                   'total': len(images),
                                   'mirror': _PLANTPAD_MIRROR if mirror else None,
                                   'image_base': 'https://plant-1302037000.cos.na-siliconvalley.myqcloud.com/data/'},
                          'data': images})
    return _err(404, 'plantpad record not found: %s' % plantpad_id)


# ---------------------------------------------------------------------------
# PVDCDB 症状层：15 个标准症状类 + 4,870 条病害-症状映射
# 源：https://dpai.ccnu.edu.cn/PVDCDB 公开 JSON API（fetch_pvdcdb.py 抓取）。
# 重要口径：PVDCDB **没有**症状实体接口、也没有症状文字描述；全部 4,870 条映射
# 的 assignment_method 均为 disease_name_rule_mapping（按病名规则推断，非田间观察），
# 其中 1,757 条为 unspecified。API 原样保留方法标签与未指明比例。
# 91 条病名精确匹配已并入 v5 的 pvdcdb 块；其余保持 PVDCDB-only。
# ---------------------------------------------------------------------------

def _pvdcdb_doc():
    if not os.path.exists(os.path.join(ROOT, _PVDCDB_FILE)):
        raise FileNotFoundError(
            'PVDCDB layer not built: data/site/pvdcdb_symptom_index.json '
            '(run src/knowledge/disease_entities/fetch_pvdcdb.py then build_pvdcdb_symptoms.py)')
    return load_json(_PVDCDB_FILE)


@app.route('/api/v1/pvdcdb/stats')
def pvdcdb_stats():
    """PVDCDB symptom-layer counts and the assignment-method caveat."""
    try:
        doc = _pvdcdb_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    return _json({'meta': {'module': 'diseases', 'dataset': 'pvdcdb_stats',
                           'data_source': _PVDCDB_FILE,
                           'generated': doc.get('generated'),
                           'sources': doc.get('sources'),
                           'quality': doc.get('quality')},
                  'data': doc.get('stats')})


@app.route('/api/v1/pvdcdb/symptoms')
def pvdcdb_symptoms():
    """The 15 standardized symptom classes with counts and ZH/std mappings."""
    try:
        doc = _pvdcdb_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    return _json({'meta': {'module': 'diseases', 'dataset': 'pvdcdb_symptoms',
                           'data_source': _PVDCDB_FILE,
                           'total': len(doc.get('symptoms') or []),
                           'declared_by_source': (doc.get('stats') or {})
                           .get('pvdcdb_declared_symptom_classes'),
                           'note': (doc.get('stats') or {})
                           .get('pvdcdb_symptom_class_note')},
                  'data': doc.get('symptoms') or []})


@app.route('/api/v1/pvdcdb/diseases')
def pvdcdb_diseases():
    """PVDCDB disease records with their rule-assigned symptom classes.

    Params: q (name/symptom), symptom (symptom key, e.g. symptom_mosaic),
    page, page_size (default 50, max 500). Source has no prose symptom text.
    """
    try:
        doc = _pvdcdb_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    rows = list(doc.get('diseases') or [])
    q = (request.args.get('q') or '').strip().lower()
    symptom = (request.args.get('symptom') or '').strip()
    if q:
        def hit(r):
            if q in str(r.get('name') or '').lower() or q in str(r.get('public_id') or '').lower():
                return True
            return any(q in ' '.join(str(x or '') for x in
                                     (s.get('key'), s.get('label_en'), s.get('label_zh'))
                                     + tuple(s.get('std_terms') or [])).lower()
                       for s in r.get('symptoms') or [])
        rows = [r for r in rows if hit(r)]
    if symptom:
        rows = [r for r in rows
                if any(s.get('key') == symptom for s in r.get('symptoms') or [])]
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except ValueError:
        return _err(400, 'page/page_size must be integers')
    total = len(rows)
    start = (page - 1) * page_size
    return _json({'meta': {'module': 'diseases', 'dataset': 'pvdcdb_diseases',
                           'data_source': _PVDCDB_FILE,
                           'total': total, 'page': page, 'page_size': page_size,
                           'pages': max(1, -(-total // page_size)),
                           'generated': doc.get('generated'),
                           'quality': doc.get('quality')},
                  'data': rows[start:start + page_size]},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/pvdcdb/diseases/<public_id>')
def pvdcdb_disease(public_id):
    """One PVDCDB disease by AVD-D id (e.g. AVD-D04430)."""
    try:
        doc = _pvdcdb_doc()
    except FileNotFoundError as e:
        return _err(404, str(e))
    pid = public_id.strip().upper()
    for r in doc.get('diseases') or []:
        if str(r.get('public_id') or '').upper() == pid:
            return _json({'meta': {'module': 'diseases', 'dataset': 'pvdcdb_disease',
                                   'data_source': _PVDCDB_FILE,
                                   'generated': doc.get('generated'),
                                   'quality': doc.get('quality')},
                          'data': r})
    return _err(404, 'PVDCDB disease not found: %s' % public_id)


# ---------------------------------------------------------------------------
# 防控/检测层：管理措施 + 检测方法（src/tools/control_detection）
# 数据源优先级（读时探测）：control_index_v2.json（EPPO datasheet 合并层）>
# control_index.json（基线层）。meta.data_source 如实给出实际读取的文件；
# datasheet 文件缺失时 v2 仍存在，meta.datasheet.status = missing。
# 定位：防控/检测（检疫/认证/检验/取样/途径风险控制 + PCR/ELISA/血清学/测序/
# 目检/媒介控制），不是药物或抗病毒治疗。
# ---------------------------------------------------------------------------

_CONTROL_DATA_FILES = (
    ('data/site/control_index_v2.json', 'control_index_v2.json (EPPO datasheet merge)'),
    ('data/site/control_index.json', 'control_index.json (base layer)'),
)
_CONTROL_DATASHEET_FILE = 'data/site/control_eppo_datasheet.json'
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
        'control index not built yet: data/site/control_index.json')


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

    Records come from data/site/control_index_v2.json (EPPO datasheet merge)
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
            'sources': ['primer design layer (data/site/primers/primer_reference.tsv)',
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
# miRNA 靶标层（src/tools/mirna_targets）：宿主 miRNA → 病毒基因组/转录本预测
# 数据源：data/site/mirna_target_index.json（边 + 统计）、
#         data/site/mirna_host_chain.json（宿主-病毒链聚合）。
# 定位：PAmiRDB 计算预测（自研 Smith-Waterman 式 DP 比对引擎 + 启发式复核；非多工具共识），
# 不是实验验证；PVDB-T 挂接按基因名称推断，也不是实验证据。
# 文件缺失时返回 404 + "layer building, check src/tools/mirna_targets" 提示；
# meta.data_source 如实给出实际读取的文件。
# ---------------------------------------------------------------------------

_MIRNA_TARGET_FILE = 'data/site/mirna_target_index.json'
_MIRNA_CORE_FILE = 'data/site/mirna_target_index_core.json'
_MIRNA_CHAIN_FILE = 'data/site/mirna_host_chain.json'
_MIRNA_CORE_CHAIN_FILE = 'data/site/mirna_host_chain_core.json'
_MIRNA_MISSING_HINT = 'layer building, check src/tools/mirna_targets'


def _mirna_missing(rel, what):
    return _err(404, 'miRNA %s layer not built yet: %s (%s)'
                % (what, rel, _MIRNA_MISSING_HINT),
                data_source=rel, hint=_MIRNA_MISSING_HINT,
                build='src/tools/mirna_targets')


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
    """Stats from the file, with counts derived from edges/mirnas when absent.

    Perf (2026-12-07): the 218k-edge index ships complete ``stats`` counts, but
    this function used to rescan every edge on every request (~167 ms in a
    fast-anything profile). Trust the shipped counts when ``stats.edges``
    matches the array length; only scan as a fallback for stale/partial files.
    """
    edges = doc.get('edges') or []
    mirnas = doc.get('mirnas') or []
    stats = dict(doc.get('stats') or {})
    consensus = dict(stats.get('by_consensus') or {})
    complete = (_mirna_num(stats.get('edges')) == len(edges)
                and bool(consensus) and bool(stats.get('by_status')))
    if not complete:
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
            'core_edges': _mirna_num(stats.get('core_edges')),
            'quality_tiers': stats.get('quality_tiers') or {},
            'core_definition': stats.get('core_definition') or {},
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
        'consensus': 'PAmiRDB custom SW-DP engine + heuristic recheck (not a multi-tool consensus)',
        'algorithms': ['custom SW-DP', 'local heuristic recheck', 'local MFE heuristic'],
        'evidence_level': 'computational prediction',
        'not': 'experimental validation',
        'pvdb_target_link': 'name-based inference, not experimental evidence',
        'caveat': 'Predicted binding sites do not establish cleavage or '
                  'translational repression; confirm experimentally.',
    }


@app.route('/api/v1/mirna/stats')
def mirna_stats():
    """miRNA target layer stats: edges, miRNAs, viruses, consensus and hosts.

    Reads data/site/mirna_target_index.json. ``meta.data_source`` names the file
    actually read; a missing file returns 404 with the build hint
    ``layer building, check src/tools/mirna_targets``. Counts fall back to the edges /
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

    Data: data/site/mirna_target_index.json (passed through unchanged;
    ``meta.data_source`` names the file). Params:
      q             fuzzy over edge_id / miRNA id+name / virus name+acc+family /
                    gene / product / host species (case-insensitive)
      consensus     exact consensus_level (HIGH / MEDIUM / LOW, case-insensitive)
      status        exact status (case-insensitive)
      seed_perfect  true|false|1|0|yes|no
      host          exact host_species (case-insensitive)
      virus         case-insensitive substring of virus name or accession
      gene          case-insensitive substring of the target gene
      tier          all|core|medium|low (core = the 14,314-edge high-confidence
                    subset; medium = remaining MEDIUM; low = LOW+)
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
    tier = (request.args.get('tier') or '').strip().lower()
    if tier and tier not in ('all', 'core', 'medium', 'low'):
        return _err(400, 'tier must be one of: all, core, medium, low')

    mir_by_id = {m.get('mirna_id'): m
                 for m in (doc.get('mirnas') or []) if isinstance(m, dict)}
    rows = list(doc.get('edges') or [])

    core_ids = set()
    if tier in ('core', 'medium') and os.path.exists(
            os.path.join(ROOT, _MIRNA_CORE_FILE)):
        core_doc = load_json(_MIRNA_CORE_FILE)
        core_ids = {e.get('edge_id') for e in (core_doc.get('edges') or [])
                    if isinstance(e, dict)}
    if tier == 'core':
        rows = [e for e in rows if e.get('edge_id') in core_ids]
    elif tier == 'medium':
        rows = [e for e in rows
                if str(e.get('consensus_level') or '').upper() == 'MEDIUM'
                and e.get('edge_id') not in core_ids]
    elif tier == 'low':
        rows = [e for e in rows
                if str(e.get('consensus_level') or '').upper() == 'LOW+']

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
                               'tier': tier or None,
                           },
                           'layer': 'mirna_targets',
                           'evidence_level': 'computational prediction',
                           'pvdb_target_link': 'name-based inference, '
                                               'not experimental evidence'},
                  'data': page_rows},
                 headers={'X-Total-Count': str(total)})


@app.route('/api/v1/mirna/antiviral')
def mirna_antiviral():
    """CMV esiRNA worked example (NAR 2025, gkaf136).

    Data: ``antiviral_sirnas`` in data/site/mirna_target_index.json, built by
    src/tools/mirna_targets/ingest_cmv_esirna.py.  These are virus-derived functional
    siRNAs from the paper's in vitro screen, **not** host miRNAs and **not**
    PAmiRDB predictions.  Params: q (siRNA/guide/passenger), rna (RNA2|RNA3),
    ago (AGO1|AGO2), candidate (true|false|1|0|yes|no), edsrna (same),
    page, page_size (default 50, max 500).
    """
    if not os.path.exists(os.path.join(ROOT, _MIRNA_TARGET_FILE)):
        return _mirna_missing(_MIRNA_TARGET_FILE, 'target index')
    doc = load_json(_MIRNA_TARGET_FILE)
    av = doc.get('antiviral_sirnas') or {}
    rows = list(av.get('records') or [])
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except (TypeError, ValueError):
        return _err(400, 'page/page_size must be integers')

    def bool_arg(name):
        raw = (request.args.get(name) or '').strip().lower()
        if not raw:
            return None
        if raw in ('true', '1', 'yes', 'y'):
            return True
        if raw in ('false', '0', 'no', 'n'):
            return False
        return 'invalid'

    candidate = bool_arg('candidate')
    edsrna = bool_arg('edsrna')
    for name, val in (('candidate', candidate), ('edsrna', edsrna)):
        if val == 'invalid':
            return _err(400, name + ' must be one of: true, false, 1, 0, yes, no')

    q = (request.args.get('q') or '').strip().lower()
    rna = (request.args.get('rna') or '').strip().upper()
    ago = (request.args.get('ago') or '').strip().upper()

    if q:
        rows = [r for r in rows if q in ' '.join(str(x or '') for x in (
            r.get('sirna_id'), r.get('guide_rna'), r.get('passenger_rna'),
            r.get('guide'), r.get('passenger'), r.get('viral_rna'),
            r.get('ago'))).lower()]
    if rna:
        rows = [r for r in rows if str(r.get('viral_rna') or '').upper() == rna]
    if ago:
        rows = [r for r in rows if str(r.get('ago') or '').upper() == ago]
    if candidate is not None:
        rows = [r for r in rows if bool(r.get('candidate')) == candidate]
    if edsrna is not None:
        rows = [r for r in rows if bool(r.get('in_edsrna')) == edsrna]

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    return _json({'meta': {
        'module': 'mirna', 'dataset': 'antiviral_sirnas',
        'data_source': _MIRNA_TARGET_FILE,
        'data_source_kind': 'mirna_target_index.json#antiviral_sirnas',
        'generated': (av.get('generated') or doc.get('generated')),
        'total': total, 'page': page, 'page_size': page_size,
        'pages': max(1, -(-total // page_size)),
        'filters': {'q': q or None, 'rna': rna or None, 'ago': ago or None,
                    'candidate': candidate, 'edsrna': edsrna},
        'source': av.get('source'),
        'stats': av.get('stats'),
        'position_convention': av.get('position_convention'),
        'scope': av.get('scope'),
        'evidence_level': 'experimental (paper slicer assay / plant protection)',
        'not': 'host miRNA; not a PAmiRDB target prediction',
    }, 'data': page_rows},
        headers={'X-Total-Count': str(total)})


@app.route('/api/v1/mirna/sirna-virus')
def mirna_sirna_virus():
    """siRNA x plant-virus association layer (module src/knowledge/sirna_antiviral).

    Data: ``sirna_virus`` block of data/site/mirna_target_index.json, built by
    src/knowledge/sirna_antiviral/build_web_dataset.py and attached by
    src/tools/mirna_targets/build_mirna_targets.py.  One row per virus species.

    Params: q (virus/family/genus/host/gene substring), family, genus,
    axis (VSR_counter_defence|engineered_siRNA|exogenous_dsRNA_SIGS|
    natural_vsiRNA_biogenesis|general_RNAi), tier (experimental_intervention|
    mechanistic|profiling|mention|review), host, dual (true|false, require
    measured vsiRNA reads),
    core=true (default, only quotable edge counts) | core=false,
    sort (usable|papers|vsirna|name), virus (exact species -> single record),
    page, page_size (default 50, max 500).
    """
    if not os.path.exists(os.path.join(ROOT, _MIRNA_TARGET_FILE)):
        return _mirna_missing(_MIRNA_TARGET_FILE, 'target index')
    doc = load_json(_MIRNA_TARGET_FILE)
    sv = doc.get('sirna_virus') or {}
    if not sv.get('viruses'):
        return _mirna_missing(_MIRNA_TARGET_FILE + '#sirna_virus', 'sirna-virus')
    rows = list(sv.get('viruses') or [])
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = min(500, max(1, int(request.args.get('page_size', 50))))
    except (TypeError, ValueError):
        return _err(400, 'page/page_size must be integers')

    def bool_arg(name):
        raw = (request.args.get(name) or '').strip().lower()
        if not raw:
            return None
        if raw in ('true', '1', 'yes', 'y'):
            return True
        if raw in ('false', '0', 'no', 'n'):
            return False
        return 'invalid'

    dual = bool_arg('dual')
    core = bool_arg('core')
    for name, val in (('dual', dual), ('core', core)):
        if val == 'invalid':
            return _err(400, name + ' must be one of: true, false, 1, 0, yes, no')
    core = True if core is None else core

    q = (request.args.get('q') or '').strip().lower()
    family = (request.args.get('family') or '').strip().lower()
    genus = (request.args.get('genus') or '').strip().lower()
    axis = (request.args.get('axis') or '').strip()
    tier = (request.args.get('tier') or '').strip()
    host = (request.args.get('host') or '').strip().lower()
    virus = (request.args.get('virus') or '').strip()
    sort = (request.args.get('sort') or 'usable').strip().lower()

    def field(r, name):
        """usable_* when core=true (default), otherwise the raw recall count."""
        return r.get('usable_' + name) if core else r.get(name)

    axis_keys = {a.get('axis') for a in (sv.get('axes') or []) if a.get('axis')}
    tier_keys = {t.get('tier') for t in (sv.get('tiers') or []) if t.get('tier')}
    if axis and axis not in axis_keys:
        return _err(400, 'axis must be one of: ' + ', '.join(sorted(axis_keys)))
    if tier and tier not in tier_keys:
        return _err(400, 'tier must be one of: ' + ', '.join(sorted(tier_keys)))

    if virus:
        rows = [r for r in rows
                if str(r.get('virus_species') or '').lower() == virus.lower()]
    if q:
        rows = [r for r in rows if q in ' '.join(str(x or '') for x in (
            r.get('virus_species'), r.get('virus_common'),
            r.get('virus_abbrev'), r.get('virus_family'),
            r.get('virus_genus'), ' '.join(r.get('hosts') or []),
            ' '.join(r.get('pathway_genes') or []))).lower()]
    if family:
        rows = [r for r in rows
                if str(r.get('virus_family') or '').lower() == family]
    if genus:
        rows = [r for r in rows
                if str(r.get('virus_genus') or '').lower() == genus]
    if axis:
        rows = [r for r in rows
                if axis in (r.get('axes') or {}) and (r['axes'][axis] or 0) > 0]
    if tier:
        rows = [r for r in rows
                if tier in (r.get('tiers') or {}) and (r['tiers'][tier] or 0) > 0]
    if host:
        rows = [r for r in rows
                if any(host in str(h or '').lower() for h in (r.get('hosts') or []))]
    if dual is True:
        rows = [r for r in rows if (r.get('vsirna_records') or 0) > 0]
    if dual is False:
        rows = [r for r in rows if not (r.get('vsirna_records') or 0)]
    if core:
        rows = [r for r in rows if (r.get('usable_edges') or 0) > 0]

    keys = {'usable': lambda r: (field(r, 'edges') or 0, field(r, 'papers') or 0),
            'papers': lambda r: (field(r, 'papers') or 0, field(r, 'edges') or 0),
            'vsirna': lambda r: (r.get('vsirna_records') or 0,
                                 field(r, 'edges') or 0),
            'name': None}
    if sort not in keys:
        return _err(400, 'sort must be one of: usable, papers, vsirna, name')
    if keys[sort] is None:
        rows.sort(key=lambda r: str(r.get('virus_species') or '').lower())
    else:
        rows.sort(key=keys[sort], reverse=True)

    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]
    stats = sv.get('stats') or {}
    meta_stats = dict(stats)
    meta_stats['rows_matching'] = total
    meta_stats['edge_basis'] = 'usable (quotable) edges' if core else 'all recall edges'
    return _json({'meta': {
        'module': 'sirna',
        'dataset': 'sirna_virus',
        'data_source': _MIRNA_TARGET_FILE,
        'data_source_kind': 'mirna_target_index.json#sirna_virus',
        'generated': sv.get('generated') or doc.get('generated'),
        'total': total, 'page': page, 'page_size': page_size,
        'pages': max(1, -(-total // page_size)),
        'filters': {'q': q or None, 'family': family or None,
                    'genus': genus or None, 'axis': axis or None,
                    'tier': tier or None, 'host': host or None,
                    'dual': dual, 'core': core, 'sort': sort,
                    'virus': virus or None},
        'stats': meta_stats,
        'ladder': sv.get('ladder'),
        'axes': sv.get('axes'),
        'tiers': sv.get('tiers'),
        'caveats': sv.get('caveats'),
        'evidence_level': 'literature-mined; sentence-scoped for quotable edges',
        'not': 'not a miRNA target prediction; not validated in planta for every edge',
    }, 'data': page_rows}, headers={'X-Total-Count': str(total)})


@app.route('/api/v1/mirna/chain')
def mirna_chain():
    """Host–virus miRNA chain aggregates from data/site/mirna_host_chain.json.

    Params: host (exact host_species, case-insensitive), virus (case-insensitive
    substring of virus name/accession), tier (all|core; core uses the 14,314-edge
    high-confidence chain), page, page_size (default 50, max 500).
    ``stats`` and ``loops`` are returned alongside the paginated ``data`` pairs;
    ``meta.data_source`` names the file actually read. Pairs are aggregated
    predictions, not validated host–virus interactions.
    """
    tier = (request.args.get('tier') or '').strip().lower()
    if tier and tier not in ('all', 'core'):
        return _err(400, 'tier must be one of: all, core')
    chain_file = _MIRNA_CORE_CHAIN_FILE if tier == 'core' else _MIRNA_CHAIN_FILE
    if not os.path.exists(os.path.join(ROOT, chain_file)):
        return _mirna_missing(chain_file, 'host chain')
    doc = load_json(chain_file)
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
                        'data_source': chain_file,
                        'data_source_kind': os.path.basename(chain_file),
                        'generated': doc.get('generated'),
                        'total': total, 'page': page,
                        'page_size': page_size,
                        'pages': max(1, -(-total // page_size)),
                        'filters': {'host': host or None,
                                    'virus': virus or None,
                                    'tier': tier or 'all'},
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
# 每层证据分级 supported/candidate；审计在 data/site/literature_mining_audit.json
# ---------------------------------------------------------------------------

_LITMIN_LAYERS = {
    'vector': ('data/site/vector_literature.json', 'edges'),
    'host': ('data/site/host_literature.json', 'edges'),
    'impact': ('data/site/impact_literature.json', 'claims'),
    'resistance': ('data/site/resistance_literature.json', 'claims'),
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
            audit_rel = 'data/site/literature_mining_audit.json'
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
# 宿主 + 症状 病毒鉴别（src/tools/symptom_differential，只读）
# ---------------------------------------------------------------------------

_DIFFERENTIAL_MOD = None


def _differential_payload():
    """懒加载鉴别索引；缺失/损坏返回 None（端点回 503）。"""
    try:
        return load_json('data/site/symptom_differential.json')
    except (OSError, ValueError):
        return None


def _differential_module():
    global _DIFFERENTIAL_MOD
    if _DIFFERENTIAL_MOD is None:
        import importlib.util
        path = os.path.join(ROOT, 'src/tools/symptom_differential', 'build_index.py')
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        spec = importlib.util.spec_from_file_location('pvdb_symptom_differential', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _DIFFERENTIAL_MOD = mod
    return _DIFFERENTIAL_MOD


def _split_symptom_param(raw):
    raw = raw or ''
    for sep in ('，', '；', ';', '、'):
        raw = raw.replace(sep, ',')
    return [x.strip() for x in raw.split(',') if x.strip()]


@app.route('/api/v1/differential/lexicon')
def differential_lexicon():
    payload = _differential_payload()
    if payload is None:
        return _err(503, 'symptom differential index not built; '
                         'run python src/tools/symptom_differential/build_index.py')
    meta = payload.get('meta') or {}
    hosts = payload.get('hosts') or []
    return _json({
        'meta': {
            'scope': meta.get('scope'),
            'generated_at': meta.get('generated_at'),
            'records': meta.get('records'),
            'species_with_record': meta.get('species_with_record'),
            'hosts': len(hosts),
            'symptoms': meta.get('symptoms'),
            'unmatched': meta.get('unmatched'),
        },
        'data': {
            'lexicon': payload.get('lexicon') or [],
            'hosts': hosts[:500],
            'categories': {
                'leaf': '叶部', 'stem': '茎/枝条', 'fruit': '果实/种子',
                'whole_plant': '整株', 'latent': '潜伏/无症状',
            },
        },
    })


@app.route('/api/v1/differential/search')
def differential_search():
    payload = _differential_payload()
    if payload is None:
        return _err(503, 'symptom differential index not built; '
                         'run python src/tools/symptom_differential/build_index.py')
    host = (request.args.get('host') or '').strip()
    raw_symptoms = request.args.get('symptoms') or request.args.get('symptom') or ''
    symptoms = _split_symptom_param(raw_symptoms)
    if not host and not symptoms:
        return _err(400, 'missing required param: host or symptoms')
    try:
        limit = int(request.args.get('limit', 50))
    except ValueError:
        return _err(400, 'limit must be an integer')
    limit = min(200, max(1, limit))
    include_review = (request.args.get('include_review', '0') or '').strip().lower() in (
        '1', 'true', 'yes', 'on')
    try:
        mod = _differential_module()
        results, qmeta = mod.rank_payload(payload, host, symptoms, include_review, limit)
    except FileNotFoundError:
        return _err(503, 'differential query module missing; '
                         'expected src/tools/symptom_differential/build_index.py')
    return _json({
        'meta': {
            'query': {'host': host, 'symptoms': symptoms,
                      'include_review': include_review},
            'total': qmeta.get('total', 0),
            'returned': len(results),
            'limit': limit,
            'host_key': qmeta.get('host_key', ''),
            'host_match_type': qmeta.get('host_match_type', 'none'),
            'resolved_symptoms': qmeta.get('symptoms', []),
            'unresolved_symptoms': qmeta.get('unresolved_symptoms', []),
            'pool_records': qmeta.get('pool_records', 0),
            'skipped_review': qmeta.get('skipped_review', 0),
        },
        'data': results,
    })


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    port = int(os.environ.get('PVDB_API_PORT', '5010'))
    app.run(host='127.0.0.1', port=port, threaded=True)
