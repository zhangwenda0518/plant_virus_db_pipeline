import copy,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from snapshot_review import channel, classify_legacy,decisions,identity,crosswalk,legacy_versions
from verify import ROOT,pc,make_contract,extract,BeautifulSoup

class SnapshotReview(unittest.TestCase):
    def setUp(self):
        self.ref=make_contract(pc.DOCS,pc.EDITION)
        self.obj=copy.deepcopy(self.ref)

    def test_fresh_checkout_without_data_junction(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            docs = root / 'src/web/site'
            for folder, names in [
                (Path('src/web/site/release') / pc.EDITION, ('manifest.json', 'SHA256SUMS.txt')),
                (Path('data/site'), ('DATA_VERSION', 'platform_stats.json')),
            ]:
                (root / folder).mkdir(parents=True)
                for name in names:
                    (root / folder / name).write_bytes((ROOT / folder / name).read_bytes())
            self.assertEqual(make_contract(docs, pc.EDITION), self.ref)

    def test_receipts(self):
        info=crosswalk(ROOT,pc.EDITION)
        self.assertEqual([],info['issues'])
        self.assertEqual(info['matching_stamp_cells'],19)
        self.assertEqual(info['matching_tsv_cells'],29)
        html=BeautifulSoup((pc.DOCS/'numbers.html').read_bytes(),'html.parser')
        self.assertEqual(set(channel(self.ref,extract(html))['fields'].values()),{'MATCH'})

    def test_time_is_not_version(self):
        self.assertEqual(identity(self.ref,{'generated':self.ref['statistics_generated']}),'UNVERSIONED')
        self.obj['statistics_generated']='another index build'
        r=channel(self.ref,self.obj)
        self.assertEqual(r['fields']['taxids'],'MATCH')
        self.assertEqual(r['fields']['full_sequences'],'INDEX_VINTAGE_UNCONFIRMED')

    def test_change_only_on_equivalent_units(self):
        self.obj['fields']['taxids']['value']+=1
        self.assertEqual(channel(self.ref,self.obj)['fields']['taxids'],'CONFLICT')
        self.obj['fields']['taxids']['definition']='other unit'
        self.assertEqual(channel(self.ref,self.obj)['fields']['taxids'],'SCOPE_UNCONFIRMED')
        self.obj['manifest_sha256']='different'
        self.assertEqual(identity(self.ref,self.obj),'DIGEST_CONFLICT')
        self.obj['edition']='prior'
        self.assertEqual(identity(self.ref,self.obj),'OTHER_EDITION')

    def test_absent_identity_neither_pass_nor_fail(self):
        rows=[['Parent','reference_records','parent',7,9,9,'different'],
              ['TaxIDs','taxids','parent',6,6,6,'match']]
        links={'web':channel(self.ref,self.ref),'api':channel(self.ref,None)}
        self.assertEqual([x['verdict'] for x in classify_legacy(rows,links)],['UNVERIFIED_EDITION']*2)
        links['api']=links['web']
        self.assertEqual([x['verdict'] for x in classify_legacy(rows,links)],['CONFLICT','MATCH'])

    def test_editorial_provenance_is_not_inherited(self):
        payload={'inventory':self.ref,'generated':self.ref.get('statistics_generated')}
        rows=[['Parent','reference_records','parent',7,9,9,'different']]
        links=legacy_versions(self.ref,self.ref,payload,payload)
        self.assertEqual(classify_legacy(rows,links)[0]['verdict'],'UNVERIFIED_EDITION')
        payload['stats_inventory']=self.ref
        links=legacy_versions(self.ref,self.ref,payload,payload)
        self.assertEqual(classify_legacy(rows,links)[0]['verdict'],'CONFLICT')

    def test_service_does_not_determine_snapshot(self):
        obj={'scope':dict(status='REVIEW',exclusions=[],manifest_sha256='a'),
            'inventory':dict(reported_exceptions=[],files_different_from_rc=[],rc_internal_digests={'counts':True},
                             current_correspondence={'x':{'classification':'Aligned'}}),
            'crosswalk':dict(issues=[],manifest_sha256='a'),'local':dict(same_as_local=True),
            'public':dict(version_check={'api':dict(identity='UNVERSIONED')})}
        self.assertEqual(decisions(obj)['snapshot'],'MANUAL REVIEW')
        self.assertEqual(decisions(obj)['live_alignment'],'UNVERIFIED_EDITION')
        obj['public']['version_check']['api']['identity']='DIGEST_CONFLICT'
        self.assertEqual(decisions(obj)['live_alignment'],'CONFLICT')
        self.assertEqual(decisions(obj)['snapshot'],'MANUAL REVIEW')
        obj['crosswalk']['issues']=['disagree']
        self.assertEqual(decisions(obj)['snapshot'],'HOLD')

if __name__=='__main__':unittest.main()
