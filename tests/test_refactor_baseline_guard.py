from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system'/'scripts'))
import cat_flow as flow


def work():
    return {
        'schema':'cat-work/v1','id':'demo.refactor.guard','entry':'refactor',
        'mode':'implementation','flow':'refactor','work_kind':'refactor',
        'parent':'','depends_on':[],'issue_ref':'refactor','project_entry_ref':'project',
        'normative':[{'uri':'spec'}],'evidence':[{'uri':'diff'}],
        'specification':{'status':'confirmed','decision_ref':'decision','artifact_refs':['demo.tce']},
        'scope':{'process_ids':['demo'],'changed_ids':[],'preserved_ids':['demo.behavior']},
        'technologies':[],'repositories':[],
        'checks':[{'id':'baseline','stage':'refactor-baseline','runner':'exit-zero',
                   'cwd':'@work','argv':[sys.executable,'-c','pass']}],
        'gates':[]
    }


class RefactorBaselineGuardTest(unittest.TestCase):
    def test_refactor_agent_requires_current_passed_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w=work();wp=root/'work.json';wp.write_bytes(flow.json_bytes(w))
            (root/'source.txt').write_text('before',encoding='utf-8')

            with self.assertRaisesRegex(flow.Blocked,'baseline evidence missing'):
                flow.handoff_work(wp,w,'refactor')

            self.assertEqual(flow.command_work(wp,w,'baseline',True)['verdict'],'passed')
            handoff=flow.handoff_work(wp,w,'refactor')
            self.assertEqual(handoff['guard']['status'],'passed')
            self.assertTrue(handoff['guard']['guard'])
            self.assertEqual(flow.guard_work(wp,w,'refactor','finish')['status'],'passed')

            (root/'source.txt').write_text('changed-before-refactor',encoding='utf-8')
            with self.assertRaisesRegex(flow.Blocked,'baseline is stale'):
                flow.handoff_work(wp,w,'refactor')


    def test_refactor_status_does_not_require_repeating_prechange_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();w=work();wp=root/'work.json'
            w['checks'].append({'id':'regression','stage':'regression','runner':'junit','cwd':'@work',
                'argv':[sys.executable,'-c','from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr('<testsuite><testcase name="preserved"/></testsuite>')+')','{report}'],
                'test_ids':['preserved']})
            repo=root/'product';repo.mkdir()
            w['repositories']=[{'name':'product','path':str(repo),'allowed_paths':['source.txt'],'production_paths':['source.txt']}]
            # Use actual Git and a normal guarded production edit.
            import subprocess
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),*args],text=True)
            git('init','-q');git('config','user.name','Test');git('config','user.email','test@example.invalid')
            (repo/'source.txt').write_text('before',encoding='utf-8')
            git('add','source.txt');git('commit','-qm','baseline')
            for c in w['checks']: c['cwd']='@repo:product'
            wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.command_work(wp,w,'baseline',True)['verdict'],'passed')
            flow.handoff_work(wp,w,'refactor')
            (repo/'source.txt').write_text('after',encoding='utf-8')
            self.assertEqual(flow.guard_work(wp,w,'refactor','finish')['status'],'passed')
            regression=flow.command_work(wp,w,'regression',True)
            self.assertEqual(regression['verdict'],'passed',regression)
            status=flow.status_work(wp,w)
            self.assertEqual(status['checks']['baseline']['status'],'stale')
            self.assertEqual(status['applicable_checks'],['regression'])
            self.assertEqual(status['overall'],'endpoint-required')
            self.assertFalse(any('baseline:' in a or 'baseline/' in a for a in status['next_actions']))
            (repo/'source.txt').write_text('changed again',encoding='utf-8')
            self.assertEqual(flow.status_work(wp,w)['overall'],'not-complete')

    def test_refactor_regression_reuses_guarded_oracle(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();w=work();wp=root/'work.json'
            repo=root/'product';repo.mkdir();(repo/'support').mkdir()
            w['repositories']=[{'name':'product','path':str(repo),
                'allowed_paths':['source.txt','test.py','support/**','fixture.txt'],
                'production_paths':['source.txt'],'test_paths':['test.py'],
                'test_support_paths':['support/**']}]
            paths={'source.txt':'before','test.py':'original test','support/helper.py':'helper','fixture.txt':'input'}
            for name,content in paths.items():
                (repo/name).write_text(content,encoding='utf-8')
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),*args],text=True)
            git('init','-q');git('config','user.name','Test');git('config','user.email','test@example.invalid')
            git('add','.');git('commit','-qm','baseline')
            w['repositories'][0]['base_ref']=git('rev-parse','HEAD').strip()
            xml='<testsuite><testcase name="preserved"/></testsuite>'
            check={'runner':'junit','cwd':'@repo:product',
                   'argv':[sys.executable,'-c','from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr(xml)+')','{report}'],
                   'test_ids':['preserved'],'input_paths':['source.txt','fixture.txt']}
            w['checks']=[{**check,'id':'baseline','stage':'refactor-baseline'},
                         {**check,'id':'regression','stage':'regression'}]
            wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.validate(w),[])
            self.assertEqual(flow.command_work(wp,w,'baseline',True)['verdict'],'passed')
            flow.handoff_work(wp,w,'refactor')
            (repo/'source.txt').write_text('after',encoding='utf-8')
            self.assertEqual(flow.guard_work(wp,w,'refactor','finish')['status'],'passed')
            self.assertEqual(flow.command_work(wp,w,'regression',True)['verdict'],'passed')
            receipt=root/'.cat-flow/evidence/regression.json';original=receipt.read_bytes()
            self.assertEqual(flow.status_work(wp,w)['overall'],'endpoint-required')
            for name in ('test.py','support/helper.py','fixture.txt'):
                target=repo/name;old=target.read_bytes()
                for replacement in (b'changed',None):
                    with self.subTest(path=name,replacement=replacement):
                        if replacement is None:target.unlink()
                        else:target.write_bytes(replacement)
                        self.assertEqual(flow.status_work(wp,w)['overall'],'not-complete')
                        with self.assertRaisesRegex(flow.Blocked,'refactor oracle changed after baseline'):
                            flow.command_work(wp,w,'regression',True)
                        self.assertEqual(receipt.read_bytes(),original)
                        target.write_bytes(old)
                        self.assertEqual(flow.status_work(wp,w)['overall'],'endpoint-required')
            extra=repo/'support/extra.py';extra.write_text('new test support',encoding='utf-8')
            with self.assertRaisesRegex(flow.Blocked,'refactor oracle changed after baseline'):
                flow.command_work(wp,w,'regression',True)
            extra.unlink()
            self.assertEqual(flow.status_work(wp,w)['overall'],'endpoint-required')

    def test_refactor_baseline_rejects_changed_report_and_declared_target(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();w=work();wp=root/'work.json'
            xml='<testsuite><testcase classname="example" name="preserved"/></testsuite>'
            check={'id':'baseline','stage':'refactor-baseline','runner':'junit',
                   'cwd':'@work','argv':[sys.executable,'-c',
                   'from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr(xml)+')',
                   '{report}'],'test_ids':['preserved']}
            w['checks']=[check];wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.command_work(wp,w,'baseline',True)['verdict'],'passed')
            receipt=root/'.cat-flow/evidence/baseline.json'
            report=root/'.cat-flow/reports/baseline.xml'
            raw=report.read_bytes()
            report.write_text('<testsuite><testcase name="other"/></testsuite>',encoding='utf-8')
            self.assertEqual(flow.status_work(wp,w)['checks']['baseline']['status'],'stale')
            with self.assertRaisesRegex(flow.Blocked,'baseline is stale'):
                flow.handoff_work(wp,w,'refactor')
            report.write_bytes(raw)
            original=receipt.read_bytes()
            evidence=flow.read_json(receipt)
            evidence['observed_targets']={'other':'passed'}
            receipt.write_bytes(flow.json_bytes(evidence))
            self.assertEqual(flow.status_work(wp,w)['checks']['baseline']['status'],'stale')
            with self.assertRaisesRegex(flow.Blocked,'baseline is stale'):
                flow.handoff_work(wp,w,'refactor')
            receipt.write_bytes(original)
            check['test_ids']=['other']
            wp.write_bytes(flow.json_bytes(w))
            with self.assertRaisesRegex(flow.Blocked,'baseline is stale'):
                flow.handoff_work(wp,w,'refactor')
            check['test_ids']=['preserved']
            wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.status_work(wp,w)['checks']['baseline']['status'],'passed')
            self.assertEqual(flow.handoff_work(wp,w,'refactor')['guard']['status'],'passed')



    def test_same_work_path_alias_preserves_check_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();w=work();wp=root/'work.json'
            (root/'subdir').mkdir()
            alias=root/'subdir'/'..'/'work.json'
            self.assertEqual(alias.resolve(),wp)
            xml='<testsuite><testcase name="preserved"/></testsuite>'
            check={'id':'baseline','stage':'refactor-baseline','runner':'junit',
                   'cwd':'@work','argv':[sys.executable,'-c',
                   'from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr(xml)+')',
                   '{report}'],'test_ids':['preserved']}
            w['checks']=[check];wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.command_work(wp,w,'baseline',True)['verdict'],'passed')
            self.assertEqual(flow.check_evidence_status(alias,w,check)['status'],'passed')
            result=flow.command_work(alias,w,'baseline',True)
            self.assertEqual(result['verdict'],'passed')
            self.assertEqual(result['cwd'],str(root))
            self.assertEqual(result['argv'][-1],str(root/'.cat-flow/reports/baseline.xml'))
            self.assertEqual(flow.check_evidence_status(wp,w,check)['status'],'passed')
            receipt=root/'.cat-flow/evidence/baseline.json'
            evidence=flow.read_json(receipt)
            evidence['argv'][-1]=str(root/'other.xml')
            receipt.write_bytes(flow.json_bytes(evidence))
            self.assertEqual(flow.check_evidence_status(alias,w,check)['status'],'stale')


if __name__=='__main__':
    unittest.main()
