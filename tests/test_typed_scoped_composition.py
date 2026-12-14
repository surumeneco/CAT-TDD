"""Pointwise typed calls compose without sharing local-dependent proof coordinates."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as ip, semantic_types as types
from test_typed_domain_rule import definition
import test_typed_domain_rule
from test_domain_rule_responsibility import front

I={'type':'integer'}
B={'type':'boolean'}
Q={'type':'rational'}
SEQ=types.parse('sequence<integer>')

class TypedScopedComposition(unittest.TestCase):
    def definitions(self):
        return {'Twice':definition('Twice',['x'],[I],I,'x+x'),
                'Positive':definition('Positive',['x'],[I],B,'x>0'),
                'At':{**definition('At',['xs','i'],[SEQ,I],I,'sequence_at(xs,i)'),
                      'precondition':c.parse_expr_text('i>=0 and i<length(xs)',['xs','i'])},
                'Recip':{**definition('Recip',['n'],[I],Q,'rational(1,n)'),
                         'precondition':c.parse_expr_text('n!=0',['n'])},
                'Copy':definition('Copy',['xs'],[SEQ],SEQ,'xs')}

    def test_composition_under_iteration(self):
        base=self.definitions()
        good=[('sum_indices(xs,"i",0,Twice(At(xs,local.i))+1)',I),
              ('all_indices(xs,"i",Positive(Twice(At(xs,local.i))))',B),
              ('filter_map_indices(xs,"i",Positive(At(xs,local.i)),Twice(At(xs,local.i))+1)',SEQ),
              ('all_indices(xs,"i",local.i==0 or Recip(local.i)>0)',B),
              ('sum_indices(Copy(xs),"i",0,Twice(sequence_at(Copy(xs),local.i))+1)',I),
              ('Twice(sum_indices(xs,"i",0,At(xs,local.i)))',I)]
        bad=[('sum_indices(xs,"i",0,Twice(At(xs,local.i+1))+1)',I),
             ('sum_indices(xs,"i",0,Twice(At(ys,local.i))+1)',I),
             ('all_indices(xs,"i",Recip(local.i)>0 or local.i==0)',B),
             ('all_indices(xs,"i",local.i!=0 or Recip(local.i)>0)',B),
             ('sum_indices(xs,"i",0,Twice(At(xs,local.j)))',I),
             ('sum_indices(xs,"i",rational(0,1),Recip(Twice(At(xs,local.i))))',Q)]
        for engine in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for source,result in good:
                with self.subTest(engine=engine.__module__,source=source):
                    ds={**base,'Example':definition('Example',['xs','ys'],[SEQ,SEQ],result,source)}
                    self.assertEqual(dr.verify_definitions(ds,engine,c.inspect_expr),set(ds))
            for source,result in bad:
                with self.subTest(engine=engine.__module__,source=source):
                    ds={**base,'Example':definition('Example',['xs','ys'],[SEQ,SEQ],result,source)}
                    with self.assertRaises((dr.RuleError,c.Blocked,types.DomainError)):
                        dr.verify_definitions(ds,engine,c.inspect_expr)

    def test_formal_source_preserves_local_call_ast(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=test_typed_domain_rule.TypedDomainRule().source(root,'Map(input.value)','sequence<integer>','sequence<integer>')
            rule.write_text(front('domain-rule','demo.domain')+'''
# Domain Rule
## Definitions
| ID | Parameters | Expression | Result Domain | Precondition |
| --- | --- | --- | --- | --- |
| At | xs: sequence<integer>, i: integer | sequence_at(xs,i) | integer | i>=0 and i<length(xs) |
| Twice | x: integer | x+x | integer | — |
| Map | xs: sequence<integer> | filter_map_indices(xs,"i",At(xs,local.i)>0,Twice(At(xs,local.i))+1) | sequence<integer> | — |
''',encoding='utf-8')
            m=c.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
            d={x['id']:x for x in m['definitions']}
            self.assertEqual(c.eval_expr(c.parse_expr_text('Map(input.value)'),{'input.value':[-2,1,4,0,2]},d),[3,9,5])
            self.assertEqual(c.eval_expr(c.parse_expr_text('Map(input.value)'),{'input.value':[]},d),[])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            self.assertNotIn('__cat_rule_proof_',c.render_model_markdown(m))
            self.assertNotIn('__cat_rule_proof_',json.dumps(m))
            original=rule.read_text(encoding='utf-8');rule.write_text(original.replace('Twice(At(xs,local.i))+1','Twice(At(xs,local.i+1))+1'),encoding='utf-8')
            try:result=independent.validate(p,pi,tce,root/'Model.json',rule)
            except c.Blocked:pass
            else:self.assertEqual(result['status'],'blocked')

if __name__=='__main__':unittest.main()
