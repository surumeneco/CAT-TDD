"""A pure filter on a source-bound acquired record collection."""
import json
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from test_cat_compile_readable import write_v2, fm
import cat_compile_v2 as compiler
import cat_model_conformance as independent


class ObservedCollectionFilterTests(unittest.TestCase):
    def fixture(self,root,selector='"published"',member='status',scope_peer='demo.user',available='submit',with_rule=True):
        p,pi,tce=write_v2(root,False)
        def confirmed(s):return s.replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: synthetic-test-only')
        def rewrite(path,replacements):
            s=confirmed(path.read_text(encoding='utf-8'))
            for before,after in replacements:
                self.assertEqual(s.count(before),1,before);s=s.replace(before,after)
            path.write_text(s,encoding='utf-8')
        domain='sequence<record<id:string,status:enum{published,draft,unpublished}>>'
        scope={'trigger':'submit','pi':'demo.process.pi','operation':'submit_op','peer':scope_peer,'cut':'trigger-entry','source':'synthetic acquired database rows'}
        expression=f'filter_by(observation.rows, "{member}", {selector})'
        rewrite(p,[('| state.ready | boolean |\n',''),('| ID | Source | Domain |\n| --- | --- | --- |','| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n| observation.rows | same-execution-observation '+json.dumps(scope,separators=(',',':'))+' | '+domain+' | '+available+' |'),('| submit | demo.process.pi |','| submit | demo.process.pi/submit_op |'+ ('\n| other | independent event |' if available=='other' else ''))])
        rewrite(pi,[('| output.accepted | send | boolean | required |','| output.items | send | '+domain+' | required |'),('| submit_op | accept | submit |','| submit_op | accept | submit |\n| reply | provide | submit |')])
        rewrite(tce,[('| demo.accept | submit | `input.enabled` | 1 | `state.ready = true; output.accepted = true` |\n| demo.reject | submit | `not input.enabled` | 1 | `output.accepted = false` |',f'| select | submit | `true` | 1 | `output.items = {expression}` |')])
        relation={k:v for k,v in scope.items() if k not in ('cut','source')};relation['peer']='demo.user'
        relation.update(provide='reply',when='true',fields=['output.items'],relation='after.output.items == '+expression)
        rule=root/'Domain.md'
        rule.write_text(confirmed(fm('domain-spec','demo.domain',[],language='en'))+'\n# Domain\n## Targets\n| Ref | Aspect |\n| --- | --- |\n| demo.process | Exact collection relation |\n## Rules\n| ID | Condition | Requirement | Verification |\n| --- | --- | --- | --- |\n| observed-filter | collection-relation '+json.dumps(relation,separators=(',',':'))+' | @cat:collection-relation/v1 | cat:intrinsic-model/v1 |\n',encoding='utf-8')
        return p,pi,tce,[rule] if with_rule else []

    def model(self,root,**kwargs):
        p,pi,tce,rules=self.fixture(root,**kwargs)
        return (p,pi,tce,rules),compiler.load(p,pi,tce,domain_specs=rules)

    def test_bound_observation_filter_closure_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(p,pi,tce,rules),model=self.model(root)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['unverified_effect_ids'],[])
            self.assertTrue(any(x['rule_id']=='observed-filter' and x['status']=='passed' for x in model['intrinsic_rule_proofs']))
            for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                dest=root/name;dest.write_text(data,encoding='utf-8')
                result=independent.validate(p,pi,tce,dest,domain_specs=rules)
                self.assertEqual(result['status'],'passed',result)
            vectors=compiler.selection_vectors(model)
            case=compiler.expand_cases(model,vectors)[0]
            observed=case['observations']['observation.rows']; expected=case['allowed'][0]['output']['output.items']
            self.assertTrue(any(x['status']!='published' for x in observed))
            self.assertEqual(expected,[x for x in observed if x['status']=='published'])
            self.assertGreater(len({x['id'] for x in expected}),1)
            self.assertLess(len(expected),len(observed))

    def test_unavailable_invalid_selector_and_wrong_scope_do_not_pass(self):
        for kwargs,reason in (({'available':'other'},'Observation unavailable'),
                ({'member':'absent'},'ill-typed collection relation'),
                ({'selector':'"unknown"'},'ill-typed collection relation')):
            with self.subTest(kwargs=kwargs),tempfile.TemporaryDirectory() as td:
                p,pi,tce,rules=self.fixture(Path(td),**kwargs)
                with self.assertRaisesRegex(compiler.Blocked,reason):
                    compiler.load(p,pi,tce,domain_specs=rules)
        with tempfile.TemporaryDirectory() as td:
            (p,pi,tce,rules),model=self.model(Path(td),scope_peer='different.peer')
            self.assertNotEqual(model['status'],'confirmed')
            self.assertEqual(model['unverified_rule_ids'],['observed-filter'])
            target=Path(td)/'Model.json';target.write_text(json.dumps(model),encoding='utf-8')
            result=independent.validate(p,pi,tce,target,domain_specs=rules)
            # A faithful *draft* may pass Source→Model conformance; the
            # unproved Rule itself remains unproved and cannot yield vectors.
            self.assertEqual(result['status'],'passed',result)
            self.assertFalse(model['intrinsic_rule_proofs'])
            with self.assertRaisesRegex(compiler.Blocked,'requires confirmed TestModel'):
                compiler.selection_vectors(model)

    def test_effect_only_does_not_invent_observation_transport(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (p,pi,tce,rules),model=self.model(root,with_rule=False)
            self.assertEqual(model['unverified_effect_ids'],[])
            self.assertEqual(model['intrinsic_rule_proofs'],[])
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                path=root/name;path.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,path,domain_specs=rules)['status'],'passed')
            # An explicit source-bound coordinate can be selected without an
            # unrelated intrinsic equality Rule; it is not a runner binding.
            vectors=compiler.selection_vectors(model)
            cases=compiler.expand_cases(model,vectors)
            self.assertTrue(cases)
            for case in cases:
                observed=case['observations']['observation.rows']
                self.assertNotIn('observation.rows',case['input'])
                self.assertEqual(case['allowed'][0]['output']['output.items'],
                                 [r for r in observed if r['status']=='published'])
            bindings=[
                ('vitest',{'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver',
                           'observation_transport':'js-driver-observed/v1'}),
                ('junit',{'schema':'cat-junit-driver-binding/v1','process':model['process'],
                          'test_package':'probe','test_class':'ProbeTest','driver_class':'probe.Driver',
                          'observation_transport':'java-driver-observed/v1'})]
            binding=root/'binding.json'
            for framework,body in bindings:
                with self.subTest(framework=framework):
                    binding.write_text(json.dumps(body),encoding='utf-8')
                    with self.assertRaisesRegex(compiler.Blocked,'explicit proved finite observation binding'):
                        compiler.emit_tests(model,vectors,binding,framework)
            # A declaration at another peer cannot generate even a vector.
            _,wrong=self.model(root,with_rule=False,scope_peer='different.peer')
            with self.assertRaisesRegex(compiler.Blocked,'explicit proved finite observation binding'):
                compiler.selection_vectors(wrong)

    def test_real_vitest_preserves_selection_and_order(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('requires installed real Vitest runner')
        entry=Path(entry).resolve()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            _,model=self.model(root);vectors=compiler.selection_vectors(model)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver','observation_transport':'js-driver-observed/v1'}),encoding='utf-8')
            (root/'filter.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for mode in ('correct','extra','missing','wrong-order','wrong-observation'):
                with self.subTest(mode=mode):
                    (root/'driver.ts').write_text("""export function createDriver() {
  let rows: any[] = [];
  return {
    observationTransport: 'js-driver-observed/v1',
    async prepare() {}, async observeState() { return {}; },
    async prepareObservations(_scope: unknown, values: Record<string,any>) { rows = values['observation.rows']; },
    async triggerObserved() {
      const selected = rows.filter(r => r.status === 'published');
      const actual = MODE === 'extra' ? rows : MODE === 'missing' ? selected.slice(1) : MODE === 'wrong-order' ? selected.slice(1).concat(selected.slice(0,1)) : selected;
      return {observations:{'observation.rows':MODE === 'wrong-observation' ? rows.slice(1) : rows},output:{'output.items':actual}};
    }
  };
}""".replace('MODE',json.dumps(mode)),encoding='utf-8')
                    report=root/'report.xml';report.unlink(missing_ok=True)
                    run=subprocess.run(['node',str(entry),'run','filter.test.ts','--reporter=junit',f'--outputFile={report}'],cwd=root,capture_output=True,text=True,timeout=60)
                    self.assertTrue(report.is_file(),run.stdout+run.stderr)
                    cases=ET.parse(report).getroot().findall('.//testcase')
                    self.assertEqual(len(cases),len(vectors['cases']))
                    self.assertTrue(all(c.find('error') is None and c.find('skipped') is None for c in cases))
                    failures=[c.find('failure') for c in cases if c.find('failure') is not None]
                    self.assertEqual(run.returncode==0,mode=='correct',run.stdout+run.stderr)
                    self.assertEqual(len(failures),0 if mode=='correct' else len(cases))
                    if mode=='wrong-observation':self.assertTrue(all('CAT observed coordinates differ' in ((f.get('message') or '')+(f.text or '')) for f in failures))
