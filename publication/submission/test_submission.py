import copy, unittest
from verify import pc, make_contract, extract, compare, access, BeautifulSoup
from publication_channels import fragment, check

class Publication(unittest.TestCase):
    def setUp(self):
        self.c=make_contract(pc.DOCS,pc.EDITION)
        self.p=BeautifulSoup((pc.DOCS/'numbers.html').read_bytes(),'html.parser')
        self.a={'inventory':self.c}

    def test_fields(self):
        self.assertEqual(check(pc.DOCS,pc.EDITION),[])
        self.assertTrue(compare(self.c,self.p,self.a,self.a)['same_as_local'])
        self.assertEqual(access.page_edition(self.p),pc.EDITION)
        self.assertEqual(len(extract(self.p)['fields']),9)
        self.assertEqual(self.c['status'],'HOLD')
        for page in ['citation.html','download.html','license.html','methods.html','numbers.html','index.html','help/index.html']:
            text=(pc.DOCS/page).read_text(encoding='utf8')
            self.assertIn(pc.EDITION,text,page)
            self.assertNotIn('2026-12-17-rc1',text,page)

    def test_semantic_mismatch(self):
        bad=copy.deepcopy(self.a)
        bad['inventory']['fields']['full_sequences']['definition']='all metadata rows'
        r=compare(self.c,self.p,self.a,bad)
        self.assertFalse(r['same_as_local']);self.assertEqual(r['matching_fields'],8)
        self.assertFalse(compare(self.c,self.p,None,None)['same_as_local'])

    def test_version_mismatch(self):
        bad=copy.deepcopy(self.a);bad['inventory']['edition']='different'
        self.assertFalse(compare(self.c,self.p,bad,self.a)['same_as_local'])
        self.p.select_one('#edition-contract')['data-manifest']='wrong'
        self.assertFalse(compare(self.c,self.p,self.a,self.a)['same_as_local'])

    def test_table_parsing(self):
        values=access.rows(self.p)
        for key,field in [('Reference taxids','taxids'),('Clustered reference records','reference_records'),
                          ('Full sequence records','archive_rows')]:
            self.assertEqual(values[key],[format(self.c['fields'][field]['value'],',')])
        self.assertEqual(values['Symptom photos'],['7,820'])
        prior=BeautifulSoup('<p>Version: 2026-12-07</p><table><tr><td>Reference taxids</td><td>6,698 / 6,550</td></tr></table>','html.parser')
        self.assertEqual(access.page_edition(prior),'2026-12-07')
        self.assertEqual(access.rows(prior)['Reference taxids'],['6,698 / 6,550'])

    def test_untrusted_fields(self):
        c=copy.deepcopy(self.c);c['exclusions']=['<script>x</script>']
        self.assertNotIn('<script>',fragment(c))
        tr=self.p.select_one('tr[data-field]');tr.insert_after(copy.deepcopy(tr))
        self.assertIsNone(extract(self.p))

if __name__=='__main__':unittest.main()
