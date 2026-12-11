"""A short-circuit prefix must prove a partial typed invocation in a quantified Guard."""
import json
import tempfile
import unittest
from pathlib import Path
import test_ascii_lexical_rule as lexical
from test_ascii_lexical_rule import regex
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from catlib import semantic_types as types

class GuardedTypedMemberCall(unittest.TestCase):
    def definitions(self):
        valid={'id':'Valid','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text(regex('x'),['x']),'result_domain':types.parse('boolean')}
        val={'id':'Value','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text('ascii_lower(x)',['x']),'result_domain':types.parse('string'),'precondition':valid['body']}
        return {'Valid':valid,'Value':val}

    def test_guard_prefix_quantified_and_direct(self):
        fields={k:{'role':'input','presence':'required','domain':types.parse(d)} for k,d in [('input.raw','record<id:string,other:string>'),('input.rows','sequence<record<id:string>>')]}
        defs=self.definitions()
        pred='Valid(input.raw.id)'
        match='any_indices(input.rows, "i", record_get(sequence_at(input.rows, local.i), "id") == Value(input.raw.id))'
        def ast(text):
            e=c.parse_expr_text(text);c._bind_member_refs(e,fields);return e
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            for text in (f'{pred} and {match}',f'(true and {pred}) and {match}',f'{pred} and not ({match})',f'{pred} and Value(record_get(input.raw,"id")) == "abc"'):
                with self.subTest(text=text):self.assertTrue(dr.prove_predicate(ast(text),fields,defs,symbolic,c.inspect_expr))
            for text in (match,f'{match} and {pred}',f'{pred} or {match}',f'not {pred} and {match}',f'Valid(input.raw.other) and {match}',f'({pred} or Valid(input.raw.other)) and {match}'):
                with self.subTest(text=text),self.assertRaises((dr.RuleError,c.Blocked)):dr.prove_predicate(ast(text),fields,defs,symbolic,c.inspect_expr)

    def test_quantified_source_gate_models_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=lexical.AsciiLexicalRule().source(root)
            pi.write_text(pi.read_text(encoding='utf8').replace('input.raw | receive | string','input.raw | receive | record<id:string,other:string>').replace('| output.accepted | send | string | required |','| input.rows | receive | sequence<record<id:string>> | required |\n| output.accepted | send | string | required |'),encoding='utf8')
            prefix='Valid(input.raw.id)'
            match='any_indices(input.rows, "i", record_get(sequence_at(input.rows, local.i), "id") == Value(input.raw.id))'
            text=tce.read_text(encoding='utf8').split('| demo.accept |')[0]
            text+=f'| demo.accept | submit | `{prefix} and {match}` | 1 | `output.accepted = "found"` |\n'
            text+=f'| demo.not_found | submit | `{prefix} and not ({match})` | 1 | `output.accepted = "not_found"` |\n'
            text+=f'| demo.reject | submit | `not {prefix}` | 1 | `output.accepted = "invalid"` |\n'
            tce.write_text(text,encoding='utf8')
            model=c.load(p,pi,tce,d)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            vectors=c.selection_vectors(model);self.assertEqual(len(vectors['cases']),3)
            for case in c.expand_cases(model,vectors):
                raw=case['input']['input.raw']['id'];rows=case['input']['input.rows']
                valid=c.eval_expr(c.parse_expr_text(regex('input.id')),{'input.id':raw},{})
                expected=('found' if any(row['id']==raw.lower() for row in rows) else 'not_found') if valid else 'invalid'
                self.assertEqual(case['allowed'][0]['output']['output.accepted'],expected)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
