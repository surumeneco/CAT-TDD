"""Direct optional record member Presence with actual wire states."""
import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture

D='record<direction:enum{record,text},payload[optional]:record<x:integer[0..255],y:integer[0..255],z:integer[0..255]>,text[optional]:string>'
P='record_get(input.request,"payload")'
T='record_get(input.request,"text")'
HAS=lambda term:f'is_present({term})'

class OptionalRecordPresence(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(D)},
                'output.value':{'id':'output.value','role':'output','domain':typed.parse('integer[0..255]')}}
    def expression(self,text,fields):
        e=c.parse_expr_text(text);c._bind_member_refs(e,fields);c.inspect_expr(e,fields,{})
        return e
    def test_distinct_present_missing_and_nested_projection(self):
        f=self.fields();e=self.expression(f'record_get({P},"x")',f)
        g=self.expression(HAS(P),f)
        self.assertFalse(c.eval_expr(g,{'input.request':{'direction':'record'}},{}))
        self.assertTrue(c.eval_expr(g,{'input.request':{'direction':'record','payload':{'x':0,'y':0,'z':0}}},{}))
        self.assertFalse(c.eval_expr(g,{'input.request':{'payload':typed.UNDEFINED}},{}))
        self.assertTrue(c.eval_expr(self.expression(f'is_undefined({P})',f),{'input.request':{'payload':typed.UNDEFINED}},{}))
        # Ordinary value reads must also retain sentinel identity and reject
        # undefined even if the parent record is copied by the evaluator.
        with self.assertRaises(c.Blocked):
            c.eval_expr(e,{'input.request':{'payload':typed.UNDEFINED}}, {})
        for guard,expected in [(HAS(P),True),(HAS(T),False),('true',False),(HAS(P)+' or true',False)]:
            g=self.expression(guard,f);w={'target':'output.value','expr':e}
            r={'id':'copy','source_artifact':'copy','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
            self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
            self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        with self.assertRaises(c.Blocked):self.expression('is_present(record_get(input.request,"missing"))',f)
        f['input.request']['presence']='optional'
        with self.assertRaises(c.Blocked):self.expression(HAS(P),f)

    def test_source_model_and_vectors_preserve_optional_wire_members(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            output='union<record<kind:enum{record},value:record<x:integer[0..255],y:integer[0..255],z:integer[0..255]>>,record<kind:enum{text},value:string>,record<kind:enum{invalid}>>'
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {D}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {output}'),encoding='utf-8')
            prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            rows=[('input.request.direction == "record" and '+HAS(P),'{"kind":"record","value":'+P+'}'),
                  ('input.request.direction == "record" and not '+HAS(P),'{"kind":"invalid"}'),
                  ('input.request.direction == "text" and '+HAS(T),'{"kind":"text","value":'+T+'}'),
                  ('input.request.direction == "text" and not '+HAS(T),'{"kind":"invalid"}')]
            tce.write_text(prefix+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n' for i,(g,v) in enumerate(rows)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            self.assertEqual(m['coverage_checks']['submit']['proof_method'],'required-record-member-partition/v1')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),4)
            for case in cases:
                source=case['input']['input.request'];actual=case['allowed'][0]['output']['output.accepted']
                selected='payload' if source['direction']=='record' else 'text'
                if selected in source:self.assertEqual(actual['value'],source[selected])
                else:self.assertEqual(actual,{'kind':'invalid'})

if __name__=='__main__':unittest.main()
