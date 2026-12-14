"""J3/J6: source-bound integer order implies bounded difference quotients."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _independent_numeric_domain
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture

class OrderedIntegerQuotient(unittest.TestCase):
    def prove(self,expr,guard,domain='integer[0..255]',presence='required'):
        fields={f'input.{x}':{'role':'input','presence':presence if x=='c' else 'required','domain':typed.parse(domain)} for x in 'abcd'}
        e,g=map(c.parse_expr_text,(expr,guard))
        return [p(e,fields,g) for p in (c._bounded_numeric_domain,_independent_numeric_domain)]

    def test_shared_endpoint_and_transitive_order(self):
        for d in self.prove('60*(input.b-input.c)/(input.a-input.c)','input.a>=input.b and input.b>=input.c and input.a>input.c'):
            self.assertEqual(d,{'type':'real','min':0,'max':60})
        for d in self.prove('(input.a-input.c)/input.a','input.a>input.c and input.a>0'):
            self.assertGreaterEqual(d['min'],0);self.assertEqual(d['max'],1)
        for d in self.prove('60*(input.c-input.b)/(input.a-input.c)+360','input.a>=input.b and input.b>input.c and input.a>input.c'):
            self.assertGreaterEqual(d['min'],300)
            self.assertLess(d['max'],360)

    def test_distinct_endpoints_and_equality(self):
        for d in self.prove('(input.b-input.c)/(input.a-input.d)','input.a>=input.b and input.b>=input.c and input.c>=input.d and input.a>input.d'):
            self.assertGreaterEqual(d['min'],0);self.assertEqual(d['max'],1)
        for d in self.prove('(input.b-input.c)/(input.a-input.d)','input.a>=input.b and input.b==input.c and input.c>=input.d and input.a>input.d'):
            self.assertEqual(d,{'type':'real','min':0,'max':0})

    def test_unproved_premises_not_narrowed(self):
        cases=[('input.a>=input.b and input.b>=input.c',{}),('input.a>=input.b or input.b>=input.c or input.a>input.c',{}),('input.a>=input.b and input.b>=input.c and input.a>input.c',{'presence':'optional'}),('input.a>=input.b and input.b>=input.c and input.a>input.c',{'domain':'real[0..255]'}),('input.a>=input.b and input.a>input.c',{})]
        for guard,kwargs in cases:
            for d in self.prove('60*(input.b-input.c)/(input.a-input.c)',guard,**kwargs):
                self.assertTrue(d is None or d['min']<0 or d['max']>60,(guard,kwargs,d))
        for d in self.prove('(input.a-input.c)/input.a','input.a>input.c and input.a>0',domain='integer[-255..255]'):
            self.assertTrue(d is None or d['max']>1)

    def test_source_to_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text().replace('| input.extra | receive | boolean | optional |','| input.rgb | receive | record<a:integer[0..255],b:integer[0..255],c:integer[0..255]> | required |\n| output.ratio | send | real[0..60] | required |'),encoding='utf-8')
            guard='input.rgb.a>=input.rgb.b and input.rgb.b>=input.rgb.c and input.rgb.a>input.rgb.c'
            # Guard proof is separate; assert only the Effect proof and independent model preservation.
            tce.write_text(tce.read_text().replace('`input.enabled`','`'+guard+'`').replace('`not input.enabled`','`not ('+guard+')`').replace('output.accepted = true','output.accepted = true; output.ratio = 60*(input.rgb.b-input.rgb.c)/(input.rgb.a-input.rgb.c)').replace('output.accepted = false','output.accepted = false; output.ratio = 0'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['unverified_effect_ids'],[])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
