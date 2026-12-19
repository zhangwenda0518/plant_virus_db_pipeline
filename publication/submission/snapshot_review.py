"""Cross-check editorial receipts without treating observation time as a release ID."""
from datetime import datetime, timezone
from pathlib import Path
import csv, hashlib, json


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(reference, observed):
    if not isinstance(observed,dict) or not observed.get('edition'):
        return 'UNVERSIONED'
    if observed['edition']!=reference['edition']:
        return 'OTHER_EDITION'
    if not observed.get('manifest_sha256'):
        return 'NO_DIGEST'
    if observed['manifest_sha256']!=reference['manifest_sha256']:
        return 'DIGEST_CONFLICT'
    return 'SAME_RECEIPT'


def channel(reference, obj):
    version=identity(reference,obj)
    result={'edition':(obj or {}).get('edition'),'identity':version}
    if version!='SAME_RECEIPT':return result
    fields=(obj.get('fields') or {})
    outcome={}
    for key,v in reference['fields'].items():
        item=fields.get(key)
        if not isinstance(item,dict) or type(item.get('value')) is not int:state='MISSING'
        elif item.get('definition')!=v['definition']:state='SCOPE_UNCONFIRMED'
        elif key=='full_sequences' and obj.get('statistics_generated')!=reference.get('statistics_generated'):
            # The index count is not part of the candidate manifest.
            state='INDEX_VINTAGE_UNCONFIRMED'
        else:state='MATCH' if item['value']==v['value'] else 'CONFLICT'
        outcome[key]=state
    result['fields']=outcome
    return result


def legacy_versions(reference, page, api, mcp):
    """A sibling editorial inventory is not provenance for a live stats build."""
    return {'page':channel(reference,page),
            'api':channel(reference,(api or {}).get('stats_inventory')),
            'local_mcp_public_api':channel(reference,(mcp or {}).get('stats_inventory'))}


def classify_legacy(rows, links):
    results=[]
    for label,key,scope,ui,api,mcp,raw in rows:
        versions=[x['identity'] for x in links.values()]
        if raw=='scope_excluded':verdict='DIFFERENT_SCOPE'
        elif raw=='missing':verdict='MISSING'
        elif 'DIGEST_CONFLICT' in versions:verdict='DIGEST_CONFLICT'
        elif 'OTHER_EDITION' in versions:verdict='OTHER_EDITION'
        elif any(v!='SAME_RECEIPT' for v in versions):verdict='UNVERIFIED_EDITION'
        elif not all(link.get('fields',{}).get(key) in ('MATCH','CONFLICT') for link in links.values()):
            verdict='SCOPE_UNCONFIRMED'
        else:verdict='MATCH' if raw=='match' else 'CONFLICT'
        results.append(dict(key=key,scope=scope,page=ui,api=api,mcp=mcp,observed=raw,verdict=verdict))
    return results


def crosswalk(root,edition):
    rc=root/'src/web/site/release'/edition;data=root/'data/site'
    m=json.loads((rc/'manifest.json').read_bytes())
    expected={}
    for name,values in {**m['tables'],'coverage':m['coverage'],'evidence':m['evidence'],
                       'evidence.status':m['evidence']['by_status']}.items():
        for key,val in values.items():
            if type(val) is int:expected[name,key]=val
    actual={};issues=[]
    with (rc/'counts.tsv').open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f,delimiter='\t'):
            key=r['layer'],r['unit']
            if key in actual or r['edition']!=edition:issues.append('duplicate or wrong edition: '+str(key))
            actual[key]=int(r['value'])
    for key in sorted(expected.keys()|actual.keys()):
        if actual.get(key)!=expected.get(key):issues.append('count mismatch: '+str(key))
    stamp={}
    for line in (data/'DATA_VERSION').read_text(encoding='utf8').splitlines():
        if line.startswith('CANDIDATE_') and '=' in line:
            k,v=line.split('=',1)
            if k in stamp:issues.append('duplicate candidate key: '+k)
            stamp[k]=v
    if not (stamp.get('CANDIDATE_EDITION')==m['edition']==edition):issues.append('edition mismatch')
    keys={'CANDIDATE_'+(a+'_'+b).upper().replace('.','_'):n for (a,b),n in expected.items()
          if a!='evidence.status' and b not in ('columns','source_field_present')}
    for k,n in keys.items():
        if stamp.get(k)!=str(n):issues.append('candidate label drift: '+k)
    if sum(m['evidence']['by_status'].values())!=m['evidence']['entries']:issues.append('status total')
    old=json.loads((data/'Plant_Virus_Ref.nr.audit.json').read_bytes())
    prior=json.loads((data/'incremental_status.json').read_bytes())
    mapping=data/'Plant_Virus_Ref.accession_map.tsv'
    return dict(edition=edition,manifest_sha256=sha(rc/'manifest.json'),counts_sha256=sha(rc/'counts.tsv'),
        expected_tsv_cells=len(expected),matching_tsv_cells=sum(actual.get(k)==v for k,v in expected.items()),
        expected_stamp_cells=len(keys),matching_stamp_cells=sum(stamp.get(k)==str(v) for k,v in keys.items()),
        evidence_status_total=sum(m['evidence']['by_status'].values()),evidence_entries=m['evidence']['entries'],
        audit_generation=old.get('generated'),audit_input=old['records_in'],audit_output=old['records_out'],
        map_rows=m['map_rows'],map_mtime_utc_not_build_time=datetime.fromtimestamp(mapping.stat().st_mtime,timezone.utc).isoformat(),
        last_sync_record_only=prior.get('last_sync_date'),issues=issues)


def decisions(obj):
    c=obj['scope'];i=obj['inventory'];p=obj.get('public')
    fixed=(i['reported_exceptions'] or c['exclusions'] or c['status']=='HOLD' or i['files_different_from_rc']
           or not all(i['rc_internal_digests'].values()) or obj['crosswalk']['issues']
           or obj['crosswalk']['manifest_sha256']!=c['manifest_sha256']
           or any(x['classification']!='Aligned' for x in i['current_correspondence'].values()))
    result={'snapshot':'HOLD' if fixed else 'MANUAL REVIEW',
            'local_channels':'MATCH' if obj['local']['same_as_local'] else 'REVIEW',
            'live_alignment':'NOT_CHECKED','service_directory':'NOT_CHECKED'}
    if p:
        directory=p.get('registry_vs_catalogue',{})
        reg_ok=bool(directory) and not any(v['only_left'] or v['only_right'] or v['duplicates_right'] for v in directory.values())
        result['service_directory']='MATCH' if reg_ok and p.get('missing_in_openapi')==0 else 'REVIEW'
        versions=list(p['version_check'].values())
        verdicts=[x['verdict'] for x in p.get('comparison',[])]
        if (any(x['identity']=='DIGEST_CONFLICT' or 'CONFLICT' in x.get('fields',{}).values() for x in versions)
                or 'CONFLICT' in verdicts or 'DIGEST_CONFLICT' in verdicts):state='CONFLICT'
        elif any(x['identity']=='OTHER_EDITION' for x in versions):state='OTHER_EDITION'
        elif any(x['identity']!='SAME_RECEIPT' for x in versions):state='UNVERIFIED_EDITION'
        elif any(v not in ('MATCH','DIFFERENT_SCOPE') for v in verdicts):state='REVIEW'
        elif not all([p.get('same_as_local'),p.get('published_digest_matches'),p.get('stats_match')]) or 'MISSING' in verdicts:state='REVIEW'
        else:state='MATCH'
        result['live_alignment']=state
    return result
