"""Computed indices require their own totality and the selected source bounds."""
import json,tempfile,unittest
from pathlib import Path
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture

P='input.request.values';I='input.request.indices'
D='record<values:sequence<integer>,indices:sequence<integer[0..]>>'
K=f'sequence_at({I},0)'
G=f'length({I})>0 and {K}<length({P})'
E=f'sequence_at({P},{K})'
class ComputedIndex(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(D)},
                'output.value':{'id':'output.value','role':'output','domain':typed.parse('integer')}}
    def proof(self,expr,guard,expected):
        f=self.fields();e=c.parse_expr_text(expr);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,f);c._bind_member_refs(g,f);c.inspect_expr(e,f,{})
        w={'target':'output.value','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_nested_and_offset_indices(self):
        env={'input.request':{'values':[10,20,30],'indices':[1]}}
        e=self.proof(E,G,True)
        self.assertEqual(c.eval_expr(e,env,{}),20)
        self.proof(E,f'{K}<length({P})',False)
        self.proof(E,f'length({I})>0 and {K}<length({I})',False)
        self.proof(E,f'length({I})>0',False)
        k=f'({K}+1)'
        g=f'length({I})>0 and {k}>=0 and {k}<length({P})'
        e=self.proof(f'sequence_at({P},{k})',g,True)
        self.assertEqual(c.eval_expr(e,env,{}),30)
        self.proof(f'sequence_at({P},{k})',g.replace(f'{k}<length({P})',f'{K}<length({P})'),False)
        self.proof(f'sequence_at({P},{K}%length({I}))',f'length({I})>0',False)
    def test_source_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {D}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | integer'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            # Include finite index quantification to use the existing logical
            # Guard partition, not an inferred bound from finite samples.
            pred=f'(all_indices({I},"i",sequence_at({I},local.i)>=0) and {G})'
            tce.write_text(h+f'| demo.accept | submit | `{pred}` | 1 | `output.accepted = {E}` |\n| demo.reject | submit | `not {pred}` | 1 | `output.accepted = 0` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
if __name__=='__main__':unittest.main()
