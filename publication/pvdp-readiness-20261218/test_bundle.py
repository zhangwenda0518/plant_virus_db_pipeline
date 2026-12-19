"""Local package and reporting checks. No live site requests or service import."""
from pathlib import Path
from urllib.parse import urlsplit
import csv, json, hashlib, re, unittest, tempfile, zipfile, subprocess, sys
from collections import Counter
from verify import verify,ROOT


def raw(name):return (ROOT/name).read_bytes()
def doc(name):return json.loads(raw(name))
def digest(blob):return hashlib.sha256(blob).hexdigest()


class Paper(unittest.TestCase):
    def test_paper_table_matches_locked_example(self):
        meta,sample,rows=verify()
        data=list(csv.DictReader(raw('Table1-bibliography.tsv').decode().splitlines(),delimiter='\t'))
        fields=[('doi','med_doi'),('local_year','med_year'),('local_year','online_year'),('online_year','print_year')]
        self.assertEqual(len(data),len(fields))
        for table,(a,b) in zip(data,fields):
            pairs=[(r[a],r[b]) for r in sample if r[a] and r[b]]
            correct=sum(x==y for x,y in pairs)
            self.assertEqual([int(table[k]) for k in ['sample_n','comparable','same','different','not_comparable']],
                    [len(rows),len(pairs),correct,len(pairs)-correct,len(rows)-len(pairs)])
            self.assertEqual(table['agreement_pct_of_comparable'],f'{100*correct/len(pairs):.2f}')

    def test_archived_qa_aggregate_math(self):
        import math
        data=list(csv.DictReader(raw('Table2-paired.tsv').decode().splitlines(),delimiter='\t'))
        self.assertEqual(len(data),2)
        for cell in data:
            n,early,late,yes,gain,lost,no=[int(cell[k]) for k in ['n','earlier','later','both','gained','lost','neither']]
            self.assertEqual(n,594); self.assertEqual(n,yes+gain+lost+no)
            self.assertEqual((early,late),(yes+lost,yes+gain))
            self.assertEqual(cell['change_pp'],f'{100*(late-early)/n:.2f}')
            d=gain+lost
            exact=min(1,2*sum(math.comb(d,j) for j in range(min(gain,lost)+1))/2**d)
            self.assertAlmostEqual(float(cell['exact_two_sided_McNemar_p']),exact,delta=1e-6)

    def test_version_holds_cannot_be_promoted(self):
        r=doc('readiness.json')['local'];candidate=r['candidate'];records=candidate['saved_table_counts']
        self.assertEqual(candidate['decision'],'HOLD')
        self.assertEqual(len(candidate['recorded_exceptions']),4)
        self.assertEqual(len(candidate['missing_or_changed']),0)
        self.assertTrue(candidate['receipts_ok'])
        self.assertEqual(candidate['frozen_source_files'],15)
        self.assertEqual(sum(v['ordered_unique_id_match'] for v in records.values()),2)
        self.assertEqual(len(r['download_review']),3)
        self.assertFalse(any(d['part_of_rc2'] for d in r['download_review']))
        self.assertTrue(all(d['present'] and d['local_catalogue_match'] for d in r['download_review']))
        self.assertEqual(r['example']['content_mismatches'],0)
        self.assertEqual(r['example']['archived_files'],9)
        self.assertTrue(r['clients']['public_manifest_matches'])
        self.assertEqual(r['clients']['skill_documents_different_from_worktree'],3)

    def test_public_checks_are_not_a_site_wide_pass(self):
        r=doc('readiness.json')['live'];site=[q for q in r['requests'] if q['url'].startswith('/')]
        self.assertEqual(len(site),23)
        self.assertEqual({x['http'] for x in site},{200})
        self.assertEqual((r['guest_public_statements'],r['required_submitter_email_fields']),(2,4))
        self.assertEqual(r['old_directory_links'],0)
        self.assertIn('/examples/',r['help_example_links']);self.assertNotIn('/help/review-example.html',r['help_example_links'])
        self.assertEqual(sum(r['catalogue']['by_status'].values()),84)
        self.assertEqual(r['catalogue']['by_status']['unavailable'],3)
        self.assertTrue(doc('release-observation.json')['empty_notice'])
        follow=doc('link-recheck.json')
        assets=follow['example']['assets']
        self.assertEqual(len({a['relative'] for a in assets}),12)
        self.assertTrue(all(a['http']==200 for a in assets))
        self.assertEqual(sum(a['listed'] for a in assets),9)
        self.assertTrue(all(a['matches_length'] for a in assets if a['listed']))
        self.assertEqual([a['relative'] for a in assets if not a['matches_length']],['output/end_to_end/report.html'])
        before,after=(follow['report'][k] for k in ('local','public'))
        self.assertEqual(before['lf_sha256'],after['lf_sha256'])
        self.assertEqual(before['bytes']-after['bytes'],before['crlf']-after['crlf'])
        self.assertEqual(follow['guide_target']['http'],200)
        self.assertIn('Host Plant Tree',follow['guide_target']['title'])
        self.assertEqual(doc('copy-local.json')['copy_status'],'MATCH')
        self.assertEqual(doc('copy-public.json')['runtime'],'NOT TESTED')
        confirmed=doc('copy-public-confirmation.json')
        self.assertEqual(confirmed['runtime'],'NOT TESTED')
        self.assertEqual(confirmed['copy_status'],'HOLD')
        self.assertEqual(confirmed['legacy_public_statements'],2)
        self.assertTrue(confirmed['reader']['linked_directly'])
        self.assertEqual(confirmed['pages']['/help/literature-check.html']['http'],404)
        from example_trace import check
        trace=check(doc('example-trace.json'))
        self.assertEqual(trace['trace']['symbols'],list('ABCDEEF'))
        self.assertEqual((trace['matches_by_sha256'],trace['common_outputs']),(8,8))
        self.assertEqual(trace['data_version'],doc('readiness.json')['local']['example']['data_version'])

    def test_study_snapshot_does_not_invent_outcomes(self):
        r=doc('readiness.json')['local']['study_returns']
        for pilot in ('pilot-1','pilot-2'):
            self.assertEqual([r[pilot][k] for k in ('participant_returns','primary_expert_returns')],[0,0])
            self.assertEqual([r[pilot][k] for k in ('participant_allocations','primary_experts_expected')],[28,2])
        self.assertEqual((r['A1']['paired_blocks'],r['A2']['complete_pairs']),(0,0))
        self.assertNotIn('token',json.dumps(r).lower());self.assertNotIn('name',json.dumps(r).lower())

    def test_browser_receipts(self):
        r=doc('viewer-checks.json')
        self.assertEqual(digest(raw('literature-check.html')),r['page_sha256'])
        self.assertEqual(Counter(v['browser'] for v in r['results']),{'Firefox':8,'Chrome':8,'Edge':8})
        self.assertTrue(all(v['layout']=='ok' and v['external_requests']==0 for v in r['results']))
        self.assertEqual(sum(v['byte_exact_exports'] for v in r['results']),3)
        r=doc('page-checks.json')
        self.assertEqual(sum(x['checks'] for x in r['results']),144)
        self.assertFalse(any(x['horizontal_overflow_px'] for x in r['results']))
        repeat=doc('page-checks-2.json')['results']
        self.assertEqual(sum(x['checks'] for x in repeat),144)
        self.assertFalse(any(x['horizontal_overflow_px'] for x in repeat))
        self.assertEqual({(x['browser'],x['supplement']) for x in repeat},
            {(b,m) for b in ['Chrome','Edge','Firefox'] for m in ['matching','not_found','wrong_edition']})

    def test_document_links_and_scope(self):
        for suffix in ('','.zh'):
            name='Proposal-v2'+suffix
            s=raw(name+'.md').decode()
            self.assertTrue(s.startswith('# PVDP'))
            self.assertTrue('Internal review only' in s or '仅供内部核对' in s)
            self.assertTrue(all(k in s for k in ['193','139','594','569','566']))
            self.assertTrue(all(k not in s for k in ['793','213,112','213,195','8,567','8,575']))
            self.assertEqual(s.count('https://'),2)
        for name in ['README.md','Figure-legends.md','Method-and-claims.zh.md']:
            for loc in re.findall(r'\]\(([^)]+)\)',raw(name).decode()):
                if '://' not in loc and not loc.startswith('..'):
                    self.assertTrue((ROOT/loc).is_file(),loc)

    def test_pdfs_and_vector_labels(self):
        try:import pymupdf as pdf
        except ImportError:self.skipTest('Optional PDF inspection requires PyMuPDF')
        for f in ['Figure1-dates','Figure2-QA','PVDP-example-trace','Proposal-v2','Proposal-v2.zh']:
            with pdf.open(ROOT/(f+'.pdf')) as d:
                self.assertEqual(len(d),1)
                if 'Proposal' in f:
                    self.assertEqual({x.get('uri') for x in d[0].get_links()},{'https://39.106.101.94/','https://39.106.101.94/examples/'})
                else:self.assertIn(b'<text',raw(f+'.svg'))
                for rec in d[0].get_text('words'):
                    self.assertTrue(d[0].rect.contains(pdf.Rect(rec[:4])))


if __name__=='__main__':unittest.main()
