"""Range proof for numeric Effects preserves native numeric semantics."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture


def numeric_proof(expression,guard,target,fields=None):
    fields=fields or {'input.position':{'id':'input.position','role':'input','presence':'required','domain':{'type':'real'}}}
    fields={**fields,'output.value':{'id':'output.value','role':'output','domain':typed.parse(target)}}
    e=c.parse_expr_text(expression);g=c.parse_expr_text(guard)
    c._bind_member_refs(e,fields);c._bind_member_refs(g,fields)
    w={'target':'output.value','expr':e};r={'id':'range','trigger':'range','source_artifact':'range','when':g,'allowed':[{'write':[w]}]}
    return next(iter(c._effect_totality_checks([r],fields,{}).values()))['result']=='proved',_certifies(r,w,fields,{}, {k:f.get('presence','required') for k,f in fields.items() if f['role']=='input'})


class BoundedNumericEffect(unittest.TestCase):
    def test_guarded_real_to_rounded_integer(self):
        g='input.position >= 0.0 and input.position <= 1.0'
        for e,guard,expected in [('floor(255 * input.position + 0.5)',g,True),('floor(256 * input.position + 0.5)',g,False),('floor(255 * input.position + 0.5)','input.position >= 0.0 or input.position <= 1.0',False),('floor(255 * input.position + 0.5)','input.position >= 0.0',False),('floor(255 * (1.0-input.position) + 0.5)',g,True)]:
            with self.subTest(e=e,guard=guard):self.assertEqual(numeric_proof(e,guard,'integer[0..255]'),(expected,expected))

    def test_required_record_member_and_union(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |','| input.position | receive | record<x:real> | required |').replace('| input.extra | receive | boolean | optional |\n','').replace('| output.accepted | send | boolean | required |','| output.accepted | send | union<record<kind:enum{ok},value:integer[0..255]>,record<kind:enum{invalid},reason:string>> | required |'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0];guard='input.position.x >= 0.0 and input.position.x <= 1.0'
            tce.write_text(header+'| demo.accept | submit | `'+guard+'` | 1 | `output.accepted = {"kind":"ok","value":floor(255 * input.position.x + 0.5)}` |\n| demo.reject | submit | `not ('+guard+')` | 1 | `output.accepted = {"kind":"invalid","reason":"range"}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m['coverage_checks'])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            c.expand_cases(m,c.selection_vectors(m))
            tce.write_text(tce.read_text(encoding='utf-8').replace('255 *','256 *'),encoding='utf-8')
            with self.assertRaisesRegex(c.Blocked,'Domain inclusion unproved'):c.load(p,pi,tce,allow_partial=True)

    def test_repeated_real_leaf_box_proof(self):
        fields={name:{'id':name,'role':'input','presence':'required','domain':typed.parse('real[0..1]')}
                for name in ('input.v','input.s')}
        expression='floor(255 * (input.v - input.v * input.s) + 0.5)'
        self.assertEqual(numeric_proof(expression,'true','integer[0..255]',fields),(True,True))
        self.assertEqual(numeric_proof(expression.replace('255 *','256 *'),'true','integer[0..255]',fields),(False,False))
        # Correlation must not be inferred across distinct readable leaves.
        fields['input.w']={**fields['input.v'],'id':'input.w'}
        self.assertEqual(numeric_proof('floor(255 * (input.v-input.w*input.s)+0.5)','true','integer[0..255]',fields),(False,False))

    def test_dynamic_divisor_and_ordered_normalized_difference(self):
        fields={name:{'id':name,'role':'input','presence':'required','domain':typed.parse('integer[0..255]')}
                for name in ('input.a','input.b','input.c')}
        e='(input.c / 255) / (input.a / 255 - input.b / 255)'
        self.assertEqual(numeric_proof(e,'input.a > input.b','real',fields),(True,True))
        self.assertEqual(numeric_proof(e,'input.b < input.a','real',fields),(True,True))
        for g in ('input.a >= input.b','input.a > input.c','input.a > input.b or input.a > input.c'):
            self.assertEqual(numeric_proof(e,g,'real',fields),(False,False))
        self.assertEqual(numeric_proof(e.replace('input.b / 255','input.b / 254'),'input.a > input.b','real',fields),(False,False))
        self.assertEqual(numeric_proof('input.a / input.b','input.b > 0','real',fields),(True,True))
        self.assertEqual(numeric_proof('input.a / input.b','input.b >= 0','real',fields),(False,False))
        # The rounded quotient difference can be zero even for strict
        # integer order outside the admissible proof fragment.
        fields['input.a']['domain']=typed.parse('real[0..255]')
        fields['input.b']['domain']=typed.parse('real[0..255]')
        self.assertEqual(numeric_proof(e,'input.a > input.b','real',fields),(False,False))

    def test_ordered_member_divisor_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.request | receive | record<a:integer[0..255],b:integer[0..255]>').replace('output.accepted | send | boolean','output.accepted | send | real'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            g='input.request.a > input.request.b'
            e='(input.request.a / 255) / (input.request.a / 255 - input.request.b / 255)'
            tce.write_text(header+f'| demo.accept | submit | `{g}` | 1 | `output.accepted = {e}` |\n| demo.reject | submit | `not ({g})` | 1 | `output.accepted = 0.0` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)

    def test_numeric_operations_and_nonfinite_are_conservative(self):
        fields={'input.position':{'id':'input.position','role':'input','presence':'required','domain':typed.parse('real[-4..4]')}}
        for e,d,expected in [('floor(abs(input.position))','integer[0..4]',True),('floor(input.position / 2)','integer[-2..2]',True),('floor(input.position * input.position)','integer[0..16]',True),('floor(input.position * 1e308)','integer',False),('floor(input.position / 0.0)','integer',False),('floor(input.position * 2.0 + 0.5)','integer[-8..8]',True)]:
            with self.subTest(e=e):self.assertEqual(numeric_proof(e,'true',d,fields),(expected,expected))
        fields['input.position']['presence']='optional'
        self.assertEqual(numeric_proof('floor(input.position)','true','integer[-4..4]',fields),(False,False))
        fields['input.position']['presence']='required';fields['input.position']['domain']=typed.parse('real[9007199254740993..9007199254740994]')
        self.assertEqual(numeric_proof('floor(input.position * 1.0)','true','integer[9007199254740993..9007199254740994]',fields),(False,False))

if __name__=='__main__':unittest.main()
