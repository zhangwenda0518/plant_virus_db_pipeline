# -*- coding: utf-8 -*-
"""由 registry 自动生成 OpenAPI 3.0.3 规范（/api/v1/openapi.json|yaml）。

Everything is derived from ``registry.py`` so the catalog, this spec and the
human docs page cannot drift. Spec conventions:

* every operation has a stable, unique ``operationId`` (codegen / MCP mapping);
* dataset operations carry ``x-dataset-id`` / ``x-primary-key`` / column
  metadata so clients can build forms without parsing prose;
* every operation documents 400/404/429/500 with the shared ``Error`` schema;
* paginated responses document the ``X-Total-Count`` header.
"""
import os
import re

from registry import CUSTOM_ROUTES, DATASETS, MODULE_LABELS, PASSTHROUGH, datasets_by_module
from store import canon

_LIST_PARAMS = [
    ('page', 'integer', '1-based page number (default 1)'),
    ('page_size', 'integer', 'rows per page (default 50, max 1000)'),
    ('q', 'string', 'fuzzy search over the dataset search columns'),
    ('sort', 'string', 'column name to sort by'),
    ('order', 'string', 'asc (default) or desc', 'asc|desc'),
    ('fields', 'string', 'comma-separated columns to return'),
    ('exclude', 'string', 'comma-separated columns to drop'),
]

_ERROR_REF = {'$ref': '#/components/schemas/Error'}
_ENVELOPE_REF = {'$ref': '#/components/schemas/Envelope'}
_TOTAL_HEADER = {'X-Total-Count': {'description': 'Total rows before pagination',
                                   'schema': {'type': 'integer'}}}


def _p(name, where='query', schema='string', desc='', enum=None):
    schema_obj = {'type': schema}
    if enum:
        schema_obj['enum'] = enum
    return {'name': name, 'in': where, 'required': where == 'path',
            'schema': schema_obj, 'description': desc}


def _json_content(schema=None):
    return {'application/json': {'schema': schema or _ENVELOPE_REF}}


def _errors():
    return {
        '400': {'description': 'invalid parameter or filter value',
                'content': _json_content(_ERROR_REF)},
        '404': {'description': 'unknown endpoint, dataset or record',
                'content': _json_content(_ERROR_REF)},
        '429': {'description': 'rate limited: nginx allows 120 requests/min per IP',
                'headers': {'Retry-After': {'description': 'Seconds until the window resets',
                                            'schema': {'type': 'integer'}}},
                'content': _json_content(_ERROR_REF)},
        '500': {'description': 'internal error (details in service logs)',
                'content': _json_content(_ERROR_REF)},
    }


def _ok(desc, schema=None, headers=None):
    resp = {'description': desc, 'content': _json_content(schema)}
    if headers:
        resp['headers'] = headers
    return resp


def _sanitize(value):
    return re.sub(r'[^A-Za-z0-9]+', '_', str(value)).strip('_') or 'root'


def _data_version(root):
    """VERSION=... from data/site/DATA_VERSION (best effort)."""
    path = os.path.join(root or '', 'data', 'site', 'DATA_VERSION')
    try:
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                if line.startswith('VERSION='):
                    return line.split('=', 1)[1].strip()
    except OSError:
        pass
    return None


def build_openapi(root, base_url=None):
    paths = {}
    tag_for = {}
    used_ids = set()

    def op_id(base):
        oid, i = base, 2
        while oid in used_ids:
            oid, i = '%s_%d' % (base, i), i + 1
        used_ids.add(oid)
        return oid

    # -- datasets ---------------------------------------------------------
    for module, dss in datasets_by_module().items():
        tag_for[module] = MODULE_LABELS.get(module, module)
        for ds in dss:
            name = ds['id'].split('.', 1)[1]
            rule = '/api/v1/%s/%s' % (module, name)
            params = [_p(canon(c), desc='exact match filter (source column: %s)' % c)
                      for c in ds.get('filter', [])]
            params += [_p(x[0], 'query', 'integer' if x[1] == 'integer' else 'string',
                          x[2], enum=x[3].split('|') if len(x) > 3 else None)
                       for x in _LIST_PARAMS]
            paths[rule] = {'get': {
                'tags': [module],
                'summary': (ds.get('description') or '')[:150],
                'description': ds.get('description'),
                'operationId': op_id('list_' + _sanitize(ds['id'])),
                'parameters': params,
                'responses': {'200': _ok('paginated rows', headers=_TOTAL_HEADER),
                              **_errors()},
                'x-dataset-id': ds['id'],
                'x-primary-key': ds.get('pk'),
                'x-columns': ds.get('columns') or ds.get('filter', []) + ds.get('search', []),
                'x-filter-columns': ds.get('filter', []),
                'x-search-columns': ds.get('search', []),
            }}
            if ds.get('pk'):
                key = canon(ds['pk'])
                detail = {
                    'tags': [module],
                    'summary': 'Single %s record by %s' % (ds['id'], ds['pk']),
                    'operationId': op_id('get_' + _sanitize(ds['id']) + '_by_' + _sanitize(key)),
                    'parameters': [{'name': key, 'in': 'path', 'required': True,
                                    'schema': {'type': 'string'},
                                    'description': 'value of column %s' % ds['pk']}],
                    'responses': {'200': _ok('full record'), **_errors()},
                    'x-dataset-id': ds['id'],
                }
                paths[rule + '/{%s}' % key] = {'get': detail}

    # -- document endpoints ----------------------------------------------
    for module, docs in PASSTHROUGH.items():
        tag_for.setdefault(module, MODULE_LABELS.get(module, module))
        for n, (path, desc) in docs.items():
            rule = '/api/v1/%s/%s' % (module, n)
            paths[rule] = {'get': {
                'tags': [module],
                'summary': desc[:150],
                'description': desc,
                'operationId': op_id('doc_' + _sanitize(module + '_' + n)),
                'parameters': [_p('pretty', desc='any value = pretty-print the JSON')],
                'responses': {
                    '200': _ok('raw JSON document', headers={
                        'ETag': {'description': 'content hash; send If-None-Match',
                                 'schema': {'type': 'string'}}}),
                    '304': {'description': 'unchanged (If-None-Match matched)'},
                    **_errors(),
                },
            }}

    # -- handwritten endpoints -------------------------------------------
    for rule, method_spec, desc in CUSTOM_ROUTES:
        methods = [m.strip().lower() for m in str(method_spec).split('|') if m.strip()]
        entries = paths.setdefault(rule, {})
        path_params = [p for p in re.findall(r'{(\w+)}', rule)]
        base_params = [_p(name, 'path', 'integer' if name == 'year' else 'string',
                          'path parameter: %s' % name) for name in path_params]
        for method in methods:
            op = {
                'tags': ['core'],
                'summary': desc[:150],
                'description': desc,
                'operationId': op_id('custom_' + _sanitize(rule) + '_' + method),
                'parameters': list(base_params),
                'responses': {'200': _ok('JSON response'), **_errors()},
            }
            entries[method] = op

        get = entries.get('get')
        if not get:
            continue
        if rule in ('/api/v1', '/api/v1/health'):
            get['tags'] = ['core']
            if rule == '/api/v1/health':
                get['responses']['200'] = _ok('liveness', {
                    'type': 'object',
                    'properties': {'status': {'type': 'string'},
                                   'time': {'type': 'string'},
                                   'datasets': {'type': 'integer'},
                                   'documents': {'type': 'integer'}}})
        if rule.endswith('/aggregate'):
            get['parameters'] += [
                _p('group_by', desc='1-3 comma-separated column names (required), e.g. VMR_Family or Family,Genus'),
                _p('q', desc='fuzzy search over the dataset search columns before grouping'),
                _p('limit', 'query', 'integer', 'maximum groups returned (default 50, max 200)')]
            get['responses']['200'] = _ok('grouped counts sorted by count desc', headers={
                'X-Total-Groups': {'description': 'Total groups before the limit',
                                   'schema': {'type': 'integer'}}})
        if rule == '/api/v1/search':
            get['parameters'] += [
                _p('q', desc='search text (required)'),
                _p('type', desc='record type filter: gene|paper|virus|compound|structure|host|pamir|photo|family|module|primer'),
                _p('limit', 'query', 'integer', 'max hits (default 50, max 500)')]
            get['responses']['200'] = _ok('ranked hits with type and deep link',
                                          headers=_TOTAL_HEADER)
        if rule == '/api/v1/suggest':
            get['parameters'] += [
                _p('q', desc='typed text (required, 1+ chars)'),
                _p('type', desc='record type filter: gene|paper|virus|compound|structure|host|pamir|photo|family|module|primer'),
                _p('limit', 'query', 'integer', 'max suggestions (default 10, max 30)')]
        if rule == '/api/v1/compounds':
            get['parameters'] += [
                _p('q', desc='substring filter on compound name'),
                _p('sort', desc='name | n_viruses | n_pairs | n_papers'),
                _p('order', desc='asc (default) | desc'),
                _p('page', 'query', 'integer', '1-based page'),
                _p('page_size', 'query', 'integer', 'rows per page (default 50)')]
            get['tags'] = ['compounds']
            get['responses']['200'] = _ok('paginated compounds', headers=_TOTAL_HEADER)
        if rule == '/api/v1/compounds/{name}':
            get['parameters'] = [_p('name', 'path', desc='compound name (exact)')]
            get['tags'] = ['compounds']
        if rule == '/api/v1/chem/similar':
            post = entries.get('post')
            if post:
                post['requestBody'] = {
                    'required': True,
                    'content': {'application/json': {'schema': {
                        'type': 'object',
                        'required': ['smiles'],
                        'properties': {
                            'smiles': {'type': 'string'},
                            'top': {'type': 'integer', 'default': 20},
                            'threshold': {'type': 'number', 'default': 0.0}}}}}}
        if rule == '/api/v1/pamir/genomes/{accession}':
            get['parameters'] = [_p('accession', 'path', desc='genome accession, e.g. NC_116488')]
            get['tags'] = ['pamir']
        if rule == '/api/v1/structures/rvpsd/species/{name}':
            get['parameters'] = [_p('name', 'path', desc='species name (exact)')]
        if rule == '/api/v1/structures/vad/species/{key}':
            get['parameters'] = [_p('key', 'path', desc='VAD species key')]
        if rule == '/api/v1/phylo/molecular/{family}':
            get['parameters'] = [_p('family', 'path', desc='virus family name, e.g. Potyviridae')]
        if rule == '/api/v1/literature/years/{year}':
            get['parameters'] = [_p('year', 'path', 'integer', 'publication year, e.g. 2024')]
        if rule == '/api/v1/reference/sequence/{accession}':
            get['tags'] = ['reference']
            get['parameters'] = [
                _p('accession', 'path', desc='versioned or versionless accession, e.g. MW365399.1'),
                _p('format', desc='json (default) or fasta', enum=['json', 'fasta']),
                _p('source', desc='auto (ref then full), ref, or full', enum=['auto', 'ref', 'full'])]
            get['responses']['200'] = {
                'description': 'sequence residues',
                'content': {
                    'application/json': {'schema': {'$ref': '#/components/schemas/Sequence'}},
                    'text/x-fasta': {'schema': {'type': 'string'}},
                }}
        if rule == '/api/v1/reference/sequence':
            get['tags'] = ['reference']
            get['parameters'] = [
                _p('accessions', desc='comma-separated accessions (max 50), e.g. MW365399.1,MW080369.1'),
                _p('format', desc='json (default) or fasta', enum=['json', 'fasta']),
                _p('source', desc='auto (ref then full), ref, or full', enum=['auto', 'ref', 'full'])]
            get['responses']['200'] = _ok('one or more sequences', headers=_TOTAL_HEADER)
        if rule == '/api/v1/openapi.yaml':
            get['responses']['200'] = {'description': 'OpenAPI 3.0.3 specification (YAML)',
                                       'content': {'application/yaml': {
                                           'schema': {'type': 'string'}}}}

    version = _data_version(root)
    info = {
        'title': 'Plant Virus Database Platform REST API',
        'version': '1.0.0',
        'description': ('Read-only REST API exposing every dataset of the platform: '
                        'reference sequences, taxonomy, hosts, primers, gallery, compounds, '
                        'EVE, antiviral genes, associations, networks, vectors, PAmiRDB, '
                        'literature, phylogeny, structures and proteomes. Machine clients '
                        'can also use the bundled MCP server and installable agent skills.'),
        'license': {'name': 'MIT'},
        'contact': {'name': 'Plant Virus Database Platform',
                    'url': (base_url.rstrip('/') if base_url else 'https://39.106.101.94')
                           + '/help/api.html'},
    }
    if version:
        info['x-data-version'] = version

    tags = [{'name': m, 'description': label} for m, label in
            sorted(tag_for.items(), key=lambda kv: kv[0])]
    if any('core' in op.get('tags', []) for ops in paths.values() for op in ops.values()):
        tags.insert(0, {'name': 'core',
                        'description': 'Catalog, search, health and sequence retrieval'})

    return {
        'openapi': '3.0.3',
        'info': info,
        'servers': [{'url': (base_url or '').rstrip('/') or '/',
                     'description': 'deployed instance' if base_url else 'same origin'}],
        'tags': tags,
        'paths': paths,
        'components': {'schemas': {
            'Envelope': {
                'type': 'object',
                'properties': {
                    'meta': {'type': 'object', 'additionalProperties': True},
                    'data': {'oneOf': [{'type': 'array', 'items': {'type': 'object',
                                                                   'additionalProperties': True}},
                                       {'type': 'object', 'additionalProperties': True}]},
                },
                'required': ['data'],
            },
            'Error': {
                'type': 'object',
                'properties': {'error': {
                    'type': 'object',
                    'properties': {'status': {'type': 'integer'},
                                   'message': {'type': 'string'},
                                   'hint': {'type': 'string'}},
                    'required': ['status', 'message']}},
                'required': ['error'],
            },
            'Sequence': {
                'type': 'object',
                'properties': {
                    'meta': {'type': 'object'},
                    'data': {'type': 'object', 'properties': {
                        'accession': {'type': 'string'},
                        'header': {'type': 'string'},
                        'length': {'type': 'integer'},
                        'sequence': {'type': 'string'},
                        'source': {'type': 'string', 'enum': ['ref', 'full']}}},
                },
            },
        }},
    }
