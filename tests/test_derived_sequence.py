"""Bind over explicitly constructed ordered values, not new PI fields."""
import sys,json,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as t
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
A='input.request.a';B='input.request.b'
S=f'sequence_concat({A},{B})'
D='record<a:sequence<integer>,b:sequence<integer>,raw:bytes,end:integer>'
class DerivedSequence(unittest.TestCase):
    def fields(self,domain):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':t.parse(D)},'output.accepted':{'id':'output.accepted','role':'output','domain':t.parse(domain)}}
    def proof(self,expr,guard,domain,expected):
        f=self.fields(domain);e=c.parse_expr_text(expr);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,f);c._bind_member_refs(g,f);c.inspect_expr(e,f,{})
        w={'target':'output.accepted','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_derived_quantifiers_and_aggregates(self):
        env={'input.request':{'a':[1,2],'b':[3,4],'raw':[0,255],'end':2}}
        term=f'sequence_at({S},local.i)'
        e=self.proof(f'sum_indices({S},"i",0,{term})','true','integer',True)
        self.assertEqual(c.eval_expr(e,env,{}),10)
        e=self.proof(f'all_indices({S},"i",{term}>0)','true','boolean',True)
        self.assertTrue(c.eval_expr(e,env,{}))
        self.proof(f'max_indices({S},"i",{term})',f'length({S})>0','integer',True)
        self.proof(f'max_indices({S},"i",{term})','true','integer',False)
        self.proof(f'all_indices({S},"i",sequence_at({A},local.i)>0)','true','boolean',False)
        raw='bytes_octets(record_get(input.request,"raw"))'
        e=self.proof(f'sum_indices({raw},"i",0,sequence_at({raw},local.i))','true','integer',True)
        self.assertEqual(c.eval_expr(e,env,{}),255)
    def test_partial_source_not_hidden_by_empty_binder(self):
        s=f'sequence_slice({A},0,input.request.end)'
        e=f'sum_indices({s},"i",0,sequence_at({s},local.i))'
        g=f'0<=input.request.end and input.request.end<=length({A})'
        self.proof(e,g,'integer',True)
        self.proof(e,'true','integer',False)
        self.proof(e,f'length({s})>0','integer',False)
        self.proof(f'all_indices({s},"i",true)','true','boolean',False)
        self.proof(f'filter_map_indices({s},"i",false,sequence_at({s},local.i))','true','sequence<integer>',False)
    def test_source_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {D}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | integer'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            pred=f'all_indices({S},"i",sequence_at({S},local.i)>0)'
            value=f'sum_indices({S},"i",0,sequence_at({S},local.i))'
            tce.write_text(h+f'| demo.accept | submit | `{pred}` | 1 | `output.accepted = {value}` |\n| demo.reject | submit | `not {pred}` | 1 | `output.accepted = 0` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
if __name__=='__main__':unittest.main()
