# -*- coding: utf-8 -*-
"""由 registry 自动生成 OpenAPI 3.0 规范（/api/v1/openapi.json）。"""
import os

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

_SCHEMA_REF = {'$ref': '#/components/schemas/Envelope'}


def _p(name, where='query', schema='string', desc=''):
    return {'name': name, 'in': where, 'required': False,
            'schema': {'type': schema}, 'description': desc}


def build_openapi(root):
    paths = {}
    tag_for = {}

    for module, dss in datasets_by_module().items():
        tag_for[module] = MODULE_LABELS.get(module, module)
        for ds in dss:
            name = ds['id'].split('.', 1)[1]
            rule = '/api/v1/%s/%s' % (module, name)
            params = [_p(c, desc='exact match filter (canonical: %s)' % canon(c))
                      for c in ds.get('filter', [])]
            params += [_p(x[0], 'query', 'integer' if x[1] == 'integer' else 'string', x[2])
                       for x in _LIST_PARAMS]
            paths[rule] = {'get': {
                'tags': [module], 'summary': (ds.get('description') or '')[:150],
                'description': ds.get('description'),
                'parameters': params,
                'responses': {'200': {'description': 'paginated rows', 'content':
                                      {'application/json': {'schema': _SCHEMA_REF}}},
                              '404': {'description': 'unknown endpoint'}}}}
            if ds.get('pk'):
                key_param = {'name': canon(ds['pk']), 'in': 'path', 'required': True,
                             'schema': {'type': 'string'},
                             'description': 'value of column %s' % ds['pk']}
                paths[rule + '/{%s}' % canon(ds['pk'])] = {'get': {
                    'tags': [module],
                    'summary': 'Single %s record by %s' % (ds['id'], ds['pk']),
                    'parameters': [key_param],
                    'responses': {'200': {'description': 'full record'},
                                  '404': {'description': 'not found'}}}}

    for module, docs in PASSTHROUGH.items():
        tag_for.setdefault(module, MODULE_LABELS.get(module, module))
        for n, (path, desc) in docs.items():
            paths['/api/v1/%s/%s' % (module, n)] = {'get': {
                'tags': [module], 'summary': desc[:150], 'description': desc,
                'parameters': [{'name': 'pretty', 'in': 'query', 'required': False,
                                'schema': {'type': 'string'},
                                'description': 'any value = pretty-print the JSON'}],
                'responses': {'200': {'description': 'raw JSON document (ETag-cached)'},
                              '304': {'description': 'unchanged'}}}}

    for rule, method, desc in CUSTOM_ROUTES:
        entry = paths.setdefault(rule, {'get': {'tags': ['core'], 'summary': desc[:150],
                                                'description': desc,
                                                'responses': {'200': {'description': 'JSON'}}}})
        if rule == '/api/v1/search':
            entry['get']['parameters'] = [
                _p('q', desc='search text (required)'),
                _p('type', desc='record type filter: gene|paper|virus|compound|structure|host|pamir|photo|family|module|primer'),
                _p('limit', 'query', 'integer', 'max hits (default 50, max 500)')]
        if rule == '/api/v1/suggest':
            entry['get']['parameters'] = [
                _p('q', desc='typed text (required, 1+ chars)'),
                _p('type', desc='record type filter: gene|paper|virus|compound|structure|host|pamir|photo|family|module|primer'),
                _p('limit', 'query', 'integer', 'max suggestions (default 10, max 30)')]
        if rule == '/api/v1/compounds':
            entry['get']['parameters'] = [
                _p('q', desc='substring filter on compound name'),
                _p('sort', desc='name | n_viruses | n_pairs | n_papers'),
                _p('order', desc='asc (default) | desc'),
                _p('page', 'query', 'integer', '1-based page'),
                _p('page_size', 'query', 'integer', 'rows per page (default 50)')]
            entry['get']['tags'] = ['compounds']
        if rule == '/api/v1/compounds/{name}':
            entry['get']['parameters'] = [_p('name', 'path', desc='compound name (exact)')]
            entry['get']['tags'] = ['compounds']
        if rule == '/api/v1/pamir/genomes/{accession}':
            entry['get']['parameters'] = [_p('accession', 'path', desc='genome accession, e.g. NC_116488')]
            entry['get']['tags'] = ['pamir']
        if rule == '/api/v1/structures/rvpsd/species/{name}':
            entry['get']['parameters'] = [_p('name', 'path', desc='species name (exact)')]
        if rule == '/api/v1/structures/vad/species/{key}':
            entry['get']['parameters'] = [_p('key', 'path', desc='VAD species key')]
        if rule == '/api/v1/phylo/molecular/{family}':
            entry['get']['parameters'] = [_p('family', 'path', desc='virus family name, e.g. Potyviridae')]
        if rule == '/api/v1/literature/years/{year}':
            entry['get']['parameters'] = [_p('year', 'path', desc='publication year, e.g. 2024')]

    return {
        'openapi': '3.0.3',
        'info': {
            'title': 'Plant Virus Database Platform REST API',
            'version': '1.0.0',
            'description': 'Read-only REST API exposing every dataset of the platform: '
                           'reference sequences, taxonomy, hosts, primers, gallery, compounds, '
                           'EVE, antiviral genes, associations, networks, vectors, PAmiRDB, '
                           'literature, phylogeny, structures and proteomes.',
            'license': {'name': 'MIT'},
        },
        'servers': [{'url': '/', 'description': 'same origin (behind nginx)'}],
        'tags': [{'name': m, 'description': label} for m, label in
                 sorted(tag_for.items(), key=lambda kv: kv[0])],
        'paths': paths,
        'components': {'schemas': {
            'Envelope': {'type': 'object',
                         'properties': {'meta': {'type': 'object'}, 'data': {'type': 'array',
                                                                             'items': {'type': 'object'}}}},
        }},
    }
