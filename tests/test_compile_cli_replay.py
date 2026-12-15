"""W08: vector/queue/test CLI must recompile exactly the same source inventory."""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system'/'scripts'))
import cat_compile_v2 as compiler
from test_typed_spec_test_sync import prepare
from test_intrinsic_rule_proofs import build


class SourceReplayCLITest(unittest.TestCase):
    def test_type_only_domain_spec_replayed_across_vectors_queue_and_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            model,paths,tces=prepare(root)
            common=['--process',paths['process'],'--pi',paths['pi'],
                    '--tce',tces[0],'--domain-spec',paths['domain_specs'][0]]
            output=root/'generated-vectors.json'
            self.assertEqual(compiler.main(['vectors',paths['model'],*common,'-o',str(output)]),0)
            self.assertEqual(json.loads(output.read_text(encoding='utf-8')),
                             compiler.selection_vectors(model))
            queue=root/'Queue.json'
            self.assertEqual(compiler.main(['queue',paths['model'],str(output),*common,
                                            '-o',str(queue)]),0)
            q=json.loads(queue.read_text(encoding='utf-8'))
            self.assertEqual(q['items'][0]['status'],'current')
            generated=root/'current.test.ts'
            self.assertEqual(compiler.main(['tests',paths['model'],str(output),paths['binding'],
                                            '--queue',str(queue),*common,
                                            '-o',str(generated)]),0)
            self.assertIn(q['items'][0]['id'],generated.read_text(encoding='utf-8'))
            # The queue already contains accepted lifecycle evidence. The
            # canonical source replay must not destructively reset it.
            import cat_queue
            receipt=root/'green.json'
            import hashlib
            receipt.write_text(json.dumps({
                'schema':'cat-flow-evidence/v1','stage':'green','verdict':'passed',
                'check_id':'green','queue_context':{
                    'current_item_id':q['items'][0]['id'],
                    'sha256':hashlib.sha256(queue.read_bytes()).hexdigest()}}),encoding='utf-8')
            cat_queue.done_from_green(queue,receipt)
            before=queue.read_bytes()
            self.assertEqual(compiler.main(['queue',paths['model'],str(output),*common,
                                            '-o',str(queue)]),2)
            self.assertEqual(queue.read_bytes(),before)
            self.assertEqual(compiler.main(['queue',paths['model'],str(output),*common,
                                            '-o',str(root/'NewQueue.json')]),0)
            self.assertEqual(compiler.main(['vectors',paths['model'],
                                            '--process',paths['process'],'--pi',paths['pi'],
                                            '--tce',tces[0],'-o',str(root/'wrong.json')]),2)

    def test_work_current_item_uses_explicit_driver_binding_schema(self):
        from test_cat_compile_readable import write_v2
        from test_typed_spec_test_sync import approve_fixture
        import cat_flow as flow
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for path in write_v2(root, False):
                approve_fixture(path)
            workpath=root/'Work.json'
            conf={'schema':'cat-compile/v2','process':'Process.md','pi':'PI.md',
                  'tce':'TCE.md','model':'Model.json','vectors':'Vectors.json',
                  'queue':'Queue.json','binding':'Binding.json',
                  'tests_output':'Generated.java','allow_draft':False}
            work={'compilation':conf,'technologies':['Java','JUnit']}
            for kind in ('model','vectors','queue'):
                result=flow.compile_work(workpath,work,kind,False)
                self.assertEqual(result['status'],'passed',result)
            queue=json.loads((root/'Queue.json').read_text(encoding='utf-8'))
            current=next(item for item in queue['items'] if item['status']=='current')
            junit={'schema':'cat-junit-driver-binding/v1','process':'demo.process',
                   'test_package':'probe','test_class':'ProbeTest','driver_class':'probe.Driver'}
            vitest={'schema':'cat-test-driver/v2','process':'demo.process','driver':'./driver'}
            binding=root/'Binding.json'
            for framework,technology,data,output,marker in (
                    ('junit','JUnit',junit,'Generated.java','@DisplayName'),
                    ('vitest','Vitest',vitest,'Generated.test.ts','vitest')):
                with self.subTest(framework=framework):
                    binding.write_text(json.dumps(data),encoding='utf-8')
                    work['technologies']=[technology]
                    conf['tests_output']=output
                    result=flow.compile_work(workpath,work,'tests',False)
                    self.assertEqual(result['status'],'passed',result)
                    generated=(root/output).read_text(encoding='utf-8')
                    self.assertIn(marker,generated)
                    self.assertIn(current['id'],generated)
                    for item in queue['items']:
                        if item['status']!='current':
                            self.assertNotIn('"'+item['id']+'"',generated)
                    self.assertEqual(flow.compile_work(workpath,work,'tests',True)['status'],'passed')
                    (root/output).write_text(generated+'// changed',encoding='utf-8')
                    self.assertEqual(flow.compile_work(workpath,work,'tests',True)['status'],'blocked')
            work['technologies']=['JUnit']
            with self.assertRaisesRegex(flow.Blocked,'contradicts'):
                flow.compile_work(workpath,work,'tests',False)
            for bad in ({'schema':'unknown'}, {}, {'schema':[]}, []):
                binding.write_text(json.dumps(bad),encoding='utf-8')
                with self.assertRaises(flow.Blocked):
                    flow.compile_work(workpath,work,'tests',False)
            binding.write_text(json.dumps({**junit,'process':'wrong.process'}),encoding='utf-8')
            self.assertEqual(flow.compile_work(workpath,work,'tests',False)['status'],'blocked')

    def test_intrinsic_common_rule_replayed_without_silent_omission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p,pi,t,rule=build(root)
            model=compiler.load(p,pi,t,common_rules=[rule])
            self.assertEqual(model['status'],'confirmed')
            mp=root/'model.json'
            mp.write_text(json.dumps(model,ensure_ascii=False),encoding='utf-8')
            args=['vectors',str(mp),'--process',str(p),'--pi',str(pi),
                  '--tce',str(t),'--common-rule',str(rule),
                  '-o',str(root/'vectors.json')]
            self.assertEqual(compiler.main(args),0)
            self.assertEqual(json.loads((root/'vectors.json').read_text()),
                             compiler.selection_vectors(model))
            args=args[:]
            offset=args.index('--common-rule')
            del args[offset:offset+2]
            self.assertEqual(compiler.main(args),2)


if __name__=='__main__':unittest.main()
