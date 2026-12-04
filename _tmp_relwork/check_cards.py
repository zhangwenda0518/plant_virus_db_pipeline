import json
m=json.load(open(r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect\virus_vector_merged.json',encoding='utf-8'))
vs=m['viruses']
by={v['canonical_name']:v for v in vs}
def show(n):
    v=by.get(n) or next((x for x in vs if x['canonical_name'].lower()==n.lower()),None)
    if not v: print('NOT FOUND',n); return
    print('==',v['canonical_name'],'| sources',v['sources'],'| fam',v['family'],'| vectors',len(v['vectors']),'| hosts',len(v['hosts']))
    if v.get('lit'):
        print('  lit: n_edges',v['lit']['n_edges'],'papers',v['lit']['n_papers'],'lit_vectors',v['lit']['vectors'][:4],'lit_hosts',v['lit']['hosts'][:4])
        if v['lit']['edges']: print('  edge0:',json.dumps(v['lit']['edges'][0],ensure_ascii=False)[:200])
    if v.get('wur'): print('  wur: label',v['wur'].get('vector_label'),'| refs',v['wur'].get('ref_count'))
    if v['relationships']: print('  rel0:',json.dumps(v['relationships'][0],ensure_ascii=False)[:160])
for n in ['Tomato spotted wilt virus','Tomato yellow leaf curl virus','Cucumber mosaic virus']:
    show(n)
litonly=[v for v in vs if v['sources']==['LIT']]
print('LIT-only sample:',json.dumps(litonly[0],ensure_ascii=False)[:400])
import statistics
print('cards with lit:',sum(1 for v in vs if v.get('lit')))
print('max edges in one card:',max((v['lit']['n_edges'] for v in vs if v.get('lit')),default=0))
