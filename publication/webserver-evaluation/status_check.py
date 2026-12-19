"""Check only public status metadata; never execute code from the network."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
import zipfile

from bs4 import BeautifulSoup
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import sync_playwright
from pydantic import AnyUrl
import requests

DOCS = Path(__file__).resolve().parents[2] / 'src/web/site'


def require(value, label):
    if not value:
        raise ValueError(label)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, allow_nan=False)


async def read_mcp(server, base):
    params = StdioServerParameters(command=sys.executable, args=['-B', str(server)],
        env={'PVDB_API_URL': base+'/api/v1', 'PVDB_MCP_TRANSPORT':'stdio', 'PYTHONUTF8':'1'})
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            resource = await client.read_resource(AnyUrl('pvdb://stats/platform'))
            return json.loads(resource.contents[0].text)


def check_assistant(origin, api, local=False):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width':1366, 'height':768}, service_workers='block')
        bad = []
        def route(r):
            url = r.request.url
            if not url.startswith(origin + '/') or r.request.method != 'GET':
                if r.request.method == 'POST':
                    bad.append('post')
                return r.abort()
            if local:
                key = url.split('?')[0][len(origin):]
                if key == '/':
                    return r.fulfill(content_type='text/html; charset=utf-8',body='<div id="pvai-mount"></div><script src="/lib/ai-assistant.js" data-context="hub" data-mount="#pvai-mount"></script>')
                if key == '/api/v1/stats/platform':
                    return r.fulfill(json=api)
                if key in ('/data/download_manifest.json','/lib/ai-assistant.js',
                            '/release/'+api['inventory']['edition']+'/manifest.json'):
                    return r.fulfill(path=DOCS/key[1:])
                return r.abort()
            return r.continue_()
        page.route('**/*', route)
        page.goto(origin+'/', wait_until='domcontentloaded', timeout=45000)
        field = page.locator('#pvai-input')
        field.click()
        field.fill('/status')
        field.press('Enter')
        page.locator('[data-pv-status="edition"]').wait_for(timeout=20000)
        values = page.locator('[data-pv-status]').evaluate_all('els => Object.fromEntries(els.map(e => [e.dataset.pvStatus,e.textContent]))')
        expected = {'generated':api['generated']}
        for k in ('status','edition','manifest_sha256'):
            expected[k] = api['inventory'][k]
        for k in ('checked_at','links','verified','size_only','unavailable'):
            expected[k] = str(api['downloads'][k])
        require(values == expected, 'Assistant fields differ')
        page.route('**/data/download_manifest.json',lambda r: r.fulfill(json={'wrong':True}))
        field.fill('下载状态')
        field.press('Enter')
        page.locator('.pvai-system').filter(has_text=re.compile('Status could not be verified|暂时无法核对版本')).last.wait_for(timeout=20000)
        require(page.locator('[data-pv-status="edition"]').count() == 1 and not bad, 'Unexpected response or POST')
        browser.close()
        return len(values)


def audit(origin):
    require(re.fullmatch(r'https://[a-zA-Z0-9.-]+',origin), 'Origin')
    def get(path):
        r = requests.get(origin+path, timeout=25, allow_redirects=False)
        require(r.status_code == 200, path)
        return r.content
    api = json.loads(get('/api/v1/stats/platform'))
    inv, d = api['inventory'], api['downloads']
    page = BeautifulSoup(get('/numbers.html'), 'html.parser').select_one('#edition-contract')
    require([page['data-'+k] for k in ('edition','status','manifest')] ==
            [inv['edition'],inv['status'],inv['manifest_sha256']], 'Page receipt')
    fields = {}
    for row in page.select('tr[data-field]'):
        label, count = row.select('td')
        fields[row['data-field']] = dict(definition=label.get_text(strip=True),value=int(count.text.replace(',','')))
    require(bool(fields) and canonical(fields) == canonical(inv['fields']), 'Definitions or values')
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}-rc\d+',inv['edition']), 'Unexpected edition')
    require(sha(get('/release/'+inv['edition']+'/manifest.json')) == inv['manifest_sha256'], 'Snapshot digest')
    raw = get('/data/download_manifest.json')
    require(sha(raw) == d['sha256'], 'Catalogue digest')
    catalog = json.loads(raw)
    files = [f for r in catalog['resources'] for f in r['files']]
    require(len(files)==d['links'] and len(catalog['resources'])==d['cards'] and
            catalog['verified_at']==d['checked_at'], 'Catalogue scope')
    for s in ('verified','size-only','unavailable'):
        require(sum(f['status']==s for f in files)==d[s.replace('-','_')], 'Download counts')
    with tempfile.TemporaryDirectory() as tmp:
        def bundled(bundle, entry):
            path = '/downloads/'+bundle+'.zip'
            trusted = DOCS/path[1:]
            digest = sha(get(path))
            require(digest == sha(trusted.read_bytes()) == next(f['sha256'] for f in files if f['href']==path), path)
            target = Path(tmp)/Path(entry).name
            with zipfile.ZipFile(trusted) as z:
                target.write_bytes(z.read(entry))
            return target
        server = bundled('pvdp-mcp','pvdp-mcp/mcp_server.py')
        cli = bundled('pvdp-agent-skills','skills/plant-virus-db/scripts/pvdb.py')
        via = asyncio.run(asyncio.wait_for(read_mcp(server, origin), 45))
        skill = json.loads(subprocess.check_output([sys.executable,'-B',str(cli),'stats'], timeout=45,
            env=dict(os.environ, PVDB_API_URL=origin+'/api/v1', PYTHONUTF8='1')))
    require(canonical(api) == canonical(via) == canonical(skill), 'REST, stdio or Skill CLI mismatch')
    ai = check_assistant(origin, api)
    return dict(utc=datetime.now(timezone.utc).isoformat(), origin=origin, edition=inv['edition'],
        status=inv['status'], statistics_generated=api['generated'], downloads=d, page_fields=len(fields),
        assistant_fields=ai, negative_browser_test='digest mismatch rejected',
        public_bundles='two hashes matched', transport='REST = bundled MCP stdio resource = bundled Skill CLI',
        limitations='Metadata only; no remote MCP, free-form LLM, scientific jobs or human ratings tested.')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',default='https://39.106.101.94')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    report=json.dumps(audit(args.origin),indent=2)
    if args.output:
        with args.output.open('x',encoding='utf8') as stream:
            stream.write(report+'\n')
    print(report)
