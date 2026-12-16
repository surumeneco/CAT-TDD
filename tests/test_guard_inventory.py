from __future__ import annotations
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_flow as flow
from test_write_guard import work


class GuardInventoryTest(unittest.TestCase):
    def test_non_git_workspace_build_is_monitored(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); wp=root/'work.json'; w=work()
            wp.write_bytes(flow.json_bytes(w))
            p=root/'build'/'real-source.txt'; p.parent.mkdir()
            p.write_text('a',encoding='utf-8')
            flow.guard_work(wp,w,'spec','start')
            p.write_text('b',encoding='utf-8')
            result=flow.guard_work(wp,w,'spec','finish')
            self.assertEqual(result['status'],'blocked')
            self.assertIn('build/real-source.txt',result['violations'][0]['paths'])

    def test_non_git_repository_is_monitored(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); wp=root/'work.json'; w=work()
            repo=root/'app'; repo.mkdir()
            w['repositories']=[{'name':'app','path':'app','allowed_paths':['src/**']}]
            wp.write_bytes(flow.json_bytes(w))
            p=repo/'src'/'main.txt'; p.parent.mkdir();p.write_text('a',encoding='utf-8')
            flow.guard_work(wp,w,'spec','start')
            p.write_text('b',encoding='utf-8')
            result=flow.guard_work(wp,w,'spec','finish')
            self.assertEqual(result['status'],'blocked')
            self.assertEqual(result['violations'][0]['repository'],'app')
            self.assertIn('src/main.txt',result['violations'][0]['paths'])

    def test_git_declared_ignored_and_tracked_files_but_not_ordinary_cache(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); wp=root/'work.json'; w=work(); repo=root/'app'; repo.mkdir()
            def git(*args):
                subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
            git('init')
            (repo/'.gitignore').write_text('build/\ncache/\n',encoding='utf-8')
            for name in ('build/tracked.txt','build/required.txt','cache/needed.txt','cache/ordinary.txt'):
                p=repo/name;p.parent.mkdir(exist_ok=True);p.write_text('a',encoding='utf-8')
            git('add','.gitignore');git('add','-f','build/tracked.txt')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','fixture')
            w['repositories']=[{'name':'app','path':'app','allowed_paths':['build/required.txt']}]
            w['checks']=[{'cwd':'@repo:app','input_paths':['cache/needed.txt']}]
            wp.write_bytes(flow.json_bytes(w))
            before=flow._repo_state(wp,w)['app']
            self.assertIn('build/tracked.txt',before)
            self.assertIn('build/required.txt',before)
            self.assertIn('cache/needed.txt',before)
            self.assertNotIn('cache/ordinary.txt',before)
            flow.guard_work(wp,w,'spec','start')
            (repo/'cache/ordinary.txt').write_text('b',encoding='utf-8')
            self.assertEqual(flow.guard_work(wp,w,'spec','finish')['status'],'passed')
            flow.guard_work(wp,w,'spec','start')
            for name in ('build/tracked.txt','build/required.txt','cache/needed.txt'):
                (repo/name).write_text('b',encoding='utf-8')
            result=flow.guard_work(wp,w,'spec','finish')
            self.assertEqual(result['status'],'blocked')
            self.assertEqual(set(result['violations'][0]['paths']),
                             {'build/tracked.txt','build/required.txt','cache/needed.txt'})

    def test_same_named_other_guard_directory_is_not_exempt(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);wp=root/'work.json';w=work()
            wp.write_bytes(flow.json_bytes(w))
            p=root/'other'/'.cat-flow'/'guards'/'not-owned.txt'
            p.parent.mkdir(parents=True);p.write_text('a',encoding='utf-8')
            flow.guard_work(wp,w,'spec','start')
            p.write_text('b',encoding='utf-8')
            result=flow.guard_work(wp,w,'spec','finish')
            self.assertEqual(result['status'],'blocked')
            self.assertIn('other/.cat-flow/guards/not-owned.txt',result['violations'][0]['paths'])

    def test_linked_source_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);wp=root/'work.json';w=work();wp.write_bytes(flow.json_bytes(w))
            p=root/'link'; target=root/'target';target.write_text('a',encoding='utf-8')
            try: p.symlink_to(target)
            except OSError as exc: self.skipTest('symlink unavailable: '+str(exc))
            with self.assertRaises(flow.Blocked):
                flow.guard_work(wp,w,'spec','start')

    def test_guard_and_gate_do_not_invalidate_own_receipts_when_work_is_in_repo(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); wp=root/'work.json'; w=work()
            w['repositories']=[{'name':'app','path':'.','allowed_paths':['src/**']}]
            wp.write_bytes(flow.json_bytes(w))
            source=root/'source.txt';source.write_text('a',encoding='utf-8')
            def git(*args):
                subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True)
            git('init');git('add','source.txt','work.json')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','fixture')
            before=flow._implementation_repository_fingerprint(wp,w)
            flow.guard_work(wp,w,'spec','start')
            self.assertEqual(flow.guard_work(wp,w,'spec','finish')['status'],'passed')
            receipt=root/'.cat-flow'/'conformance'/'implementation-conformance.json'
            receipt.parent.mkdir(parents=True);receipt.write_text('receipt',encoding='utf-8')
            self.assertEqual(before,flow._implementation_repository_fingerprint(wp,w))
            # A declared actual dependency remains relevant even in the
            # executor-owned directory; only incidental receipts are excluded.
            w['checks']=[{'cwd':'@work','input_paths':['.cat-flow/required.txt']}]
            wp.write_bytes(flow.json_bytes(w))
            required=root/'.cat-flow'/'required.txt';required.write_text('a',encoding='utf-8')
            before=flow._implementation_repository_fingerprint(wp,w)
            required.write_text('b',encoding='utf-8')
            self.assertNotEqual(before,flow._implementation_repository_fingerprint(wp,w))


if __name__=='__main__': unittest.main()
