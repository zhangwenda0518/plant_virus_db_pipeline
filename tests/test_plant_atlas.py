import csv
import json
import zipfile
from pathlib import Path

import pytest

from src.knowledge.distribution.botany import assign_ranges
from src.knowledge.distribution.plant_fit import evaluate, extract, weight

ROOT=Path(__file__).resolve().parents[1]


def test_plant_boundaries():
    bounds=(0,10,25,35)
    assert [weight(x,bounds) for x in (-1,0,5,10,20,25,30,35,50)]==[0,0,.5,1,1,1,.5,0,0]
    assert evaluate((5,30,35),[bounds]*3)==([.5,.5,0],0)
    for values in [(1,1,3,4),(1,3,2,4),(0,1,3,3),(0,1,3,float('inf'))]:
        with pytest.raises(ValueError):
            weight(1,values)


def test_uncertain_catalog_rows_excluded():
    profiles={'10':dict(native=[], introduced=[], excluded=0)}
    rows=[('10',region,*flags) for region,flags in [('A','000'),('B','100'),('C','001'),
          ('D','010'),('E','000'),('E','100'),('F','000'),('A','000')]]
    audit=assign_ranges(profiles,rows,'ABCDE')
    assert profiles['10']==dict(native=['A'],introduced=['B'],excluded=4)
    assert audit['conflict']==1 and audit['unmapped']==1 and audit['filtered']==2


def test_crop_ambiguity_does_not_impute():
    data={'1':dict(name='Test plant')}
    source=[{'SCIENTNAME':s} for s in ('Test plant L.','Test plant Mill.','Test plant x Other')]
    traits,audit=extract(source,data)
    assert not traits and audit['duplicate_taxon']==1


def test_published_plant_layers():
    data=(ROOT/'src/web/site/distribution/atlas-data.js').read_text(encoding='utf8')
    db=json.loads(data.strip().split('=',1)[1][:-1]); b=db['botany']
    assert len(b['plants'])==sum(b['biomes'].values())==b['stats']['plants']
    assert all(set(v['plant_ids'])<=b['plants'].keys() for v in db['taxa'].values())
    assert sum(bool(v['plant_ids']) for v in db['taxa'].values())==db['stats']['taxa_with_plant_map']
    assert all(not set(p['introduced']).intersection(p['native']) for p in b['plants'].values())
    assert all(code in b['regions'] for p in b['plants'].values() for code in p['native']+p['introduced'])
    for k in ('introduced','native'):
        assert sum(len(p[k]) for p in b['plants'].values())==b['stats'][k]
    assert not set(b['ambiguous']).intersection(b['by_label'])
    assert b['by_label']['Musa acuminata'] in db['taxa']['Babuvirus musae']['plant_ids']
    assert 'Musa' not in b['by_label']
    fit=b['fit']
    assert len(fit['traits'])==fit['stats']['assessed']
    for pid, row in fit['traits'].items():
        assert pid in b['plants']
        scores,total=evaluate(fit['reference'],row['limits'])
        assert [round(x,5) for x in [*scores,total]]==row['reference']
        assert 0<=total<=1


def test_archive_tables_if_built():
    p=ROOT/'data/out/distribution/evidence.zip'
    if not p.exists():
        pytest.skip('local release bundle not generated')
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        stats=json.loads(z.read('audit.json'))
        for name, number in [('plant_response',stats['plant_fit']['assessed']),
                             ('plant_habitat',stats['botany']['plants']),
                             ('botanical_checklist',stats['botany']['native']+stats['botany']['introduced'])]:
            assert len(z.read(name+'.tsv').decode('utf-8-sig').splitlines())==number+1
