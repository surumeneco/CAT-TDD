"""Typed calls in finite result predicates retain the full allowed set."""
import json
import tempfile
import unittest
from pathlib import Path
from test_domain_rule_responsibility import fixture, front, compiler, conformance

class TypedFiniteResultRelation(unittest.TestCase):
    def build(self, root, predicate='Allowed(local.r)', definition='| Allowed | x: integer[0..3] | x >= 1 | boolean | — |', target='integer[0..3]', carrier='integer[0..3]'):
        p,pi,tce,rule=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('| input.extra | receive | boolean | optional |',f'| output.result | send | {target} | required |'),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').replace('  - demo.process.pi\n','  - demo.process.pi\n  - demo.rules\n').replace('output.accepted = true`',f'output.accepted = true; output.result = result_where("{carrier}", "r", {predicate})`').replace('output.accepted = false`','output.accepted = false; output.result = 0`'),encoding='utf-8')
        domain=root/'Typed.md'
        domain.write_text(front('domain-rule','demo.rules')+'\n# Definitions\n## Definitions\n| ID | Parameters | Expression | Result Domain | Precondition |\n| --- | --- | --- | --- | --- |\n'+definition+'\n',encoding='utf-8')
        return p,pi,tce,domain

    def test_source_and_vectors_keep_every_allowed_result(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,domain=self.build(root)
            m=compiler.load(p,pi,tce,domain,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',compiler.render_model_markdown(m))]:
                dest=root/name;dest.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,dest,domain)['status'],'passed')
            cases=compiler.expand_cases(m,compiler.selection_vectors(m))
            active=[c for c in cases if c['input']['input.enabled']]
            self.assertTrue(active)
            for c in active:
                self.assertEqual({v['output']['output.result'] for v in c['allowed']},{1,2,3})
                self.assertTrue(all(v['output']['output.accepted'] and v['state']['state.ready'] for v in c['allowed']))
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':domain.name,'allow_partial':True,'allow_draft':False}}
            path=root/'Work.json';path.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(compiler.typed_domain_rule.has_call(m['rules'][0]['allowed'][0]['write'][-1]['expr'],{d['id']:d for d in m['definitions']}),True)
            import cat_flow
            self.assertEqual(cat_flow.conformance_work(path,work,'process-closure')['status'],'passed')
            domain.write_text(domain.read_text(encoding='utf-8').replace('x >= 1','x >= 2'),encoding='utf-8')
            self.assertNotEqual(conformance.validate(p,pi,tce,root/'Model.json',domain)['status'],'passed')

    def test_empty_and_outside_target_never_proved(self):
        for kwargs in ({'definition':'| Allowed | x: integer[0..3] | x > 3 | boolean | — |'},{'target':'integer[0..2]'}):
            with self.subTest(kwargs=kwargs),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,domain=self.build(root,**kwargs)
                m=compiler.load(p,pi,tce,domain,allow_partial=True)
                self.assertNotEqual(m['status'],'confirmed')
                self.assertTrue(m['unverified_effect_ids'])
                m['status']='confirmed';m['unverified_effect_ids']=[]
                dest=root/'Forged.json';dest.write_text(json.dumps(m),encoding='utf-8')
                self.assertNotEqual(conformance.validate(p,pi,tce,dest,domain)['status'],'passed')

    def test_unknown_wrong_argument_partial_and_nonboolean_rejected(self):
        for kwargs in ({'predicate':'Unknown(local.r)'},{'predicate':'Allowed(true)'},{'predicate':'Allowed(local.r,local.r)'},{'predicate':'Allowed(input.__cat_rule_proof_4)'},{'definition':'| Allowed | x: integer[1..3] | x >= 1 | boolean | — |'}, {'definition':'| Allowed | x: integer[0..3] | x >= 1 | boolean | x > 0 |'}, {'definition':'| Allowed | x: integer[0..3] | x | integer[0..3] | — |'}):
            with self.subTest(kwargs=kwargs),tempfile.TemporaryDirectory() as td:
                p,pi,tce,domain=self.build(Path(td),**kwargs)
                with self.assertRaises(compiler.Blocked):compiler.load(p,pi,tce,domain,allow_partial=True)

    def test_composed_call_and_input_context(self):
        definition=('| Lower | x: integer[0..3] | x >= 1 | boolean | — |\n'
                    '| Allowed | x: integer[0..3], enabled: boolean | Lower(x) and enabled | boolean | — |')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,domain=self.build(root,predicate='Allowed(local.r,input.enabled) and local.r != 2',definition=definition)
            m=compiler.load(p,pi,tce,domain,allow_partial=True)
            self.assertEqual(m['status'],'confirmed')
            dest=root/'Model.json';dest.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,dest,domain)['status'],'passed')
            cases=compiler.expand_cases(m,compiler.selection_vectors(m))
            self.assertTrue(any(c['input']['input.enabled'] for c in cases))
            for c in cases:
                if c['input']['input.enabled']:
                    self.assertEqual({v['output']['output.result'] for v in c['allowed']},{1,3})

    def test_unbounded_carrier_not_proved(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce,domain=self.build(Path(td),carrier='integer',target='integer',definition='| Allowed | x: integer | x >= 1 | boolean | — |')
            m=compiler.load(p,pi,tce,domain,allow_partial=True)
            self.assertNotEqual(m['status'],'confirmed')
            self.assertTrue(m['unverified_effect_ids'])

if __name__=='__main__':unittest.main()
