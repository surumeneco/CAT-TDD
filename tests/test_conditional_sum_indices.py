"""J6: conditional exact finite sum, with predicate-scoped totality."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from cat_compile_v2 import (Blocked, parse_expr_text, inspect_expr, eval_expr,
                            used_refs, _bind_member_refs, _effect_totality_checks,
                            load, render_model_markdown, selection_vectors, expand_cases)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed
import test_modulo_sequence_index as fixture_fields
import test_sequence_member_projection as fixture_source

S='input.request.vertices'
OTHER='input.request.other'
Q=f'record_get(sequence_at({S}, local.i), "x")'

class ConditionalSumIndices(unittest.TestCase):
    def proof(self,predicate,body,expected,domain='rational',zero='rational(0,1)'):
        f=fixture_fields.ModuloSequenceIndex().fields();f['output.q']['domain']=typed.parse(domain)
        e=parse_expr_text(f'sum_indices({S}, "i", {zero}, {predicate}, {body})')
        _bind_member_refs(e,f);self.assertEqual(inspect_expr(e,f,{}),f['output.q']['domain']['type'])
        w={'target':'output.q','expr':e};r={'id':'test','source_artifact':'test','trigger':'test','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e

    def test_guarded_reciprocal_and_empty_selection(self):
        e=self.proof('local.i != 0','rational(1,local.i)',True)
        for n,total in ((0,Fraction(0)),(1,Fraction(0)),(4,Fraction(11,6))):
            with self.subTest(n=n):
                self.assertEqual(eval_expr(e,{'input.request':{'vertices':[{}]*n}},{}),total)
        self.proof('true','rational(1,local.i)',False)
        self.proof('local.i != 0 or true','rational(1,local.i)',False)

    def test_nested_predicate_and_external_refs(self):
        q2=f'record_get(sequence_at({OTHER}, local.j), "x")'
        e=self.proof(f'not any_indices({OTHER}, "j", {Q} == {q2})',Q,True)
        self.assertEqual(used_refs(e,{}),{'input.request'})
        env={'input.request':{'vertices':[{'x':Fraction(2)},{'x':Fraction(3)}], 'other':[{'x':Fraction(2)}]}}
        self.assertEqual(eval_expr(e,env,{}),Fraction(3))
        self.proof(f'record_get(sequence_at({OTHER}, local.i), "x") == rational(0,1)',Q,False)

    def test_integer_identity_and_narrow_output(self):
        e=self.proof('local.i > 0','local.i',True,'integer','0')
        self.assertEqual(eval_expr(e,{'input.request':{'vertices':[{}]*4}},{}),6)
        self.proof('local.i > 0','local.i',False,'integer[0..2]','0')

    def test_scope_and_type_fail_closed(self):
        f=fixture_fields.ModuloSequenceIndex().fields()
        for pred in ('1','local.free',f'any_indices({S}, "i", true)'):
            with self.subTest(pred=pred), self.assertRaises(Blocked):
                e=parse_expr_text(f'sum_indices({S}, "i", rational(0,1), {pred}, {Q})');_bind_member_refs(e,f);inspect_expr(e,f,{})

    def test_source_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            expr=f'sum_indices({S}, "i", rational(0,1), local.i != 0, rational(1,local.i))'
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',expr).replace('{"x":rational(0,1),"z":rational(0,1)}','rational(0,1)'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(expand_cases(m,selection_vectors(m))),2)
            m['rules'][0]['allowed'][0]['write'][0]['expr']['args'][3]={'literal':True}
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
