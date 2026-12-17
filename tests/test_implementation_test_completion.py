"""Final implementation gate must independently require the complete canonical test selection."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as compiler
import cat_flow
import cat_queue
import cat_queue_evidence
from catlib.common import json_bytes,sha
from test_domain_rule_responsibility import fixture


class ImplementationTestCompletion(unittest.TestCase):
    def prepare(self,root,model_suffix='.json'):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
        model=compiler.load(p,pi,tce,allow_partial=True)
        self.assertEqual(model['status'],'confirmed')
        model_path=root/('Model'+model_suffix)
        compiler.write(model_path,compiler._model_content(model,model_path),False)
        vectors=compiler.selection_vectors(model)
        self.assertGreaterEqual(len(vectors['cases']),2)
        skeleton={'schema':'cat-implementation-obligations/v1','items':[]}
        for category in ('interface','capability','domain','implementation-constraint'):
            skeleton['items'].append({'id':category,'category':category,'source_ref':'fixture#'+category,'method':'model-conformance','status':'passed','evidence':'fixture','limitation':'isolated non-test obligations'})
        (root/'Obligations.json').write_bytes(json_bytes(skeleton))
        (root/'Binding.json').write_bytes(json_bytes({'schema':compiler.D,'process':model['process'],'driver':'./driver'}))
        w={'id':'demo.work','scope':{'process_ids':['demo.process']},'technologies':['Vitest'], 'repositories':[], 'checks':[], 'flow':'spec-implementation','mode':'implementation','specification':{'status':'confirmed','decision_ref':'https://example.org/decision'}, 'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'model':model_path.name,'vectors':'Vectors.json','queue':'Queue.json','binding':'Binding.json','obligations':'Obligations.json','allow_partial':True,'allow_draft':False}}
        wp=root/'Work.json';wp.write_bytes(json_bytes(w))
        return wp,w,model,vectors

    def queue(self,wp,model,vectors,done):
        root=wp.parent;vpath=root/'Vectors.json';qpath=root/'Queue.json'
        compiler.write(vpath,compiler.decimal_integer.dumps(vectors,sort_keys=True,ensure_ascii=False,indent=2)+'\n',False)
        model_path=root/json.loads(wp.read_bytes())['compilation']['model']
        queue=compiler.make_queue(model,vectors,model_path.read_bytes(),vpath.read_bytes())
        qpath.write_bytes(json_bytes(queue))
        evidence_dir=root/'.cat-flow'/'evidence';evidence_dir.mkdir(parents=True,exist_ok=True)
        reports=evidence_dir.parent/'reports';reports.mkdir(exist_ok=True)
        for i in range(done):
            current=cat_queue.current(cat_queue.load(qpath)[1]);ep=evidence_dir/f'green-{i}.json'
            target=model['process']+' CAT symbolic contract > '+current['vector_ref']
            identity=cat_queue_evidence.generated_identity(model,vectors,current,root/'Binding.json',['Vitest'])
            report=reports/f'green-{i}.xml';report.write_text('<testsuite><testcase name="'+target.replace('>','&gt;')+'"/></testsuite>',encoding='utf-8')
            ep.write_bytes(json_bytes({'schema':'cat-flow-evidence/v1','work_id':'demo.work','stage':'green','verdict':'passed','check_id':f'green-{i}','runner':'junit','exit_code':0,'observed_targets':{target:'passed'},'junit_sha256':sha(report.read_bytes()),'input_sha256':{'current.test.ts':identity['test_sha256']},'queue_context':{'current_item_id':current['id'],'sha256':sha(qpath.read_bytes()),'generated_test':{'input':'current.test.ts','binding_sha256':identity['binding_sha256']}}}))
            cat_queue.done_from_green(qpath,ep,expected_work_id='demo.work',allowed_evidence_root=evidence_dir)

    def regression(self,wp,w):
        # Synthetic named-report transport for these isolated Gate aggregation
        # tests. Actual generated-code execution is covered by the real Vitest
        # and JUnit final-regression integration contrasts.
        repo=wp.parent/'app';repo.mkdir()
        w['repositories']=[{'name':'app','path':str(repo),'allowed_paths':['current.test.ts'],'test_paths':['current.test.ts']}]
        w['compilation']['tests_output']='@repo:app/current.test.ts'
        generated=cat_flow.compile_work(wp,w,'regression',False)
        self.assertEqual(generated['status'],'passed',generated)
        targets=generated['test_ids']
        import xml.etree.ElementTree as ET
        suite=ET.Element('testsuite')
        for target in targets: ET.SubElement(suite,'testcase',name=target)
        xml=ET.tostring(suite,encoding='unicode')
        w['checks']=[{'id':'regression','stage':'regression','runner':'junit','cwd':'@repo:app',
                      'argv':[sys.executable,'-c','from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2],encoding="utf-8")','{report}',xml],
                      'input_paths':['current.test.ts'],'test_ids':targets}]
        wp.write_bytes(json_bytes(w))
        with patch.object(cat_flow,'conformance_evidence_status',return_value={'status':'passed','evidence':'fixture'}):
            receipt=cat_flow.command_work(wp,w,'regression',True)
        self.assertEqual(receipt['verdict'],'passed',receipt)

    def gate(self,wp,w):
        # Isolate the actual test completion/receipt checks from unrelated
        # interface, technology and independently proved model obligations.
        with patch.object(cat_flow,'obligations_work',return_value={'status':'passed'}),patch.object(cat_flow,'conformance_evidence_status',return_value={'status':'passed','evidence':'fixture'}):
            return cat_flow.conformance_work(wp,w,'implementation-conformance')

    def test_history_survives_state_moves_without_rewriting_queue(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve() / 'Lifecycle/Works'
            root = base / 'InProgress/demo.work'
            root.mkdir(parents=True)
            wp, w, m, v = self.prepare(root)
            self.queue(wp, m, v, len(v['cases']))
            queue = (root/'Queue.json').read_bytes()
            for state in ('Blocked', 'InProgress', 'Completed'):
                target = base / state / root.name
                target.parent.mkdir(exist_ok=True)
                root.rename(target)
                root = target
                self.assertEqual((root/'Queue.json').read_bytes(), queue)
                gate = self.gate(root/'Work.json', w)
                self.assertEqual(gate['tce_test_evidence']['history_status'], 'passed', gate)
                self.assertNotEqual(gate['status'], 'passed')
                inputs = cat_flow.conformance_input_hashes(root/'Work.json', w, 'implementation-conformance')
                self.assertEqual(sum(k.startswith('green:') for k in inputs), len(v['cases']))
            (root/'.cat-flow/reports/green-0.xml').write_bytes(b'<testsuite/>')
            self.assertEqual(self.gate(root/'Work.json', w)['status'], 'blocked')

    def test_regression_retry_cannot_reuse_a_previous_pass(self):
        with tempfile.TemporaryDirectory() as td:
            wp, w, m, v = self.prepare(Path(td))
            self.queue(wp, m, v, len(v['cases']))
            self.regression(wp, w)
            runtime = wp.parent / '.cat-flow'
            files = [runtime/'evidence/regression.json', runtime/'reports/regression.xml']
            before = [p.read_bytes() for p in files]
            with patch.object(cat_flow, 'conformance_evidence_status', return_value={'status':'passed'}):
                w['checks'][0]['argv'][0] = str(wp.parent / 'missing-runner')
                wp.write_bytes(json_bytes(w))
                self.assertNotEqual(cat_flow.command_work(wp, w, 'regression', True)['verdict'], 'passed')
                self.assertNotEqual(cat_flow.final_regression_evidence(wp, w)['status'], 'passed')
                self.assertNotEqual(self.gate(wp, w)['status'], 'passed')
                self.assertEqual([(runtime/'previous'/p.name).read_bytes() for p in files], before)
                w['checks'][0]['argv'][0] = sys.executable
                wp.write_bytes(json_bytes(w))
                self.assertEqual(cat_flow.command_work(wp, w, 'regression', True)['verdict'], 'passed')
                self.assertEqual(self.gate(wp, w)['status'], 'passed')
                self.assertFalse(any((runtime/'previous'/p.name).exists() for p in files))

    def test_partial_queue_cannot_pass_even_if_other_obligations_pass(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));self.queue(wp,m,v,1)
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['tce_test_evidence']['remaining'],len(v['cases'])-1)

    def test_no_queue_cannot_pass(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));w['compilation'].pop('queue')
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['tce_test_evidence']['status'],'not-run')

    def test_valid_but_noncanonical_vector_selection_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td))
            v['cases'][0]['state']['state.ready']=not v['cases'][0]['state']['state.ready']
            # Valid concrete witnesses and exact Green receipts do not prove
            # the current deterministic selection was executed.
            self.queue(wp,m,v,len(v['cases']))
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'blocked',result)
            self.assertEqual(result['tce_test_evidence']['status'],'blocked')

    def test_retired_trace_does_not_replace_missing_queue(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));w['compilation'].pop('queue')
            w['compilation']['effect_trace']='trace.json'
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('retired Effect diagnostic fields',result['reason'])
            del w['compilation']['effect_trace']
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['tce_test_evidence']['status'],'not-run')

    def test_complete_queue_without_named_target_evidence_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));self.queue(wp,m,v,len(v['cases']))
            ep=wp.parent/'.cat-flow'/'evidence'/'green-0.json'
            receipt=json.loads(ep.read_bytes());receipt['observed_targets']={'unrelated':'passed'}
            ep.write_bytes(json_bytes(receipt))
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('canonical Queue vector',result['reason'])

    def test_invalid_green_retains_independent_refutation(self):
        # This isolated aggregation fixture exercises actual Queue receipt
        # verification and the real obligation aggregator. It does not
        # assert an external runner or product conformance pass.
        for field,value in (('work_id','another.work'),('stage','regression'),
                            ('observed_targets',{'unrelated':'passed'})):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as td:
                wp,w,m,v=self.prepare(Path(td));self.queue(wp,m,v,len(v['cases']))
                skeleton=wp.parent/'Obligations.json'
                document=json.loads(skeleton.read_bytes())
                interface=next(i for i in document['items'] if i['category']=='interface')
                interface.update(method='technology-inspector:public-interface')
                skeleton.write_bytes(json_bytes(document))
                ep=wp.parent/'.cat-flow'/'evidence'/'green-0.json'
                receipt=json.loads(ep.read_bytes());receipt[field]=value
                ep.write_bytes(json_bytes(receipt))
                refutation={'technology':'TypeScript','status':'blocked',
                            'refuted_obligation_ids':['interface']}
                with patch.object(cat_flow,'technology_conformance',
                                  return_value={'status':'blocked','reason':'fixture contradiction',
                                                'results':[refutation]}):
                    result=self.gate(wp,w)
                self.assertEqual(result['status'],'blocked',result)
                self.assertEqual(result['reason'],'one or more implementation obligations failed',result)
                self.assertEqual(result['tce_test_evidence']['status'],'blocked',result)
                self.assertIn('Queue Green evidence invalid',result['tce_test_evidence']['reason'])
                self.assertEqual(result['tce_test_evidence']['verified'],0)
                evaluated=json.loads(Path(result['evaluated_obligations']).read_bytes())
                by={i['id']:i for i in evaluated['items']}
                self.assertEqual(by['interface']['status'],'failed',evaluated)
                self.assertEqual(evaluated['tce_test_evidence'],result['tce_test_evidence'])
                self.assertEqual(by['domain']['status'],'passed',evaluated)

    def test_generic_technology_rejection_preserves_other_verdicts(self):
        # Actual canonical Queue and regression receipt verification; isolate
        # the independent technology result, not the semantic aggregation.
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));self.queue(wp,m,v,len(v['cases']))
            self.regression(wp,w)
            failure={'technology':'TypeScript','status':'blocked',
                     'reason':'compiler rejected project','covered_obligation_ids':[]}
            with patch.object(cat_flow,'technology_conformance',
                              return_value={'status':'blocked','reason':'technology conformance violation',
                                            'results':[failure]}):
                result=self.gate(wp,w)
                self.assertEqual(result['status'],'blocked',result)
                self.assertEqual(result['reason'],'technology conformance violation',result)
                self.assertEqual(result['tce_test_evidence']['status'],'passed',result)
                self.assertIn(failure,result['technology_results'])
                evaluated=json.loads(Path(result['evaluated_obligations']).read_bytes())
                self.assertEqual(evaluated['tce_test_evidence'],result['tce_test_evidence'])
                self.assertTrue(all(i['status']=='passed' for i in evaluated['items']),evaluated)
                # Failed independent technology and invalid TCE evidence
                # must both remain visible.
                report=wp.parent/'.cat-flow'/'reports'/'regression.xml'
                report.write_bytes(report.read_bytes()+b' ')
                bad=self.gate(wp,w)
                self.assertEqual(bad['status'],'blocked',bad)
                self.assertNotEqual(bad['tce_test_evidence']['status'],'passed',bad)
                self.assertIn(failure,bad['technology_results'])

    def test_canonical_markdown_model_supports_target_and_final_gate(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td),'.md')
            self.queue(wp,m,v,0)
            self.assertEqual(cat_flow.current_tdd_target(wp,w),
                             m['process']+' CAT symbolic contract > '+v['cases'][0]['id'])
            self.queue(wp,m,v,len(v['cases']))
            missing=self.gate(wp,w)
            self.assertEqual(missing['status'],'inconclusive',missing)
            self.assertEqual(missing['tce_test_evidence']['history_status'],'passed')
            self.assertEqual(missing['tce_test_evidence']['regression']['status'],'not-run')
            self.regression(wp,w)
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'passed',result)
            mp=wp.parent/'Model.md'
            mp.write_text(mp.read_text(encoding='utf-8')+'\n',encoding='utf-8')
            self.assertEqual(self.gate(wp,w)['status'],'blocked')

    def test_complete_canonical_selection_has_its_own_verdict(self):
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=self.prepare(Path(td));self.queue(wp,m,v,len(v['cases']))
            self.regression(wp,w)
            result=self.gate(wp,w)
            self.assertEqual(result['status'],'passed',result)
            self.assertEqual(result['tce_test_evidence']['status'],'passed')
            self.assertEqual(result['tce_test_evidence']['verified'],len(v['cases']))
            self.assertEqual(result['tce_test_evidence']['remaining'],0)

if __name__=='__main__':unittest.main()
