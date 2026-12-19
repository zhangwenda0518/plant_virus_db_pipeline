import csv, json, tempfile, unittest
from pathlib import Path
import access_check as web
from evidence_check import clustered
from reader_score import KEY,HEADER,score
from bs4 import BeautifulSoup

class Checks(unittest.TestCase):
    def test_scope_and_absence(self):
        result=web.numbers({},None,None)
        self.assertEqual([r[-1] for r in result],['missing']*5+['scope_excluded']*2)
    def test_labels_not_substrings(self):
        html=BeautifulSoup('<table><tr><td>Reference taxids</td><td>6,698 / 6,550</td></tr></table>','html.parser')
        data={'stats':{'taxids':6698}}
        table=web.rows(html)
        self.assertEqual(web.numbers(table,data,data)[1][-1],'match')
        self.assertEqual(web.numbers(table,data,{'stats':{'taxids':6550}})[1][-1],'different')
        table['Reference taxids']*=2
        self.assertEqual(web.numbers(table,data,data)[1][-1],'missing')
    def test_route_units(self):
        self.assertEqual(len(web.ops(dict(datasets=['/a'],documents=['/b'],custom=[('/c','GET|POST')]))),4)
    def test_clusters(self):
        self.assertEqual(clustered({1:1,2:-1},{1:'x',2:'x'})['percentile95_pp'],[0,0])
        with self.assertRaises(ValueError):clustered({1:1},{2:'b'})
    def test_snapshot(self):
        a=json.loads((web.HERE/'access.json').read_bytes())
        with (web.HERE/'channels.tsv').open(encoding='utf8') as f:records=list(csv.DictReader(f,delimiter='\t'))
        self.assertEqual(len(records),len(web.FIELDS))
        for state,n in a['ui_api_mcp'].items():self.assertEqual(sum(r['state']==state for r in records),n)
        with (web.HERE/'Reader_blank.tsv').open(encoding='utf8') as f:blank=list(csv.reader(f,delimiter='\t'))
        self.assertEqual(blank[0],HEADER)
        self.assertEqual([len(r) for r in blank[1:]],[6]*8)
    def test_paired_scoring(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            def write(name,role,codes):
                with (p/name).open('w',encoding='utf8',newline='') as f:
                    w=csv.writer(f,delimiter='\t');w.writerow(HEADER)
                    for i,cs in enumerate(codes,1):w.writerow(['A1','1234',role,i,*cs])
            self.assertIsNone(score(p)['descriptive_by_pair'])
            write('a.tsv','agent',KEY[:-1]+['AA'])
            self.assertEqual(score(p)['incomplete'],1)
            write('h.tsv','human',KEY[:-1]+['AA'])
            z=score(p)['descriptive_by_pair'][0]
            self.assertEqual([z[k] for k in ('same_wrong','exact_agreement','both_joint_correct')],[1,8,7])
            write('dup.tsv','human',KEY)
            with self.assertRaises(ValueError):score(p)
            write('dup.tsv','human',['AB'])
            with self.assertRaises(ValueError):score(p)

if __name__=='__main__':unittest.main()
