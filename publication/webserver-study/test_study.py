"""Instrument-only tests; synthetic ratings never touch private-pilot/returns."""
import json
from collections import Counter
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from study import build,analyse,taskset,save,encode,DESIGNS,kappa
from reconciliation import differences


class InventoryTests(unittest.TestCase):
    def test_accounting(self):
        self.assertEqual(differences(['a','b'],['b','a'])['classification'],'Order only')
        d=differences(['a','b','b'],['a','c'])
        self.assertEqual((d['header_excess'],d['metadata_excess'],d['repeat_headers']),(2,1,1))
        self.assertEqual(differences(['a','a'],['a','a'])['classification'],'Invalid keys')
        self.assertEqual(differences([''],[''])['blanks'],2)
        self.assertEqual(differences(['a'],['a'])['classification'],'Aligned')


class StudyTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=Path(temp.name)/'trial';build(self.p)
        self.key=json.loads((self.p/'private/key.json').read_text(encoding='utf8'))

    def put(self,name,token,**values):
        save(self.p/'returns'/(name+'.json'),encode(dict(token=token,study=self.key['study'],**values)))

    def test_allocation(self):
        designs=list(map(tuple,self.key['codes'].values()))
        self.assertEqual(len(designs),28)
        for i in range(0,28,4):self.assertEqual(set(designs[i:i+4]),set(DESIGNS))
        counts=analyse(self.p,monitor=True)
        self.assertEqual(counts['allocations_without_return'],28)
        self.assertNotIn('primary_together_minus_split',counts)
        self.assertFalse((self.p/'private/summary.json').exists())
        self.assertIsNone(analyse(self.p)['primary_together_minus_split'])
        for p in (self.p/'participants').glob('*.html'):
            html=p.read_text(encoding='utf8')
            self.assertEqual(1,sum(code in html for code in self.key['codes']))
            self.assertNotIn('cited_titles',html)

    def test_paired(self):
        for code,(view,bank) in self.key['codes'].items():
            rows=[]
            for _ in range(2):
                b=taskset()[bank]
                for t in b['targets']:
                    r=next(x for x in b['rows'] if x['id']==t)
                    rows.append(dict(item=t,view=view,bank=bank,seconds=120 if view=='split' else 1,
                                     result='timeout' if view=='split' else 'submitted',source=r['source'],status=r['status']))
                view='together' if view=='split' else 'split';bank='Y' if bank=='X' else 'X'
            self.put(code,code,rows=rows,consent=True,final=True)
        summary=analyse(self.p)
        self.assertEqual(summary['by_view']['split']['timeout_rate'],1)
        self.assertIsNone(summary['by_view']['split']['submitted_median_seconds'])
        self.assertEqual(summary['by_view']['together']['submitted_median_seconds'],1)
        self.assertEqual(summary['by_first_view_descriptive_pp']['split']['n'],14)
        result=summary['primary_together_minus_split']
        self.assertEqual(result['n'],28);self.assertEqual(result['mean_difference_pp'],100)
        self.put('duplicate',code,rows=rows,consent=True,final=True)
        with self.assertRaisesRegex(ValueError,'duplicate return'):analyse(self.p)

    def test_bad_returns(self):
        code=next(iter(self.key['codes']))
        self.put('a',code,rows=[{}]*8,consent=True,final=False)
        with self.assertRaisesRegex(ValueError,'incomplete'):analyse(self.p)
        save(self.p/'returns/a.json','{"token":"A","token":"B"}')
        with self.assertRaisesRegex(ValueError,'Duplicate JSON'):analyse(self.p)
        save(self.p/'returns/a.json','{')
        with self.assertRaisesRegex(ValueError,'a.json'):analyse(self.p)
        self.put('a','R3-invalid',final=True)
        with self.assertRaisesRegex(ValueError,'Both primary'):analyse(self.p)

    def test_adjudication(self):
        legacy=self.p/'private/adjudication.tsv';save(legacy,'manual decision')
        for r,mapping in self.key['reviews'].items():
            scores={k:[[2]*5,[2]*5] for k in mapping}
            if r=='R2':scores[next(iter(mapping))][0][1]=0
            self.put(r,r,final=True,scores=scores)
            summary=analyse(self.p)
            if r=='R1':self.assertIsNone(summary['adjudication'])
        info=summary['adjudication'];self.assertEqual(info['cells'],1)
        token=info['folder'];folder=self.p/'private'/token
        html=(folder/'Expert-R3.html').read_text(encoding='utf8')
        pack=json.JSONDecoder().raw_decode(html.split('const pack=',1)[1])[0]
        self.assertEqual(set(pack['cases'][0]),{'case','fields','outputs','question'})
        self.assertEqual(pack['cases'][0]['fields'],[1])
        for t,vals in [('R3-bad',[[0]]),(token,[[True]]),(token,[[0,1]]),(token,[[3]])]:
            self.put('third',t,final=True,scores={'C001':vals})
            with self.assertRaises(ValueError):analyse(self.p)
        self.put('third',token,final=True,scores={'C001':[[-1]]})
        final=analyse(self.p)
        self.assertEqual(final['adjudication']['unassessable'],1)
        self.assertEqual(final['expert_agreement'],summary['expert_agreement'])
        self.assertEqual(analyse(self.p),final)
        self.assertEqual(legacy.read_text(),'manual decision')
        before=(folder/'decisions.tsv').read_bytes()
        self.put('third',token,final=True,scores={'C001':[[1]]})
        with self.assertRaisesRegex(ValueError,'Frozen'):analyse(self.p)
        self.assertEqual(before,(folder/'decisions.tsv').read_bytes())

    def test_blinding(self):
        for r,mapping in self.key['reviews'].items():
            self.assertEqual(Counter(s for i,s in mapping.values()),{0:75,1:75})
            self.assertEqual(len({i for i,s in mapping.values()}),150)
            scores={}
            for cid,(_,side) in mapping.items():
                values=[[0,1,-1,1,0],[2,1,-1,1,0]]
                scores[cid]=values[::-1] if side else values
            self.put(r,r,final=True,scores=scores)
        summary=analyse(self.p)
        self.assertEqual(summary['expert_agreement']['correctness']['weighted_kappa'],1)
        self.assertEqual(summary['expert_agreement']['support']['excluded'],300)
        self.assertEqual(summary['expert_correctness_full_later_minus_baseline']['mean_difference_pp'],100)
        self.assertIsNone(kappa([(1,1)]))
        self.put(r,r,final=False,scores=scores)
        with self.assertRaises(ValueError):analyse(self.p)

if __name__=='__main__':unittest.main()
