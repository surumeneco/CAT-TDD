"""Explicit J10 bytes expressions preserve type, carrier and source relation."""
import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as t
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
A='record_get(input.request,"a")'
B='record_get(input.request,"b")'
P=f'bytes_equal({A},{B})'
Q=f'bytes_equal(octets_bytes(bytes_octets({A})),{B})'
REQ='record<a:bytes,b:bytes,octets:sequence<integer[0..255]>>'
class ExplicitBytes(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':t.parse(REQ)},
                'output.accepted':{'id':'output.accepted','role':'output','domain':t.parse('boolean')}}
    def parse(self,x,f):
        e=c.parse_expr_text(x);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def test_typed_conversions_and_equality(self):
        f=self.fields();env={'input.request':{'a':bytes([0,255]),'b':bytearray([0,255]),'octets':[0,255]}}
        for text in (P,Q,f'bytes_equal(octets_bytes(record_get(input.request,"octets")),{B})'):
            self.assertTrue(c.eval_expr(self.parse(text,f),env,{}))
        env['input.request']['b']=[255,0]
        self.assertFalse(c.eval_expr(self.parse(P,f),env,{}))
        self.assertEqual(c.eval_expr(self.parse(f'bytes_octets({A})',f),env,{}),[0,255])
        for bad in (f'bytes_equal({A},[0,255])','octets_bytes([256])','octets_bytes([true])','bytes_octets([0])'):
            with self.subTest(bad=bad),self.assertRaises(c.Blocked):self.parse(bad,f)
    def test_containment_and_optional(self):
        for text,target,guard,expected in [
            (f'bytes_octets({A})','sequence<integer[0..255]>','true',True),
            (f'bytes_octets({A})','sequence<integer[0..254]>','true',False),
            (f'octets_bytes(bytes_octets({A}))','bytes','true',True),
            (P,'boolean','true',True),
        ]:
            f=self.fields();f['output.accepted']['domain']=t.parse(target)
            e=self.parse(text,f);g=self.parse(guard,f);w={'target':'output.accepted','expr':e}
            r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
            self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
            self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        f=self.fields();f['input.request']['domain']=t.parse(REQ.replace('a:bytes','a[optional]:bytes'))
        e=self.parse(P,f)
        self.assertFalse(c._total_index_predicate(e,f,{'literal':True}))
        self.assertTrue(c._total_index_predicate(e,f,self.parse(f'is_present({A})',f)))
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | bytes'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+f'| demo.accept | submit | `{P}` | 1 | `output.accepted = octets_bytes(bytes_octets({A}))` |\n| demo.reject | submit | `not {P}` | 1 | `output.accepted = {B}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),2)
            for case in cases:
                src=case['input']['input.request']
                self.assertEqual(case['allowed'][0]['output']['output.accepted'],src['b'])
if __name__=='__main__':unittest.main()
