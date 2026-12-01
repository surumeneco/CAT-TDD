"""J5: exact rational literal thresholds preserve every Guard truth cell."""
from fractions import Fraction
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture

class RationalGuardPartition(unittest.TestCase):
    def make(self,root,guards):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |','| input.q | receive | rational | required |').replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(header+''.join(f'| demo.rule{i} | submit | `{g}` | 1 | `output.accepted = true` |\n' for i,g in enumerate(guards)),encoding='utf-8')
        return p,pi,tce

    def test_exact_neighbouring_fraction_boundaries(self):
        a='rational(9007199254740992,9007199254740993)'
        b='rational(9007199254740993,9007199254740994)'
        guards=[f'input.q < {a}',f'input.q == {a}',f'{a} < input.q and input.q < {b}',f'input.q == {b}',f'{b} < input.q']
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=self.make(root,guards);m=c.load(*paths,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m['coverage_checks'])
            receipt=m['coverage_checks']['submit'];self.assertEqual(receipt['proof_method'],'rational-literal-order-partition/v1')
            self.assertEqual(receipt['abstract_state_count'],5)
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                p=root/name;p.write_text(body,encoding='utf-8');self.assertEqual(validate(*paths,p)['status'],'passed')
            v=c.selection_vectors(m);self.assertEqual(v['semantic_value_transport'],'cat-exact-values/v1')
            self.assertEqual(len(v['cases']),5)
            seen=[typed.decode_rational(x['input']['input.q']) for x in v['cases']]
            lo=Fraction(9007199254740992,9007199254740993);hi=Fraction(9007199254740993,9007199254740994)
            self.assertTrue(any(lo<x<hi for x in seen));self.assertIn(lo,seen);self.assertIn(hi,seen)
            c.expand_cases(m,v)

    def test_gap_and_overlap_remain_exact_and_json_serializable(self):
        for guards,kind in [(['input.q < 0','input.q > 0'],'uncovered'),(['input.q <= 0','input.q >= 0'],'conflict')]:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);paths=self.make(root,guards);m=c.load(*paths,allow_draft=True,allow_partial=True)
                rec=m['coverage_checks']['submit'];self.assertEqual(rec['result'],kind)
                witness=rec['uncovered'][0] if kind=='uncovered' else rec['overlaps'][0]['state']
                self.assertEqual(typed.decode_rational(witness['input.q']),Fraction(0))
                out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
                self.assertEqual(validate(*paths,out,allow_draft=True)['status'],'passed')

    def test_nonzero_rational_guard_drives_exact_effect(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.make(root,['input.q != 0','input.q == 0'])
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | rational'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('demo.rule0 | submit | `input.q != 0` | 1 | `output.accepted = true`','demo.rule0 | submit | `input.q != 0` | 1 | `output.accepted = 1 / input.q`').replace('output.accepted = true','output.accepted = rational(0,1)'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m['coverage_checks'])
            v=c.selection_vectors(m);self.assertEqual(len(v['cases']),2);c.expand_cases(m,v)

    def test_unsupported_fragments_do_not_get_proof(self):
        from catlib.semantic_interval_partition import rational_partition_values
        from catlib.independent_coverage import _independent_rational_cells
        for fn in (rational_partition_values,_independent_rational_cells):
            for g in ('input.q + 1 < 2','input.q < input.other','input.q < 0.5','input.q < rational(1,0)','input.q < rational(input.n,3)','input.q < 0 and opaque(input.q)'):
                with self.subTest(fn=fn.__name__,g=g):
                    self.assertIsNone(fn({'type':'rational'},'input.q',[c.parse_expr_text(g)]))
            self.assertIsNone(fn({'type':'real'},'input.q',[c.parse_expr_text('input.q < 0')]))

if __name__=='__main__':unittest.main()
