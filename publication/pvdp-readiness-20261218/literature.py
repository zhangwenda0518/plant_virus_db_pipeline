"""ID/year-only literature provenance check. Nothing runs when imported.

Run 'sample' on a local catalogue, 'collect' to read public bibliographic
metadata, and 'score' for a network-free deterministic result. No job APIs.
"""
from __future__ import annotations
import argparse, csv, hashlib, io, json, os, re, tempfile, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
SCHEMA = 'pvdp-literature-metadata-v1'
FIELDS = ['row', 'pmid', 'doi', 'local_year', 'med_status', 'med_doi', 'med_year',
          'crossref_status', 'crossref_doi', 'online_year', 'print_year']
OUTCOME = ['identity', 'med_year_relation', 'online_relation', 'year_interpretation']
PUBLIC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
REGISTRY = 'https://api.crossref.org/works'


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(b):
    return hashlib.sha256(b).hexdigest()


def save(path, blob):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(blob, bytes):
        blob = (json.dumps(blob, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()
    if path.exists():
        if path.read_bytes() == blob:
            return
        raise FileExistsError('Will not rewrite a dated artifact: '+path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(blob)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        # Atomic create rather than overwrite in case another writer finished first.
        os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def read(path):
    return json.loads(Path(path).read_bytes())


def doi(s):
    v = re.sub(r'^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)', '', str(s or '').strip().lower())
    return v if len(v) <= 256 and re.fullmatch(r'10\.[0-9]{4,9}/[!-~]+', v) else ''


def year(s):
    v = str(s or '').strip()
    return v if re.fullmatch('[1-9][0-9]{3}', v) else ''


def sample(raw, count=200):
    doc = json.loads(raw)
    records = doc['papers']
    if len(records) != doc['total']:
        raise ValueError('Tracker count does not match the row total')
    by_id = {}
    for r in records:
        ident = str(r.get('pmid') or '').strip()
        if not re.fullmatch('[1-9][0-9]{0,8}', ident):
            continue
        if ident in by_id:
            raise ValueError('Repeated PMID in source')
        by_id[ident] = {'pmid':ident, 'doi':doi(r.get('doi')), 'local_year':year(r.get('year'))}
    if count < 1 or count > 1000 or len(by_id) < count:
        raise ValueError('Insufficient rows')
    ids = sorted(by_id, key=lambda k:(digest((SCHEMA+':'+k).encode()), k))[:count]
    return {'schema':SCHEMA, 'source_sha256':digest(raw), 'source_updated_as_written':doc['last_updated'],
            'protocol_sha256':digest((HERE/'Literature-protocol.md').read_bytes()),
            'population':len(records), 'eligible':len(by_id), 'n':len(ids),
            'rows':[{'row':f'L{i:03}', **by_id[k]} for i,k in enumerate(ids,1)]}


def get(session, url, params):
    for attempt in range(3):
        time.sleep(.85 + attempt*2)
        try:
            r = session.get(url, params=params, timeout=(7,25), allow_redirects=False)
            if r.status_code == 429:
                delay = r.headers.get('Retry-After','20')
                time.sleep(int(delay) if delay.isdigit() else 20)
                continue
            if r.status_code in (502,503,504):
                continue
            if r.status_code == 404:
                return 'not_indexed', None
            if r.status_code != 200:
                return 'http_error', None
            return 'ok', r.json()
        except (ValueError, OSError):
            pass
    return 'request_failed', None


def med(records, session):
    # Europe PMC MED results are PubMed-indexed, not independent human curation.
    ids = [s['pmid'] for s in records]
    if any(not re.fullmatch('[1-9][0-9]{0,8}', x) for x in ids):
        raise ValueError('Invalid PMID')
    state, resp = get(session,PUBLIC,{'query':'SRC:MED AND ('+' OR '.join('EXT_ID:'+i for i in ids)+')',
                                      'pageSize':max(40,len(ids)*2),'format':'json','resultType':'lite'})
    if not isinstance(resp,dict) or not isinstance(resp.get('resultList',{}).get('result'),list):
        return {i:{'med_status':state if state!='ok' else 'invalid_response'} for i in ids}
    found = {}
    for item in resp['resultList']['result']:
        ident = str(item.get('pmid',''))
        if ident not in ids or item.get('source')!='MED':
            continue
        if ident in found:
            found[ident] = {'med_status':'ambiguous'}
        else:
            found[ident] = {'med_status':'ok', 'med_doi':doi(item.get('doi')), 'med_year':year(item.get('pubYear'))}
    return {i:found.get(i,{'med_status':'not_indexed'}) for i in ids}


def date_field(x,name):
    try:
        return year(x[name]['date-parts'][0][0])
    except (KeyError, TypeError, IndexError):
        return ''


def cross(records, session):
    names = list(dict.fromkeys(s['doi'] for s in records))
    if any(not doi(i) or doi(i)!=i for i in names):
        raise ValueError('Invalid DOI')
    selected='DOI,published-online,published-print'
    if len(names)==1:
        state,b=get(session,REGISTRY+'/'+quote(names[0],safe='/'),None)
        items=[b.get('message')] if b and isinstance(b,dict) else []
    else:
        state,b=get(session,REGISTRY,{'filter':','.join('doi:'+i for i in names),'select':selected,'rows':len(names)})
        items=b.get('message',{}).get('items',[]) if state=='ok' and isinstance(b,dict) and isinstance(b.get('message'),dict) else []
    found={}
    for x in items:
        if not isinstance(x,dict):continue
        key=doi(x.get('DOI'))
        if key not in names:continue
        if key in found:
            found[key]={'crossref_status':'ambiguous'}
        else:
            found[key]={'crossref_status':'ok','crossref_doi':key,'online_year':date_field(x,'published-online'),'print_year':date_field(x,'published-print')}
    return {i:found.get(i,{'crossref_status':'not_indexed' if state=='ok' and not items else ('not_returned' if state=='ok' else state)}) for i in names}


def collect(path):
    import requests
    src=read(path/'sample.json')
    if src['schema']!=SCHEMA or len(src['rows'])!=src['n'] or (path/'metadata.json').exists():
        raise ValueError('Invalid or already completed sample')
    session=requests.Session()
    session.headers.update({'User-Agent':'PVDP-bibliography-check/1.0 (https://39.106.101.94/)','Accept':'application/json'})
    start=timestamp()
    def batch(typ,rows,size,fn):
        cache={}
        for i in range(0,len(rows),size):
            part=rows[i:i+size];tag=digest(json.dumps(part,sort_keys=True).encode())[:20];target=path/'checkpoints'/(typ+'-'+tag+'.json')
            if not target.is_file():
                result=fn(part,session)
                save(target,{'utc':timestamp(),'fields':result})
            cached=read(target);cache.update(cached['fields']);dates.append(cached['utc'])
            status_key = 'med_status' if typ == 'med' else 'crossref_status'
            print(typ, min(i+size,len(rows)), '/',len(rows),'matched',sum(v.get(status_key)=='ok' for v in cache.values()),flush=True)
        return cache
    dates=[]
    mx=batch('med',src['rows'],25,med)
    linked=[r for r in src['rows'] if r['doi'] and mx.get(r['pmid'],{}).get('med_doi')==r['doi']]
    if not linked:
        raise RuntimeError('No cross-referenceable PMIDs; review service availability before scoring.')
    cr=batch('crossref',linked,12,cross)
    # Retry individual DOI lookups when the batch API omitted a DOI. Never replace a sampled row.
    unfound=[r for r in linked if cr.get(r['doi'],{}).get('crossref_status') in ('not_indexed','not_returned','http_error')]
    if unfound:
        cr.update(batch('individual',unfound,1,cross))
    expanded=[]
    for local in src['rows']:
        m=mx[local['pmid']];c=cr.get(local['doi'],{}) if m.get('med_doi')==local['doi'] else {}
        row={**local, **m, **(c or {'crossref_status':'not_compared'})}
        expanded.append({f:row.get(f,'') for f in FIELDS})
    save(path/'metadata.json',{**src,'rows':expanded,'first_lookup_utc':min(dates+[start]),'last_lookup_utc':max(dates),
          'providers':{'med':PUBLIC,'crossref':REGISTRY}})


def compare(a,b):
    return 'unavailable' if not a or not b else ('same' if a==b else 'different')


def classify(r):
    base,online,pr=r['local_year'],r['online_year'],r['print_year']
    ident=compare(r['doi'],r['med_doi']);yr=compare(base,r['med_year']);od=compare(base,online)
    outcome='incomplete'
    if base and online and pr:
        if online==pr:outcome='both' if base==pr else 'neither_same_dates'
        elif base==online:outcome='online_only'
        elif base==pr:outcome='print_only'
        else:outcome='neither'
    return dict(zip(OUTCOME,(ident,yr,od,outcome)))


def summarize(rows):
    def n(fn):return sum(bool(fn(r)) for r in rows)
    summary={'n':len(rows),'med_returned':n(lambda r:r['med_status']=='ok'),'crossref_returned':n(lambda r:r['crossref_status']=='ok')}
    for k in OUTCOME[:3]:
        summary[k]={t:n(lambda r:r[k]==t) for t in ['same','different','unavailable']}
    summary['year_interpretation']={t:n(lambda r:r['year_interpretation']==t) for t in ['both','online_only','print_only','neither','neither_same_dates','incomplete']}
    summary['two_dates_differ']=n(lambda r:r['print_year'] and r['online_year'] and r['print_year']!=r['online_year'])
    summary['two_dates_present']=n(lambda r:r['print_year'] and r['online_year'])
    summary['online_disagreement_matches_print']=n(lambda r:r['online_relation']=='different' and r['local_year']==r['print_year'])
    return summary


def validate(rows):
    if not rows or len(rows)>1000:raise ValueError('Expected 1 to 1,000 rows')
    for name in ('pmid','row'):
        if len({r[name] for r in rows})!=len(rows):raise ValueError('Repeated '+name)
    for row in rows:
        if set(row)!=set(FIELDS) or not all(isinstance(v,str) for v in row.values()):raise ValueError('Wrong schema')
        if not re.fullmatch('L[0-9]{3,4}',row['row']) or not re.fullmatch('[1-9][0-9]{0,8}',row['pmid']):raise ValueError('Check row ID or PMID')
        if any(year(row[f])!=row[f] for f in FIELDS if f.endswith('_year')):raise ValueError('Calendar year out of range')
        if any(doi(row[f])!=row[f] for f in FIELDS if f.endswith('doi')):raise ValueError('Non-normalized DOI')
        for source,attrs in [('med',['med_doi','med_year']),('crossref',['crossref_doi','online_year','print_year'])]:
            state=row[source+'_status']
            if state not in ('ok','not_indexed','request_failed','not_returned','ambiguous','invalid_response','http_error','not_compared'):raise ValueError('Unknown provider status')
            if state!='ok' and any(row[k] for k in attrs):raise ValueError('Unexpected fields for missing provider')
        if row['crossref_status']=='ok' and (not row['doi'] or row['doi']!=row['med_doi'] or row['doi']!=row['crossref_doi']):raise ValueError('Unmatched Crossref DOI')


def tsv(rows,fields=FIELDS):
    s=io.StringIO(newline='');writer=csv.DictWriter(s,fields,delimiter='\t',quoting=csv.QUOTE_NONE,quotechar=None,lineterminator='\n',extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    return s.getvalue().encode('utf-8')


def score(path,output):
    data=read(path/'metadata.json');src=read(path/'sample.json');rs=data['rows'];validate(rs)
    if src['schema'] != SCHEMA or any(n != len(rs) for n in (data['n'], src['n'], len(src['rows']))):
        raise ValueError('Snapshot size or schema changed')
    if src['protocol_sha256'] != digest((HERE/'Literature-protocol.md').read_bytes()):
        raise ValueError('Analysis plan changed')
    if any(set(row) != set(FIELDS[:4]) for row in src['rows']):
        raise ValueError('Invalid sample columns')
    if any({k:v for k,v in row.items() if k in orig}!=orig for row,orig in zip(rs,src['rows'])):raise ValueError('Sample changed after selection')
    if any(data[k]!=v for k,v in src.items() if k!='rows'):raise ValueError('Provenance mismatch')
    rr=[{**r,**classify(r)} for r in rs];summary=summarize(rr)
    a=tsv(rs);b=tsv(rr,FIELDS+OUTCOME)
    rec={k:v for k,v in data.items() if k!='rows'}
    rec.update(aggregate=summary,tsv_sha256=digest(a),result_sha256=digest(b))
    save(output/'literature-sample.tsv',a);save(output/'literature-results.tsv',b);save(output/'literature-receipt.json',rec)
    print(json.dumps(summary,ensure_ascii=False))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['sample','collect','score']);p.add_argument('folder',type=Path);p.add_argument('--catalogue',type=Path);p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.action=='sample':
        if not a.catalogue:p.error('Provide --catalogue for sampling')
        data=sample(a.catalogue.read_bytes());save(a.folder/'sample.json',data);print('Candidate records:',data['population'],'sampled:',data['n'])
    elif a.action=='collect':collect(a.folder)
    elif a.action=='score':score(a.folder,a.output or a.folder)


if __name__=='__main__':main()
