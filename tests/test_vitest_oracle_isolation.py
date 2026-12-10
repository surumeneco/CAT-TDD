"""The generated oracle must not share mutable fixtures with test preparation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_cat_compile_readable import write_v2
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
