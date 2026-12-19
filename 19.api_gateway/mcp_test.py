# -*- coding: utf-8 -*-
"""MCP server end-to-end test: stdio handshake → tools/resources/prompts.

Usage::

    python mcp_test.py [api_url]

The server must be reachable at ``api_url`` (default http://127.0.0.1:5011/api/v1).
Tests tools, static resources, resource templates and prompts; exits non-zero on
failure so it can gate a deploy.
"""
import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

API = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5011/api/v1'
HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []

CALLS = [
    ('api_catalog', {'module': 'primers'}),
    ('dataset_query', {'dataset': 'reference.refseqs',
                       'filters': {'vmr_family': 'Potyviridae',
                                   'nuc_completeness': 'complete'},
                       'fields': 'Accession,Species_NCBI,Length', 'page_size': 3}),
    ('get_record', {'dataset': 'reference.refseqs', 'key': 'MW080369.1'}),
    ('global_search', {'q': 'tylcv', 'limit': 3}),
    ('suggest', {'q': 'tylcv', 'limit': 3}),
    ('resolve_virus_name', {'query': 'Tomato yellow leaf curl'}),
    ('virus_profile', {'name': 'Tomato yellow leaf curl virus'}),
    ('get_sequence', {'accessions': 'NC_013413.1', 'format': 'fasta'}),
    ('fetch_document', {'path': 'stats/platform'}),
    ('fetch_document', {'path': 'phylo/molecular/Potyviridae'}),
    ('dataset_query', {'dataset': 'genes.vsirna',
                       'filters': {'virus_abbr': 'PVY'}, 'page_size': 2}),
]

RESOURCES = [
    'pvdb://catalog',
    'pvdb://catalog/reference',
    'pvdb://dataset/reference.refseqs',
    'pvdb://stats/platform',
    'pvdb://conventions',
    'pvdb://sequence/NC_013413.1',
]

PROMPTS = [('virus_brief', {'name': 'TYLCV'}),
           ('evidence_check', {'claim': 'TYLCV is vectored by Bemisia tabaci',
                               'virus': 'TYLCV'}),
           ('dataset_recipe', {'dataset': 'reference.refseqs'})]


def _check(label, ok, detail=''):
    print('%-4s %-34s %s' % ('ok' if ok else 'FAIL', label, detail[:120].replace('\n', ' ')))
    if not ok:
        FAILS.append(label)


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=[os.path.join(HERE, 'mcp_server.py')],
        env={**os.environ, 'PVDB_API_URL': API, 'PYTHONIOENCODING': 'utf-8'})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print('connected:', info.serverInfo.name)
            if info.instructions:
                print('instructions:', info.instructions.splitlines()[0][:100])

            tools = await session.list_tools()
            print('tools(%d): %s' % (len(tools.tools),
                                     ', '.join(t.name for t in tools.tools)))
            by_name = {t.name: t for t in tools.tools}
            ro = by_name['dataset_query'].annotations
            _check('annotations:dataset_query', bool(ro and ro.readOnlyHint is True), str(ro))
            rw = by_name['agent_run'].annotations
            _check('annotations:agent_run', bool(rw and rw.readOnlyHint is False), str(rw))
            for name, args in CALLS:
                try:
                    res = await session.call_tool(name, args)
                    text = res.content[0].text
                    _check(name, len(text) > 20 and not res.isError, text[:120])
                except Exception as exc:                      # noqa: BLE001
                    _check(name, False, repr(exc))

            resources = await session.list_resources()
            templates = await session.list_resource_templates()
            print('resources(%d static, %d templates)'
                  % (len(resources.resources), len(templates.resourceTemplates)))
            for uri in RESOURCES:
                try:
                    res = await session.read_resource(AnyUrl(uri))
                    text = res.contents[0].text
                    _check(uri, len(text) > 20, text[:120])
                except Exception as exc:                      # noqa: BLE001
                    _check(uri, False, repr(exc))

            prompts = await session.list_prompts()
            print('prompts(%d): %s' % (len(prompts.prompts),
                                       ', '.join(p.name for p in prompts.prompts)))
            for name, args in PROMPTS:
                try:
                    res = await session.get_prompt(name, args)
                    text = res.messages[0].content.text
                    _check('prompt:' + name, len(text) > 40, text[:120])
                except Exception as exc:                      # noqa: BLE001
                    _check('prompt:' + name, False, repr(exc))

            try:
                res = await session.call_tool('dataset_query', {'dataset': 'nope'})
                _check('error-path', res.isError, res.content[0].text[:100])
            except Exception as exc:                          # noqa: BLE001
                _check('error-path', True, repr(exc))

    total = len(CALLS) + len(RESOURCES) + len(PROMPTS) + 3
    print('\n%d/%d checks ok' % (total - len(FAILS), total))
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
