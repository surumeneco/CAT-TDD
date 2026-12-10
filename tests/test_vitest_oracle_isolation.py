"""The generated oracle must not share mutable fixtures with test preparation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_cat_compile_readable import write_v2, fm
import cat_compile_v2 as compiler


class VitestOracleIsolationTests(unittest.TestCase):
    def test_preparation_cannot_modify_oracle_or_trigger_input(self):
        entry = os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:
            self.skipTest('requires installed real Vitest runner')
        entry = Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'node_modules').symlink_to(entry.parent.parent, target_is_directory=True)
            paths = write_v2(root, False)
            for path in paths:
                path.write_text(path.read_text(encoding='utf-8').replace(
                    'status: draft', 'status: confirmed').replace(
                    "decision_ref: ''", 'decision_ref: https://example.org/approved'), encoding='utf-8')
            paths[0].write_text(paths[0].read_text(encoding='utf-8').replace(
                '| state.ready | boolean |', '| state.ready | boolean |\n| state.payload | record<flag:boolean> |'), encoding='utf-8')
            model = compiler.load(*paths)
            vectors = compiler.selection_vectors(model)
            self.assertEqual(len(vectors['cases']), 2)
            binding = root / 'binding.json'
            binding.write_text(json.dumps({'schema': 'cat-test-driver/v2',
                'process': model['process'], 'driver': './driver'}), encoding='utf-8')
            (root / 'generated.test.ts').write_text(compiler.emit_vitest(model, vectors, binding), encoding='utf-8')
            for mode in ('correct', 'wrong-initial-state', 'wrong-nested-state', 'mutates-preparation-input'):
                with self.subTest(mode=mode):
                    (root / 'driver.ts').write_text('''export function createDriver() {
  let ready = false;
  let payload = {flag: false};
  return {
    async prepare(pre: Record<string,unknown>, input: Record<string,unknown>) {
      if (MODE === 'wrong-initial-state' && input['input.enabled'] === true) pre['state.ready'] = true;
      ready = pre['state.ready'] as boolean;
      payload = pre['state.payload'] as {flag: boolean};
      if (MODE === 'wrong-nested-state' && input['input.enabled'] === true) payload.flag = true;
      if (MODE === 'mutates-preparation-input') input['input.enabled'] = false;
    },
    async observeState() { return {'state.ready': ready, 'state.payload': payload}; },
    async trigger(_id: string, input: Record<string,unknown>) {
      const enabled = input['input.enabled'] === true;
      if (enabled) ready = true;
      payload.flag = false;
      return {'output.accepted': enabled};
    }
  };
}'''.replace('MODE', json.dumps(mode)), encoding='utf-8')
                    report = root / 'report.xml'
                    report.unlink(missing_ok=True)
                    run = subprocess.run(['node', str(entry), 'run', 'generated.test.ts',
                        '--reporter=junit', f'--outputFile={report}'], cwd=root,
                        capture_output=True, text=True, timeout=60)
                    self.assertTrue(report.is_file(), run.stdout + run.stderr)
                    cases = ET.parse(report).getroot().findall('.//testcase')
                    self.assertEqual(len(cases), 2, run.stdout + run.stderr)
                    self.assertTrue(all(c.find('error') is None and c.find('skipped') is None for c in cases))
                    failures = [c for c in cases if c.find('failure') is not None]
                    if mode in ('wrong-initial-state', 'wrong-nested-state'):
                        self.assertNotEqual(run.returncode, 0, 'invalid precondition was accepted')
                        self.assertEqual(len(failures), 1)
                        self.assertIn('case.demo.accept', failures[0].get('name', ''))
                        self.assertIn('expected false to be true', failures[0].find('failure').get('message', ''))
                    else:
                        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                        self.assertEqual(failures, [])

    def test_observation_preparation_cannot_modify_nested_oracle(self):
        entry = os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:
            self.skipTest('requires installed real Vitest runner')
        entry = Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            p,pi,tce=write_v2(root,False)
            def confirmed(s):
                return s.replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: synthetic-test-only')
            def rewrite(path, replacements):
                s=confirmed(path.read_text(encoding='utf-8'))
                for before,after in replacements:
                    self.assertEqual(s.count(before),1,before)
                    s=s.replace(before,after)
                path.write_text(s,encoding='utf-8')
            scope={'trigger':'submit','pi':'demo.process.pi','operation':'submit_op','peer':'demo.user','cut':'trigger-entry','source':'synthetic acquired record'}
            domain='record<flag:boolean>'
            rewrite(p,[('| state.ready | boolean |\n',''),
                       ('| ID | Source | Domain |\n| --- | --- | --- |','| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n| observation.payload | same-execution-observation '+json.dumps(scope)+' | '+domain+' | submit |'),
                       ('| submit | demo.process.pi |','| submit | demo.process.pi/submit_op |')])
            rewrite(pi,[('| output.accepted | send | boolean | required |','| output.payload | send | '+domain+' | required |'),
                        ('| submit_op | accept | submit |','| submit_op | accept | submit |\n| reply | provide | submit |')])
            rewrite(tce,[('| demo.accept | submit | `input.enabled` | 1 | `state.ready = true; output.accepted = true` |\n| demo.reject | submit | `not input.enabled` | 1 | `output.accepted = false` |',
                          '| copy | submit | `true` | 1 | `output.payload = observation.payload` |')])
            relation={k:v for k,v in scope.items() if k not in ('cut','source')}
            relation.update(provide='reply',when='true',fields=['output.payload'],relation='after.output.payload == observation.payload')
            rule=root/'Domain.md'
            rule.write_text(confirmed(fm('domain-spec','demo.domain',[],language='en'))+"\n# Domain\n## Targets\n| Ref | Aspect |\n| --- | --- |\n| demo.process | Exact structural relation |\n## Rules\n| ID | Condition | Requirement | Verification |\n| --- | --- | --- | --- |\n| copy-observed | structural-copy-relation "+json.dumps(relation,separators=(',',':'))+" | @cat:structural-copy-relation/v1 | cat:intrinsic-model/v1 |\n",encoding='utf-8')
            model=compiler.load(p,pi,tce,domain_specs=[rule])
            vectors=compiler.selection_vectors(model)
            self.assertTrue(vectors['cases'])
            binding=root/'binding.json'
            binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver','observation_transport':'js-driver-observed/v1'}),encoding='utf-8')
            (root/'generated.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for wrong in (False,True):
                (root/'driver.ts').write_text("export function createDriver() {\n  let acquired: Record<string,any> = {};\n  let output: Record<string,any> = {};\n  return {\n    observationTransport: 'js-driver-observed/v1',\n    async prepare() {}, async observeState() { return {}; },\n    async prepareObservations(_scope: unknown, values: Record<string,any>) {\n      output = {'output.payload':structuredClone(values['observation.payload'])};\n      acquired=values;\n      if (WRONG) acquired['observation.payload'].flag=!acquired['observation.payload'].flag;\n    },\n    async triggerObserved() { return {observations:acquired,output}; }\n  };\n}".replace('WRONG',json.dumps(wrong)),encoding='utf-8')
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',str(entry),'run','generated.test.ts','--reporter=junit',f'--outputFile={report}'],cwd=root,capture_output=True,text=True,timeout=60)
                self.assertTrue(report.is_file(),run.stdout+run.stderr)
                cases=ET.parse(report).getroot().findall('.//testcase')
                self.assertEqual(len(cases),len(vectors['cases']))
                self.assertTrue(all(c.find('error') is None and c.find('skipped') is None for c in cases))
                failures=[c.find('failure') for c in cases if c.find('failure') is not None]
                if wrong:
                    self.assertNotEqual(run.returncode,0,'mutated observation oracle accepted invalid observation')
                    self.assertEqual(len(failures),len(cases))
                    self.assertTrue(all('CAT observed coordinates differ' in ((f.get('message') or '')+(f.text or '')) for f in failures))
                else:
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                    self.assertEqual(failures,[])
