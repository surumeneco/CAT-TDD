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

    def test_ignored_production_and_test_scope_invalidates_actual_check_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); wp=root/'Work.json'; repo=root/'app'; repo.mkdir()
            def git(*args):
                subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
            git('init')
            (repo/'.gitignore').write_text('build/\ncache/\n',encoding='utf-8')
            git('add','.gitignore')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','base')
            for name in ('build/source.txt','build/test.txt','cache/ordinary.txt'):
                p=repo/name;p.parent.mkdir(exist_ok=True);p.write_text('A',encoding='utf-8')
            check={'id':'lint','stage':'review','runner':'exit-zero','cwd':'@repo:app',
                   'argv':[sys.executable,'-c','pass']}
            w={'id':'fixture.check','mode':'implementation','entry':'issue',
               'specification':{'status':'candidate'},'technologies':[],
               'scope':{'process_ids':['fixture']},'checks':[check],'gates':[],
               'repositories':[{'name':'app','path':str(repo),
                                'production_paths':['build/source.txt'],
                                'test_paths':['build/test.txt']}]}
            wp.write_bytes(flow.json_bytes(w))
            original=flow.check_context_fingerprint(wp,w,check)
            (repo/'cache/ordinary.txt').write_text('B',encoding='utf-8')
            self.assertEqual(original,flow.check_context_fingerprint(wp,w,check))
            for name in ('build/source.txt','build/test.txt'):
                p=repo/name;p.write_text('B',encoding='utf-8')
                self.assertNotEqual(original,flow.check_context_fingerprint(wp,w,check))
                p.write_text('A',encoding='utf-8')
            result=flow.command_work(wp,w,'lint',True)
            self.assertEqual(result['verdict'],'passed')
            self.assertEqual(result['context_sha256'],flow.check_context_fingerprint(wp,w,check))
            (repo/'build/source.txt').write_text('C',encoding='utf-8')
            self.assertNotEqual(result['context_sha256'],flow.check_context_fingerprint(wp,w,check))

    def test_tracked_symlink_cannot_hide_external_dependency(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); repo=root/'app'; repo.mkdir()
            target=root/'outside.txt';target.write_text('A',encoding='utf-8')
            link=repo/'link'
            try: link.symlink_to(target)
            except OSError as exc: self.skipTest('symlink unavailable: '+str(exc))
            def git(*args):
                subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
            git('init');git('add','link')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','base')
            with self.assertRaisesRegex(flow.Blocked,'linked tracked path'):
                flow.context_fingerprint(repo)

if __name__=='__main__': unittest.main()
