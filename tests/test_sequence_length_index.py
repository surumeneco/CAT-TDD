"""Finite index domains induce an exhaustive partition of unbounded sequence lengths."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture

class SequenceLengthIndex(unittest.TestCase):
    def prepare(self,root,domain='integer[0..2]',guard='input.i < length(input.s)',otherwise='input.i >= length(input.s)',presence='required'):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.s | receive | sequence<integer[0..5]>').replace('| input.extra | receive | boolean | optional |',f'| input.i | receive | {domain} | {presence} |').replace('output.accepted | send | boolean','output.accepted | send | integer[0..5]'),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(header+f'| demo.accept | submit | `{guard}` | 1 | `output.accepted = sequence_at(input.s,input.i)` |\n| demo.reject | submit | `{otherwise}` | 1 | `output.accepted = 0` |\n',encoding='utf-8')
        return p,pi,tce

    def test_bounded_index_closure_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.prepare(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            check=m['coverage_checks']['submit']
            self.assertEqual(check['proof_method'],'sequence-length-finite-index-partition/v1')
            self.assertEqual(check['abstract_state_count'],12) # 0..3 lengths x 0..2 indices
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),2)
            for case in cases:
                s,i=case['input']['input.s'],case['input']['input.i']
                self.assertEqual(case['allowed'][0]['output']['output.accepted'],s[i] if i<len(s) else 0)

    def test_mixed_constraints_and_source_receipt_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.prepare(root,domain='integer[-1..2]',guard='input.i >= 0 and length(input.s) > input.i',otherwise='input.i < 0 or length(input.s) <= input.i')
            # Constraint uses a different literal comparison in the same
            # partition. It must not be lost when the index cut is added.
            pi.write_text(pi.read_text(encoding='utf-8')+'| `length(input.s) <= 5` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            path=root/'Model.json';path.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,path)['status'],'passed')
            m['coverage_checks']['submit']['abstract_state_count']-=1
            path.write_text(json.dumps(m),encoding='utf-8')
            self.assertNotEqual(validate(p,pi,tce,path)['status'],'passed')

    def test_boundary_gap_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.prepare(Path(td),otherwise='input.i > length(input.s)')
            m=c.load(p,pi,tce,allow_draft=True,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'uncovered')
            self.assertEqual(m['status'],'draft')

    def test_overlap_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.prepare(Path(td),otherwise='input.i >= length(input.s) or input.i == 0')
            m=c.load(p,pi,tce,allow_draft=True,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'conflict')
            self.assertEqual(m['status'],'draft')

    def test_unsupported_domains_and_reads_remain_unproved(self):
        for domain,guard,otherwise,presence in [
            ('integer[0..]','input.i < length(input.s)','input.i >= length(input.s)','required'),
            ('integer[0..4096]','input.i < length(input.s)','input.i >= length(input.s)','required'),
            ('integer[0..2]','input.i < length(input.s)','input.i >= length(input.s)','optional'),
            ('integer[0..2]','input.i < length(input.s) and input.s != []','input.i >= length(input.s)','required'),
        ]:
            with self.subTest(domain=domain,guard=guard,presence=presence),tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.prepare(Path(td),domain,guard,otherwise,presence)
                try:m=c.load(p,pi,tce,allow_draft=True,allow_partial=True)
                except c.Blocked:continue
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')
                self.assertEqual(m['status'],'draft')

if __name__=='__main__':unittest.main()
