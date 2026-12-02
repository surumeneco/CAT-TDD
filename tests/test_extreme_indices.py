"""J6: exact nonempty indexed extrema."""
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
X=f'record_get(sequence_at({S}, local.i), "x")'
MIN=f'min_indices({S}, "i", {X})'
MAX=f'max_indices({S}, "i", {X})'
NONEMPTY=f'length({S}) > 0'

class ExtremeIndices(unittest.TestCase):
    def proof(self,expression,expected,guard=NONEMPTY,domain='rational'):
        f=fixture_fields.ModuloSequenceIndex().fields();f['output.q']['domain']=typed.parse(domain)
        e=parse_expr_text(expression);g=parse_expr_text(guard);_bind_member_refs(e,f);_bind_member_refs(g,f)
        inspect_expr(e,f,{})
        w={'target':'output.q','expr':e};r={'id':'test','source_artifact':'test','trigger':'test','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_extremes_exact(self):
        vals=[Fraction(9007199254740993,2),Fraction(9007199254740992,2),Fraction(-1,7)]
        env={'input.request':{'vertices':[{'x':x,'z':Fraction(0)} for x in vals]}}
        for expr,expected in [(MIN,min(vals)),(MAX,max(vals))]:
            e=self.proof(expr,True);self.assertEqual(used_refs(e,{}),{'input.request'});self.assertEqual(eval_expr(e,env,{}),expected)
            with self.assertRaises(Blocked):eval_expr(e,{'input.request':{'vertices':[]}}, {})
    def test_empty_or_wrong_bound_rejected(self):
        for guard in ('true','length(input.request.other)>0',NONEMPTY+' or true'):
            self.proof(MIN,False,guard)
        self.proof(MIN.replace(f'sequence_at({S},', 'sequence_at(input.request.other,'),False)
        self.proof(MIN.replace(X,f'({X} / rational(local.i,1))'),False)
    def test_integer_and_narrow_target(self):
        expr=f'max_indices({S}, "i", local.i)'
        self.proof(expr,True,domain='integer')
        self.proof(expr,False,domain='integer[0..2]')
    def test_invalid_scope_and_type(self):
        f=fixture_fields.ModuloSequenceIndex().fields()
        for expr in (MIN.replace('"i"','"j"'),MIN.replace(X,'true'),MIN.replace(X,'1.5'),MIN.replace(X,'local.free')):
            with self.subTest(expr=expr), self.assertRaises(Blocked):
                e=parse_expr_text(expr);_bind_member_refs(e,f);inspect_expr(e,f,{})
    def test_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',MIN).replace('{"x":rational(0,1),"z":rational(0,1)}','rational(0,1)'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(expand_cases(m,selection_vectors(m))),2)
            m['rules'][0]['allowed'][0]['write'][0]['expr']['op']='max-indices'
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')
    def test_nested_exact_extrema_distinct_sequences(self):
        other='input.request.other'
        y=f'record_get(sequence_at({other},local.j),"x")'
        dx=f'({X} - {y})'
        inner=f'min_indices({other},"j",{dx} * {dx})'
        pair=f'min_indices({S},"i",{inner})'
        both=f'{NONEMPTY} and length({other}) > 0'
        expr=self.proof(pair,True,both)
        env={'input.request':{'vertices':[{'x':Fraction(v)} for v in (0,4,9)],
                              'other':[{'x':Fraction(v)} for v in (2,10)]}}
        self.assertEqual(used_refs(expr,{}),{'input.request'})
        self.assertEqual(eval_expr(expr,env,{}),Fraction(1))
        for guard in (NONEMPTY, f'length({other}) > 0', f'{NONEMPTY} or length({other}) > 0'):
            self.proof(pair,False,guard)
        # Even an outer nonempty sequence cannot prove an unrelated inner source.
        self.proof(pair.replace(f'sequence_at({other},local.j)',f'sequence_at({S},local.j)'),False,both)
        for invalid in (pair.replace('"j"','"i"'),pair.replace('local.j','local.free')):
            f=fixture_fields.ModuloSequenceIndex().fields()
            e=parse_expr_text(invalid);_bind_member_refs(e,f)
            with self.assertRaises(Blocked):inspect_expr(e,f,{})
        # An empty outer sum is total, and a nested same-source extremum is
        # nonempty precisely on the outer iterations that actually execute.
        total=f'sum_indices({S},"i",rational(0,1),min_indices({S},"j",{X}+record_get(sequence_at({S},local.j),"x")))'
        expr=self.proof(total,True,'true')
        self.assertEqual(eval_expr(expr,{'input.request':{'vertices':[]}},{}),Fraction(0))
        self.assertEqual(eval_expr(expr,env,{}),Fraction(13))

    def test_nested_extrema_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | rational'),encoding='utf-8')
            dx=f'({X} - record_get(sequence_at({S},local.j),"x"))'
            expr=f'max_indices({S},"i",max_indices({S},"j",{dx}*{dx}))'
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',expr).replace('{"x":rational(0,1),"z":rational(0,1)}','rational(0,1)'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(expand_cases(m,selection_vectors(m))),2)

if __name__=='__main__':unittest.main()
