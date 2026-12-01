"""J6: exact finite sums with a lexical index and total body."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
import test_modulo_sequence_index as modulo_fixture
import test_sequence_member_projection as sequence_fixture
from cat_compile_v2 import (parse_expr_text, inspect_expr, eval_expr, used_refs,
                           _bind_member_refs, _effect_totality_checks, Blocked,
                           load, render_model_markdown, selection_vectors, expand_cases)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed


S='input.request.vertices'
X=f'record_get(sequence_at({S}, local.i), "x")'
Z=f'record_get(sequence_at({S}, (local.i + 1) % length({S})), "z")'
SUM=f'sum_indices({S}, "i", rational(0,1), {X} * {Z})'

class SumIndices(unittest.TestCase):
    def proof(self,text,expected,fields=None):
        fields=fields or modulo_fixture.ModuloSequenceIndex().fields()
        expr=parse_expr_text(text);_bind_member_refs(expr,fields)
        self.assertEqual(inspect_expr(expr,fields,{}),fields['output.q']['domain']['type'])
        self.assertEqual(used_refs(expr,{}),{'input.request'})
        write={'target':'output.q','expr':expr}
        rule={'id':'test','source_artifact':'test','trigger':'test','when':{'literal':True},'allowed':[{'write':[write]}]}
        self.assertEqual(next(iter(_effect_totality_checks([rule],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(rule,write,fields,{}, {'input.request':'required'}),expected)
        return expr

    def test_exact_cyclic_sum_and_empty_identity(self):
        expr=self.proof(SUM,True)
        for vertices,expected in [([],Fraction(0)),([{'x':Fraction(2,3),'z':Fraction(3,5)}],Fraction(2,5)),([{'x':Fraction(1,3),'z':Fraction(2,7)},{'x':Fraction(5,11),'z':Fraction(3,13)}],Fraction(1,13)+Fraction(10,77))]:
            value=eval_expr(expr,{'input.request':{'vertices':vertices}}, {})
            self.assertEqual(value,expected);self.assertIs(type(value),Fraction)

    def test_unsafe_body_and_narrow_range(self):
        self.proof(SUM.replace(f'sequence_at({S}, local.i)', 'sequence_at(input.request.other, local.i)'),False)
        self.proof(SUM.replace(X, f'({X} / rational(local.i,1))'),False)
        fields=modulo_fixture.ModuloSequenceIndex().fields();fields['output.q']['domain']=typed.parse('integer[0..5]')
        self.proof(f'sum_indices({S}, "i", 0, local.i)',False,fields)

    def test_invalid_scope_or_identity(self):
        fields=modulo_fixture.ModuloSequenceIndex().fields()
        for text in (SUM.replace('"i"','"j"'),SUM.replace('rational(0,1)','rational(1,1)'),SUM.replace('rational(0,1)','0'),SUM.replace(X,'local.free'), SUM.replace('"i"','"bad.name"')):
            with self.subTest(text=text), self.assertRaises(Blocked):
                e=parse_expr_text(text);_bind_member_refs(e,fields);inspect_expr(e,fields,{})
        with self.assertRaises(Blocked):inspect_expr(parse_expr_text('local.i'),fields,{})

    def test_integer_sum_and_free_reference_collision(self):
        f=modulo_fixture.ModuloSequenceIndex().fields()
        f['output.q']['domain']=typed.parse('integer')
        e=self.proof(f'sum_indices({S}, "i", 0, local.i * 2)',True,f)
        self.assertEqual(eval_expr(e,{'input.request':{'vertices':[{}, {}, {}]}},{}),6)
        self.assertEqual(eval_expr(e,{'input.request':{'vertices':[]}},{}),0)
        f['local.i']={'role':'state','domain':typed.parse('integer')}
        with self.assertRaises(Blocked):inspect_expr(e,f,{})

    def test_exact_sum_composes_with_division(self):
        e=self.proof(f'{SUM} / 2',True)
        vertices=[{'x':Fraction(2,3),'z':Fraction(3,5)}]
        self.assertEqual(eval_expr(e,{'input.request':{'vertices':vertices}},{}),Fraction(1,5))

    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=sequence_fixture.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',SUM).replace('{"x":rational(0,1),"z":rational(0,1)}', 'rational(0,1)'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:self.assertEqual(case['allowed'][0]['output']['output.accepted']['$cat_value'],'rational')
            m['rules'][0]['allowed'][0]['write'][0]['expr']['args'][1]['literal']='other'
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
