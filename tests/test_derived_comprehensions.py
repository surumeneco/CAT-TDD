"""Finite nested comprehensions become reusable exact typed sequences."""
import json,tempfile,unittest
from fractions import Fraction
from pathlib import Path
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as t
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
A='input.request.a';B='input.request.b'
X=f'sequence_at({A},local.i)';Y=f'sequence_at({B},local.j)'
INNER=f'filter_map_indices({B},"j",{X}!={Y},rational({X}+{Y},1))'
OUTER=f'filter_map_indices({A},"i",true,{INNER})'
FLAT=f'sequence_flatten({OUTER})'
SUM=f'sum_indices({FLAT},"k",rational(0,1),sequence_at({FLAT},local.k))'
REQ='record<a:sequence<integer>,b:sequence<integer>>'
class DerivedComprehensions(unittest.TestCase):
    def fields(self,target):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':t.parse(REQ)},
                'output.value':{'id':'output.value','role':'output','domain':t.parse(target)}}
    def proof(self,expr,target,expected,guard='true'):
        f=self.fields(target);e=c.parse_expr_text(expr);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,f);c._bind_member_refs(g,f);c.inspect_expr(e,f,{})
        w={'target':'output.value','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_nested_filter_flatten_and_sum(self):
        env={'input.request':{'a':[1,2,1],'b':[2,3]}}
        e=self.proof(FLAT,'sequence<rational>',True)
        self.assertEqual(c.eval_expr(e,env,{}),[Fraction(x) for x in [3,4,5,3,4]])
        e=self.proof(SUM,'rational',True)
        self.assertEqual(c.eval_expr(e,env,{}),Fraction(19))
        self.assertEqual(c.used_refs(e,{}),{'input.request'})
        env['input.request']['a']=[]
        self.assertEqual(c.eval_expr(e,env,{}),Fraction(0))
    def test_partial_inner_and_scope(self):
        partial=FLAT.replace(f'rational({X}+{Y},1)',f'rational({X}+{Y},local.j)')
        self.proof(partial,'sequence<rational>',False)
        safe=partial.replace(f'{X}!={Y},',f'({X}!={Y} and local.j!=0),')
        self.proof(safe,'sequence<rational>',True)
        self.proof(f'all_indices({partial},"k",true)','boolean',False)
        with self.assertRaises(c.Blocked):
            f=self.fields('sequence<rational>');e=c.parse_expr_text(f'sequence_flatten({A})');c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        with self.assertRaises(c.Blocked):
            f=self.fields('sequence<rational>');e=c.parse_expr_text(FLAT.replace('"j"','"i"'));c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}')
                .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | rational'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+f'| demo.accept | submit | `true` | 1 | `output.accepted = {SUM}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),1)
if __name__=='__main__':unittest.main()
