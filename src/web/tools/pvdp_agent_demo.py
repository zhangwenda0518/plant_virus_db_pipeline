#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PVDP access demo — application scenarios across REST, MCP and skills.

    python tools/pvdp_agent_demo.py
    python tools/pvdp_agent_demo.py --base https://39.106.101.94/api/v1
    python tools/pvdp_agent_demo.py --skip-mcp --skip-skills

Each scenario is a real call against the deployed API; failures exit non-zero.
MCP runs the bundled stdio server (requires ``pip install mcp``); skills run the
bundled ``pvdb.py`` CLI and validate the three ``SKILL.md`` files.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_BASE = 'https://39.106.101.94/api/v1'
FMT = '%-26s %-5s %s'
RESULTS = []


def check(name, ok, detail=''):
    RESULTS.append((name, ok))
    print(FMT % (name, 'ok' if ok else 'FAIL', str(detail)[:160].replace('\n', ' ')))
    return ok


class Api:
    def __init__(self, base):
        self.base = base.rstrip('/')

    def get(self, path, **params):
        r = requests.get('%s/%s' % (self.base, path.lstrip('/')),
                         params=params, timeout=90)
        r.raise_for_status()
        return r.json()

    def text(self, path, **params):
        r = requests.get('%s/%s' % (self.base, path.lstrip('/')),
                         params=params, timeout=90)
        r.raise_for_status()
        return r.text


def rest_scenarios(api):
    print('\n== REST scenarios ==')

    # A. virus brief -----------------------------------------------------
    t = api.get('virus360/TYLCV')
    cov = t.get('coverage') or {}
    check('A brief TYLCV', t.get('ok') and cov.get('papers', 0) > 50,
          'ICTV=%s; hosts=%s, vectors=%s, primers=%s, symptoms=%s, papers=%s'
          % (t.get('ictv_species'),
             (t.get('sections', {}).get('hosts') or {}).get('num_hosts'),
             cov.get('vectors'), cov.get('primers'), cov.get('symptoms'),
             cov.get('papers')))

    # B. comparison ------------------------------------------------------
    b = api.get('virus360/Tomato brown rugose fruit virus')
    cb = b.get('coverage') or {}
    ok = b.get('ok') and cb.get('symptoms', 0) > 100
    check('B compare TYLCV vs ToBRFV', ok,
          'ToBRFV ICTV=%s; primers=%s, symptoms=%s, papers=%s'
          % (b.get('ictv_species'), cb.get('primers'), cb.get('symptoms'),
             cb.get('papers')))

    # C. hosts & vectors -------------------------------------------------
    hosts = (t.get('sections', {}).get('hosts') or {})
    vectors = (t.get('sections', {}).get('vectors') or {})
    vs = (vectors.get('samples') or [{}])[0]
    check('C hosts/vectors TYLCV',
          int(hosts.get('num_hosts') or 0) > 100 and vectors.get('triplets', 0) >= 10,
          'hosts=%s; vector triplets=%s; example=%s / %s'
          % (hosts.get('num_hosts'), vectors.get('triplets'),
             vs.get('vector'), vs.get('mode')))

    # D. diagnostic primers ---------------------------------------------
    p = api.get('primers/catalog', Species='Begomovirus coheni', page_size=1)
    fuzzy = api.get('primers/catalog', q='Tomato yellow leaf curl', page_size=1)
    pair = (p.get('data') or [{}])[0]
    check('D primers TYLCV', p.get('meta', {}).get('total', 0) >= 1,
          'exact canonical=%s; fuzzy q=%s; %s %s, product=%s bp, Tm=%s/%s'
          % (p.get('meta', {}).get('total'), fuzzy.get('meta', {}).get('total'),
             pair.get('Pair_ID'), pair.get('Type'), pair.get('Product'),
             pair.get('Fwd_Tm'), pair.get('Rev_Tm')))

    # E. sequence retrieval ---------------------------------------------
    seq = api.get('reference/sequence/NC_013413.1')
    d = seq.get('data') or {}
    check('E sequence NC_013413.1', d.get('length') == 2751,
          'length=%s bp; source=%s; first 24=%s'
          % (d.get('length'), d.get('source'), (d.get('sequence') or '')[:24]))

    # F. symptom/host differential --------------------------------------
    diff = api.get('differential/search', host='tomato', symptoms='mosaic', limit=3)
    hits = diff.get('data') or []
    check('F differential tomato+mosaic', len(hits) >= 3,
          'candidates=%s; top=%s (%s)'
          % (diff.get('meta', {}).get('total'),
             hits[0].get('display') if hits else None,
             hits[0].get('confidence') if hits else None))

    # G. antiviral compound ---------------------------------------------
    c = api.get('compounds/Salicylic acid')
    cd = c.get('data') or {}
    check('G compound Salicylic acid',
          cd.get('n_viruses', 0) > 10 and cd.get('n_pairs', 0) > 10,
          'viruses=%s; pairs=%s; papers=%s'
          % (cd.get('n_viruses'), cd.get('n_pairs'), cd.get('n_papers')))

    # H. structure models ------------------------------------------------
    s = api.get('structures/rvpsd/species/Tomato brown rugose fruit virus')
    sd = s.get('data') or {}
    prot = (sd.get('proteins') or [{}])[0]
    check('H structure ToBRFV', sd.get('count', 0) >= 5,
          'models=%s; first=%s pLDDT=%s'
          % (sd.get('count'), prot.get('product'), prot.get('plddt')))

    # I. literature ------------------------------------------------------
    lit = api.get('literature/papers', year=2024, page_size=1)
    key = api.get('literature/papers', q='tomato yellow leaf curl', page_size=1)
    check('I literature 2024 / TYLCV',
          lit.get('meta', {}).get('total', 0) > 1000,
          '2024=%s; TYLCV query=%s'
          % (lit.get('meta', {}).get('total'), key.get('meta', {}).get('total')))


async def mcp_scenarios(base):
    print('\n== MCP scenarios ==')
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        check('J MCP tools', True, 'SKIP: pip install mcp')
        return

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / 'src/web/api_gateway' / 'mcp_server.py')],
        env={**os.environ, 'PVDB_API_URL': base, 'PYTHONIOENCODING': 'utf-8'})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            check('J MCP tools', len(names) == 13,
                  '%d tools incl. %s' % (len(names), ', '.join(names[:4])))
            res = await session.call_tool('virus_profile', {'name': 'ToBRFV'})
            text = res.content[0].text
            check('K MCP virus_profile', (not res.isError) and 'tobrfv' in text.lower(),
                  text[:110])
            res = await session.call_tool('get_sequence', {'accessions': 'NC_013413.1'})
            check('L MCP get_sequence', (not res.isError) and '>NC_013413.1' in res.content[0].text,
                  res.content[0].text[:80])


def skill_scenarios(api):
    print('\n== Skill scenarios ==')
    skill_root = ROOT / 'skills'
    names = []
    for path in sorted(skill_root.glob('*/SKILL.md')):
        text = path.read_text(encoding='utf-8')
        name = path.parent.name
        names.append(name if ('name: ' + name) in text else 'BAD:' + name)
    check('M skills installed', len(names) == 3 and not any(n.startswith('BAD') for n in names),
          ', '.join(names))

    cli = skill_root / 'plant-virus-db' / 'scripts' / 'pvdb.py'
    proc = subprocess.run([sys.executable, str(cli), 'profile', 'TYLCV',
                           '--base', api.base, '--compact'],
                          capture_output=True, text=True, timeout=120)
    payload = proc.stdout.lower()
    check('N skill CLI profile', proc.returncode == 0 and 'begomovirus coheni' in payload,
          'exit=%s; %s' % (proc.returncode, proc.stdout[:90]))

    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, 'tylcv_primers.csv')
        proc = subprocess.run([sys.executable, str(cli), 'export', 'primers.catalog',
                               '--filter', 'Species=Begomovirus coheni',
                               '--page-size', '10', '--out', out,
                               '--base', api.base],
                              capture_output=True, text=True, timeout=120)
        rows = 0
        if os.path.exists(out):
            with open(out, encoding='utf-8') as fh:
                rows = sum(1 for _ in fh) - 1
        check('O skill CLI export', proc.returncode == 0 and rows == 14,
              'rows=%s; %s' % (rows, (proc.stderr or '').strip()[:70]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default=DEFAULT_BASE)
    ap.add_argument('--skip-mcp', action='store_true')
    ap.add_argument('--skip-skills', action='store_true')
    args = ap.parse_args(argv)

    api = Api(args.base)
    print('PVDP access demo @ %s' % api.base)
    rest_scenarios(api)
    if not args.skip_mcp:
        asyncio.run(mcp_scenarios(api.base))
    if not args.skip_skills:
        skill_scenarios(api)

    ok = sum(1 for _, passed in RESULTS if passed)
    print('\n%d/%d scenarios ok' % (ok, len(RESULTS)))
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
