"""Bounded result relations may constrain emitted actions without narrowing results."""
import json
import tempfile
import unittest
from pathlib import Path
from test_domain_rule_responsibility import fixture, compiler, conformance


class ActionResultRelations(unittest.TestCase):
    def build(self, root, domain='integer[0..2]', expression='result_where("integer[0..2]", "r", local.r >= 1)', target='action.effect'):
        p,pi,tce,_=fixture(root)
        p.write_text(p.read_text(encoding='utf-8').replace('## Triggers',f'| action.effect | demo.target | {domain} |\n## Triggers'),encoding='utf-8')
        pi.write_text(pi.read_text(encoding='utf-8').replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true`',f'output.accepted = true; {target} = {expression}`'),encoding='utf-8')
        return p,pi,tce

    def checked(self,root,paths):
        m=compiler.load(*paths,allow_partial=True)
        self.assertEqual(m['status'],'confirmed')
        for name,body in [('Model.json',json.dumps(m)),('Model.md',compiler.render_model_markdown(m))]:
            model=root/name;model.write_text(body,encoding='utf-8')
            self.assertEqual(conformance.validate(*paths,model)['status'],'passed')
        return m

    def test_finite_action_retains_all_values_and_other_effects(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);m=self.checked(root,self.build(root))
            cases=compiler.expand_cases(m,compiler.selection_vectors(m))
            good=[x for x in cases if x['input']['input.enabled']]
            self.assertTrue(good)
            for case in good:
                self.assertEqual({x['output']['action.effect'] for x in case['allowed']},{1,2})
                self.assertTrue(all(x['output']['output.accepted'] is True and x['state']['state.ready'] is True for x in case['allowed']))
            self.assertTrue(all('action.effect' not in x['output'] for c in cases if not c['input']['input.enabled'] for x in c['allowed']))

    def test_constructive_action_keeps_predicate_not_witness(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);m=self.checked(root,self.build(root,'string','result_where("string", "r", local.r != "forbidden", "ok")'))
            cases=compiler.expand_cases(m,compiler.selection_vectors(m))
            for case in (x for x in cases if x['input']['input.enabled']):
                for alt in case['allowed']:
                    self.assertNotIn('action.effect',alt['output'])
                    self.assertEqual(alt['relations']['action.effect']['predicate'],{'op':'ne','args':[{'ref':'local.r'},{'literal':'forbidden'}]})
            # A renderer that cannot observe actions or evaluate a relation must not silently erase it.
            for framework,binding in [('vitest',{'schema':'cat-test-driver/v2','process':m['process'],'driver':'./driver'}),('junit',{'schema':'cat-junit-driver-binding/v1','process':m['process'],'test_package':'demo','test_class':'Generated','driver_class':'demo.Driver','capability_scope':{'kind':'pi-only-unverified','observations':[],'actions':['action.effect']}})]:
                from catlib import test_renderers
                renderer,_=test_renderers.load(compiler.ROOT,framework,test_renderers.catalogue(compiler.ROOT)[framework])
                reason='general result relation requires actual PI output observation' if framework=='junit' else 'observation/action capabilities'
                with self.assertRaisesRegex((ValueError,compiler.Blocked),reason):
                    compiler.render_selected_tests(m,compiler.selection_vectors(m),binding,renderer)

    def test_invalid_relations_remain_unproved(self):
        for expression in ['result_where("integer[0..3]", "r", local.r >= 1)','result_where("integer[0..2]", "r", local.r > 2)']:
            with self.subTest(expression=expression),tempfile.TemporaryDirectory() as td:
                root=Path(td);paths=self.build(root,expression=expression);m=compiler.load(*paths,allow_partial=True)
                self.assertNotEqual(m['status'],'confirmed')
                self.assertTrue(m['unverified_effect_ids'])
                m['status']='confirmed';m['coverage_requirement']='closed';m['coverage_claim']='closed';m['unverified_effect_ids']=[]
                path=root/'forged.json';path.write_text(json.dumps(m),encoding='utf-8')
                self.assertEqual(conformance.validate(*paths,path)['status'],'blocked')

    def test_state_write_stays_outside_supported_relation_fragment(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=self.build(root,expression='result_where("boolean", "r", local.r == true)',target='state.ready')
            # Remove the original deterministic state assignment to test the target role, not duplicate writes.
            tce=paths[-1];tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = true; ',''),encoding='utf-8')
            with self.assertRaisesRegex(compiler.Blocked,'markdown-v2 output'):
                compiler.load(*paths,allow_partial=True)
