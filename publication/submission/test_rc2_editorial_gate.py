"""Only receipt copies are mutated. No writes to archived evidence."""
import json
import unittest
from unittest.mock import patch
import importlib.util
from pathlib import Path

path=Path(__file__).with_name('rc2_editorial_gate.py')
spec=importlib.util.spec_from_file_location('gate',path)
gate=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class Tests(unittest.TestCase):
    def setUp(self):
        self.r=json.loads((gate.ARCHIVE/'receipt-2026-12-19T08-49-57+00-00.json').read_bytes())
        self.a=json.loads(gate.AGG.read_bytes())
        self.old=dict(generated='2026-12-07',records_in=8787,records_out=8575,species_rep_records=7091)

    def verify(self):return gate.reconcile(self.r,self.a,self.old)
    def test_old_holds(self):self.assertEqual(len(self.verify()),4)
    def test_order(self):
        self.a['tables']['Full']['equal_positions']=999999
        self.assertRaises(ValueError,self.verify)
    def test_tampered_sum(self):
        self.a['tables']['Ref']['left']+=1
        self.assertRaises(ValueError,self.verify)
    def test_boolean_as_number(self):
        self.a['tables']['Full']['duplicate_excess'][1]=True
        self.assertRaises(ValueError,self.verify)
    def test_lost_hold(self):
        self.r['open_issues'].pop()
        self.assertRaises(ValueError,self.verify)
    def test_wrong_edition(self):
        self.a['edition']='another edition'
        self.assertRaises(ValueError,self.verify)
    def test_one_edited_digest(self):
        self.a['receipt']['manifest.json']='0'*64
        self.assertRaises(ValueError,self.verify)
    def test_audit_third_value(self):
        self.old['species_rep_records']+=1
        self.assertRaises(ValueError,self.verify)
    def test_wrong_map_scope(self):
        self.a['mapping']['rows']+=1
        self.assertRaises(ValueError,self.verify)
    def test_fake_pass(self):
        self.a['decision']='PASS'
        self.assertRaises(ValueError,self.verify)
    def test_pins(self):
        with patch.object(gate,'PINS',{gate.AGG:'0'*64}):self.assertRaises(ValueError,gate.pin)
    def test_label_duplicates(self):
        self.a['recorded_holds'].append('mapping')
        self.assertRaises(ValueError,self.verify)
    def test_empty_scope_cannot_pass(self):
        self.a['integrity'] = {}
        self.assertRaises(ValueError, self.verify)

    def test_reduced_scope_in_both_receipts(self):
        self.a['integrity']['numeric_fields_matched'] = self.r['numeric_fields_matched'] = 28
        self.assertRaises(ValueError, self.verify)

    def test_both_digest_sets_empty(self):
        self.a['receipt'] = self.r['receipt_sha256'] = {}
        self.assertRaises(ValueError, self.verify)

    def test_both_digests_malformed(self):
        self.a['receipt']['counts.tsv'] = self.r['receipt_sha256']['counts.tsv'] = 'x' * 64
        self.assertRaises(ValueError, self.verify)

    def test_exit_codes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d,patch.object(gate,'HERE',Path(d)),patch('builtins.print'):
            with patch.object(gate,'run',return_value={'status':'HOLD'}):self.assertEqual(gate.main(),1)
            with patch.object(gate,'run',side_effect=ValueError('receipt changed')):self.assertEqual(gate.main(),2)
            self.assertEqual(json.loads((Path(d)/'RC2-editorial-status.json').read_bytes())['status'],'ERROR')

