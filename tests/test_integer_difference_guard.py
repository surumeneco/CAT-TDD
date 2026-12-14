"""Integer difference-vs-zero is an exact weak-order Guard atom."""
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib.independent_coverage import _independent_integer_range_values
from test_domain_rule_responsibility import fixture


class IntegerDifferenceGuard(unittest.TestCase):
    def palettes(self,expressions,domains=None,presence=None):
        domains=domains or {f'input.{n}':{'type':'integer','min':0,'max':6} for n in 'abc'}
        names=sorted(domains);presence=presence or {n:'required' for n in names}
        fields={n:{'id':n,'role':'input','domain':domains[n],'presence':presence[n]} for n in names}
        clauses=list(map(c.parse_expr_text,expressions))
        return (c._integer_reference_range_values(fields,names,clauses,presence,{}),
                _independent_integer_range_values(names,domains,fields,presence.__getitem__,clauses,{}),clauses)

    def test_exact_order_profiles_and_literal_cuts(self):
        clauses=['input.a-input.b'+op+'0' for op in ('==','!=','<','<=','>','>=')]
        clauses+=['0<input.b-input.c','input.a>2','input.c==5']
        left,right,asts=self.palettes(clauses)
        self.assertTrue(left);self.assertEqual(left,right)
        names=sorted(left)
        def profiles(dimensions):
            return {tuple(c.eval_expr(x,dict(zip(names,values)),{}) for x in asts)
                    for values in itertools.product(*dimensions)}
        self.assertEqual(profiles([left[n] for n in names]),profiles([range(7)]*3))

    def test_out_of_fragment_not_admitted(self):
        base={f'input.{n}':{'type':'integer','min':0,'max':255} for n in 'abc'}
        for expr,domains,presence in [('input.a-input.b>1',base,None),
            ('input.a-input.b>0.0',base,None),('input.a+input.b>0',base,None),
            ('input.a-input.b>0',{**base,'input.a':{'type':'real','min':0,'max':255}},None),
            ('input.a-input.b>0',base,{'input.a':'optional','input.b':'required','input.c':'required'})]:
            with self.subTest(expr=expr,domains=domains,presence=presence):
                a,b,_=self.palettes([expr,'input.c>0'],domains,presence)
                self.assertEqual((a,b),({},{}))

    def test_projected_required_member_partition_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text().replace('| input.extra | receive | boolean | optional |',
                '| input.rgb | receive | record<a:integer[0..255],b:integer[0..255],c:integer[0..255]> | required |'),encoding='utf-8')
            guard='input.rgb.a-input.rgb.b>0 and input.rgb.c>=0 and input.rgb.a>0'
            tce.write_text(tce.read_text().replace('`input.enabled`','`'+guard+'`').replace('`not input.enabled`','`not ('+guard+')`'),encoding='utf-8')
            model=c.load(p,pi,tce,allow_partial=True)
            check=model['coverage_checks']['submit']
            self.assertEqual(check.get('proof_method'),'required-record-member-partition/v1',check)
            self.assertEqual(check['result'],'proved')
            self.assertIn('sub',json.dumps(model['rules'][0]['when']))
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')


if __name__=='__main__':unittest.main()
