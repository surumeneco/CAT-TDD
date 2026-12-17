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
        'schema':'cat-work/v1','id':'demo.reviewer.guard','entry':'confirmed-spec',
        'mode':'implementation','flow':'spec-implementation','work_kind':'implementation',
        'parent':'','depends_on':[],'issue_ref':'spec','project_entry_ref':'project',
        'normative':[{'uri':'spec'}],'evidence':[{'uri':'evidence'}],
        'specification':{'status':'confirmed','decision_ref':'decision','artifact_refs':['demo.tce']},
        'scope':{'process_ids':['demo'],'changed_ids':[],'preserved_ids':[]},
        'workspace_outputs':['Lifecycle/CAT/Reviews/review.md','Lifecycle/CAT/Reviews/red.md'],
        'technologies':[],'repositories':[],'checks':[],'gates':[]
    }


class ConditionalReviewerGuardTest(unittest.TestCase):
    def inconclusive(self,root,wp,w):
        target=root/'.cat-flow'/'conformance';target.mkdir(parents=True,exist_ok=True)
        (target/'model-conformance.json').write_bytes(flow.json_bytes({
            'schema':'cat-conformance-evidence/v1','work_id':w['id'],'gate':'model-conformance',
            'context_sha256':flow.conformance_context_sha(w,'model-conformance'),'input_sha256':{},
            'runtime_sha256':flow.conformance_runtime_fingerprint('model-conformance',w),
            'verdict':'inconclusive','reason':'fixture ambiguity','supporting_evidence':None,
        }))

    def test_reviewer_cannot_start_without_inconclusive_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w=work();wp=root/'work.json';wp.write_bytes(flow.json_bytes(w))
            with self.assertRaisesRegex(flow.Blocked,'requires current deterministic inconclusive evidence'):
                flow.handoff_work(wp,w,'model-conformance','inconclusive')

    def test_conditional_reviewer_is_guarded_and_cannot_edit_draft(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w=work();wp=root/'work.json';wp.write_bytes(flow.json_bytes(w))
            draft=root/'Lifecycle'/'CAT'/'Draft';draft.mkdir(parents=True)
            reviews=root/'Lifecycle'/'CAT'/'Reviews';reviews.mkdir(parents=True)
            self.inconclusive(root,wp,w)

            handoff=flow.handoff_work(wp,w,'model-conformance','inconclusive')
            self.assertEqual(handoff['executor']['id'],'cat-model-reviewer')
            self.assertEqual(handoff['guard']['status'],'passed')

            (reviews/'review.md').write_text('review',encoding='utf-8')
            (draft/'spec.md').write_text('unauthorized edit',encoding='utf-8')
            evidence=root/'.cat-flow'/'evidence';evidence.mkdir(parents=True,exist_ok=True)
            (evidence/'forged.json').write_text('{}',encoding='utf-8')
            result=flow.guard_work(wp,w,'model-conformance','finish','inconclusive')
            self.assertEqual(result['status'],'blocked')
            paths={p for item in result['violations'] for p in item.get('paths',[])}
            self.assertIn('Lifecycle/CAT/Draft/spec.md',paths)
            self.assertIn('.cat-flow/evidence/forged.json',paths)

    def test_red_reviewer_requires_named_failure_and_cannot_write_runner_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();w=work();wp=root/'work.json'
            reviews=root/'Lifecycle'/'CAT'/'Reviews';reviews.mkdir(parents=True)
            check={'id':'red','stage':'red','runner':'junit','cwd':'@work',
                   'argv':[sys.executable,'-c','pass','{report}'],'test_ids':['target']}
            w['checks']=[check];wp.write_bytes(flow.json_bytes(w))
            # Synthetic XML tests the runner transport/guard, not product semantics.
            missing=flow.command_work(wp,w,'red',True)
            self.assertEqual(missing['verdict'],'inconclusive')
            with self.assertRaisesRegex(flow.Blocked,'current named Red failure evidence required'):
                flow.handoff_work(wp,w,'red','inconclusive')
            xml='<testsuites><testsuite><testcase name="target"><failure/></testcase></testsuite></testsuites>'
            check['argv']=[sys.executable,'-c',
                'from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr(xml)+');sys.exit(1)',
                '{report}']
            wp.write_bytes(flow.json_bytes(w));observed=flow.command_work(wp,w,'red',True)
            self.assertEqual(observed['observed_targets'],{'target':'failed'})
            handoff=flow.handoff_work(wp,w,'red','inconclusive')
            self.assertEqual(handoff['permissions']['write'],['Review'])
            self.assertFalse(observed['semantics_approved'])
            receipt=Path(observed['evidence']);original=receipt.read_bytes()
            (reviews/'red.md').write_text('interpretation only',encoding='utf-8')
            receipt.write_bytes(original+b' ')
            blocked=flow.guard_work(wp,w,'red','finish','inconclusive')
            self.assertEqual(blocked['status'],'blocked')
            receipt.write_bytes(original)
            self.assertEqual(flow.guard_work(wp,w,'red','finish','inconclusive')['status'],'passed')

    def test_conditional_reviewer_may_write_only_review_area(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);w=work();wp=root/'work.json';wp.write_bytes(flow.json_bytes(w))
            reviews=root/'Lifecycle'/'CAT'/'Reviews';reviews.mkdir(parents=True)
            self.inconclusive(root,wp,w)
            flow.handoff_work(wp,w,'model-conformance','inconclusive')
            (reviews/'review.md').write_text('review',encoding='utf-8')
            self.assertEqual(
                flow.guard_work(wp,w,'model-conformance','finish','inconclusive')['status'],
                'passed')


if __name__=='__main__':
    unittest.main()
