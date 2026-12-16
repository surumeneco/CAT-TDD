"""Only necessary facts on proved Guard paths cross into an Effect."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
import test_typed_semantic_rule as fixture
from test_typed_semantic_rule import definition
from catlib import typed_domain_rule as rules, independent_effect_proof as ip, semantic_types as types

SEQ = 'sequence<integer>'
BOTH = (c._typed_rule_symbolic, ip._typed_rule_symbolic)


class SequencePremise(unittest.TestCase):
    def check_read(self, guard, source, expected, defs, index=0):
        fields = {key: {'id': key, 'role': 'input', 'domain': types.parse(SEQ), 'presence': 'required'}
                  for key in ('input.x', 'input.y')}
        cond = c.parse_expr_text(guard)
        expr = c.parse_expr_text(f'sequence_at({source},{index})')
        for proof in BOTH:
            with self.subTest(guard=guard, source=source, index=index, proof=proof.__module__):
                self.assertTrue(rules.prove_predicate(cond, fields, defs, proof, c.inspect_expr))
                self.assertEqual(rules.prove_effect(expr, types.parse('integer'), fields, defs,
                                                   proof, c.inspect_expr, cond), expected)

    def test_direct_and_nested_same_call_only(self):
        defs = {'Rows': definition('Rows', ['x'], [SEQ], 'x', SEQ),
                'Selected': definition('Selected', ['x'], [SEQ],
                    'filter_map_indices(x,"i",sequence_at(x,local.i)>0,sequence_at(x,local.i))', SEQ),
                'Ready': definition('Ready', ['x'], [SEQ], 'length(Selected(x))>0'),
                'Alias': definition('Alias', ['x'], [SEQ], 'Selected(x)', SEQ)}
        for source in ('Rows(input.x)', 'Selected(input.x)'):
            self.check_read(f'length({source})>0', source, True, defs)
            self.check_read(f'length({source})>0', source, False, defs, 1)
            self.check_read(f'length({source})>1', source, True, defs, 1)
            self.check_read(f'length({source})>0', source.replace('.x', '.y'), False, defs)
        for guard, ok in [('Ready(input.x)', True), ('not Ready(input.x)', False),
                          ('length(Rows(input.x))>0', False), ('Ready(input.x) or Ready(input.y)', False),
                          ('not (length(Selected(input.x))<=0)', True),
                          ('(Ready(input.x) and Ready(input.y)) or length(Selected(input.x))==2', True)]:
            self.check_read(guard, 'Alias(input.x)', ok, defs)

    def test_existential_filter_and_fallback(self):
        defs = {'Pick': definition('Pick', ['x'], [SEQ],
                    'filter_map_indices(x,"i",local.i==0 and sequence_at(x,local.i)>0,sequence_at(x,local.i))', SEQ),
                'Choice': definition('Choice', ['x','y'], [SEQ,SEQ],
                    'sequence_concat(Pick(x),filter_map_indices(y,"i",length(Pick(x))==0,sequence_at(y,local.i)))', SEQ)}
        choice = 'Choice(input.x,input.y)'
        good = 'any_indices(input.x,"j",local.j==0 and sequence_at(input.x,local.j)>0)'
        for guard, ok in [(good, True), (good+' or length(input.y)>0', True),
                          (good.replace('==0', '==1'), False),
                          (good.replace('any_indices','all_indices'), False),
                          ('any_indices(input.x,"i",local.i==0) and any_indices(input.x,"i",sequence_at(input.x,local.i)>0)', False),
                          ('length(input.x)>0 and length(input.x)==length(input.y)', True),
                          ('length(input.x)>0 or length(input.y)>0', False)]:
            self.check_read(guard, choice, ok, defs)
        defs['Choice'] = definition('Choice',['x','y'],[SEQ,SEQ],
            'sequence_concat(Pick(x),filter_map_indices(y,"i",length(Pick(x))>0,sequence_at(y,local.i)))',SEQ)
        self.check_read('length(input.y)>0',choice,False,defs)

    def test_transitive_equal_lengths_and_output_type(self):
        defs = {'Rows': definition('Rows', ['x'], [SEQ], 'x', SEQ)}
        for test,expected in [('length(input.x)==length(input.y)',True),
                              ('length(input.x)>=length(input.y)',False)]:
            self.check_read('length(input.x)>0 and '+test,'Rows(input.y)',expected,defs)
        fields = {'input.x':{'role':'input','domain':types.parse(SEQ)}}
        for proof in BOTH:
            self.assertFalse(rules.prove_effect(c.parse_expr_text('sequence_at(Rows(input.x),0)'),
                types.parse('record<id:string>'),fields,defs,proof,c.inspect_expr,
                c.parse_expr_text('length(input.x)>0')))

    def test_source_to_models_and_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p,pi,tce,d = fixture.TypedSemanticRule().source(root, SEQ,'x: '+SEQ,
                'length(Rows(x))>0','Predicate(input.value)')
            d.write_text(d.read_text(encoding='utf-8')+f'| Rows | x: {SEQ} | `x` | {SEQ} |\n',encoding='utf-8')
            pi.write_text(pi.read_text(encoding='utf-8').replace('send | boolean','send | integer'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('= true`','= sequence_at(Rows(input.value),0)`')
                           .replace('= false`','= 0`'),encoding='utf-8')
            model = c.load(p,pi,tce,d)
            work = {'id':'demo.sequence','scope':{'process_ids':['demo.process']},'compilation':
                    {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json'
            wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name
                c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,d)['status'],'passed')
            v=c.selection_vectors(model)
            self.assertEqual(len(c.expand_cases(model,v)),2)
            mb,vb=json.dumps(model).encode(),json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
            tce.write_text(tce.read_text(encoding='utf-8').replace('input.value),0','input.value),1'),encoding='utf-8')
            self.assertNotEqual(independent.validate(p,pi,tce,out,d)["status"],"passed")
            self.assertNotEqual(cat_flow.conformance_work(wp,work,"process-closure")["status"],"passed")
