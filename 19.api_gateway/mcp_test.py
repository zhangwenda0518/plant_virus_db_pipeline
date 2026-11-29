# -*- coding: utf-8 -*-
"""MCP server 端到端测试：stdio 握手 → tools/list → 逐个调用工具。
用法：python mcp_test.py [api_url]
"""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

API = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5011/api/v1'
HERE = os.path.dirname(os.path.abspath(__file__))

CALLS = [
    ('api_catalog', {'module': 'primers'}),
    ('dataset_query', {'dataset': 'reference.refseqs',
                       'filters': {'vmr_family': 'Potyviridae',
                                   'nuc_completeness': 'complete'},
                       'fields': 'Accession,Species_NCBI,Length', 'page_size': 3}),
    ('get_record', {'dataset': 'reference.refseqs', 'key': 'MW080369.1'}),
    ('global_search', {'q': 'tylcv', 'limit': 3}),
    ('resolve_virus_name', {'query': 'Tomato yellow leaf curl'}),
    ('fetch_document', {'path': 'stats/platform'}),
    ('fetch_document', {'path': 'phylo/molecular/Potyviridae'}),
    ('dataset_query', {'dataset': 'genes.vsirna',
                       'filters': {'virus_abbr': 'PVY'}, 'page_size': 2}),
]


async def main():
    params = StdioServerParameters(
        command=sys.executable, args=[os.path.join(HERE, 'mcp_server.py')],
        env={**os.environ, 'PVDB_API_URL': API, 'PYTHONIOENCODING': 'utf-8'})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print('connected:', info.serverInfo.name)
            tools = await session.list_tools()
            print('tools(%d):' % len(tools.tools), ', '.join(t.name for t in tools.tools))
            ok = 0
            for name, args in CALLS:
                res = await session.call_tool(name, args)
                text = res.content[0].text
                head = text[:130].replace('\n', ' ')
                status = 'ok' if len(text) > 20 and 'Error' not in head[:60] else 'FAIL'
                if status == 'ok':
                    ok += 1
                print('%-4s %-18s %s…' % (status, name, head))
            # 异常路径：错误数据集 id 应返回可读错误而非挂起
            res = await session.call_tool('dataset_query', {'dataset': 'nope'})
            print('err-case:', res.content[0].text[:100])
            print('\n%d/%d tool calls ok' % (ok, len(CALLS)))


if __name__ == '__main__':
    asyncio.run(main())
