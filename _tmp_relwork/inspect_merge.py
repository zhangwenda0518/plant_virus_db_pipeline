import json, csv
from collections import Counter

base = r'D:\桌面\C-host_classify\plant_virus_db_pipeline\8.plant-insect'
m = json.load(open(base + r'\virus_vector_merged.json', encoding='utf-8'))
lit = json.load(open(base + r'\vector_host_lit.json', encoding='utf-8'))
vh = list(csv.DictReader(open(base + r'\virus_vector_host.tsv', encoding='utf-8'), delimiter='\t'))
wur = list(csv.DictReader(open(base + r'\wur_virus_full.tsv', encoding='utf-8'), delimiter='\t'))

print('merged viruses:', len(m['viruses']))
print('merged stats:', m['stats'])
print('sources:', Counter(tuple(v['sources']) for v in m['viruses']))
print('vh rows:', len(vh), 'wur rows:', len(wur))
print('vh cols:', list(vh[0].keys()))
print('wur cols:', list(wur[0].keys()))

# lit virus -> merged match coverage
names = set()
for v in m['viruses']:
    names.add(v['canonical_name'].lower())
    if v.get('ictv_name'): names.add(v['ictv_name'].lower())
    for n in v.get('matched_names', []): names.add(n.lower())

lv = set(e['virus'].lower() for e in lit['edges'])
lv_ictv = set(e['virus_ictv'].lower() for e in lit['edges'] if e.get('virus_ictv'))
print('lit viruses:', len(lv), 'with ictv:', len(lv_ictv))
print('lit viruses matching merged:', len(lv & names), '+ ictv matches:', len((lv_ictv - lv) & names))
print('lit-only viruses (no match):', len(lv - names - set(x for x in lv_ictv if x in names)))
