"""Typed nested record projection over safely indexed sequences (J6)."""
import json
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
import test_sequence_member_projection as fixture_source


class RecordGet(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse('record<vertices:sequence<record<x:rational,z:rational,position:record<x:rational>,extra[optional]:integer>>,other:sequence<integer>,index:integer[0..2]>')},'output.q':{'id':'output.q','role':'output','domain':typed.parse('rational')}}

    def checked(self,text,guard,expected,fields=None):
        fields=fields or self.fields()
        e=c.parse_expr_text(text);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,fields);c._bind_member_refs(g,fields)
        self.assertEqual(c.inspect_expr(e,fields,{}),'rational')
        w={'target':'output.q','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'demo','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,fields,{}, {'input.request':'required'}),expected)
        return e

    def test_projection_and_exact_arithmetic(self):
        expr='record_get(sequence_at(input.request.vertices, input.request.index), "x")'
        e=self.checked(expr+' * rational(2,3)','input.request.index < length(input.request.vertices)',True)
        self.assertEqual(c.eval_expr(e,{'input.request':{'vertices':[{'x':Fraction(1,7)}],'index':0}},{}),Fraction(2,21))
        self.checked('record_get(record_get(sequence_at(input.request.vertices,0),"position"),"x")','length(input.request.vertices)>0',True)

    def test_unsafe_projection(self):
        expr='record_get(sequence_at(input.request.vertices,0), "x")'
        for guard in ('true','length(input.request.other)>0','length(input.request.vertices)>0 or true'):
            with self.subTest(guard=guard):self.checked(expr,guard,False)
        for key in ('extra','missing'):
            fields=self.fields();e=c.parse_expr_text('record_get(sequence_at(input.request.vertices,0),'+json.dumps(key)+')');c._bind_member_refs(e,fields)
            with self.assertRaises(c.Blocked):c.inspect_expr(e,fields,{})

    def test_nested_input_record_and_optional_member(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('phase:string','point:record<x:rational>').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)','record_get(record_get(input.request,"point"),"x")').replace('{"x":rational(0,1),"z":rational(0,1)}','rational(0,1)'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
            pi.write_text(pi.read_text(encoding='utf-8').replace('point:record<x:rational>','point[optional]:record<x:rational>'),encoding='utf-8')
            # Optional projection now has a static type. Without the
            # member's true Presence premise it still cannot close.
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertNotEqual(m['status'],'confirmed')
            self.assertTrue(m['unverified_effect_ids'])
            self.assertTrue(any(v['result']!='proved' for v in m['effect_checks'].values()))

    def test_integer_projection_does_not_prove_narrower_target(self):
        fields=self.fields()
        fields['input.request']['domain']=typed.parse('record<vertices:sequence<record<x:integer[0..5]>>,index:integer[0..2]>')
        fields['output.q']['domain']=typed.parse('integer[0..4]')
        e=c.parse_expr_text('record_get(sequence_at(input.request.vertices,0),"x")');g=c.parse_expr_text('length(input.request.vertices)>0')
        c._bind_member_refs(e,fields);c._bind_member_refs(g,fields)
        w={'target':'output.q','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'demo','when':g,'allowed':[{'write':[w]}]}
        self.assertNotEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
        self.assertFalse(_certifies(r,w,fields,{}, {'input.request':'required'}))
        fields['output.q']['domain']=typed.parse('integer[0..5]')
        self.assertEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
        self.assertTrue(_certifies(r,w,fields,{}, {'input.request':'required'}))

    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root,dynamic=True)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, input.request.index)','record_get(sequence_at(input.request.vertices, input.request.index), "x") + rational(1,3)').replace('{"x":rational(0,1),"z":rational(0,1)}','rational(0,1)'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                self.assertEqual(case['allowed'][0]['output']['output.accepted']['$cat_value'],'rational')
            m['rules'][0]['allowed'][0]['write'][0]['expr']['args'][0]['args'][1]['literal']='z'
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8')
            self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
