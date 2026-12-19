"""Recheck only approved public pages after maintenance. Writes a new UTC directory.
No deployment, credential, scientific operation, personal job ID or non-public endpoint.
Requires the existing workspace, requests, bs4, Playwright, Chrome, Edge and Firefox.
0 = selected public controls passed; 1 = HOLD; 2 = incomplete run, never release approval.
"""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,json,subprocess,sys
from public_walk import store,clock,HOME,READER
from automatic_visit import VISIT
from visitor_check import PAGES

HERE=Path(__file__).resolve().parent
READY=HERE.parent/'pvdp-readiness-20261218'
ENGINES={'Chrome','Edge','Firefox'}
STEPS=(('wording',READY/'check_copy.py',['--public']),('reader',HERE/'public_walk.py',[]),
       ('landing',HERE/'visitor_check.py',[]),('first',HERE/'automatic_visit.py',[]))


def digest(b):return hashlib.sha256(b).hexdigest()


def safe_attrs(xs):
    return all(c['secure'] and c['http_only'] and c['samesite'] in ('Lax','Strict') and c['session'] for c in xs)


def summarize(results,baseline):
    w=results['wording'];a=results['first'];r=results['reader'];v=results['landing']
    if {w['source'],a['origin'],r['origin'],v['origin']}!={HOME}:raise ValueError('Different origin')
    rows=a['visits'];hits=count_visits(rows)
    if set((x['browser'],x['path']) for x in rows)!={(b,p) for b in ENGINES for p in VISIT} or len(rows)!=12:raise ValueError('First visit coverage')
    if any(len(items)!=3 or {x[key] for x in items}!=ENGINES for items,key in ((r['results'],'browser'),(v['results'],'name'))):raise ValueError('Missing browser')
    if any(x['http']!=200 or not x['same_url'] or x['user_actions'] for x in rows):raise ValueError('Fresh page coverage')
    reader_ok=(w['reader']['matching_edition'] and w['pages'][READER]['http']==200 and
       w['pages'][READER]['sha256']==baseline['reader']['sha256'] and all(x['reader']['table_matches'] and x['reader']['entered_from_help'] and
       x['reader']['tsv_sha256']==baseline['reader']['export_sha256'] and x['reader']['counts']=='200/16/2/1/200' and x['reader']['bilingual'] for x in r['results']))
    reader_clean=all(not x['cookie_attributes'] and not x['history_responses'] for x in rows if x['path']==READER)
    work=[x for x in rows if x['path']!=READER]
    task_covered=all(x['tasks_script_loaded'] and x['history_responses'] and all(t['http']==200 and t['empty'] and
        t['vary_cookie'] and {'private','no-store'}<={i.strip() for i in (t['cache'] or '').split(',')} for t in x['history_responses']) for x in work)
    history_ok=all(x['outcome']['own_empty_listing']=='PASS' and x['outcome']['guest_center_html_no_store'] and
         len(x['own_history'])==2 and all(h['empty_success'] for h in x['own_history']) for x in v['results'])
    anon_ok=all(x['outcome']['public_shells']=='PASS' and tuple(t['path'] for t in x['visitor']['checks'])==PAGES for x in v['results'])
    attrs_ok=all(safe_attrs(x['cookie_attributes']) for x in rows) and all(
       all(safe_attrs(p['cookie_attributes']) for p in x['visitor']['checks']) and all(safe_attrs(h['attributes']) for h in x['own_history'])
       for x in v['results'])
    core=('summary_table','summary_tsv','output_manifest','format_help','absence_explained')
    views=all(not item['js_errors'] and item['example']['tables']>0 and not item['example']['credentials_required'] and
            all(all(side['controls'][x] for x in core) and not any(side['viewport_overflow'].values()) for side in (item['example'],item['ordinary_fixture']))
            for item in r['results'])
    checks={'sampled_public_pages':anon_ok,'empty_history_and_cache':history_ok,'automatic_task_history_observed':task_covered,
            'no_persistent_markers_in_scope':hits['persistent']==0 and attrs_ok,'reader_no_history_or_cookie':reader_clean,
            'current_frozen_reader':reader_ok,'example_and_generic_display':views,'privacy_copy':w['copy_status']=='MATCH' and not w['holds']}
    return {'checks':checks,'first_visits':hits,'legacy_public_copy_nodes':w['legacy_public_statements'],
            'required_form_contact_fields':w['required_contact_fields'],'result':'HOLD' if not all(checks.values()) else 'PASS_IN_SCOPE',
            'production_default_privacy':'REQUIRES SEPARATE ACCEPTANCE WITH PERMITTED TEST RECORDS',
            'ordinary_result':'ISOLATED DISPLAY ONLY','reader_expected_sha256':baseline['reader']['sha256']}


def count_visits(rows):
    return {'checked':len(rows),'persistent':sum(bool(x['persisted_before_input']) for x in rows),
           'persistent_by_path':{p:sum(bool(x['persisted_before_input']) for x in rows if x['path']==p) for p in VISIT}}


def follow():
    when=datetime.now(timezone.utc);dest=HERE/'rechecks'/when.strftime('%Y%m%dT%H%M%S%fZ')
    if not dest.resolve().is_relative_to(HERE):raise ValueError('Unexpected destination')
    dest.mkdir(exist_ok=False,parents=True)
    decision=json.loads((HERE/'decision.json').read_bytes());data={};parts={}
    doc={'start_utc':clock(),'scope':'Fixed public URLs, fresh anonymous profiles, current visitor empty list and isolated generic UI. No user submission, authentication, service configuration, original study packet or rollout action. A digest change calls for explicit version review.',
         'parts':parts,'result':'INCOMPLETE'}
    for name,app,extra in STEPS:
        output=dest/(name+'.json')
        try:
            p=subprocess.run([sys.executable,'-B',str(app),*extra,'--out',str(output)],cwd=HERE.parents[1],capture_output=True,timeout=280)
            if p.returncode not in (0,1) or not output.is_file():raise RuntimeError('No valid receipt')
            b=output.read_bytes();data[name]=json.loads(b)
            parts[name]={'code':p.returncode,'sha256':digest(b),'script_sha256':digest(app.read_bytes())}
            print(name,'receipt saved',flush=True)
        except Exception as e:
            parts[name]={'error_class':type(e).__name__};print(name,'incomplete',flush=True)
    if set(data)=={n for n,_,_ in STEPS}:
        try:
            doc.update(summarize(data,decision))
            if any(r['code'] for r in parts.values()) and doc['result']=='PASS_IN_SCOPE':doc['result']='HOLD'
        except Exception as e:doc['error_class']=type(e).__name__
    doc['end_utc']=clock();store(dest/'result.json',doc)
    print(dest.relative_to(HERE),doc['result'],doc.get('checks',{}),flush=True)
    return {'INCOMPLETE':2,'HOLD':1,'PASS_IN_SCOPE':0}[doc['result']]


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--public',action='store_true',required=True,help='Read the specified public PVDP site')
    cli.parse_args();raise SystemExit(follow())
