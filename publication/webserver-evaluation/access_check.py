"""Publication checks on public catalogue metadata only. No jobs or user inputs."""
import ast, asyncio, csv, hashlib, io, json, re, sys
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
import requests

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
GW=ROOT/'src/web/api_gateway'
sys.path.insert(0,str(HERE.parent/'webserver-study'))
from study import save
BASE='https://39.106.101.94'
# Table labels, API keys and definition guards specified before numeric comparison.
FIELDS=[
 ('Clustered reference records','reference_records','parent','int'),
 ('Reference taxids','taxids','parent','first'),
 ('Symptom photos','symptom_photos','gallery entries','int'),
 ('EVE loci','eve_loci','loci','int'),
 ('Structure layers (3 scopes)','rvpsd_models','RVPSD models only','models'),
 ('Literature records','papers_tracked','master index vs tracked: scope unconfirmed','scope'),
 ('Full sequence records','full_sequences','metadata rows vs index: different units','scope'),
]
def registry():
    nodes=ast.parse((GW/'registry.py').read_text(encoding='utf8')).body
    data={n.targets[0].id:n.value for n in nodes if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name)}
    ids=[next(ast.literal_eval(k.value) for k in c.keywords if k.arg=='id') for c in data['DATASETS'].elts]
    docs=data['PASSTHROUGH']
    doc=[ast.literal_eval(m)+'/'+ast.literal_eval(k) for m,v in zip(docs.keys,docs.values) for k in v.keys]
    custom=[tuple(ast.literal_eval(x) for x in c.elts[:2]) for c in data['CUSTOM_ROUTES'].elts]
    paths={'datasets':['/api/v1/'+n.replace('.','/',1) for n in ids],
           'documents':['/api/v1/'+n for n in doc],'custom':custom}
    if any(len(v)!=len(set(v)) for v in paths.values()):raise ValueError('duplicate registry entries')
    return paths

def catalog(data):
    entries=[x for m in data['modules'].values() for x in m['datasets']]
    return dict(datasets=[x['endpoint'] for x in entries if x.get('type')!='document'],
                documents=[x['endpoint'] for x in entries if x.get('type')=='document'],
                custom=[(x['endpoint'],x['method']) for x in data['custom_endpoints']])

def ops(paths):
    return {(p,'GET') for t in ('datasets','documents') for p in paths[t]} | {
        (p,v.strip().upper()) for p,methods in paths['custom'] for v in methods.split('|')}

def compare(a,b):
    return {k:dict(left=len(v),right=len(b[k]),only_left=len(set(v)-set(b[k])),
              only_right=len(set(b[k])-set(v)),duplicates_right=len(b[k])-len(set(b[k]))) for k,v in a.items()}

def get(path):
    log=[]
    for attempt in range(2):
        try:
            r=requests.get(BASE+path,timeout=14,allow_redirects=False)
            log.append(r.status_code)
            if r.status_code==200:
                body=r.content
                val=r.json() if path.startswith('/api/') else BeautifulSoup(body,'html.parser')
                return dict(attempts=log,sha256=hashlib.sha256(body).hexdigest()),val
            if r.status_code<500:break
        except (requests.RequestException,ValueError) as ex:log.append(type(ex).__name__)
    return dict(attempts=log),None

async def mcp_read(report,base=BASE):
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    from pydantic import AnyUrl
    spec=StdioServerParameters(command=sys.executable,args=[str(GW/'mcp_server.py')],
         env={'PVDB_API_URL':base+'/api/v1','PVDB_MCP_TRANSPORT':'stdio','PYTHONUTF8':'1'})
    async with stdio_client(spec) as (reader,writer):
        async with ClientSession(reader,writer) as s:
            await s.initialize()
            tools=(await s.list_tools()).tools
            registered=[t.name for t in tools]
            src=ast.parse((GW/'mcp_server.py').read_text(encoding='utf8'))
            declared=[n.name for n in src.body for d in getattr(n,'decorator_list',[])
                      if isinstance(d,ast.Call) and ast.unparse(d.func)=='mcp.tool']
            report.update(static_tools=len(declared),registered=len(registered),
                     symmetric_difference=len(set(declared)^set(registered)),
                     unique_names=len(set(registered)),descriptions=sum(bool(t.description) for t in tools),
                     resources=len((await s.list_resources()).resources),
                     templates=len((await s.list_resource_templates()).resourceTemplates),
                     prompts=len((await s.list_prompts()).prompts))
            for _ in range(2):
                try:
                    result=await s.read_resource(AnyUrl('pvdb://stats/platform'))
                    data=json.loads(result.contents[0].text)
                    if not isinstance(data.get('stats'),dict):raise ValueError('invalid stats')
                    report['stats_resource']='read'
                    return data
                except Exception as ex:report.setdefault('read_errors',[]).append(type(ex).__name__)

def rows(html):
    out={}
    if html is not None:
        for row in html.select('tr'):
            cells=[' '.join(x.stripped_strings) for x in row.select('td')]
            if len(cells)>=2:out.setdefault(cells[0],[]).append(cells[1])
        # New editorial pages use table headings, rather than the old metric list.
        for table in html.select('table'):
            cols=[x.get_text(' ',strip=True) for x in table.select('thead th')]
            for row in table.select('tbody tr'):
                label=row.select_one('th[scope=row]')
                if not label:continue
                name=label.get_text(' ',strip=True)
                values=[x.get_text(' ',strip=True) for x in row.select('td')]
                if len(values)+1!=len(cols):continue
                for title,field in [('Headers','Clustered reference records'),('Distinct TaxID values','Reference taxids')]:
                    if name=='Parent' and title in cols:
                        out.setdefault(field,[]).append(values[cols.index(title)-1])
                if name=='Full archive' and 'TSV rows' in cols:
                    out.setdefault('Full sequence records',[]).append(values[cols.index('TSV rows')-1])
        for label in list(out):
            if re.fullmatch(r'Gallery \(recounted for RC\d+\)',label):
                out.setdefault('Symptom photos',[]).extend(v.removesuffix(' records') for v in out[label])
    return out

def page_edition(html):
    if html is None:return None
    # The machine-readable contract is independent of page copy and locale.
    nodes=html.select('#edition-contract')
    if nodes:
        version=nodes[0].get('data-edition','')
        return version if len(nodes)==1 and re.fullmatch(r'\d{4}-\d{2}-\d{2}-rc\d+',version) else None
    text=' '.join(html.stripped_strings)
    matched=re.search(r'(\d{4}-\d{2}-\d{2}-rc\d+)\s*·\s*Editorial inventory',text,re.I)
    if not matched:matched=re.search(r'Version:\s*(\d{4}-\d{2}-\d{2})',text)
    return matched[1] if matched else None

def numbers(table,direct,mcp):
    out=[]
    for label,key,scope,mode in FIELDS:
        vals=table.get(label,[])
        text=vals[0] if len(vals)==1 else ''
        if mode=='first':text=text.split('/')[0].strip()
        if mode=='models':
            hit=re.match(r'RVPSD\s+([\d,]+)\s+models\b',text)
            text=hit[1] if hit else ''
        a=int(text.replace(',','')) if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+',text) else None
        b,c=[(d or {}).get('stats',{}).get(key) for d in (direct,mcp)]
        if mode=='scope':state='scope_excluded'
        elif not all(type(v) is int for v in (a,b,c)):state='missing'
        else:state='match' if a==b==c else 'different'
        out.append([label,key,scope,a,b,c,state])
    return out

def main():
    report={'utc_start':datetime.now(timezone.utc).isoformat(),'base':BASE,'requests':{},'mcp':{}}
    paths=['/','/help/','/numbers.html','/api/v1/','/api/v1/openapi.json','/api/v1/stats/platform']
    responses={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name,(log,obj) in zip(paths,pool.map(get,paths)):
            report['requests'][name]=log;responses[name]=obj
            if isinstance(obj,BeautifulSoup):
                log['title']=obj.title.get_text(strip=True)[:100] if obj.title else None
    local=registry()
    report['registry']={k:len(v) for k,v in local.items()}
    live=responses['/api/v1/'];api=responses['/api/v1/openapi.json']
    if live:
        listed=catalog(live)
        report['registry_vs_catalogue']=compare(local,listed)
        report['catalogue_version']=live.get('version')
    if api:
        present={(path,verb.upper()) for path,verbs in api['paths'].items() for verb in verbs
                 if verb.lower() in ['get','put','post','delete','patch','options','head','trace']}
        report['openapi_version']=api['info'].get('version')
        report['openapi_operations']=len(present)
        for k,v in [('registry',local),('catalogue',listed if live else None)]:
            if v:
                want=ops(v)
                report[k+'_vs_openapi']=dict(base_operations=len(want),missing=len(want-present),
                                                other_including_details=len(present-want))
    direct=responses[paths[-1]]
    try:via=asyncio.run(asyncio.wait_for(mcp_read(report['mcp']),timeout=95))
    except Exception as e:
        report['mcp']['error']=type(e).__name__;via=None
        print('MCP status:',type(e).__name__)
    if direct and via:
        stats=direct['stats'];other=via['stats']
        report['api_vs_mcp']=dict(api_keys=len(stats),mcp_keys=len(other),
            same_generated=bool(direct.get('generated')) and direct.get('generated')==via.get('generated'),
            type_and_value_matches=sum(k in other and type(v)==type(other[k]) and v==other[k] for k,v in stats.items()),
            api_generated=direct.get('generated'),mcp_generated=via.get('generated'))
    html=responses['/numbers.html']
    report['numbers_page_version']=page_edition(html)
    checks=numbers(rows(html),direct,via)
    report['ui_api_mcp']={state:sum(row[-1]==state for row in checks)
                          for state in ('match','different','missing','scope_excluded')}
    report['utc_end']=datetime.now(timezone.utc).isoformat()
    stream=io.StringIO()
    w=csv.writer(stream,delimiter='\t',lineterminator='\n')
    w.writerow(['UI field','API key','scope','public_page','api','local_MCP_public_API','state'])
    w.writerows(checks)
    save(HERE/'channels.tsv',stream.getvalue())
    save(HERE/'access.json',json.dumps(report,ensure_ascii=False,indent=2))
    print(report['registry'],report['mcp'],report['ui_api_mcp'])

if __name__=='__main__':main()
