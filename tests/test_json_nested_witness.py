"""Nested raw JSON calls need legal concrete witnesses, not a new proof partition."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import logical_guard
import test_typed_semantic_rule as fixture


class JSONNestedWitness(unittest.TestCase):
    def test_nested_shape_source_closure_and_selection(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            expr='(json_keys_equal(x,["path"]) and json_member_kind_is(x,"path","string")) or (json_keys_equal(x,["id"]) and json_member_kind_is(x,"id","string"))'
            source='record_get(input.value,"image")'
            guard=f'is_present(input.value) and json_member_kind_is(input.value,"image","object") and Predicate({source})'
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'json','x: json',expr,guard)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.value | receive | json | required','input.value | receive | json | optional'),encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(model['coverage_claim'],'closed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                dest=root/name;c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')
            self.assertEqual(len(c.expand_cases(model,c.selection_vectors(model))),2)
            defs={d['id']:d for d in model['definitions']};pred=c.parse_expr_text(guard)
            for v,w in [(None,False),({},False),({'image':{'path':'a'}},True),({'image':{'id':'a'}},True),({'image':{'path':'a','id':'b'}},False),({'image':{'id':None}},False),({'image':{'id':'a','extra':False}},False),({'image':[]},False)]:
                self.assertEqual(c.eval_expr(pred,{'input.value':v},defs),w)

    def test_witness_candidates_follow_nested_call_arguments(self):
        defs={
            'Inner':fixture.definition('Inner',['x'],['json'],'json_keys_equal(x,["id"]) and json_member_kind_is(x,"id","string")'),
            'Outer':fixture.definition('Outer',['x'],['json'],'json_member_kind_is(x,"inner","object") and Inner(record_get(x,"inner"))')}
        guard=c.parse_expr_text('json_member_kind_is(input.x,"outer","object") and Outer(record_get(input.x,"outer"))')
        self.assertTrue(any(c.eval_expr(guard,{'input.x':v},defs) for v in logical_guard.candidates({'type':'json','root':'value'},[guard],defs)))
