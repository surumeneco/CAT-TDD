#!/usr/bin/env python3
"""Green execution receipts must match prior Queue bytes, model, vectors and Work."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as compiler
import cat_queue
import cat_queue_evidence
import cat_flow as flow
import cat_implementation_obligations as obligations
from catlib.common import Blocked,json_bytes,sha


def spec():
    model={
      'schema':compiler.M,'process':'demo.process','status':'confirmed',
      'triggers':[{'id':'submit','origin':'demo.pi'}],
      'fields':[{'id':'input.flag','role':'input','presence':'required','domain':{'type':'boolean'}},
                {'id':'state.ready','role':'state','domain':{'type':'boolean'}},
                {'id':'output.ok','role':'output','presence':'required','domain':{'type':'boolean'}}],
      'pi_constraints':[],'definitions':[],
      'rules':[{'id':'demo.rule','trigger':'submit','when':{'literal':True},
                'allowed':[{'write':[{'target':'output.ok','expr':{'literal':True}}],
                            'unchanged':['state.ready'],'absent_outputs':[]}]}]
    }
    vectors={'schema':compiler.V,'process':'demo.process','cases':[
      {'id':'case.demo.rule','trigger':'submit',
       'input':{'input.flag':True},'state':{'state.ready':False}}]}
    return model,vectors


class QueueEvidenceTest(unittest.TestCase):
    def prepare(self,root):
        model,vectors=spec()
        model_path=root/'model.json';model_path.write_bytes(json_bytes(model))
        vector_path=root/'vectors.json';vector_path.write_bytes(json_bytes(vectors))
        queue=compiler.make_queue(model,vectors,model_path.read_bytes(),vector_path.read_bytes())
        queue_path=root/'queue.json';queue_path.write_bytes(json_bytes(queue))
        evidence_dir=root/'.cat-flow'/'evidence';evidence_dir.mkdir(parents=True)
        evidence_path=evidence_dir/'green.json'
        binding=root/'binding.json';binding.write_bytes(json_bytes({'schema':compiler.D,'process':model['process'],'driver':'./driver'}))
        target='demo.process CAT symbolic contract > case.demo.rule'
        test=root/'current.test.ts'
        compiler.write(test,compiler.emit_vitest(model,vectors,binding),False)
        identity=cat_queue_evidence.generated_identity(model,vectors,queue['items'][0],binding,['Vitest'])
        report=evidence_dir.parent/'reports'/'green.xml';report.parent.mkdir()
        report.write_text('<testsuite><testcase name="'+target.replace('>','&gt;')+'"/></testsuite>',encoding='utf-8')
        receipt={'schema':'cat-flow-evidence/v1','stage':'green','verdict':'passed',
                 'check_id':'green','runner':'junit','exit_code':0,'observed_targets':{target:'passed'},'junit_sha256':sha(report.read_bytes()),
                 'work_id':'demo.work','queue_context':{
                     'current_item_id':queue['items'][0]['id'],
                     'sha256':sha(queue_path.read_bytes()),
                     'generated_test':{'input':test.name,'binding_sha256':identity['binding_sha256']}},
                 'input_sha256':{test.name:identity['test_sha256']}}
        evidence_path.write_bytes(json_bytes(receipt))
        return model_path,vector_path,queue_path,evidence_dir,evidence_path

    def test_real_queue_transition_is_verified(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',
                                      allowed_evidence_root=root)
            verified=cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])
            self.assertEqual(len(verified['demo.rule']),1)
            self.assertIn('#sha256=',verified['demo.rule'][0])
            obligation={'schema':'cat-implementation-obligations/v1',
                        'items':[{'id':'behavior.demo.rule','category':'behavior',
                                  'source_ref':'demo.tce#demo.rule','method':'generated-test',
                                  'status':'not-run','reason':'not-run','limitation':'none'}]}
            without=obligations.aggregate(obligation)
            self.assertEqual(without['items'][0]['status'],'inconclusive')
            with_proof=obligations.aggregate(obligation,verified_green=verified)
            self.assertEqual(with_proof['items'][0]['status'],'passed')

    def test_evidence_mutation_or_wrong_work_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',
                                      allowed_evidence_root=root)
            rec=json.loads(e.read_text())
            rec['verdict']='failed';e.write_bytes(json_bytes(rec))
            with self.assertRaisesRegex(Blocked,'does not prove'):
                cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])
            rec['verdict']='passed';e.write_bytes(json_bytes(rec))
            with self.assertRaisesRegex(Blocked,'does not prove'):
                cat_queue_evidence.verify('different.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])

    def test_changed_queue_pretransition_hash_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',
                                      allowed_evidence_root=root)
            rec=json.loads(e.read_text());rec['queue_context']['sha256']='0'*64
            e.write_bytes(json_bytes(rec))
            with self.assertRaisesRegex(Blocked,'pre-transition'):
                cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])

    def test_wrong_named_target_or_changed_report_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',allowed_evidence_root=root)
            receipt=json.loads(e.read_bytes())
            def verify():
                return cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])
            self.assertTrue(verify())
            e.write_bytes(json_bytes({**receipt,'observed_targets':{'unrelated':'passed'}}))
            with self.assertRaisesRegex(Blocked,'canonical Queue vector'):
                verify()
            e.write_bytes(json_bytes(receipt))
            report=root.parent/'reports'/'green.xml'
            report.write_text('<testsuite><testcase name="unrelated"/></testsuite>',encoding='utf-8')
            with self.assertRaisesRegex(Blocked,'missing or changed'):
                verify()
            receipt['junit_sha256']=sha(report.read_bytes())
            e.write_bytes(json_bytes(receipt))
            with self.assertRaises(Blocked):
                verify()

    def test_wrong_target_is_rejected_before_command_or_queue_transition(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);m,v,q,ev,e=self.prepare(root)
            wp=root/'Work.json'
            w={'id':'demo.work','mode':'implementation','specification':{'status':'confirmed'},
               'technologies':['Vitest'],'repositories':[],
               'compilation':{'model':m.name,'queue':q.name,'vectors':v.name,'binding':'binding.json','tests_output':'current.test.ts'},
               'checks':[{'id':'green','stage':'green','runner':'junit','cwd':'@work',
                          'argv':[sys.executable,'-c','raise SystemExit(0)','{report}'],
                          'test_ids':['unrelated']}]}
            wp.write_bytes(json_bytes(w))
            with self.assertRaisesRegex(Blocked,'canonical Queue vector'):
                flow.command_work(wp,w,'green',True)
            before=q.read_bytes()
            receipt=json.loads(e.read_bytes())
            e.write_bytes(json_bytes({**receipt,'observed_targets':{'unrelated':'passed'}}))
            with self.assertRaisesRegex(Blocked,'canonical Queue vector'):
                flow.queue_state_work(wp,w,str(e))
            self.assertEqual(q.read_bytes(),before)
            e.write_bytes(json_bytes(receipt))
            self.assertEqual(flow.queue_state_work(wp,w,str(e))['outcome'],'complete')

    def test_same_name_wrong_generated_source_and_binding_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',allowed_evidence_root=root)
            binding=m.parent/'binding.json'
            def verify():
                return cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=binding,technologies=['Vitest'])
            self.assertTrue(verify())
            receipt=json.loads(e.read_bytes())
            e.write_bytes(json_bytes({**receipt,'input_sha256':{'current.test.ts':sha(b'wrong same-name test')}}))
            with self.assertRaisesRegex(Blocked,'canonical generated test'):
                verify()
            e.write_bytes(json_bytes(receipt))
            original=binding.read_bytes()
            binding.write_bytes(original+b' ')
            with self.assertRaisesRegex(Blocked,'current test binding'):
                verify()
            binding.write_bytes(original)
            self.assertTrue(verify())

    def test_modified_current_test_refused_before_execution(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);m,v,q,ev,e=self.prepare(root)
            wp=root/'Work.json'
            check={'id':'green','stage':'green','runner':'junit','cwd':'@work',
                   'argv':[sys.executable,'-c','raise SystemExit(0)','{report}'],
                   'input_paths':['current.test.ts'],
                   'test_ids':['demo.process CAT symbolic contract > case.demo.rule']}
            w={'id':'demo.work','mode':'implementation','specification':{'status':'confirmed'},
               'technologies':['Vitest'],'repositories':[],'checks':[check],
               'compilation':{'model':m.name,'vectors':v.name,'queue':q.name,
                              'binding':'binding.json','tests_output':'current.test.ts'}}
            wp.write_bytes(json_bytes(w))
            report=ev.parent/'reports'/'green.xml'
            before=(q.read_bytes(),e.read_bytes(),report.read_bytes())
            (root/'current.test.ts').write_text('// same test name, different oracle',encoding='utf-8')
            with self.assertRaisesRegex(Blocked,'current generated test differs'):
                flow.command_work(wp,w,'green',True)
            with self.assertRaisesRegex(Blocked,'current generated test differs'):
                flow.queue_state_work(wp,w,str(e))
            self.assertEqual((q.read_bytes(),e.read_bytes(),report.read_bytes()),before)

    def test_model_change_after_queue_generation_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            m,v,q,root,e=self.prepare(Path(td))
            cat_queue.done_from_green(q,e,expected_work_id='demo.work',
                                      allowed_evidence_root=root)
            data=json.loads(m.read_text());data['fields'][0]['presence']='optional'
            m.write_bytes(json_bytes(data))
            with self.assertRaisesRegex(compiler.Blocked,'stale'):
                cat_queue_evidence.verify('demo.work',q,m,v,root,binding_path=m.parent/'binding.json',technologies=['Vitest'])


if __name__=='__main__':unittest.main()
