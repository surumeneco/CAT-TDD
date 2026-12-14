"""Length comparisons and typed predicate conjunctions retain their exact coordinates."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from test_ascii_lexical_rule import AsciiLexicalRule
from catlib import logical_guard as lg, semantic_types as types, typed_domain_rule as dr, independent_effect_proof as proof


class TypedLengthGuard(unittest.TestCase):
    def source(self, root, body='length(p) >= 3 and any_indices(p,"i",sequence_at(p,local.i)>0)'):
        p,pi,tce,d=AsciiLexicalRule().source(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.raw | receive | string','input.raw | receive | record<values:sequence<integer>,other:sequence<integer>>'),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        rules=['length(record_get(input.raw,"values")) < 3',
               'Good(record_get(input.raw,"values"))',
               'length(record_get(input.raw,"values")) >= 3 and not Good(record_get(input.raw,"values"))']
        tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = "{i}"` |\n' for i,g in enumerate(rules)),encoding='utf-8')
        d.write_text(d.read_text(encoding='utf-8').split('| Valid |')[0]+f'| Good | p: sequence<integer> | `{body}` | boolean | — |\n',encoding='utf-8')
        return p,pi,tce,d

    def test_source_gate_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=self.source(root)
            m=c.load(p,pi,tce,d)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),3)
            for case in cases:
                v=case['input']['input.raw']['values'];expected='0' if len(v)<3 else '1' if any(x>0 for x in v) else '2'
                self.assertEqual(case['allowed'][0]['output']['output.accepted'],expected)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')

    def test_no_cross_coordinate_or_disjunctive_inference(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for disjunction in (False,True):
                p,pi,tce,d=self.source(root,body='length(p) >= 3 or any_indices(p,"i",sequence_at(p,local.i)>0)' if disjunction else 'length(p) >= 3 and any_indices(p,"i",sequence_at(p,local.i)>0)')
                if not disjunction:
                    text=tce.read_text(encoding='utf-8');tce.write_text(text.replace('Good(record_get(input.raw,"values"))','Good(record_get(input.raw,"other"))'),encoding='utf-8')
                m=c.load(p,pi,tce,d,allow_partial=True,allow_draft=True)
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')

    def test_unbounded_length_profile_and_unproved_call(self):
        fields={'input.a':{'role':'input','presence':'required','domain':types.parse('sequence<integer>')},
                'input.b':{'role':'input','presence':'required','domain':types.parse('sequence<integer>')}}
        expressions=['length(input.a) < 3','3 <= length(input.a)','length(input.a) == 1000000000000',
                     'length(input.a) >= 0','Good(input.a)','Good(input.b)']
        atoms={json.dumps(c.parse_expr_text(expr),sort_keys=True,separators=(',',':')):i for i,expr in enumerate(expressions)}
        definition={'id':'Good','params':['p'],'param_domains':[types.parse('sequence<integer>')],
                    'body':c.parse_expr_text('length(p) >= 3 and any_indices(p,"i",sequence_at(p,local.i)>0)',['p']),
                    'result_domain':types.parse('boolean')}
        for symbolic,plain in ((c._typed_rule_symbolic,c._total_index_predicate),(proof._typed_rule_symbolic,proof._index_predicate)):
            for variant in (definition,{**definition,'precondition':c.parse_expr_text('length(p)>0',['p'])}):
                defs={'Good':variant}
                def total(expr,scope,guard):
                    try:return dr.prove_predicate(expr,scope,defs,symbolic,c.inspect_expr) if dr.has_call(expr,defs) else plain(expr,scope,guard)
                    except (ValueError,c.Blocked,TypeError,KeyError):return False
                profiles=lg._length_atom_profiles(atoms,fields,defs,total)
                self.assertEqual(profiles[0],([0,1,2,3],{(True,False,False,True),(False,True,False,True),(False,True,True,True)}))
                self.assertFalse(any(5 in indices for indices,_ in profiles))
                if 'precondition' in variant:self.assertEqual(len(profiles),1)
                else:
                    self.assertEqual(len(profiles),2)
                    self.assertIn((False,True,False,False,True),profiles[1][1])
                    self.assertNotIn((True,True,False,False,True),profiles[1][1])
                    self.assertIn((True,False,True,True,True),profiles[1][1])
