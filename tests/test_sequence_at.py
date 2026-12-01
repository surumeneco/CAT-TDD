"""M1-02c: typed ordered value projection, with a proved valid index."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture

class SequenceAt(unittest.TestCase):
    def fields(self, index='integer', elem='integer[0..5]', target='integer[0..5]'):
        return {'input.s':{'id':'input.s','role':'input','presence':'required','domain':typed.parse('sequence<'+elem+'>')},
                'input.i':{'id':'input.i','role':'input','presence':'required','domain':typed.parse(index)},
                'input.other':{'id':'input.other','role':'input','presence':'required','domain':typed.parse('sequence<integer>')},
                'output.v':{'id':'output.v','role':'output','domain':typed.parse(target)}}
    def prove(self,fields,text,guard,expected):
        expr=c.parse_expr_text(text);cond=c.parse_expr_text(guard)
        write={'target':'output.v','expr':expr}
        rule={'id':'demo','source_artifact':'demo','trigger':'demo','when':cond,'allowed':[{'write':[write]}]}
        checks=c._effect_totality_checks([rule],fields,{})
        self.assertEqual(next(iter(checks.values()))['result']=='proved',expected,checks)
        self.assertEqual(_certifies(rule,write,fields,{}, {f:'required' for f in fields if f.startswith('input.')}),expected)
    def test_semantics_and_type(self):
        fields=self.fields()
        e=c.parse_expr_text('sequence_at(input.s, 1)')
        self.assertEqual(c.inspect_expr(e,fields,{}),'integer')
        self.assertEqual(c.eval_expr(e,{'input.s':[5,2,5]},{}),2)
        self.assertEqual(c.parse_expr_text(c.format_expr(e,language='ja')),e)
        self.assertEqual(c.parse_expr_text(c.format_expr(e)),e)
        for idx in (-1,3,True):
            with self.subTest(idx=idx),self.assertRaises(c.Blocked):
                c.eval_expr(c.parse_expr_text('sequence_at(input.s,input.i)'),{'input.s':[5,2,5],'input.i':idx},{})
        for text in ('sequence_at(input.i,0)','sequence_at(input.s,true)','sequence_at(input.s,0.5)'):
            with self.subTest(text=text),self.assertRaises(c.Blocked):c.inspect_expr(c.parse_expr_text(text),fields,{})
    def test_constant_and_dynamic_bounds(self):
        for text,guard,expected in [
            ('sequence_at(input.s,0)','length(input.s) > 0',True),
            ('sequence_at(input.s,1)','2 <= length(input.s)',True),
            ('sequence_at(input.s,1)','length(input.s) == 2',True),
            ('sequence_at(input.s,1)','length(input.s) >= 1',False),
            ('sequence_at(input.s,-1)','length(input.s) > 0',False),
            ('sequence_at(input.s,0)','true',False),
            ('sequence_at(input.s,0)','length(input.other) > 0',False),
            ('sequence_at(input.s,0)','length(input.s) > 0 or true',False),
            ('sequence_at(input.s,input.i)','input.i >= 0 and input.i < length(input.s)',True),
            ('sequence_at(input.s,input.i)','input.i > -1 and length(input.s) > input.i',True),
            ('sequence_at(input.s,input.i)','input.i >= 0 and input.i <= length(input.s)',False),
            ('sequence_at(input.s,input.i)','input.i < length(input.s)',False),
            ('sequence_at(input.s,input.i)','input.i >= 0 or input.i < length(input.s)',False),
            ('sequence_at(input.s,input.i)','input.i >= 0 and input.i < length(input.other)',False),
        ]:
            with self.subTest(text=text,guard=guard): self.prove(self.fields(),text,guard,expected)
        self.prove(self.fields(index='integer[0..1]'),'sequence_at(input.s,input.i)','length(input.s) >= 2',True)
        self.prove(self.fields(index='integer[0..]'),'sequence_at(input.s,input.i)','input.i < length(input.s)',True)
        self.prove(self.fields(target='integer[0..4]'),'sequence_at(input.s,0)','length(input.s) > 0',False)
    def test_record_rational_projection_and_exact_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.s | receive | sequence<record<x:rational,y:rational>>').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | record<x:rational,y:rational>'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+'| demo.accept | submit | `length(input.s) > 0` | 1 | `output.accepted = sequence_at(input.s, 0)` |\n| demo.reject | submit | `length(input.s) == 0` | 1 | `output.accepted = {"x":rational(0,1),"y":rational(0,1)}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),2)
            for case in cases:
                self.assertEqual(case['allowed'][0]['output']['output.accepted']['x']['$cat_value'],'rational')

    def test_nested_record_and_presence(self):
        self.prove(self.fields(target='record<value:integer[0..5]>'),' {"value":sequence_at(input.s,0)} ','length(input.s) > 0',True)
        fields=self.fields();fields['input.s']['presence']='optional'
        expr=c.parse_expr_text('sequence_at(input.s,0)');condition=c.parse_expr_text('length(input.s)>0')
        write={'target':'output.v','expr':expr};rule={'id':'test','source_artifact':'demo','trigger':'demo','when':condition,'allowed':[{'write':[write]}]}
        self.assertNotEqual(next(iter(c._effect_totality_checks([rule],fields,{}).values()))['result'],'proved')
        self.assertFalse(_certifies(rule,write,fields,{}, {'input.s':'optional'}))

    def test_source_bound_constant_guard_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.s | receive | sequence<integer[0..5]>').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | integer[0..5]'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+'| demo.accept | submit | `length(input.s) > 0` | 1 | `output.accepted = sequence_at(input.s, 0)` |\n| demo.reject | submit | `length(input.s) == 0` | 1 | `output.accepted = 0` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),2)
            for case in cases:
                s=case['input']['input.s'];self.assertEqual(case['allowed'][0]['output']['output.accepted'],s[0] if s else 0)

if __name__=='__main__':unittest.main()
