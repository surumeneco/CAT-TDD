from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system'/'scripts'))
import cat_flow as flow


class QueueStateFlowTest(unittest.TestCase):
    def work(self):
        return {
            'schema':'cat-work/v1','id':'demo.queue.state','entry':'confirmed-spec',
            'mode':'implementation','flow':'spec-implementation','work_kind':'implementation',
            'parent':'','depends_on':[],'issue_ref':'spec','project_entry_ref':'project',
            'normative':[{'uri':'spec'}],'evidence':[{'uri':'evidence'}],
            'specification':{'status':'confirmed','decision_ref':'decision','artifact_refs':['demo.tce']},
            'scope':{'process_ids':['demo'],'changed_ids':[],'preserved_ids':[]},
            'technologies':[],'repositories':[],'checks':[],'gates':[],
            'compilation':{'schema':'cat-compile/v2','queue':'Queue.json'}
        }

    def queue(self):
        return {'schema':'cat-tdd-queue/v1','process':'demo','items':[
            {'id':'case.one','model_ref':'demo.one','vector_ref':'case.one','order':1,'status':'current','evidence_ref':None},
            {'id':'case.two','model_ref':'demo.two','vector_ref':'case.two','order':2,'status':'pending','evidence_ref':None},
        ]}

    def green(self,root,work,qpath,current):
        evidence=root/'.cat-flow'/'evidence'/'green.json'
        evidence.parent.mkdir(parents=True,exist_ok=True)
        evidence.write_bytes(flow.json_bytes({
            'schema':'cat-flow-evidence/v1','work_id':work['id'],'stage':'green','verdict':'passed',
            'queue_context':{'path':str(qpath),'sha256':flow.sha(qpath.read_bytes()),'current_item_id':current},
        }))
        return evidence

    def test_green_evidence_advances_exact_current_item(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);work=self.work();wp=root/'Work.json';wp.write_bytes(flow.json_bytes(work))
            qpath=root/'Queue.json';qpath.write_text(json.dumps(self.queue()),encoding='utf-8')
            evidence=self.green(root,work,qpath,'case.one')
            result=flow.queue_state_work(wp,work,str(evidence))
            self.assertEqual(result['outcome'],'next-item')
            updated=json.loads(qpath.read_text(encoding='utf-8'))
            self.assertEqual(updated['items'][0]['status'],'done')
            self.assertEqual(updated['items'][1]['status'],'current')
            self.assertEqual(updated['items'][0]['evidence_ref'],'@work/.cat-flow/evidence/green.json')

    def test_completed_receipt_and_report_identity_cannot_be_reused(self):
        import cat_queue
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=self.work();wp=root/'Work.json';wp.write_bytes(flow.json_bytes(work))
            qpath=root/'Queue.json';qpath.write_bytes(flow.json_bytes(self.queue()))
            evidence=self.green(root,work,qpath,'case.one')
            receipt=json.loads(evidence.read_bytes())
            receipt['check_id']='green'
            evidence.write_bytes(flow.json_bytes(receipt))
            flow.queue_state_work(wp,work,str(evidence))
            report=root/'.cat-flow/reports/green.xml';report.parent.mkdir()
            report.write_bytes(b'<testsuite><testcase name="first"/></testsuite>')
            marker=root/'executed'
            work['checks']=[{'id':'green','stage':'green','runner':'junit','cwd':'@work',
                             'argv':[sys.executable,'-c','from pathlib import Path; Path("executed").touch()', '{report}'],
                             'test_ids':['second']}]
            wp.write_bytes(flow.json_bytes(work))
            before=(qpath.read_bytes(),evidence.read_bytes(),report.read_bytes())
            with self.assertRaisesRegex(flow.Blocked,'completed Queue item'):
                flow.command_work(wp,work,'green',True)
            self.assertFalse(marker.exists())
            self.assertEqual(before,(qpath.read_bytes(),evidence.read_bytes(),report.read_bytes()))
            # A second receipt file using the same report identity cannot
            # make another current item done via the state manager either.
            copy=evidence.with_name('copy.json')
            receipt['queue_context']={'current_item_id':'case.two','sha256':flow.sha(qpath.read_bytes())}
            copy.write_bytes(flow.json_bytes(receipt))
            with self.assertRaisesRegex(cat_queue.Blocked,'completed Queue item'):
                flow.queue_state_work(wp,work,str(copy))
            self.assertEqual(before,(qpath.read_bytes(),evidence.read_bytes(),report.read_bytes()))
            # The direct state manager rejects a reused path, even when an
            # external caller already overwrote the accepted receipt.
            evidence.write_bytes(flow.json_bytes(receipt))
            with self.assertRaisesRegex(cat_queue.Blocked,'completed Queue item'):
                cat_queue.done_from_green(qpath,evidence)
            self.assertEqual(qpath.read_bytes(),before[0])

    def test_blocked_receipt_and_legacy_address_are_root_bound(self):
        import cat_queue
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            queue = root / 'Queue.json'
            queue.write_bytes(flow.json_bytes(self.queue()))
            path = self.green(root, self.work(), queue, 'case.one')
            record = json.loads(path.read_bytes())
            path.write_bytes(flow.json_bytes({**record, 'verdict':'blocked'}))
            cat_queue.block_from_evidence(queue, path, allowed_evidence_root=path.parent)
            ref = cat_queue.load(queue)[1]['items'][0]['evidence_ref']
            self.assertEqual(ref, '@work/.cat-flow/evidence/green.json')
            self.assertEqual(cat_queue.resolve_evidence(str(path), path.parent), path)
            self.assertEqual(cat_queue.resolve_evidence(ref, path.parent), path)
            archived = root / '.cat-flow/previous/green.json'
            archived.parent.mkdir()
            archived.write_bytes(path.read_bytes())
            for bad in (str(archived), ref.replace('green', '../previous/green'), str(root/'foreign.json')):
                with self.assertRaises(flow.Blocked):
                    cat_queue.resolve_evidence(bad, path.parent)
            alias = path.parent / 'alias.json'
            try:
                alias.symlink_to(path)
            except OSError:
                return  # Symlink creation may be unavailable on Windows.
            with self.assertRaises(flow.Blocked):
                cat_queue.resolve_evidence(str(alias), path.parent)

    def test_stale_green_evidence_cannot_advance_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);work=self.work();wp=root/'Work.json';wp.write_bytes(flow.json_bytes(work))
            qpath=root/'Queue.json';qpath.write_text(json.dumps(self.queue()),encoding='utf-8')
            evidence=self.green(root,work,qpath,'case.one')
            q=json.loads(qpath.read_text(encoding='utf-8'));q['items'][1]['evidence_ref']='tamper'
            qpath.write_text(json.dumps(q),encoding='utf-8')
            with self.assertRaisesRegex(flow.Blocked,'Queue changed since Green evidence'):
                flow.queue_state_work(wp,work,str(evidence))


if __name__=='__main__':
    unittest.main()
