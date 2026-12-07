from __future__ import annotations
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_flow as flow


class ContextFingerprintTest(unittest.TestCase):
    def test_non_git_uses_actual_paths_not_technology_names(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for name in ('build','dist','target','node_modules','venv','__pycache__'):
                p=root/name/'source.txt'
                p.parent.mkdir()
                p.write_text('A',encoding='utf-8')
                old=flow.context_fingerprint(root)
                p.write_text('B',encoding='utf-8')
                self.assertNotEqual(old,flow.context_fingerprint(root),name)
            evidence=root/'.cat-flow'/'evidence'/'receipt.json'
            evidence.parent.mkdir(parents=True)
            old=flow.context_fingerprint(root)
            evidence.write_text('one',encoding='utf-8')
            self.assertEqual(old,flow.context_fingerprint(root))
            evidence.write_text('two',encoding='utf-8')
            self.assertEqual(old,flow.context_fingerprint(root))
            source=root/'build'/'.cat-flow'/'source.txt'
            source.parent.mkdir()
            source.write_text('not executor evidence',encoding='utf-8')
            self.assertNotEqual(old,flow.context_fingerprint(root))

    def test_git_ignored_declared_dependencies_and_actual_evidence_root(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            def git(*args):
                subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True)
            git('init')
            (root/'.gitignore').write_text('cache/\n',encoding='utf-8')
            git('add','.gitignore')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','base')
            p=root/'cache'/'needed.txt'
            p.parent.mkdir()
            p.write_text('A',encoding='utf-8')
            generic=flow.context_fingerprint(root)
            bound=flow.context_fingerprint(root,declared_paths=['cache/needed.txt'])
            p.write_text('B',encoding='utf-8')
            self.assertEqual(generic,flow.context_fingerprint(root))
            self.assertNotEqual(bound,flow.context_fingerprint(root,declared_paths=['cache/needed.txt']))
            p.unlink()
            self.assertNotEqual(bound,flow.context_fingerprint(root,declared_paths=['cache/needed.txt']))
            evidence=root/'work'/'.cat-flow'/'evidence'/'receipt.json'
            evidence.parent.mkdir(parents=True)
            before=flow.context_fingerprint(root,evidence_root=evidence.parent.parent)
            evidence.write_text('result',encoding='utf-8')
            self.assertEqual(before,flow.context_fingerprint(root,evidence_root=evidence.parent.parent))
            source=root/'other'/'.cat-flow'/'source.txt'
            source.parent.mkdir(parents=True)
            source.write_text('actual source',encoding='utf-8')
            self.assertNotEqual(before,flow.context_fingerprint(root,evidence_root=evidence.parent.parent))

    def test_symlink_does_not_become_an_unobserved_dependency(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p=root/'source.txt'
            p.write_text('A',encoding='utf-8')
            link=root/'link'
            try:
                link.symlink_to(p)
            except OSError as exc:
                self.skipTest('symlink creation unavailable: '+str(exc))
            with self.assertRaises(flow.Blocked):
                flow.context_fingerprint(root)

if __name__=='__main__': unittest.main()
