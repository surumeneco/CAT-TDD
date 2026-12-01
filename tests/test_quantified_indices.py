"""J6: finite universal/existential predicates over lexically bound indices."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
import test_modulo_sequence_index as fixture_fields
import test_sequence_member_projection as fixture_source
from cat_compile_v2 import (parse_expr_text, inspect_expr, eval_expr, used_refs,
                           _bind_member_refs, _effect_totality_checks, Blocked,
                           load, render_model_markdown, selection_vectors, expand_cases)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed

S='input.request.vertices'
X=lambda i:f'record_get(sequence_at({S}, local.{i}), "x")'
ALL=f'all_indices({S}, "i", {X("i")} >= rational(0,1))'
ANY=f'any_indices({S}, "i", {X("i")} < rational(0,1))'
DISTINCT=f'all_indices({S}, "i", all_indices({S}, "j", local.i == local.j or {X("i")} != {X("j")}))'

class QuantifiedIndices(unittest.TestCase):
    def fields(self):
        f=fixture_fields.ModuloSequenceIndex().fields()
        f['output.q']['domain']=typed.parse('boolean')
        return f

    def proof(self,text,expected=True,fields=None,guard='true'):
        f=fields or self.fields()
        e=parse_expr_text(text);g=parse_expr_text(guard)
        _bind_member_refs(e,f);_bind_member_refs(g,f)
        self.assertEqual(inspect_expr(e,f,{}),'boolean')
        w={'target':'output.q','expr':e}
        r={'id':'test','source_artifact':'test','trigger':'test','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e

    def env(self,values):
        return {'input.request':{'vertices':[{'x':Fraction(v),'z':Fraction(0)} for v in values]}}

    def test_universal_existential_empty_and_nonempty(self):
        all_expr=self.proof(ALL);any_expr=self.proof(ANY)
        self.assertEqual(used_refs(all_expr,{}),{'input.request'})
        for values,expected in [([],True),([0,1],True),([1,-1],False)]:
            self.assertIs(eval_expr(all_expr,self.env(values),{}),expected)
            self.assertIs(eval_expr(any_expr,self.env(values),{}),not expected)

    def test_pairwise_nested_scope(self):
        e=self.proof(DISTINCT)
        self.assertEqual(used_refs(e,{}),{'input.request'})
        for values,expected in [([],True),([1],True),([1,2,3],True),([1,2,1],False)]:
            self.assertIs(eval_expr(e,self.env(values),{}),expected)

    def test_unproved_body_and_wrong_sequence(self):
        self.proof(ALL.replace(f'sequence_at({S}, local.i)','sequence_at(input.request.other, local.i)'),False)
        # Non-cyclic arbitrary arithmetic indices are not admitted by the current type fragment.
        f=self.fields();e=parse_expr_text(ALL.replace('local.i)', 'local.i + 1)'));_bind_member_refs(e,f)
        with self.assertRaises(Blocked):inspect_expr(e,f,{})
        self.proof(ALL.replace(X('i'),f'({X("i")} / rational(local.i,1))'),False)
        self.proof(ALL.replace(X('i'),f'({X("i")} / rational(0,1))'),False)

    def test_scope_errors(self):
        f=self.fields()
        for text in (ALL.replace('"i"','"j"'),ALL.replace(X('i'),'local.free'),DISTINCT.replace('"j"','"i"'),ALL.replace('"i"','"bad.name"'),ALL.replace(' >= rational(0,1)','')):
            with self.subTest(text=text), self.assertRaises(Blocked):
                e=parse_expr_text(text);_bind_member_refs(e,f);inspect_expr(e,f,{})
        f['local.i']={'role':'state','domain':typed.parse('integer')}
        with self.assertRaises(Blocked):inspect_expr(parse_expr_text(ALL),f,{})

    def test_content_dependent_guard_proved_by_logic_not_length_witnesses(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | boolean'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+f'| demo.accept | submit | `{ALL}` | 1 | `output.accepted = true` |\n| demo.reject | submit | `not {ALL}` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(m['coverage_checks']['submit']['proof_method'],'total-predicate-logic/v1')
            self.assertEqual(m['status'],'confirmed')
            out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m))
            self.assertEqual(len(cases),2)
            self.assertEqual({case['allowed'][0]['output']['output.accepted'] for case in cases},{True,False})
            self.assertIs(eval_expr(parse_expr_text(ALL), {'input.request.vertices':[{'x':Fraction(1)}]},{}),True)
            self.assertIs(eval_expr(parse_expr_text(ALL), {'input.request.vertices':[{'x':Fraction(-1)}]},{}),False)

    def test_source_model_vectors_and_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | record<x:rational,z:rational>','output.accepted | send | boolean'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)',DISTINCT).replace('{"x":rational(0,1),"z":rational(0,1)}', 'true'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:self.assertIs(case['allowed'][0]['output']['output.accepted'],True)
            m['rules'][0]['allowed'][0]['write'][0]['expr']['op']='any-indices'
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
