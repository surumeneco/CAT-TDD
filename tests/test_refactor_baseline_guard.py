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


if __name__=='__main__':
    unittest.main()
