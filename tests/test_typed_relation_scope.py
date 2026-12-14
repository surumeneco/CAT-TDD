"""Result predicates use the same source-bound typed invocation semantics."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import independent_effect_proof as ip, semantic_types as types
import test_typed_domain_rule as fixtures
from test_domain_rule_responsibility import front

class TypedRelationScope(unittest.TestCase):
    def source(self,root,predicate,carrier='integer[0..1]',target='integer[0..1]',guard='input.value!=0',base='required',override='required'):
        p,pi,tce,rule=fixtures.TypedDomainRule().source(root,'0','integer[-1..1]',target)
        rule.write_text(front('domain-rule','demo.domain')+'''\n# Domain Rule\n## Definitions\n| ID | Parameters | Expression | Result Domain | Precondition |\n| --- | --- | --- | --- | --- |\n| Recip | n: integer | rational(1,n) | rational | n!=0 |\n| Allowed | n: integer | n>=0 | boolean | — |\n| Build | n: integer | [0,1] | sequence<integer> | — |\n''',encoding='utf-8')
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.value | receive | integer[-1..1] | required','input.value | receive | integer[-1..1] | '+base)+'\n## Operation presence\n| Operation | Field | Presence |\n| --- | --- | --- |\n| submit_op | input.value | '+override+' |\n',encoding='utf-8')
        h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        rel=f'result_where("{carrier}", "r", {predicate})'
        tce.write_text(h+f'| demo.accept | submit | `{guard}` | 1 | `output.accepted = {rel}` |\n'+('' if guard=='true' else f'| demo.reject | submit | `not ({guard})` | 1 | `output.accepted = 0` |\n'),encoding='utf-8')
        return p,pi,tce,rule

    def check(self,paths):
        p,pi,tce,rule=paths;root=p.parent
        m=c.load(p,pi,tce,rule,allow_partial=True)
        self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
        work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
        wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
        self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
        for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
            out=root/name;out.write_text(body,encoding='utf-8')
            self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
        return m

    def test_guard_and_operation_scope(self):
        for base,override in [('required','required'),('optional','required')]:
            with self.subTest(base=base),tempfile.TemporaryDirectory() as td:
                paths=self.source(Path(td),'Recip(input.value)>0 or local.r==0',base=base,override=override)
                m=self.check(paths);defs={d['id']:d for d in m['definitions']}
                expr=m['rules'][0]['allowed'][0]['write'][0]['expr']
                self.assertEqual(c.result_values(expr,{'input.value':1},defs),[0,1])
                self.assertEqual(c.result_values(expr,{'input.value':-1},defs),[0])

    def test_record_carrier_and_nested_binder(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);carrier='record<kind:enum{a,b},n:integer[0..1]>'
            paths=self.source(root,'Allowed(record_get(local.r,"n")) and record_get(local.r,"n")==0',carrier,carrier,'true')
            m=self.check(paths);defs={d['id']:d for d in m['definitions']}
            expr=m['rules'][0]['allowed'][0]['write'][0]['expr']
            self.assertEqual(c.result_values(expr,{},defs),[{'kind':'a','n':0},{'kind':'b','n':0}])
        with tempfile.TemporaryDirectory() as td:
            paths=self.source(Path(td),'all_indices(Build(input.value),"i",Allowed(sequence_at(Build(input.value),local.i))) and local.r>=0',guard='true')
            m=self.check(paths);defs={d['id']:d for d in m['definitions']}
            expr=m['rules'][0]['allowed'][0]['write'][0]['expr']
            self.assertEqual(c.result_values(expr,{'input.value':0},defs),[0,1])

    def test_record_input_uses_actual_operation_for_source_binding(self):
        for override in ('required','optional','absent','undefined'):
            with self.subTest(override=override),tempfile.TemporaryDirectory() as td:
                paths=self.source(Path(td),'Allowed(record_get(input.value,"n")) and local.r>=0',guard='true',base='optional',override=override)
                p,pi,tce,rule=paths
                pi.write_text(pi.read_text(encoding='utf-8').replace('input.value | receive | integer[-1..1]','input.value | receive | record<n:integer[0..1]>'),encoding='utf-8')
                if override=='required':self.check(paths)
                else:
                    try:m=c.load(*paths,allow_partial=True)
                    except c.Blocked:continue
                    self.assertNotEqual(m['status'],'confirmed')

    def test_no_false_positive(self):
        cases=[('Recip(input.value)>0 or local.r==0','integer[0..1]','integer[0..1]','true','required'),
               ('Recip(input.value)>0 or local.r==0','integer[0..1]','integer[0..1]','input.value==0','required'),
               ('Recip(input.value)>0 or local.r==0','integer[0..1]','integer[0..1]','input.value!=0','optional'),
               ('all_indices(Build(input.value),"r",Allowed(local.r))','integer[0..1]','integer[0..1]','true','required'),
               ('Allowed(local.r) and local.r>1','integer[0..1]','integer[0..1]','true','required'),
               ('Allowed(local.r)','integer[0..1]','integer[0..0]','true','required')]
        for predicate,carrier,target,guard,override in cases:
            with self.subTest(predicate=predicate,guard=guard,override=override),tempfile.TemporaryDirectory() as td:
                paths=self.source(Path(td),predicate,carrier,target,guard,override=override)
                try:m=c.load(*paths,allow_partial=True)
                except c.Blocked:continue
                self.assertNotEqual(m['status'],'confirmed')

if __name__=='__main__':unittest.main()
