"""Only independently checked, incomplete models authorize closure review."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_conformance_runtime import ROOT, flow


class GateVerdicts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def cli(self, root, cmd, *args):
        run = subprocess.run([sys.executable, str(ROOT / '.cat-system/scripts/cat_flow.py'),
                              cmd, '--work', str(root / 'Work.md'), *args],
                             text=True, capture_output=True, timeout=90)
        return run.returncode, json.loads(run.stdout or run.stderr)

    def test_invalid_process_is_never_reviewable(self):
        for name in ('plain', 'unsupported', '未証明-unproven'):
            root = shutil.copytree(ROOT / 'tests/fixtures/minimal', self.root / name)
            code, result = self.cli(root, 'compile', '--kind', 'model')
            self.assertEqual(code, 0, result)
            shutil.copyfile(root / 'PI.md', root / 'Process.md')
            for gate in ('process-closure', 'model-conformance'):
                with self.subTest(name=name, gate=gate):
                    code, result = self.cli(root, 'conformance', '--kind', gate)
                    record = root / '.cat-flow/conformance' / (gate + '.json')
                    saved = json.loads(record.read_text(encoding='utf-8'))
                    self.assertEqual((code, result['status'], saved['verdict']),
                                     (2, 'blocked', 'blocked'))
                    self.assertEqual(saved['reason_code'], result['reason_code'])
            with self.subTest(name=name, stage='spec-closure'):
                code, result = self.cli(root, 'handoff', '--stage', 'spec-closure',
                                        '--conditional', 'inconclusive')
                self.assertEqual((code, result.get('status')), (2, 'blocked'), result)

    def test_abnormal_or_contradictory_responses_block(self):
        root = shutil.copytree(ROOT / 'tests/fixtures/minimal', self.root / 'work')
        path, work = flow.work_file(str(root / 'Work.md'))
        (root / 'Model.md').write_bytes(b'placeholder')
        for rc, out, err in [(-9, '', 'unsupported'), (2, 'unproven', ''),
                             (0, 'unknown', ''), (0, '{"status":"blocked"}', ''),
                             (0, '{"status":"passed"}', 'unexpected'), (0, '', '')]:
            for gate in ('process-closure', 'model-conformance'):
                with self.subTest(rc=rc, out=out, err=err, gate=gate):
                    response = subprocess.CompletedProcess([], rc, out, err)
                    with patch.object(flow.subprocess, 'run', return_value=response):
                        verdict = flow.conformance_work(path, work, gate)
                    self.assertEqual(verdict['status'], 'blocked', verdict)
