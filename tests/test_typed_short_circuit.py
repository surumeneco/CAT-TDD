"""A typed call's premise follows the actually evaluated logical prefix."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as ip
from test_typed_domain_rule import definition
import test_typed_domain_rule
from test_domain_rule_responsibility import front

I={'type':'integer'}
Q={'type':'rational'}

class TypedShortCircuit(unittest.TestCase):
    def test_boolean_premise_propagation(self):
        reciprocal={**definition('Recip',['n'],[I],Q,'rational(1,n)'),
                    'precondition':c.parse_expr_text('n!=0',['n'])}
        defs={'Recip':reciprocal}
        fields={name:{'role':'input','presence':'required','domain':I}
                for name in ('input.x','input.y')}
        good=['input.x!=0 and Recip(input.x)>0',
              'input.x==0 or Recip(input.x)>0',
              'not(input.x==0) and Recip(input.x)>0',
              'not(input.x!=0) or Recip(input.x)>0',
              'input.x>0 and (input.y==0 or Recip(input.y)>0)']
        bad=['Recip(input.x)>0 and input.x!=0',
             'input.x==0 and Recip(input.x)>0',
             'input.x!=0 or Recip(input.x)>0',
             'input.y!=0 and Recip(input.x)>0',
             '(input.x!=0 or input.y!=0) and Recip(input.x)>0']
        for engine in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for source in good:
                with self.subTest(engine=engine.__module__,source=source):
                    self.assertTrue(dr.prove_predicate(c.parse_expr_text(source),fields,defs,engine,c.inspect_expr))
            for source in bad:
                with self.subTest(engine=engine.__module__,source=source):
                    try: result=dr.prove_predicate(c.parse_expr_text(source),fields,defs,engine,c.inspect_expr)
                    except (dr.RuleError,c.Blocked): result=False
                    self.assertFalse(result)

    def test_typed_guard_uses_effective_operation_presence(self):
        for base,override,expected in (('optional','required',True),('required','optional',False),('required','absent',False),('required','undefined',False)):
            with self.subTest(base=base,override=override),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=test_typed_domain_rule.TypedDomainRule().source(root,'true','integer[-1..1]','boolean')
                rule.write_text(front('domain-rule','demo.domain')+"\n# Domain Rule\n## Definitions\n| ID | Parameters | Expression | Result Domain |\n| --- | --- | --- | --- |\n| Positive | n: integer | n>0 | boolean |\n",encoding='utf-8')
                pi.write_text(pi.read_text(encoding='utf-8').replace('input.value | receive | integer[-1..1] | required','input.value | receive | integer[-1..1] | '+base)+'\n## Operation presence\n| Operation | Field | Presence |\n| --- | --- | --- |\n| submit_op | input.value | '+override+' |\n',encoding='utf-8')
                h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
                tce.write_text(h+'| demo.accept | submit | `Positive(input.value)` | 1 | `output.accepted = true` |\n| demo.reject | submit | `not Positive(input.value)` | 1 | `output.accepted = false` |\n',encoding='utf-8')
                if not expected:
                    try:m=c.load(p,pi,tce,rule,allow_partial=True)
                    except c.Blocked:continue
                    self.assertNotEqual(m['status'],'confirmed')
                    continue
                m=c.load(p,pi,tce,rule,allow_partial=True)
                self.assertEqual(m['status'],'confirmed')
                for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                # Same Source but a nonrequired accepted cut cannot reuse the positive Model.
                pi.write_text(pi.read_text(encoding='utf-8').replace('| submit_op | input.value | required |','| submit_op | input.value | optional |'),encoding='utf-8')
                try:result=independent.validate(p,pi,tce,root/'Model.json',rule)
                except independent.Blocked:pass
                else:self.assertEqual(result['status'],'blocked')

    def test_source_guard_closure_and_model(self):
        for guard in ('input.value!=0 and Recip(input.value)>0','input.value==0 or Recip(input.value)>0'):
            with self.subTest(guard=guard),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=test_typed_domain_rule.TypedDomainRule().source(root,'true','integer[-1..1]','boolean')
                rule.write_text(front('domain-rule','demo.domain')+'''\n# Domain Rule\n## Definitions\n| ID | Parameters | Expression | Result Domain | Precondition |\n| --- | --- | --- | --- | --- |\n| Recip | n: integer | rational(1,n) | rational | n!=0 |\n''',encoding='utf-8')
                h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
                tce.write_text(h+f'| demo.accept | submit | `{guard}` | 1 | `output.accepted = true` |\n| demo.reject | submit | `not ({guard})` | 1 | `output.accepted = false` |\n',encoding='utf-8')
                m=c.load(p,pi,tce,rule,allow_partial=True)
                self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
                for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')

if __name__=='__main__':unittest.main()
