"""Existing JSON kind predicates compose with bounded array projections."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture


class JSONValueComposition(unittest.TestCase):
    def test_array_kind_and_projection(self):
        at='sequence_at(xs,local.i)'
        kind=f'json_kind_is({at},"string")'
        defs={
            'AllStrings':definition('AllStrings',['xs'],['sequence<json>'],f'all_indices(xs,"i",{kind})'),
            'Strings':definition('Strings',['xs'],['sequence<json>'],f'filter_map_indices(xs,"i",{kind},{at})','sequence<string>'),
        }
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,symbolic,c.inspect_expr),set(defs))
        for values in ([],['a','a','😀'],[None,False,1,{},[],'a','a','\ud800']):
            self.assertEqual(dr.evaluate('AllStrings',[values],defs,c.eval_expr),all(type(x) is str for x in values))
            self.assertEqual(dr.evaluate('Strings',[values],defs,c.eval_expr),[x for x in values if type(x) is str])

    def test_kind_does_not_prove_other_coordinates_or_wrong_domains(self):
        at='sequence_at(xs,local.i)'
        kind=f'json_kind_is({at},"string")'
        bad=[
            (f'filter_map_indices(xs,"i",not ({kind}),{at})','sequence<string>'),
            (f'filter_map_indices(xs,"i",({kind}) or true,{at})','sequence<string>'),
            (f'filter_map_indices(xs,"i",{kind},sequence_at(ys,local.i))','sequence<string>'),
            (f'filter_map_indices(xs,"i",{kind},sequence_at(xs,local.i+1))','sequence<string>'),
            (f'filter_map_indices(xs,"i",json_kind_is({at},"number"),{at})','sequence<integer>'),
            ('json_kind_is(sequence_at(xs,0),"string")','boolean'),
        ]
        for expr,result in bad:
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(expr=expr,symbolic=symbolic),self.assertRaises((dr.RuleError,c.Blocked)):
                    dr.verify_definitions({'Bad':definition('Bad',['xs','ys'],['sequence<json>','sequence<json>'],expr,result)},symbolic,c.inspect_expr)

    def test_raw_array_source_closure_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);at='sequence_at(xs,local.i)';kind=f'json_kind_is({at},"string")'
            source='record_get(input.value,"items")'
            guard=f'is_present(input.value) and json_member_kind_is(input.value,"items","array") and Predicate({source})'
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'json','xs: sequence<json>',f'all_indices(xs,"i",{kind})',guard)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.value | receive | json | required','input.value | receive | json | optional').replace('output.accepted | send | boolean','output.accepted | send | sequence<string>'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true',f'output.accepted = Strings({source})').replace('output.accepted = false','output.accepted = []'),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8')+f'| Strings | xs: sequence<json> | `filter_map_indices(xs,"i",{kind},{at})` | sequence<string> |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            cases=c.expand_cases(model,c.selection_vectors(model))
            self.assertEqual(len(cases),2)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                dest=root/name;c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')
            defs={d['id']:d for d in model['definitions']}
            pred=c.parse_expr_text(guard)
            for items in ([],['b','a','b','😀','\ud800'],[1],['a',False],[None],{},None):
                env={'input.value':{'items':items}}
                good=type(items) is list and all(type(x) is str for x in items)
                self.assertEqual(c.eval_expr(pred,env,defs),good)
                if good:self.assertEqual(c.eval_expr(c.parse_expr_text(f'Strings({source})'),env,defs),items)
