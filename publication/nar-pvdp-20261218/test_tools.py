import csv,json,tempfile,unittest,zipfile
from pathlib import Path
from collect import HEADER,KEY,D,score,report
from verify_pair import verify

class Checks(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def response(self,name,role,code='0001',answers=KEY):
        with (self.d/name).open('w',encoding='utf8',newline='') as f:
            w=csv.writer(f,delimiter='\t');w.writerow(HEADER)
            for i,v in enumerate(answers,1):w.writerow(['A2',code,role,i,v[0],v[1:]])
    def test_empty_or_incomplete(self):
        self.assertIsNone(score(self.d)['paired_results']);self.response('a.tsv','human')
        self.assertEqual(score(self.d)['unmatched'],1);self.response('b.tsv','agent','0099');self.assertIsNone(score(self.d)['paired_results'])
    def test_joint(self):
        self.response('a.tsv','human');self.response('b.tsv','agent',answers=['BS4',*KEY[1:]])
        r=score(self.d)['paired_results'];self.assertEqual((r['human_joint'],r['agent_joint'],r['agent_minus_human_pp']),(8,7,-12.5))
    def test_wrong_and_duplicate(self):
        for name in ['1.tsv','2.tsv']:self.response(name,'agent',answers=['CS4']*8)
        with self.assertRaises(ValueError):score(self.d)
        self.response('2.tsv','human',answers=['CS4']*8);self.assertEqual(score(self.d)['paired_results']['both_wrong_same'],7)
    def test_invalid(self):
        self.response('a.tsv','agent',answers=['AS5']*8)
        with self.assertRaises(ValueError):score(self.d)
    def test_reader_packet(self):
        with zipfile.ZipFile(D/'A2-reader-only.zip') as z:
            self.assertEqual(z.namelist(),['A2.md','response.tsv']);self.assertEqual(z.read('A2.md'),(D/'A2.md').read_bytes())
    def test_qa(self):
        folder=D.parents[1]/'src/web/site/help';verify(folder)
        for ext in ('csv','json'):
            name='qa-study-20261218.'+ext;(self.d/name).write_bytes((folder/name).read_bytes())
        p=self.d/'qa-study-20261218.json';d=json.loads(p.read_bytes());d['citation_anchor']['both']+=1;p.write_text(json.dumps(d),encoding='utf8')
        with self.assertRaises(ValueError):verify(self.d)
if __name__=='__main__':unittest.main()
