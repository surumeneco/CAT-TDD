"""J6: ordered sequence comprehension with lexical indices and predicate."""
import json
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction
import test_modulo_sequence_index as fixture_fields
import test_sequence_member_projection as fixture_source
from cat_compile_v2 import (parse_expr_text, inspect_expr, eval_expr, used_refs,
                           _bind_member_refs, _effect_totality_checks, Blocked,
                           load, render_model_markdown, selection_vectors, expand_cases)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed
S='input.request.vertices'
OTHER='input.request.other'
X=lambda source,index:f'record_get(sequence_at({source}, local.{index}), "x")'
PRED=f'not any_indices({OTHER}, "j", {X(S,"i")} == {X(OTHER,"j")})'
BODY=f'{{"index":local.i,"point":sequence_at({S}, local.i)}}'
EXPR=f'filter_map_indices({S}, "i", {PRED}, {BODY})'
DOMAIN='sequence<record<index:integer[0..],point:record<x:rational,z:rational>>>'

class FilterMapIndices(unittest.TestCase):
    def proof(self,text,expected,domain=DOMAIN):
        f=fixture_fields.ModuloSequenceIndex().fields();f['output.q']['domain']=typed.parse(domain)
        e=parse_expr_text(text);_bind_member_refs(e,f);self.assertEqual(inspect_expr(e,f,{}),'sequence')
        w={'target':'output.q','expr':e};r={'id':'test','source_artifact':'test','trigger':'test','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_order_indices_and_filter(self):
        e=self.proof(EXPR,True);self.assertEqual(used_refs(e,{}),{'input.request'})
        vertices=[{'x':Fraction(n),'z':Fraction(0)} for n in [3,2,4,2]];other=[{'x':Fraction(2),'z':Fraction(0)}]
        env={'input.request':{'vertices':vertices,'other':other}}
        self.assertEqual(eval_expr(e,env,{}),[{'index':0,'point':vertices[0]},{'index':2,'point':vertices[2]}])
        env['input.request']['vertices']=[];self.assertEqual(eval_expr(e,env,{}),[])
    def test_narrow_target_and_bad_body_rejected(self):
        self.proof(EXPR,False,DOMAIN.replace('integer[0..]','integer[0..0]'))
        self.proof(EXPR.replace(f'"point":sequence_at({S}',f'"point":sequence_at({OTHER}'),False)
        self.proof(EXPR.replace('"index":local.i','"index":-1'),False)
    def test_conditional_body_safety(self):
        body='rational(1,local.i)';d='sequence<rational>'
        e=self.proof(f'filter_map_indices({S}, "i", local.i != 0, {body})',True,d)
        self.assertEqual(eval_expr(e,{'input.request':{'vertices':[{}, {}, {}]}},{}),[Fraction(1),Fraction(1,2)])
        self.proof(f'filter_map_indices({S}, "i", true, {body})',False,d)
        self.proof(f'filter_map_indices({S}, "i", local.i != 0 or true, {body})',False,d)
    def test_bad_scope(self):
        f=fixture_fields.ModuloSequenceIndex().fields()
        for text in (EXPR.replace('"i"','"other"'),EXPR.replace('"j"','"i"'),EXPR.replace(PRED,'1'),EXPR.replace(BODY,'local.free')):
            with self.subTest(text=text),self.assertRaises(Blocked):
                e=parse_expr_text(text);_bind_member_refs(e,f);inspect_expr(e,f,{})
    def test_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | '+DOMAIN),encoding='utf-8')
            map_expr=f'filter_map_indices({S}, "i", true, {BODY})'
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',map_expr).replace('{"x":rational(0,1),"z":rational(0,1)}','[]'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                r=case['input']['input.request'];self.assertEqual(case['allowed'][0]['output']['output.accepted'],[{'index':i,'point':v} for i,v in enumerate(r['vertices'])])
            m['rules'][0]['allowed'][0]['write'][0]['expr']['args'][2]={'literal':False}
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')
if __name__=='__main__':unittest.main()
