"""Offline regression checks for the distribution module."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from src.knowledge.distribution.build import Atlas, load_sra, year

ROOT = Path(__file__).resolve().parents[1]


def atlas():
    return Atlas([dict(name='Example virus', aliases=['EV'], family='Test', url='/test/')],
                 {'alias': {'ev': 0, 'ambiguous': [0, 1]}, 'canon': ['Example virus', 'Other']},
                 {'USA': 'United States', 'CHN': 'China'})


def test_collection_dates():
    for stamp in ('2018', '2018-02', '2018-02-28', 'Dec-2018', '15-May-2018', '2018-01/2018-11'):
        assert year(stamp) == 2018
    for stamp in ('', None, '2018-02-29', '2018-13', '2018-01/2019-01', '2018-10/2018-01', '2999'):
        assert year(stamp) == 0


def test_dedup_and_no_release_date_fallback():
    a = atlas()
    row = dict(Accession='X.1', Species_ICTV='EV', Country_ISO3='', Collection_Date='', Release_Date='2024')
    other = dict(row, Accession='Y.1', Country_ISO3='CHN')
    a.records([row, row, other, dict(other, Country_ISO3='USA'), dict(row, Species_ICTV='ambiguous')])
    assert a.data['Example virus']['samples'] == [['', 0, 1]]
    assert a.audit['samples_conflicts'] == 1
    assert a.missing['samples']['ambiguous'] == 1


def test_event_types_and_duplicate_ids():
    a = atlas()
    event = dict(tier='official_report', official=1, virus_ictv_name='EV', event_id='record',
                 country_iso3='CHN', date_published='2023-05-02', date_observed='2014',
                 source_id='ippc', title='Update', source_url='https://example.org', event_type='eradication')
    a.reports([event,event,dict(event,event_id='x',tier='regulatory'),
               dict(event,event_id='y',event_type='interception'),dict(event,event_id='z',virus_ictv_name='')])
    report, = a.data['Example virus']['events']
    assert report['year'] == 2023 and report['type'] == 'eradication'
    assert not a.data['Example virus']['states']


def test_regional_data_not_promoted(tmp_path):
    a = atlas()
    table = dict(headers=['Continent','Country','State','Status'], rows=[
        ['Asia','China','', 'Absent, unreliable record'],
        ['America','United States of America','Hawaii','Present, no details']])
    (tmp_path/'TEST.json').write_text(json.dumps({'distribution':{'tables':[table]}}),encoding='utf-8')
    a.eppo([dict(eppocode='TEST',level='Species',title='EV')],tmp_path)
    a.data['Example virus']['samples'] = [['CHN', 2021, 1]]
    result=a.finish({}, {}, False)
    assert result['stats']['country_pairs']==1
    assert result['stats']['sample_absent_overlap']==1
    assert result['stats']['subnational']==1
    assert result['stats']['additional_pairs']==0


def test_read_only_sra_adapter(tmp_path):
    path = tmp_path/'sra_detail.db'
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE run_virus(acc, tax_id, spots);
        CREATE TABLE run_meta(acc, country, theyear, side);
        CREATE TABLE virus_tax(tax_id, name, family, genus);
        INSERT INTO virus_tax VALUES(1,'old name','f','g');
        INSERT INTO run_meta VALUES('SRR1','China: test',2010,'plant'),('SRR2','China',2000,'insect'),('SRR3','China',2000,'plant');
        INSERT INTO run_virus VALUES('SRR1',1,20),('SRR1',1,10),('SRR2',1,80),('SRR3',1,9);
        """)
    tsv=tmp_path/'mapping.tsv'
    tsv.write_text('NCBI_Taxids\tSpecies_ICTV\n1;2\tExample virus\n',encoding='utf-8')
    a=atlas()
    before=path.read_bytes()
    load_sra(a,path,tsv)
    assert path.read_bytes()==before
    assert a.data['Example virus']['runs']==[['CHN',2010,1]]
    assert not a.data['Example virus']['samples']


def test_published_atlas_reconciliation():
    text=(ROOT/'src/web/site/distribution/atlas-data.js').read_text(encoding='utf-8').strip()
    db=json.loads(text.removeprefix('window.PVDP_ATLAS=').removesuffix(';'))
    stats=db['stats']
    taxa=db['taxa']
    assert len(taxa)==stats['taxa']
    assert sum(n for v in taxa.values() for _,_,n in v['samples'])==stats['samples']
    assert sum(len(v['events']) for v in taxa.values())==stats['events']
    assert sum(len(v['states']) for v in taxa.values())==sum(stats[k] for k in ('national_Present','national_Absent','national_Transient','subnational'))
    assert all(i in db['countries'] for v in taxa.values() for i,y,n in v['samples'] if i)
    assert stats['qpd_periods']==5*stats['taxa_climate']
    assert '香蕉束顶病毒' in taxa['Babuvirus musae']['zh']
    assert taxa['Babuvirus musae']['climate']['name']=='Banana bunchy top virus'
    for v in taxa.values():
        if 'climate' not in v:
            continue
        c=v['climate']
        assert c['name']!='Sacbrood virus'
        assert len(c['series'])==5
        for s in c['series'].values():
            assert s['pixels']==s['low']+s['mid']+s['high']
            if s['tss'] is not None and abs(s['tss'])>1:
                assert 'tss_range' in c['flags']


def test_metadata_precision_and_host_labels():
    a=atlas()
    row=dict(Accession='Z', Species_ICTV='EV', Country_ISO3='CHN', Collection_Date='2020',
             Geo_Level='country_subdivision', Country_Subdivision='example', Host='unknown')
    a.records([row, row, dict(row, Accession='A', Country_ISO3='', Host=''),
               dict(row, Accession='B', Country_Subdivision='', Collection_Date='')])
    a.host_catalog([dict(Species='EV', Num_Hosts='3', Origin='metadata', Lit_Edge_Count='0')])
    item=a.data['Example virus']
    assert item['precision']=={'country':1,'subdivision':1,'unlocated':1}
    assert item['host_fields']=={'filled':2,'located_dated':1}
    assert item['host_catalog']['labels']==3
    assert not item['events'] and not item['states']


def test_quality_totals():
    path=ROOT/'src/web/site/distribution/atlas-data.js'
    data=json.loads(path.read_text(encoding='utf-8').strip().split('=',1)[1][:-1])
    for item in data['taxa'].values():
        total=sum(n for _,_,n in item['samples'])
        assert sum(item['precision'].values())==total
        assert item['host_fields'].get('located_dated',0)<=item['host_fields'].get('filled',0)<=total
