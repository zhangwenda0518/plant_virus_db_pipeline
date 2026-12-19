"""Reconcile immutable, dated observations. No network or workspace dependencies.
Checks the logic behind this particular review; it never promotes a new version.
Exit code 0 means the evidence agrees, NOT that service acceptance was granted.
"""
import argparse,hashlib,json,os,tempfile
from pathlib import Path
from collections import Counter

HERE=Path(__file__).resolve().parent
INPUTS=('copy-before','copy-after-reader','reader-upload','reader-transport',
    'browser-public-and-display','interaction-keys-2','visitor-roles','automatic-visit',
    'session-staged','metadata-fixture','privacy-preflight','privacy-preflight-anchored',
    'rc2-aggregate-review','download-head','git-versions','public-archive-search','study-recheck','test-receipt')
BROWSERS={'Chrome','Edge','Firefox'}
HOME='https://39.106.101.94'
READER='/help/literature-check.html'
PAGES={'/','/help/','/examples/',READER}


def need(ok,reason):
    if not ok:raise ValueError(reason)


def sha(b):return hashlib.sha256(b).hexdigest()

def validate_receipts(record):
    need(set(record)==set(INPUTS),'Missing or unexpected evidence group')
    out={'schema':'PVDP acceptance summary 1','as_of':'2026-12-18','scope':'Dated engineering review; no signed acceptance, release or study result.'}
    before,after=record['copy-before'],record['copy-after-reader']
    published=record['reader-upload'];wire=record['reader-transport'];checks=wire['checks']
    need(before['pages'][READER]['http']==404 and after['pages'][READER]['http']==200 and after['reader']['matching_edition'],'Publication history')
    need(published['status']=='created' and published['target']==READER and published['previously_present'] is False,'Reader upload')
    main,=[r for r in published['files'] if not r['suffix']]
    need(wire['page']==HOME+READER and len(checks)==3 and {r['requested'] for r in checks}=={'identity','gzip','br'},'Encoding set')
    need(all(r['http']==200 and r['encoding']==r['requested'] and r['match'] and r['bytes']==main['size'] and
         r['sha256']==main['sha256']==after['pages'][READER]['sha256'] for r in checks),'Reader byte mismatch')
    need(after['legacy_public_statements']==2 and after['copy_status']=='HOLD','Privacy wording')
    need(after['required_contact_fields']==after['explained_fields']==4,'Email field scope')
    walk=record['browser-public-and-display'];keys=record['interaction-keys-2']
    need(walk['source_hashes']==keys['view_hashes'] and walk['full_equivalence']=='NOT ESTABLISHED' and keys['ordinary_live_job']=='NOT TESTED','Unmatched result display versions or unsupported claim')
    def browsers(group,key='browser'):
        need(len(group)==3 and {x[key] for x in group}==BROWSERS,'Browser coverage')
        return {r[key]:r for r in group}
    keyboard=browsers(keys['browsers']);common=set();exports=set()
    for name,r in browsers(walk['results']).items():
        reader=r['reader'];a,b=r['example'],r['ordinary_fixture'];k=keyboard[name]
        need(r['version']==k['version'] and reader['entered_from_help'] and reader['table_matches'] and reader['bilingual'] and reader['counts']=='200/16/2/1/200' and not r['js_errors'],'Reader interaction')
        exports.add(reader['tsv_sha256'])
        need(a['help_link'] and a['navigate_files'] and a['tables']==10 and a['credentials_required']==0,'Author example')
        for side in (a,b):
            need(set(side['viewport_overflow'])=={'390','1280','1366','1920'} and not any(side['viewport_overflow'].values()),'Layout')
        present={x for x,v in a['controls'].items() if v and b['controls'].get(x)}
        need(present=={'summary_table','summary_tsv','output_manifest','format_help','absence_explained'},'Shared reading controls')
        common=present
        for part,fields in [('public',{'guide','summary.tsv','manifest.json','readme'}),('ordinary_display',{'guide','summary.tsv','manifest.json','inline_manifest_toggle'}),('offline_help',{'missing','wrong_edition','wrong_mime','incomplete','matching'})]:
            need(set(k[part])==fields and all(x is True for x in k[part].values()),'Keyboard or fallback case')
    need(len(exports)==1 and len(keys['static'])==5 and len({r['path'] for r in keys['static']})==5 and all(r['http']==200 and r['exact_local'] for r in keys['static']),'Static artifacts')
    out['reader']={'http_before':404,'http_after':200,'encodings_verified':3,'browsers':3,'exported_rows':200,
       'sha256':main['sha256'],'export_sha256':next(iter(exports)),'fallback_states_per_browser':5}
    out['results']={'common_visible_controls':sorted(common),'common_enter_actions':['guide','summary.tsv','manifest.json'],
        'static_public_targets_verified':5,'ordinary_result_scope':'ISOLATED DISPLAY ONLY','live_equivalence':'NOT ESTABLISHED'}
    pages=record['visitor-roles'];auto=record['automatic-visit'];local=record['session-staged']
    need(len(auto['visits'])==12 and {(r['browser'],r['path']) for r in auto['visits']}=={(b,p) for b in BROWSERS for p in PAGES},'Visitor matrix')
    for name,r in browsers(pages['results'],'name').items():
        v=r['visitor']['checks'];li=r['own_history'];need(len(v)==7 and len({m['path'] for m in v})==7 and len(li)==2,'Page matrix')
        need(all(m['status']==200 and m['same_page'] and m['main_visible'] and m['visible_admin_markers']==0 and not m['credential_fields'] for m in v),'Visible public content')
        need(v[0]['task_card_inside_admin_section'] and not v[0]['task_center_card'] and v[-1]['guest_empty_state'],'Task center role distinction')
        need(r['outcome']['guest_center_html_no_store'] and all(t['empty_success'] and t['http']==200 and t['cache_control']=='private, no-store' and t['vary_cookie'] for t in li),'History responses')
    for r in auto['visits']:
        need(r['user_actions']==0 and r['http']==200 and r['same_url'],'Fresh visit')
        if r['path']==READER:
            need(not r['persisted_before_input'] and not r['history_responses'] and not r['cookie_attributes'],'Standalone reader')
        else:
            need(r['tasks_script_sha256']==local['dock_lf_sha256'] and r['observed_set_cookie_sources']==['/task-center/api/jobs'] and r['persisted_before_input'],'Initial persistence')
            need(len(r['history_responses'])==1 and r['history_responses'][0]['empty'] and all(c['secure'] and c['http_only'] and c['samesite']=='Lax' for c in r['cookie_attributes']),'Anonymous properties')
    for r in browsers(local['results']).values():
        need(r['session_defaults']=='PASS' and r['requests']==2 and r['headers'][0]['session_only'] and not r['headers'][1]['issued'],'Offline defaults')
    fixtures=record['metadata-fixture']['checks']
    for name,expected in [('deployment',{('evolution','guest'),('analyze','guest'),('analyze','account')}),('local',set())]:
        batch=fixtures[name]['rows'];need(len(batch)==4 and len({(r['service'],r['role']) for r in batch})==4,'Registration coverage')
        need({(r['service'],r['role']) for r in batch if r['registry_public']}==expected and all(r['owner_history'] and not r['unrelated_history'] for r in batch),'Registration or ownership drift')
    initial=record['privacy-preflight'];preview=record['privacy-preflight-anchored']
    need(initial['passed_text_previews']==14 and preview['passed_text_previews']==preview['total']==15 and len(preview['shared_preview'])==2,'Previews')
    joined=preview['rows']+preview['shared_preview']
    need(all(v.get('rollback_bytes_verified') and v['state'] in ('PREVIEW_ONLY','NO_CHANGE') and v.get('functions_match',True) for v in joined),'Preview rollback check')
    out['visitor']={'public_page_observations':21,'public_access':'PASS FOR SAMPLED PAGES','own_empty_history_checks':6,'persistent_before_interaction':9,
        'standalone_reader_no_cookie_observed':3,'staged_session_checks':3,'deployed_source_public_flags':3,'local_source_public_flags':0,
        'registration_combinations_per_source':4,'production_privacy':'HOLD','actual_private_job_test':'NOT PERFORMED','text_previews_reversed_in_memory':17}
    rc=record['rc2-aggregate-review'];head=record['download-head'];git=record['git-versions'];discovery=record['public-archive-search']
    need(rc['status']=='HOLD' and len(rc['open_issues'])==4 and (rc['frozen_files_rechecked'],rc['numeric_fields_matched'],rc['stamp_fields_matched'])==(15,29,4),'RC2 accounting')
    need(all(r['headers']-r['excess_headers']==r['metadata_rows']-r['excess_rows']==r['shared_occurrences_by_subtraction'] for r in rc['aggregates']),'Saved excess arithmetic')
    need(len(head['results'])==3 and all(r['http']==404 and r['manifest_status']=='unavailable' for r in head['results']),'Downloads observations')
    component=git['report_component'];selected=Counter(git['selected_anchors']['HEAD'].values())
    need(git['published_nonprereleases_observed']==0 and component['draft'] and not component['published_at'] and len(component['assets'])==2 and all(x['same_local_file'] for x in component['assets']),'GitHub record')
    need(selected['not_in_tree']==8 and selected['different']==2 and selected['exact']==1,'Commit coverage')
    need(discovery['deposit']=='NOT VERIFIED' and len(discovery['queries'])==6 and all(x.get('http')==200 and not x['candidates_needing_verification'] for x in discovery['queries']),'DOI search')
    out['edition']={'candidate':rc['edition'],'frozen_bytes':'MATCH','unresolved':rc['open_issues'],'downloads_head_404':3,
        'draft':'REPORTING COMPONENT ONLY','study_software':'NOT RELEASED BY THIS REVIEW','archive_doi':'NOT VERIFIED'}
    st=record['study-recheck'];c=st['return_counts']
    need(st['coordinator_inventory']=='MATCH' and {r['edition'] for r in st['pilot_checks']}=={'pilot-1','pilot-2'},'Questionnaire identity')
    for row in st['pilot_checks']:
        need((row['users'],row['primary_experts'],row['shared_cases'],row['per_side_per_reviewer'],row['payload_matches'])==(28,2,150,75,30),'Pilot validation')
        ret=c[row['edition']];need(ret['participant_returns']==ret['primary_expert_returns']==0,'Fresh returns require new assessment')
    need(st['a1']['blank_items']==st['a2']['blank_items']==8 and c['A1']['paired_blocks']==c['A2']['complete_pairs']==c['A2']['unmatched']==0,'Reading versions')
    out['research']={'counts_only':True,'versions_separate':True,'expert_final_returns_per_version':0,'participant_final_returns_per_version':0,
        'A1_complete_pairs':0,'A2_complete_pairs':0,'invitation_count':None,'independent_effect_estimates':None}
    tests=record['test-receipt'];need(tests['all_selected_passed']==sum(tests['unit_groups'].values())==86 and tests['out_of_scope_tests_deselected']==4,'Regression record')
    need(tests['current_development_tree']['state']=='HOLD' and tests['public_package']['state']==tests['frozen_package']['state']=='PASS','Client build state')
    out['initial_regression_receipt']={'selected_passed':86,'not_run':4,'frozen_clients':'PASS','development_clients':'HOLD'}
    return out


def build(base=HERE):
    raw={k:(base/(k+'.json')).read_bytes() for k in INPUTS}
    result=validate_receipts({k:json.loads(blob) for k,blob in raw.items()})
    result['source_sha256']={k+'.json':sha(b) for k,b in raw.items()}
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--freeze',action='store_true');args=p.parse_args()
    value=build();target=HERE/'decision.json'
    if args.freeze:
        if target.exists():raise FileExistsError('Keep frozen decision, verify without --freeze')
        with tempfile.NamedTemporaryFile(dir=HERE,delete=False) as tmp:tmp.write((json.dumps(value,indent=2)+'\n').encode())
        try:os.link(tmp.name,target)
        finally:Path(tmp.name).unlink(missing_ok=True)
    need(value==json.loads(target.read_bytes()),'Decision or receipt drift')
    print('Evidence is internally consistent:',len(INPUTS),'records. Privacy and research release: HOLD. No efficacy claim.')
