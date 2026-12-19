"""Offline checks for the source, data, labels, exports and standalone example."""
from pathlib import Path
import csv, hashlib, json, re, shutil, subprocess, tempfile, unittest
import literature as lt
from verify import verify, DEFAULT, ROOT
from build_viewer import render, b64hash


class Bibliography(unittest.TestCase):
    def test_frozen_example(self):
        meta,sample,rows=verify()
        self.assertEqual(len(sample),len(rows))
        self.assertEqual(meta['aggregate']['identity'],dict(same=193,different=0,unavailable=7))
        self.assertEqual(meta['aggregate']['med_year_relation'],dict(same=199,different=1,unavailable=0))
        self.assertEqual(meta['aggregate']['online_relation'],dict(same=123,different=16,unavailable=61))
        self.assertEqual(sum(bool(r['online_year']) and bool(r['print_year']) for r in rows),66)
        self.assertEqual(meta['aggregate']['two_dates_differ'],15)
        self.assertEqual(meta['aggregate']['online_disagreement_matches_print'],14)
        self.assertEqual(sum(r['online_relation']=='different' and not r['print_year'] for r in rows),2)
        self.assertEqual(rows[93]['year_interpretation'],'print_only')
        self.assertTrue(all(r['identity']=='same' for r in rows if r['crossref_status']=='ok'))

    def test_order_invariant_sampling(self):
        raw=[dict(pmid=str(i),year='2000') for i in range(1,10)]
        def get(items):return lt.sample(json.dumps(dict(papers=items,total=len(items),last_updated='test')).encode(),4)
        self.assertEqual(get(raw)['rows'],get(raw[::-1])['rows'])
        with self.assertRaises(ValueError):get(raw+[raw[0]])
        with self.assertRaises(ValueError):get(raw[:2])

    def test_normalization(self):
        self.assertEqual(lt.doi(' DOI: 10.1093/NAR/gkac872 '),'10.1093/nar/gkac872')
        self.assertEqual(lt.doi('https://doi.org/10.1093/NAR/gkac872'),'10.1093/nar/gkac872')
        for x in ['-','2022-12-01','0201','２０２２','-123']:
            self.assertFalse(lt.year(x))
        for x in ['10.1/name','10.1111/a\tb','=bad','12.1000/name']:
            self.assertFalse(lt.doi(x))

    def test_missing_is_not_disagreement(self):
        self.assertEqual(lt.compare('', ''),'unavailable')
        self.assertEqual(lt.compare('2022',''),'unavailable')
        for y,p,q,expected in [('2005','2006','2005','print_only'),('2005','2005','2006','online_only'),
              ('2005','2006','2007','neither'),('2005','2006','2006','neither_same_dates'),
              ('2005','2005','2005','both'),('2005','','2005','incomplete')]:
            r=dict(local_year=y,online_year=p,print_year=q,doi='',med_doi='',med_year='')
            self.assertEqual(lt.classify(r)['year_interpretation'],expected)

    def test_incompatible_sources_rejected(self):
        row=verify()[1][0]
        for data in [[row,row],[{**row,'print_year':'2001-12'}],[{**row,'med_status':'http_error'}],
                     [{**row,'crossref_doi':'10.1111/different'}],[{**row,'pmid':'id'}],
                     [{**row,'identity':'same'}],[{**row,'med_year':2018}]]:
            with self.assertRaises(ValueError):lt.validate(data)

    def test_no_overwrite_or_silent_tamper(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'frozen';shutil.copytree(DEFAULT,folder)
            file=folder/'literature-sample.tsv'
            old=file.read_bytes();lt.save(file,old)
            with self.assertRaises(FileExistsError):lt.save(file,b'changed')
            self.assertEqual(file.read_bytes(),old)
            file.write_bytes(old+b'\n')
            with self.assertRaises(ValueError):verify(folder)

    def test_standalone_build(self):
        blob=render()
        self.assertEqual(blob,(ROOT/'literature-check.html').read_bytes())
        text=blob.decode()
        scripts=re.findall(r'<script>(.*?)</script>',text,re.S)
        self.assertEqual(len(scripts),2)
        for script in scripts:
            self.assertIn(b64hash(script),text)
            self.assertNotRegex(script,r'\b(?:fetch|XMLHttpRequest|WebSocket|sendBeacon)\b')
        self.assertIn("connect-src 'none'",text)
        with self.assertRaises(ValueError):render('http://example.org')
        self.assertNotIn('39.106.101.94',render('https://example.org').decode())

    @unittest.skipUnless(shutil.which('node'),'Node.js optional')
    def test_node_exports_all_rows(self):
        code='''const cmp=require('./viewer/compare.js');const fs=require('fs');
          const original=fs.readFileSync('literature-evidence/literature-sample.tsv','utf8');
          const rows=cmp.parse(original); const assert=require('node:assert/strict');
          assert.deepEqual(cmp.summary(rows),JSON.parse(fs.readFileSync('literature-evidence/literature-receipt.json')).aggregate);
          assert.equal(cmp.tsv(rows),fs.readFileSync('literature-evidence/literature-results.tsv','utf8'));
          const incomplete=cmp.tsv([rows[0]],cmp.compact);
          assert.equal(cmp.parse(incomplete)[0].online_relation,'unavailable');
          assert.throws(()=>cmp.parse(''));
          assert.throws(()=>cmp.parse(cmp.tsv([rows[0],rows[0]],cmp.columns)));
          for (const change of [{print_year:'20'}, {pmid:'-1'}, {med_status:'ambiguous'}, {doi:'=bad'}, {crossref_doi:''}]) {
            assert.throws(()=>cmp.parse(cmp.tsv([{...rows[0],...change}],cmp.columns)));
          }'''
        subprocess.run(['node','-e',code],cwd=ROOT,check=True)

if __name__=='__main__':unittest.main()
