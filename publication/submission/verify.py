"""Local release checks and optional comparison to the published numbers page."""
import argparse, asyncio, hashlib, json, os, sys, tempfile, threading, re
from pathlib import Path
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from werkzeug.serving import make_server

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT/f) for f in ('scripts','src/web/api_gateway','publication/webserver-evaluation','publication/webserver-study')]
import publication_check as pc
from publication_channels import make_contract,check
import access_check as access
import evidence_check as evidence
from study import save,analyse
from reader_score import score
from snapshot_review import channel, classify_legacy, crosswalk, decisions, legacy_versions


def extract(page):
    if page is None:return None
    nodes=page.select('#edition-contract')
    if len(nodes)!=1:return None
    node=nodes[0];fields={}
    for tr in node.select('tr[data-field]'):
        key=tr['data-field'];cells=tr.select('td')
        if len(cells)!=2 or key in fields or tr.select_one('th').get_text(strip=True)!=key:return None
        try:num=int(cells[1].get_text(strip=True).replace(',',''))
        except ValueError:return None
        fields[key]={'definition':cells[0].get_text(strip=True),'value':num}
    timestamp=re.search(r'index timestamp \(([^)]+)\)',node.get_text(' ',strip=True))
    return dict(edition=node.get('data-edition'),manifest_sha256=node.get('data-manifest'),
                status=node.get('data-status'),fields=fields,
                statistics_generated=timestamp[1] if timestamp else None)


def compare(expected,html,api,mcp):
    ui=extract(html);a=(api or {}).get('inventory');b=(mcp or {}).get('inventory')
    same=lambda x,y: json.dumps(x,sort_keys=True)==json.dumps(y,sort_keys=True)
    subset={k:expected[k] for k in ('edition','manifest_sha256','status','fields','statistics_generated')}
    match=sum(all(same((obj or {}).get('fields',{}).get(k),v) for obj in (ui,a,b))
              for k,v in expected['fields'].items())
    return dict(page_matches=same(ui,subset),api_matches=same(a,expected),mcp_matches=same(b,expected),
                expected_fields=len(expected['fields']),matching_fields=match,
                same_as_local=all([same(ui,subset),same(a,expected),same(b,expected)]))


def local(c):
    from werkzeug.wrappers import Response
    with tempfile.TemporaryDirectory() as t:
        os.environ['PVDB_API_CACHE']=t;os.environ['PVDB_ROOT']=str(ROOT)
        from app import app
        def only_stats(env,start):
            if env['REQUEST_METHOD']=='GET' and env['PATH_INFO']=='/api/v1/stats/platform':
                return app(env,start)
            return Response('Not available',status=404)(env,start)
        server=make_server('127.0.0.1',0,only_stats)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            api=app.test_client().get('/api/v1/stats/platform')
            if api.status_code!=200:raise RuntimeError('Local stats unavailable')
            detail={}
            via=asyncio.run(asyncio.wait_for(access.mcp_read(detail,'http://127.0.0.1:'+str(server.server_port)),45))
            page=BeautifulSoup((pc.DOCS/'numbers.html').read_bytes(),'html.parser')
            report=compare(c,page,api.get_json(),via)
            report['local_discovery']=detail
            return report
        finally:server.shutdown();worker.join();server.server_close()


def public(c):
    paths=['/numbers.html','/api/v1/stats/platform','/api/v1/','/api/v1/openapi.json']
    with ThreadPoolExecutor(2) as pool:
        results=dict(zip(paths,pool.map(access.get,paths)))
    ui,api,listing,spec=[results[p][1] for p in paths]
    detail={}
    try:via=asyncio.run(asyncio.wait_for(access.mcp_read(detail),95))
    except Exception as ex:via=None;detail['error']=type(ex).__name__
    report=compare(c,ui,api,via)
    report['version_check']={'page':channel(c,extract(ui)),
        'api':channel(c,(api or {}).get('inventory')),
        'local_mcp_public_api':channel(c,(via or {}).get('inventory'))}
    report.update(base=access.BASE,reads={k:v[0] for k,v in results.items()},
                  stats_generated=(api or {}).get('generated'),local_mcp_public_api=detail)
    if api and via:
        report['stats_match']=api['stats']==via['stats'] and api.get('generated')==via.get('generated')
        report['stats_count']=len(api['stats'])
    if ui:
        report['page_edition']=(extract(ui) or {}).get('edition') or access.page_edition(ui)
        receipt='/release/'+c['edition']+'/manifest.json'
        if ui.select_one('a[href="'+receipt+'"]'):
            info,_=access.get(receipt)
            report['published_manifest']=info
            report['published_digest_matches']=info.get('sha256')==c['manifest_sha256']
        report['legacy_page_checks']=access.numbers(access.rows(ui),api,via)
        report['legacy_version_check']=legacy_versions(c,extract(ui),api,via)
        report['comparison']=classify_legacy(report['legacy_page_checks'],report['legacy_version_check'])
    if listing:
        live=access.catalog(listing)
        report['registry_vs_catalogue']=access.compare(access.registry(),live)
        if spec:
            reported={(k,v.upper()) for k,ops in spec['paths'].items() for v in ops}
            report['catalogue_operations']=len(access.ops(live))
            report['missing_in_openapi']=len(access.ops(live)-reported)
    return report


def main():
    cli=argparse.ArgumentParser();cli.add_argument('--public',action='store_true');args=cli.parse_args()
    c=make_contract(pc.DOCS,pc.EDITION)
    if check(pc.DOCS,pc.EDITION):raise ValueError('Recheck channel metadata')
    inventory=evidence.inventory()
    if inventory['edition']!=pc.EDITION:raise ValueError('Incorrect edition')
    responses={p.name:analyse(p,monitor=True) for p in sorted(evidence.STUDY.glob('private-pilot*')) if (p/'private/key.json').exists()}
    folder=HERE.parent/'webserver-evaluation/private-reader-returns'
    reader=score(folder) if folder.is_dir() else None
    if reader:reader.pop('descriptive_by_pair')
    obj=dict(utc_start=datetime.now(timezone.utc).isoformat(),inventory=inventory,scope=c,
             local=local(c),public=public(c) if args.public else None,returns=responses,reading_counts=reader)
    obj['utc_end']=datetime.now(timezone.utc).isoformat()
    obj['crosswalk']=crosswalk(ROOT,pc.EDITION)
    obj['decisions']=decisions(obj)
    obj['decision']='HOLD' if (obj['decisions']['snapshot']=='HOLD' or
        any(obj['decisions'][k]!='MATCH' for k in ('local_channels','live_alignment','service_directory'))) else 'MANUAL REVIEW'
    save(HERE/('audit.json' if args.public else 'local-audit.json'),json.dumps(obj,indent=2,ensure_ascii=False))
    print(obj['decision'],obj['decisions'])
    return 1 if obj['decision']=='HOLD' else 0

if __name__=='__main__':raise SystemExit(main())
