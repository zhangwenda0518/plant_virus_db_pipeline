"""Negative controls use synthetic objects, copies of the saved receipts, or in-memory ZIPs."""
import copy,csv,io,json,unittest,zipfile,hashlib
from pathlib import Path
import audit_digest as a
import verify_archive as z
import preserve as p
import snapshot_review as s
import privacy_preview as pv
import study_preflight as st

HERE=Path(__file__).resolve().parent


class Reconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.rec={n:json.loads((HERE/(n+'.json')).read_bytes()) for n in a.INPUTS}

    def negative(self,mutate):
        obj=copy.deepcopy(self.rec);mutate(obj)
        with self.assertRaises(ValueError):a.validate_receipts(obj)

    def test_receipt_frozen(self):self.assertEqual(a.build(),json.loads((HERE/'decision.json').read_bytes()))
    def test_missing_engine(self):self.negative(lambda obj:obj['visitor-roles']['results'].pop())
    def test_media_mismatch(self):self.negative(lambda obj:obj['reader-transport']['checks'][1].update(sha256='bad'))
    def test_interaction_overclaim(self):self.negative(lambda obj:obj['browser-public-and-display'].update(full_equivalence='YES'))
    def test_new_answer_requires_new_report(self):self.negative(lambda obj:obj['study-recheck']['return_counts']['pilot-2'].update(participant_returns=1))
    def test_distinguish_draft(self):self.negative(lambda obj:obj['git-versions']['report_component'].update(draft=False))
    def test_blocks_public_success(self):self.negative(lambda obj:obj['automatic-visit']['visits'][0].update(persisted_before_input=False))
    def test_aggregate_preservation(self):self.negative(lambda obj:obj['rc2-aggregate-review']['aggregates'][0].update(excess_rows=0))
    def test_reversal_missing(self):self.negative(lambda obj:obj['privacy-preflight-anchored']['rows'][0].update(rollback_bytes_verified=False))


class Preview(unittest.TestCase):
    def test_concurrent_change_survives(self):
        plan=pv.delta(b'one\ntwo\nthree\nfour\nfive\n',b'A\nB\ntwo\nthree\nC\nfive\n')
        result,info=pv.rehearse(plan,b'one\r\ntwo\r\nthree\r\nfour\r\nZ\r\n')
        self.assertEqual(result,b'A\r\nB\r\ntwo\r\nthree\r\nC\r\nZ\r\n');self.assertTrue(info['rollback_bytes_verified'])
    def test_same_insertion_handled_once(self):
        plan=pv.delta(b'a\nb\n',b'a\nx\nb\n');r,info=pv.rehearse(plan,b'a\nx\nb\n')
        self.assertEqual(r,b'a\nx\nb\n');self.assertEqual(info['state'],'NO_CHANGE')
    def test_overlapping_edit_review(self):
        r,info=pv.rehearse(pv.delta(b'a\nb\n',b'a\nx\n'),b'a\ny\n')
        self.assertIsNone(r);self.assertEqual(info['ambiguous_hunks'],1)
    def test_removed_anchor_not_restored(self):
        r,info=pv.rehearse(pv.delta(b'a\nb\nc\nd\n',b'a\nb\nx\nc\nd\n'),b'a\nd\n')
        self.assertIsNone(r);self.assertEqual(info['state'],'REVIEW')
    def test_hold_mixed_line_endings(self):
        r,info=pv.rehearse(pv.delta(b'a\nb\n',b'x\nb\n'),b'a\r\nb\n')
        self.assertIsNone(r);self.assertEqual(info['state'],'MIXED_EOL')
    def test_edit_scope(self):
        plan=pv.delta(b'nav\nmiddle\nold\n',b'nav2\nmiddle\nnew\n',{3})
        r,info=pv.rehearse(plan,b'nav3\nmiddle\nold\n');self.assertEqual(r,b'nav3\nmiddle\nnew\n');self.assertEqual(info['excluded_hunks'],1)


class Pilot(unittest.TestCase):
    def test_block_order(self):
        designs=list(st.study.DESIGNS)*7;self.assertTrue(st.balance(designs));designs[1],designs[6]=designs[6],designs[1]
        self.assertFalse(st.balance(designs))
    def test_duplicate_json(self):
        with self.assertRaises(ValueError):st.payload(b'const config={"v":1,"v":2};var study="test"','const config=','test')
    def test_reject_network_shell(self):
        with self.assertRaises(ValueError):st.payload(b'const config={};var study="test";fetch("/")','const config=','test')
    def test_nonblank_packet(self):
        buff=io.BytesIO()
        with zipfile.ZipFile(buff,'w') as book:book.writestr('A2.md','test');book.writestr('response.tsv',b'filled')
        raw=buff.getvalue()
        with self.assertRaises(ValueError):st.a2_check(raw,st.sha(raw),b'test')
    def test_extra_entry(self):
        buff=io.BytesIO()
        with zipfile.ZipFile(buff,'w') as book:book.writestr('A2.md','test');book.writestr('response.tsv','text');book.writestr('third.txt','test')
        with self.assertRaises(ValueError):st.a2_check(buff.getvalue(),st.sha(buff.getvalue()),b'test')


class Fixity(unittest.TestCase):
    files={'record.txt':b'one\ntwo\n','notes/01.txt':b'notes'}
    def make(self):return p.serialize(z.AUDIT,self.files,'2026-12-18')
    def test_deterministic(self):
        d=self.make();self.assertEqual(d,self.make());self.assertEqual(z.verify_zip(d,z.AUDIT),(2,13))
    def test_reject_old_checksum(self):
        d=self.make();buff=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(d)) as before,zipfile.ZipFile(buff,'w') as edited:
            for n in before.namelist():edited.writestr(n,b'new' if n.endswith('record.txt') else before.read(n))
        with self.assertRaises(ValueError):z.verify_zip(buff.getvalue(),z.AUDIT)
    def test_no_extra_member(self):
        b=io.BytesIO(self.make())
        with zipfile.ZipFile(b,'a') as bag:bag.writestr(z.AUDIT+'/data/more.txt','not declared')
        with self.assertRaises(ValueError):z.verify_zip(b.getvalue(),z.AUDIT)
    def test_no_path_escape(self):
        for name in ('../x','data//two','/tmp/1','data/../x','data\\x','data/X:folder'):
            self.assertFalse(z.valid_path(name))
    def test_duplicate_receipt(self):
        with self.assertRaises(ValueError):z.sums((('0'*64+'  manifest.json\n')*2).encode())
    def test_duplicate_count(self):
        typ=b'edition\tlayer\tunit\tvalue\n';entry=b'2026-12-17-rc2\tfake\trows\t2\n'
        with self.assertRaises(ValueError):s.summaries(typ+entry*2,{})
    def test_different_edition(self):
        with self.assertRaises(ValueError):s.summaries(b'edition\tlayer\tunit\tvalue\nother\tfake\trows\t3\n',{})
    def test_no_duplicate_keys(self):
        with self.assertRaises(ValueError):s.object_unique([('n',1),('n',1)])


if __name__=='__main__':unittest.main()
