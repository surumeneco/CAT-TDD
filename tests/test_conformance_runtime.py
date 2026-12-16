from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cat-system' / 'scripts'))
import cat_flow as flow


def base_work():
    return {
        'schema': 'cat-work/v1',
        'id': 'demo.conformance.work',
        'entry': 'confirmed-spec',
        'mode': 'implementation',
        'flow': 'spec-implementation',
        'work_kind': 'implementation',
        'parent': '',
        'depends_on': [],
        'issue_ref': 'spec-entry',
        'project_entry_ref': 'project-entry',
        'normative': [{'uri': 'spec'}],
        'evidence': [{'uri': 'evidence'}],
        'specification': {'status': 'confirmed', 'decision_ref': 'decision', 'artifact_refs': ['demo.tce']},
        'scope': {'process_ids': ['demo.process'], 'changed_ids': [], 'preserved_ids': []},
        'technologies': [],
        'repositories': [],
        'checks': [],
        'gates': [],
    }


class ConformanceRuntimeTest(unittest.TestCase):
    def write_work(self, root, work):
        path = root / 'work.json'
        path.write_bytes(flow.json_bytes(work))
        return path

    def test_declared_conformance_pass_is_not_accepted_without_machine_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['gates'] = [{'id': 'process-closure', 'status': 'passed', 'evidence': 'review:claimed'}]
            path = self.write_work(root, work)
            status = flow.status_work(path, work)
            self.assertEqual(status['gates']['process-closure']['status'], 'not-run')

    def test_blocked_machine_gate_cannot_be_overridden_by_review_claim(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['gates'] = [{'id': 'process-closure', 'status': 'passed', 'evidence': 'review:claimed'}]
            path = self.write_work(root, work)
            target = root / '.cat-flow' / 'conformance'
            target.mkdir(parents=True)
            (target / 'process-closure.json').write_bytes(flow.json_bytes({
                'schema': 'cat-conformance-evidence/v1',
                'work_id': work['id'],
                'gate': 'process-closure',
                'context_sha256': flow.conformance_context_sha(work,'process-closure'),
                'input_sha256': {},
                'runtime_sha256': flow.conformance_runtime_fingerprint('process-closure',work),
                'verdict': 'blocked',
                'reason': 'deterministic failure',
                'supporting_evidence': None,
            }))
            status = flow.status_work(path, work)
            self.assertEqual(status['gates']['process-closure']['status'], 'blocked')

    def test_inconclusive_machine_gate_stays_inconclusive_despite_review_claim(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['gates'] = [{'id': 'process-closure', 'status': 'passed', 'evidence': 'review:independent'}]
            path = self.write_work(root, work)
            target = root / '.cat-flow' / 'conformance'
            target.mkdir(parents=True)
            (target / 'process-closure.json').write_bytes(flow.json_bytes({
                'schema': 'cat-conformance-evidence/v1',
                'work_id': work['id'],
                'gate': 'process-closure',
                'context_sha256': flow.conformance_context_sha(work,'process-closure'),
                'input_sha256': {},
                'runtime_sha256': flow.conformance_runtime_fingerprint('process-closure',work),
                'verdict': 'inconclusive',
                'reason': 'composition requires semantic review',
                'supporting_evidence': None,
            }))
            status = flow.status_work(path, work)
            self.assertEqual(status['gates']['process-closure']['status'], 'inconclusive')
            self.assertEqual(status['gates']['process-closure']['evidence'],
                             str(target / 'process-closure.json'))
            self.assertEqual(status['review_claims']['process-closure']['status'], 'unverified-claim')
            self.assertEqual(status['review_claims']['process-closure']['reference'],
                             'review:independent')
            self.assertIn('process-closure', status['independent_unverified_gates'])

    def test_all_conformance_gates_never_promote_review_reference(self):
        for gid in flow.CONFORMANCE_GATES:
            with self.subTest(gate=gid), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                work = base_work()
                work['gates'] = [{'id': gid, 'status': 'passed',
                                  'evidence': 'review:independent'}]
                path = self.write_work(root, work)
                target = root / '.cat-flow' / 'conformance'
                target.mkdir(parents=True)
                (target / (gid + '.json')).write_bytes(flow.json_bytes({
                    'schema': 'cat-conformance-evidence/v1',
                    'work_id': work['id'], 'gate': gid,
                    'context_sha256': flow.conformance_context_sha(work,gid),
                    'input_sha256': {},
                'runtime_sha256': flow.conformance_runtime_fingerprint(gid,work),
                    **({'repo_state_sha256': flow._implementation_repository_fingerprint(path, work)}
                       if gid == 'implementation-conformance' else {}),
                    'verdict': 'inconclusive', 'reason': 'unproved meaning',
                }))
                status = flow.status_work(path, work)
                self.assertEqual(status['gates'][gid]['status'], 'inconclusive')
                self.assertEqual(status['review_claims'][gid]['reference'],
                                 'review:independent')
                self.assertEqual(status['overall'], 'not-complete')

    def test_false_review_claim_remains_separate_when_machine_evidence_is_stale(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['gates'] = [{'id': 'model-conformance',
                              'status': 'passed',
                              'evidence': 'review:missing-or-other-work'}]
            path = self.write_work(root, work)
            evidence_dir = root / '.cat-flow' / 'conformance'
            evidence_dir.mkdir(parents=True)
            (evidence_dir / 'model-conformance.json').write_bytes(flow.json_bytes({
                'schema': 'cat-conformance-evidence/v1',
                'work_id': 'unrelated.work',
                'gate': 'model-conformance',
                'context_sha256': flow.conformance_context_sha(work,'model-conformance'),
                'input_sha256': {},
                'runtime_sha256': flow.conformance_runtime_fingerprint('model-conformance',work), 'verdict': 'inconclusive',
            }))
            report = flow.status_work(path, work)
            self.assertEqual(report['gates']['model-conformance']['status'], 'stale')
            self.assertEqual(report['review_claims']['model-conformance']['status'],
                             'unverified-claim')

    def test_machine_pass_remains_pass_with_separate_review_claim(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['gates'] = [{'id': 'model-conformance', 'status': 'passed',
                              'evidence': 'review:unverified'}]
            path = self.write_work(root, work)
            evidence_dir = root / '.cat-flow' / 'conformance'
            evidence_dir.mkdir(parents=True)
            (evidence_dir / 'model-conformance.json').write_bytes(flow.json_bytes({
                'schema': 'cat-conformance-evidence/v1',
                'work_id': work['id'], 'gate': 'model-conformance',
                'context_sha256': flow.conformance_context_sha(work,'model-conformance'),
                'input_sha256': {},
                'runtime_sha256': flow.conformance_runtime_fingerprint('model-conformance',work), 'verdict': 'passed',
            }))
            report = flow.status_work(path, work)
            self.assertEqual(report['gates']['model-conformance']['status'], 'passed')
            self.assertEqual(report['review_claims']['model-conformance']['status'],
                             'unverified-claim')

    def test_partial_local_tce_cannot_pass_process_closure_by_itself(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            for name in ('Process.md', 'PI.md', 'TCE.md'):
                (root / name).write_text('placeholder', encoding='utf-8')
            work['compilation'] = {
                'schema': 'cat-compile/v2',
                'process': 'Process.md',
                'pi': 'PI.md',
                'tce': 'TCE.md',
                'model': 'Model.json',
                'allow_draft': False,
            }
            path = self.write_work(root, work)

            def fake_run(argv, **kwargs):
                out = Path(argv[argv.index('-o') + 1])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps({
                    'coverage_requirement': 'partial',
                    'coverage_checks': {'submit': {'result': 'proved'}},
                }), encoding='utf-8')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(flow.subprocess, 'run', side_effect=fake_run):
                result = flow.conformance_work(path, work, 'process-closure')
            # A fabricated partial Model emitted from placeholder Sources
            # is not a Source-conformant partial specification. It must be
            # rejected, not merely treated as a real incomplete closed world.
            self.assertEqual(result['status'], 'blocked')
            self.assertIn('independent Source-to-Model', result['reason'])

    def test_unmapped_common_rule_or_domain_spec_blocks_normative_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            work['compilation'] = {
                'schema': 'cat-compile/v2',
                'process': 'Process.md',
                'pi': 'PI.md',
                'tce': 'TCE.md',
                'model': 'Model.md',
                'common_rules': ['CommonRule.md'],
                'domain_specs': ['DomainSpec.md'],
                'allow_draft': False,
            }
            for name in ('Process.md','PI.md','TCE.md'):
                (root/name).write_text('placeholder',encoding='utf-8')
            path = self.write_work(root, work)
            result = flow.conformance_work(path, work, 'process-closure')
            self.assertEqual(result['status'], 'blocked')
            self.assertIn('common_rule not found',result['reason'])
            with self.assertRaisesRegex(flow.Blocked, 'common_rule not found'):
                flow.compile_work(path, work, 'model', True)


    def test_implementation_gate_freshness_excludes_optional_fixture_diagnostics(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);work=base_work()
            work['compilation']={'schema':'cat-compile/v2','process':'Process.md',
                                 'pi':'PI.md','tce':'TCE.md','model':'Model.json',
                                 'obligations':'Obligations.json',
                                 'allow_draft':False}
            for name in ('Process.md','PI.md','TCE.md','Model.json','Obligations.json'):
                (root/name).write_text('{}',encoding='utf-8')
            (root/'fixture.json').write_text('{"version":1}',encoding='utf-8')
            (root/'runner.py').write_text('print("pass")',encoding='utf-8')
            (root/'Registry.json').write_text(json.dumps({'entries':[{
                'fixture':{'path':'fixture.json','sha256':'0'*64},
                'runner':{'path':'runner.py','sha256':'0'*64}}]}),encoding='utf-8')
            work_path=self.write_work(root,work)
            before=flow.conformance_input_hashes(work_path,work,'implementation-conformance')
            self.assertNotIn('verifier:1:runner',before)
            (root/'runner.py').write_text('print("changed")',encoding='utf-8')
            after=flow.conformance_input_hashes(work_path,work,'implementation-conformance')
            self.assertEqual(before,after)
            (root/'fixture.json').write_text('{"version":2}',encoding='utf-8')
            final=flow.conformance_input_hashes(work_path,work,'implementation-conformance')
            self.assertEqual(after,final)

    def test_implementation_obligations_require_trace_and_method(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            obligations = root / 'obligations.json'
            obligations.write_text(json.dumps({
                'schema': 'cat-implementation-obligations/v1',
                'items': [
                    {'category': category, 'status': 'passed', 'evidence': 'e:' + category}
                    for category in ('interface', 'capability',
                                     'domain', 'implementation-constraint')
                ],
            }), encoding='utf-8')
            work['compilation'] = {
                'schema': 'cat-compile/v2',
                'process': 'Process.md',
                'pi': 'PI.md',
                'tce': 'TCE.md',
                'model': 'Model.md',
                'obligations': 'obligations.json',
                'allow_draft': False,
            }
            path = self.write_work(root, work)
            with patch.object(flow, 'obligations_work', return_value={'status':'passed'}):
                with self.assertRaisesRegex(flow.Blocked, 'source_ref'):
                    flow.conformance_work(path, work, 'implementation-conformance')


    def test_implementation_receipt_stales_when_check_changes_without_spec_change(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            work=base_work()
            for name in ('Process.md','PI.md','TCE.md'):
                (root/name).write_text('fixture '+name,encoding='utf-8')
            work['compilation']={'process':'Process.md','pi':'PI.md','tce':'TCE.md'}
            # Use existing receipt machinery to isolate the context dependency.
            work['checks']=[{'id':'browser-real','stage':'implementation-conformance',
                            'cwd':'@work','argv':['node','first.mjs'],
                            'runner':'junit','input_paths':[],'test_ids':['case']}]
            wp=self.write_work(root,work)
            for kind in ('process-closure','model-conformance','implementation-conformance'):
                flow.record_conformance_evidence(wp,work,kind,{'status':'inconclusive'})
            work['checks'][0]['argv']=['node','different.mjs']
            wp.write_bytes(flow.json_bytes(work))
            for kind in ('process-closure','model-conformance'):
                self.assertEqual(flow.conformance_evidence_status(wp,work,kind)['status'],'inconclusive')
            result=flow.conformance_evidence_status(wp,work,'implementation-conformance')
            self.assertEqual(result['status'],'stale',result)
            self.assertIn('context',result['reason'])

    def test_semantic_gates_survive_connection_changes_but_not_semantic_inputs(self):
        from test_cat_compile_readable import write_v2
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=base_work()
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace(
                    'status: draft','status: confirmed').replace(
                    "decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            work['compilation']={'process':process.name,'pi':pi.name,'tce':tce.name,
                                 'model':'Model.json','allow_draft':False}
            wp=self.write_work(root,work)
            def gates():
                return {gate:flow.conformance_evidence_status(wp,work,gate)['status']
                        for gate in ('process-closure','model-conformance')}
            for phase in ('process-closure','model','model-conformance'):
                if phase=='model':
                    r=flow.compile_work(wp,work,phase,False)
                else:
                    r=flow.conformance_work(wp,work,phase)
                    flow.record_conformance_evidence(wp,work,phase,r)
                self.assertEqual(r['status'],'passed',r)
            accepted={'process-closure':'passed','model-conformance':'passed'}
            self.assertEqual(gates(),accepted)
            work['technologies']=['JUnit']
            work['repositories']=[{'name':'app','path':'app','allowed_paths':['src/*']}]
            work['compilation'].update(binding='Binding.json',vectors='Vectors.json',
                                       queue='Queue.json',tests_output='tests/current.java',
                                       obligations='Obligations.json')
            self.write_work(root,work)
            self.assertEqual(gates(),accepted)
            work['scope']['changed_ids']=['demo.change']
            self.write_work(root,work)
            self.assertEqual(gates(),accepted)
            model=root/'Model.json';original=model.read_bytes()
            model.write_bytes(original+b' ')
            self.assertEqual(gates(),{'process-closure':'passed','model-conformance':'stale'})
            model.write_bytes(original)
            self.assertEqual(gates(),accepted)
            work['scope']['process_ids']=['other.process']
            self.assertEqual(set(gates().values()),{'stale'})
            work['scope']['process_ids']=['demo.process']
            self.assertEqual(gates(),accepted)
            work['specification']['decision_ref']='different-authority'
            self.assertEqual(set(gates().values()),{'stale'})
            work['specification']['decision_ref']='decision'
            self.assertEqual(gates(),accepted)
            work['compilation']['verifier_registry']='retired.json'
            self.assertEqual(set(gates().values()),{'stale'})
            del work['compilation']['verifier_registry']
            self.assertEqual(gates(),accepted)
            tce.write_bytes(tce.read_bytes()+b'\n')
            self.assertEqual(set(gates().values()),{'stale'})

    def test_cli_conformance_never_stamps_changed_source_with_old_result(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from test_cat_compile_readable import write_v2
        for kind in ('process-closure', 'model-conformance'):
            with self.subTest(gate=kind), tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve();work=base_work()
                process,pi,tce=write_v2(root,False)
                for source in (process,pi,tce):
                    source.write_text(source.read_text(encoding='utf-8').replace(
                        'status: draft','status: confirmed').replace(
                        "decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
                work['compilation']={'schema':'cat-compile/v2','process':process.name,
                                     'pi':pi.name,'tce':tce.name,'model':'Model.json',
                                     'allow_draft':False}
                wp=self.write_work(root,work)
                if kind=='model-conformance':
                    self.assertEqual(flow.compile_work(wp,work,'model',False)['status'],'passed')
                args=['conformance','--work',str(wp),'--kind',kind]
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(flow.main(args),0)
                result=json.loads(out.getvalue())
                self.assertEqual(result['status'],'passed',result)
                receipt=Path(result['evidence']);original=receipt.read_bytes()
                real=flow.conformance_work
                def change_after_evaluation(p,w,k):
                    result=real(p,w,k)
                    self.assertEqual(result['status'],'passed',result)
                    tce.write_text(tce.read_text(encoding='utf-8').replace(
                        'not input.enabled','input.enabled'),encoding='utf-8')
                    return result
                with patch.object(flow,'conformance_work',side_effect=change_after_evaluation):
                    with redirect_stdout(StringIO()) as out:
                        self.assertEqual(flow.main(args),2)
                result=json.loads(out.getvalue())
                self.assertEqual(result['status'],'blocked',result)
                self.assertIn('changed during execution',result['reason'])
                self.assertEqual(receipt.read_bytes(),original)
                self.assertEqual(flow.conformance_evidence_status(wp,work,kind)['status'],'stale')
                self.assertNotEqual(real(wp,work,kind)['status'],'passed')

    def test_cli_conformance_compares_reloaded_work_at_the_selected_gate_scope(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from test_cat_compile_readable import write_v2
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=base_work()
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace(
                    'status: draft','status: confirmed').replace(
                    "decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            work['compilation']={'schema':'cat-compile/v2','process':process.name,
                                 'pi':pi.name,'tce':tce.name,'model':'Model.json',
                                 'allow_draft':False}
            wp=self.write_work(root,work)
            args=['conformance','--work',str(wp),'--kind','process-closure']
            real=flow.conformance_work
            for field,value,expected in [('technologies',['JUnit'],'passed'),
                                          ('decision_ref','different-authority','blocked')]:
                def change_after_evaluation(p,w,k):
                    result=real(p,w,k)
                    self.assertEqual(result['status'],'passed',result)
                    current=json.loads(wp.read_bytes())
                    if field=='technologies':current[field]=value
                    else:current['specification'][field]=value
                    wp.write_bytes(flow.json_bytes(current))
                    return result
                with patch.object(flow,'conformance_work',side_effect=change_after_evaluation):
                    with redirect_stdout(StringIO()) as out:
                        self.assertEqual(flow.main(args),0 if expected=='passed' else 2)
                result=json.loads(out.getvalue())
                self.assertEqual(result['status'],expected,result)
                _,current=flow.work_file(str(wp))
                self.assertEqual(flow.conformance_evidence_status(wp,current,'process-closure')['status'],
                                 'passed' if expected=='passed' else 'stale')

    def test_cli_implementation_gate_rejects_repository_change_during_execution(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from test_cat_compile_readable import write_v2
        for mutation in ('head','file'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve();work=base_work()
                process,pi,tce=write_v2(root,False)
                for source in (process,pi,tce):
                    source.write_text(source.read_text(encoding='utf-8').replace(
                        'status: draft','status: confirmed').replace(
                        "decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
                repo=root/'repo';repo.mkdir()
                source=repo/'service.py';source.write_text('SERVICE = 1\n',encoding='utf-8')
                def git(*args):
                    return subprocess.run(['git','-C',str(repo),*args],check=True,
                                          capture_output=True,text=True).stdout.strip()
                author=('-c','user.email=cat@example.test','-c','user.name=CAT Test')
                git('init','-q');git('add','service.py');git(*author,'commit','-qm','first')
                work['repositories']=[{'name':'source','path':'repo',
                                       'allowed_paths':['**'],'production_paths':['service.py']}]
                work['compilation']={'schema':'cat-compile/v2','process':process.name,
                                     'pi':pi.name,'tce':tce.name,'model':'Model.json',
                                     'obligations':'Obligations.json','allow_draft':False}
                wp=self.write_work(root,work)
                self.assertEqual(flow.compile_work(wp,work,'model',False)['status'],'passed')
                self.assertEqual(flow.obligations_work(wp,work)['status'],'passed')
                args=['conformance','--work',str(wp),'--kind','implementation-conformance']
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(flow.main(args),0)
                initial=json.loads(out.getvalue())
                # No actual Interface/Queue evidence: this genuine Gate is
                # inconclusive, never a fabricated implementation pass.
                self.assertEqual(initial['status'],'inconclusive',initial)
                receipt=Path(initial['evidence']);original=receipt.read_bytes()
                real=flow.conformance_work
                def change_after_evaluation(p,w,k):
                    result=real(p,w,k)
                    self.assertEqual(result['status'],'inconclusive',result)
                    if mutation=='head':git(*author,'commit','--allow-empty','-qm','new head')
                    else:source.write_text('SERVICE = 2\n',encoding='utf-8')
                    return result
                with patch.object(flow,'conformance_work',side_effect=change_after_evaluation):
                    with redirect_stdout(StringIO()) as out:
                        self.assertEqual(flow.main(args),2)
                result=json.loads(out.getvalue())
                self.assertEqual(result['status'],'blocked',result)
                self.assertIn('changed during execution',result['reason'])
                self.assertEqual(receipt.read_bytes(),original)
                self.assertEqual(flow.conformance_evidence_status(wp,work,'implementation-conformance')['status'],'stale')

    def test_implementation_review_handoff_uses_only_current_unproved_obligations(self):
        from test_cat_compile_readable import write_v2
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=base_work()
            subprocess.run(['git','init','-q',str(root)],check=True,capture_output=True)
            (root/'.gitignore').write_text('.cat-flow/\n',encoding='utf-8')
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace(
                    'status: draft','status: confirmed').replace(
                    "decision_ref: ''",'decision_ref: https://example.org/synthetic-test-only'),encoding='utf-8')
            work['compilation']={'schema':'cat-compile/v2','process':process.name,
                                 'pi':pi.name,'tce':tce.name,'model':'Model.json',
                                 'obligations':'Obligations.json','allow_draft':False}
            wp=self.write_work(root,work)
            def cli(*args):
                from contextlib import redirect_stdout,redirect_stderr
                from io import StringIO
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                return code,json.loads(out.getvalue() or err.getvalue())
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),
                         ('conformance','--kind','model-conformance'),('obligations',)]:
                code,result=cli(*args);self.assertEqual(code,0,result);self.assertEqual(result['status'],'passed',result)
            code,result=cli('conformance','--kind','implementation-conformance')
            self.assertEqual(code,0,result);self.assertEqual(result['status'],'inconclusive',result)
            receipt=Path(result['evidence']);receipt_bytes=receipt.read_bytes()
            evaluated=Path(result['evaluated_obligations']);original=evaluated.read_bytes()
            report=json.loads(original);expected=[item for item in report['items'] if item['status']=='inconclusive']
            self.assertTrue(expected);self.assertTrue(any(item['status']=='passed' for item in report['items']))
            handoff_args=('handoff','--stage','implementation-conformance','--conditional','inconclusive')
            finish_args=('guard','--stage','implementation-conformance','--phase','finish','--conditional','inconclusive')
            for changed in (None,original+b' '):
                if changed is None:evaluated.unlink()
                else:evaluated.write_bytes(changed)
                self.assertEqual(cli('status')[1]['gates']['implementation-conformance']['status'],'stale')
                self.assertEqual(cli(*handoff_args)[0],2)
                evaluated.write_bytes(original)
            # Removing the output identity cannot retain a current aggregate receipt.
            missing=json.loads(receipt_bytes);del missing['evaluated_obligations']
            receipt.write_bytes(flow.json_bytes(missing))
            self.assertEqual(cli('status')[1]['gates']['implementation-conformance']['status'],'stale')
            self.assertEqual(cli(*handoff_args)[0],2)
            receipt.write_bytes(receipt_bytes)
            code,handoff=cli(*handoff_args);self.assertEqual(code,0,handoff)
            self.assertEqual(handoff['permissions']['commands'],[])
            self.assertEqual(handoff['permissions']['write'],['Review'])
            context=handoff['review_context']
            self.assertEqual(context['receipt'],{'path':str(receipt),'sha256':flow.sha(receipt_bytes)})
            self.assertEqual(context['evaluated_obligations'],{'path':str(evaluated),'sha256':flow.sha(original)})
            self.assertEqual(context['obligations'],expected)
            self.assertEqual(context['tce_test_evidence']['status'],'not-run')
            review=root/'Lifecycle/CAT/Reviews/implementation.md';review.parent.mkdir(parents=True)
            review.write_text('Independent interpretation, no Gate promotion.',encoding='utf-8')
            code,finish=cli(*finish_args);self.assertEqual(code,0,finish);self.assertEqual(finish['status'],'passed')
            self.assertEqual(receipt.read_bytes(),receipt_bytes);self.assertEqual(evaluated.read_bytes(),original)
            self.assertEqual(cli('status')[1]['gates']['implementation-conformance']['status'],'inconclusive')
            # Even a changed evidence file in a Git-ignored cache cannot be
            # handed back as the same reviewed evidence.
            code,handoff=cli(*handoff_args);self.assertEqual(code,0,handoff)
            evaluated.write_bytes(original+b' ')
            code,finish=cli(*finish_args);self.assertEqual(code,2,finish)
            self.assertEqual(finish['status'],'blocked')
            self.assertTrue(any('conformance review evidence changed' in x.get('reason','') for x in finish['violations']))

    def test_spec_closure_alias_uses_existing_closure_receipt_and_review_only_permissions(self):
        from test_cat_compile_readable import write_v2
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=base_work()
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace(
                    'status: draft','status: confirmed').replace(
                    "decision_ref: ''",'decision_ref: https://example.org/synthetic-test-only'),encoding='utf-8')
            partial=tce.read_text(encoding='utf-8').replace('Coverage requirement: closed','Coverage requirement: partial')
            tce.write_text('\n'.join(line for line in partial.splitlines() if not line.startswith('| demo.reject |'))+'\n',encoding='utf-8')
            work.update(flow='code-to-spec',entry='existing-code',work_kind='specification')
            work['compilation']={'schema':'cat-compile/v2','process':process.name,
                                 'pi':pi.name,'tce':tce.name,'model':'Model.json','allow_draft':False}
            wp=self.write_work(root,work)
            for stage in ('process-closure','model-conformance','implementation-conformance','spec-closure'):
                permissions=flow.execution_route(work,stage,'inconclusive')['permissions']
                self.assertEqual(permissions['commands'],[])
                self.assertEqual(permissions['write'],['Review'])
                self.assertIn('execution-evidence',permissions['read'])
            with self.assertRaises(flow.Blocked):
                flow.handoff_work(wp,work,'spec-closure','inconclusive')
            result=flow.record_conformance_evidence(wp,work,'process-closure',
                    flow.conformance_work(wp,work,'process-closure'))
            self.assertEqual(result['status'],'inconclusive',result)
            alias=root/'..'/root.name/wp.name
            handoff=flow.handoff_work(alias,work,'spec-closure','inconclusive')
            self.assertEqual(handoff['route_status'],'ready',handoff)
            self.assertEqual(handoff['review_context']['receipt']['path'],result['evidence'])
            self.assertEqual(flow.guard_work(wp,work,'spec-closure','finish','inconclusive')['status'],'passed')

    def test_final_gate_freshness_binds_independent_predecessor_verdicts(self):
        # Receipt lifecycle fixture, not a real product pass.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=base_work()
            for name in ('Process.md','PI.md','TCE.md'):
                (root/name).write_text('fixture '+name,encoding='utf-8')
            work['compilation']={'process':'Process.md','pi':'PI.md','tce':'TCE.md'}
            wp=self.write_work(root,work)
            def record(gate,status):
                return flow.record_conformance_evidence(wp,work,gate,{'status':status})
            def final():
                return flow.conformance_evidence_status(wp,work,'implementation-conformance')
            for gate in ('process-closure','model-conformance'):
                record(gate,'passed')
            record('implementation-conformance','passed')
            self.assertEqual(final()['status'],'passed')
            record('model-conformance','blocked')
            self.assertEqual(final()['status'],'stale')
            record('implementation-conformance','passed')
            self.assertEqual(final()['status'],'stale')
            record('model-conformance','passed')
            self.assertEqual(final()['status'],'stale')
            record('implementation-conformance','passed')
            self.assertEqual(final()['status'],'passed')

    def test_gate_receipt_stales_on_runtime_script_change_without_source_change(self):
        """U06: new CAT verifier semantics invalidate old Gate receipts."""
        for gate in flow.CONFORMANCE_GATES:
            with self.subTest(gate=gate), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                installed = root / 'installed'
                scripts = installed / 'scripts'
                scripts.mkdir(parents=True)
                (scripts / 'cat_flow.py').write_bytes(b'# gate runtime version one\n')
                config = installed / 'config'
                config.mkdir()
                (config / 'routing.json').write_bytes(b'{"schema":"cat-routing/v2"}\n')
                work = base_work()
                for name in ('Process.md','PI.md','TCE.md'):
                    (root / name).write_text('fixture '+name, encoding='utf-8')
                work['compilation']={'process':'Process.md','pi':'PI.md','tce':'TCE.md'}
                path = self.write_work(root, work)
                # Simulate an actual runtime installation update; Source and
                # Work are byte-identical across both evaluations.
                with patch.object(flow, 'ROOT', installed):
                    flow.record_conformance_evidence(path, work, gate,
                        {'status': 'inconclusive', 'reason': 'bounded evidence'})
                    self.assertEqual(
                        flow.conformance_evidence_status(path, work, gate)['status'],
                        'inconclusive')
                    (scripts / 'cat_flow.py').write_bytes(b'# gate runtime version two\n')
                    verdict = flow.conformance_evidence_status(path, work, gate)
                self.assertEqual(verdict['status'], 'stale', verdict)
                self.assertIn('runtime', verdict['reason'])

    def test_runtime_freshness_tracks_adopted_technology_only_after_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);installed=root/'installed'
            scripts=installed/'scripts';scripts.mkdir(parents=True)
            (scripts/'cat_flow.py').write_bytes(b'# fixed CAT gate\n')
            config=installed/'config';config.mkdir()
            routing=config/'routing.json'
            catalogue={'schema':'cat-routing/v2','technology_skills':{'TypeScript':'tech-typescript','Java':'tech-java'},
                       'implementation_profiles':{'conformance_binding':{'technologies':['TypeScript'],
                           'script':'skills/tech-typescript/scripts/cat_typescript_conformance.py','constraint':False}}}
            routing.write_bytes(flow.json_bytes(catalogue))
            tech=installed/'skills'/'tech-typescript'/'scripts';tech.mkdir(parents=True)
            inspector=tech/'cat_typescript_conformance.py';inspector.write_bytes(b'# inspector v1\n')
            ast=tech/'cat_typed_data_capabilities.mjs';ast.write_bytes(b'// AST v1\n')
            other=installed/'skills'/'tech-java'/'scripts';other.mkdir(parents=True)
            java=other/'inspect.py';java.write_bytes(b'# Java\n')
            for name in ('Process.md','PI.md','TCE.md','binding.json'):
                (root/name).write_text('fixture '+name,encoding='utf-8')
            with patch.object(flow,'ROOT',installed),patch.object(flow,'CATALOG',routing):
                for adopted in (['Java'],['TypeScript'],['Java','TypeScript']):
                    work=base_work();work['technologies']=adopted
                    work['compilation']={'process':'Process.md','pi':'PI.md','tce':'TCE.md'}
                    if 'TypeScript' in adopted:work['compilation']['conformance_binding']='binding.json'
                    wp=self.write_work(root,work)
                    def record():
                        for gate in flow.CONFORMANCE_GATES:
                            flow.record_conformance_evidence(wp,work,gate,{'status':'inconclusive','reason':'bounded evidence'})
                    def statuses():
                        return {g:flow.conformance_evidence_status(wp,work,g)['status'] for g in flow.CONFORMANCE_GATES}
                    record()
                    self.assertEqual(set(statuses().values()),{'inconclusive'})
                    for target in (inspector,ast):
                        target.write_bytes(target.read_bytes()+b'\n')
                        states=statuses()
                        self.assertEqual(states['process-closure'],'inconclusive',states)
                        self.assertEqual(states['model-conformance'],'inconclusive',states)
                        self.assertEqual(states['implementation-conformance'],
                            'stale' if 'TypeScript' in adopted else 'inconclusive',states)
                        record()
                    routing.write_bytes(routing.read_bytes()+b'\n')
                    self.assertEqual(set(statuses().values()),{'stale'})
                    record()

    def test_gate_receipt_cannot_drop_or_rebind_its_runtime_fingerprint(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = base_work()
            for name in ('Process.md','PI.md','TCE.md'):
                (root / name).write_text('fixture '+name, encoding='utf-8')
            work['compilation']={'process':'Process.md','pi':'PI.md','tce':'TCE.md'}
            path = self.write_work(root, work)
            outcome = flow.record_conformance_evidence(path, work, 'model-conformance',
                {'status':'inconclusive', 'reason':'synthetic gate fixture'})
            receipt = Path(outcome['evidence'])
            original = json.loads(receipt.read_bytes())
            self.assertEqual(flow.conformance_evidence_status(path, work,
                             'model-conformance')['status'], 'inconclusive')
            missing = dict(original)
            del missing['runtime_sha256']
            receipt.write_bytes(flow.json_bytes(missing))
            self.assertEqual(flow.conformance_evidence_status(path, work,
                             'model-conformance')['status'], 'stale')
            rebound = dict(original)
            rebound['runtime_sha256'] = '0'*64
            receipt.write_bytes(flow.json_bytes(rebound))
            self.assertEqual(flow.conformance_evidence_status(path, work,
                             'model-conformance')['status'], 'stale')

    def test_observed_input_inventory_is_repo_scoped_and_technology_independent(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            work=base_work();work['repositories']=[{'name':'app','path':'app','allowed_paths':[]}]
            source=repo/'actual';source.write_bytes(b'actual dependency')
            outside=root/'outside';outside.write_bytes(source.read_bytes())
            base={'technology':'fixture','status':'inconclusive','observed_input_repository':'app'}
            def verify(paths,**updates):
                flow.require_current_observed_inputs(root/'Work.json',work,[{
                    **base,'observed_input_sha256':paths,**updates}])
            digest=flow.sha(source.read_bytes())
            verify({'actual':digest})
            for paths,updates in [({'../outside':digest},{}),({str(outside):digest},{}),
                                  ({'actual':'0'*64},{}),({'missing':digest},{}),
                                  ({'actual':digest},{'observed_input_repository':'other'})]:
                with self.subTest(paths=paths,updates=updates),self.assertRaises(flow.Blocked):
                    verify(paths,**updates)

    def test_real_typescript_observed_ignored_dependency_freshness(self):
        import os
        import shutil
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from test_cat_compile_readable import write_v2
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            installed=repo/'node_modules'/'typescript'
            shutil.copytree(package,installed)
            version=json.loads((installed/'package.json').read_bytes())['version']
            (repo/'package-lock.json').write_bytes(flow.json_bytes({
                'packages':{'node_modules/typescript':{'version':version}}}))
            (repo/'package.json').write_text('{"private":true}',encoding='utf-8')
            (repo/'.gitignore').write_text('node_modules/\nignored/\n',encoding='utf-8')
            (repo/'api.ts').write_text('export function submit(enabled:boolean,ready:boolean) { return {accepted:enabled,ready:ready||enabled}; }\n',encoding='utf-8')
            (repo/'tsconfig.json').write_bytes(flow.json_bytes({'extends':'./ignored/base.json','files':['api.ts']}))
            ignored=repo/'ignored';ignored.mkdir()
            config=ignored/'base.json';original=flow.json_bytes({'compilerOptions':{'target':'ES2020','strict':True}})
            changed=flow.json_bytes({'compilerOptions':{'target':'ES2022','strict':True}})
            config.write_bytes(original)
            def git(*args):
                return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q');git('add','.');git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm','fixture')
            self.assertNotIn('ignored/base.json',git('ls-files'))
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            binding=root/'Binding.json';binding.write_bytes(flow.json_bytes({
                'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                'interface_symbols':{'submit':'submit_op'},'capabilities':{},
                'capability_analysis':'primitive-pure-functions/v1'}))
            work=base_work();work['technologies']=['TypeScript'];work['repositories']=[{
                'name':'app','path':'app','allowed_paths':['api.ts'],'production_paths':['api.ts'],'test_paths':[]}]
            work['compilation']={'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,
                'model':'Model.json','obligations':'Obligations.json','conformance_binding':binding.name,'allow_draft':False}
            wp=self.write_work(root,work)
            def cli(*args,exit_code=0):
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                result=json.loads(out.getvalue() or err.getvalue())
                self.assertEqual(code,exit_code,result)
                return result
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),
                         ('conformance','--kind','model-conformance'),('obligations',)]:
                self.assertEqual(cli(*args)['status'],'passed')
            gate='implementation-conformance';args=('conformance','--kind',gate)
            result=cli(*args);self.assertEqual(result['status'],'inconclusive',result)
            discovery=result['technology_results'][0]['source_discovery']
            self.assertEqual(discovery['status'],'candidate',discovery)
            self.assertEqual(discovery['source_sha256']['ignored/base.json'],flow.sha(original))
            receipt=Path(result['evidence']);saved=receipt.read_bytes()
            state=lambda:flow.conformance_evidence_status(wp,work,gate)['status']
            self.assertEqual(state(),'inconclusive')
            (ignored/'unrelated-cache').write_text('arbitrary',encoding='utf-8')
            self.assertEqual(state(),'inconclusive')
            compiler=installed/'lib/typescript.js';compiler_bytes=compiler.read_bytes()
            compiler.write_bytes(compiler_bytes+b'\n// changed after inspection\n')
            self.assertEqual(state(),'stale')
            compiler.write_bytes(compiler_bytes);self.assertEqual(state(),'inconclusive')
            config.write_bytes(changed)
            self.assertEqual(state(),'stale')
            self.assertIn('ignored/base.json',flow.conformance_evidence_status(wp,work,gate)['reason'])
            self.assertEqual(cli('handoff','--stage',gate,'--conditional','inconclusive',exit_code=2)['status'],'blocked')
            config.unlink();self.assertEqual(state(),'stale')
            config.write_bytes(original);self.assertEqual(state(),'inconclusive')
            self.assertEqual(cli('handoff','--stage',gate,'--conditional','inconclusive')['route_status'],'ready')
            config.write_bytes(changed)
            self.assertEqual(cli('guard','--stage',gate,'--phase','finish','--conditional','inconclusive',exit_code=2)['status'],'blocked')
            config.write_bytes(original)
            real=flow.conformance_work
            def mutate_after_inspection(p,w,k):
                result=real(p,w,k)
                config.write_bytes(changed)
                return result
            with patch.object(flow,'conformance_work',side_effect=mutate_after_inspection):
                self.assertEqual(cli(*args,exit_code=2)['status'],'blocked')
            self.assertEqual(receipt.read_bytes(),saved)
            self.assertEqual(state(),'stale')
            self.assertEqual(cli(*args)['status'],'inconclusive')
            self.assertEqual(state(),'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'process-closure')['status'],'passed')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'model-conformance')['status'],'passed')

    def test_proved_capability_refutation_is_aggregated_without_overclaiming(self):
        import os
        import shutil
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from test_cat_compile_readable import write_v2
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            installed=repo/'node_modules'/'typescript';shutil.copytree(package,installed)
            version=json.loads((installed/'package.json').read_bytes())['version']
            (repo/'package-lock.json').write_bytes(flow.json_bytes({'packages':{'node_modules/typescript':{'version':version}}}))
            (repo/'package.json').write_text('{"private":true}',encoding='utf-8')
            (repo/'.gitignore').write_text('node_modules/\n',encoding='utf-8')
            source=repo/'api.ts'
            pure='export const submit=(enabled:boolean,ready:boolean)=>({accepted:enabled,ready:ready});'
            source.write_text(pure,encoding='utf-8')
            process,pi,tce=write_v2(root,False)
            for artifact in (process,pi,tce):
                artifact.write_text(artifact.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/synthetic-test-only'),encoding='utf-8')
            binding=root/'Binding.json';binding.write_bytes(flow.json_bytes({
                'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                'interface_symbols':{'submit':'submit_op'},'capabilities':{},
                'capability_analysis':'typed-data-functions/v1'}))
            work=base_work();work['technologies']=['TypeScript']
            work['repositories']=[{'name':'app','path':'app','allowed_paths':['api.ts'],'production_paths':['api.ts'],'test_paths':[]}]
            work['compilation']={'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,
                'model':'Model.json','obligations':'Obligations.json','conformance_binding':binding.name,'allow_draft':False}
            # A real, independently declared check of a source property. Its
            # success must not erase a closed-set contradiction or prove TCE.
            checker=repo/'check.py'
            checker.write_text("import sys\nfrom pathlib import Path\nfrom xml.etree.ElementTree import Element, SubElement, ElementTree\n"
                "ok='export const submit=' in Path('api.ts').read_text(encoding='utf-8')\n"
                "suite=Element('testsuite',tests='1',failures=str(int(not ok)))\n"
                "case=SubElement(suite,'testcase',name='entrypoint-present')\n"
                "if not ok: SubElement(case,'failure')\n"
                "ElementTree(suite).write(sys.argv[1],encoding='utf-8')\nsys.exit(0 if ok else 1)\n",encoding='utf-8')
            work['repositories'][0]['test_paths']=['check.py']
            work['checks']=[{'id':'independent','stage':'implementation-conformance','runner':'junit',
                'cwd':'@repo:app','argv':[sys.executable,'check.py','{report}'],'test_ids':['entrypoint-present'],
                'input_paths':['check.py','api.ts'],'output_paths':[]}]
            wp=self.write_work(root,work)
            def cli(*args,exit_code=0):
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                result=json.loads(out.getvalue() or err.getvalue());self.assertEqual(code,exit_code,result);return result
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),('conformance','--kind','model-conformance'),('obligations',)]:
                self.assertEqual(cli(*args)['status'],'passed')
            gate='implementation-conformance';args=('conformance','--kind',gate)
            cases=[('clock',pure.replace('ready:ready','ready:Date.now()')),
                   ('network','export const submit=(enabled:boolean,ready:boolean)=>{void fetch("https://example.org/api");return {accepted:enabled,ready:ready};};')]
            for kind,code in cases:
                with self.subTest(kind=kind):
                    source.write_text(code,encoding='utf-8')
                    self.assertEqual(cli('run','--id','independent','--execute')['verdict'],'passed')
                    result=cli(*args,exit_code=2)
                    self.assertEqual(result['status'],'blocked',result)
                    self.assertIn('evaluated_obligations',result)
                    items={i['id']:i for i in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
                    self.assertEqual(items['capability.closed-set']['status'],'failed',items)
                    self.assertTrue(items['capability.closed-set']['evidence'])
                    self.assertEqual(items['interface-set.closed']['status'],'inconclusive')
                    self.assertEqual(items['domain.semantic-map']['status'],'passed')
                    self.assertEqual(result['tce_test_evidence']['status'],'not-run')
                    self.assertEqual(result['implementation_checks']['independent']['status'],'passed')
                    technology,=result['technology_results']
                    self.assertEqual(technology['refuted_obligation_ids'],['capability.closed-set'])
                    self.assertEqual(technology['covered_obligation_ids'],[])
                    self.assertEqual(flow.conformance_evidence_status(wp,work,gate)['status'],'blocked')
                    source.write_text(pure,encoding='utf-8')
                    self.assertEqual(flow.conformance_evidence_status(wp,work,gate)['status'],'stale')
                    self.assertEqual(flow.conformance_evidence_status(wp,work,'process-closure')['status'],'passed')
            result=cli(*args)
            self.assertEqual(result['status'],'inconclusive')
            items={i['id']:i for i in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
            self.assertNotEqual(items['capability.closed-set']['status'],'failed')
            self.assertEqual(result['implementation_checks']['independent']['status'],'stale')

    def test_proved_return_record_refutation_is_bound_to_provide_operation(self):
        import os
        import shutil
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from test_cat_compile_readable import write_v2
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            installed=repo/'node_modules'/'typescript';shutil.copytree(package,installed)
            version=json.loads((installed/'package.json').read_bytes())['version']
            (repo/'package-lock.json').write_bytes(flow.json_bytes({'packages':{'node_modules/typescript':{'version':version}}}))
            (repo/'package.json').write_text('{"private":true,"type":"module"}',encoding='utf-8')
            (repo/'.gitignore').write_text('node_modules/\n',encoding='utf-8')
            source=repo/'api.ts'
            process,pi,tce=write_v2(root,False)
            for artifact in (process,pi,tce):
                artifact.write_text(artifact.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/synthetic-test-only'),encoding='utf-8')
            pi.write_text(pi.read_text(encoding='utf-8').replace('| submit_op | accept | submit |',
                '| submit_op | accept | submit |\n| reply | provide | — |'),encoding='utf-8')
            pure='export function reply(enabled:boolean){return {accepted:enabled};}'
            source.write_text(pure,encoding='utf-8')
            binding=root/'Binding.json';binding.write_bytes(flow.json_bytes({
                'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                'interface_symbols':{'reply':'reply'},'capabilities':{},
                'capability_analysis':'typed-data-functions/v1',
                'return_record_fields':{'reply':{'accepted':'output.accepted'}}}))
            work=base_work();work['technologies']=['TypeScript']
            work['repositories']=[{'name':'app','path':'app','allowed_paths':['api.ts'],'production_paths':['api.ts'],'test_paths':[]}]
            work['compilation']={'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,
                'model':'Model.json','obligations':'Obligations.json','conformance_binding':binding.name,'allow_draft':False}
            wp=self.write_work(root,work)
            def cli(*args,exit_code=0):
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                result=json.loads(out.getvalue() or err.getvalue());self.assertEqual(code,exit_code,result);return result
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),('conformance','--kind','model-conformance'),('obligations',)]:
                self.assertEqual(cli(*args)['status'],'passed')
            gate='implementation-conformance';args=('conformance','--kind',gate)
            cases=[('extra',pure.replace('accepted:enabled','accepted:enabled,debug:true'),{'accepted':True,'debug':True}),
                   ('missing',pure.replace('accepted:enabled',''),{}),
                   ('wrong-type',pure.replace('accepted:enabled','accepted:"yes"'),{'accepted':'yes'})]
            for kind,code,actual in cases:
                with self.subTest(kind=kind):
                    source.write_text(code,encoding='utf-8')
                    # Independent actual TypeScript compilation and execution, not
                    # a type annotation or a projected Driver's observations.
                    emitted=repo/'out'
                    subprocess.run(['node',str(installed/'lib/tsc.js'),'--target','ES2022','--module','NodeNext',
                                    '--outDir',str(emitted),'--strict',str(source)],cwd=repo,check=True,capture_output=True,text=True)
                    output=subprocess.check_output(['node','--input-type=module','-e',
                        "import {reply} from './out/api.js'; console.log(JSON.stringify(reply(true)));"],cwd=repo,text=True)
                    self.assertEqual(json.loads(output),actual)
                    result=cli(*args,exit_code=2)
                    self.assertEqual(result['status'],'blocked',result)
                    items={i['id']:i for i in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
                    self.assertEqual(items['interface.reply']['status'],'failed',items)
                    self.assertEqual(items['interface.submit_op']['status'],'inconclusive')
                    self.assertEqual(items['interface-set.closed']['status'],'inconclusive')
                    self.assertEqual(items['domain.semantic-map']['status'],'passed')
                    self.assertEqual(result['tce_test_evidence']['status'],'not-run')
                    technology,=result['technology_results']
                    self.assertEqual(technology['refuted_obligation_ids'],['interface.reply'])
                    self.assertEqual(flow.conformance_evidence_status(wp,work,gate)['status'],'blocked')
                    source.write_text(pure,encoding='utf-8')
                    self.assertEqual(flow.conformance_evidence_status(wp,work,gate)['status'],'stale')
                    self.assertEqual(flow.conformance_evidence_status(wp,work,'process-closure')['status'],'passed')
            result=cli(*args)
            self.assertEqual(result['status'],'inconclusive')
            items={i['id']:i for i in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
            self.assertEqual(items['interface.reply']['status'],'inconclusive')
            self.assertEqual(result['technology_results'][0]['refuted_obligation_ids'],[])

    def test_explicit_refutation_wins_over_conflicting_coverage(self):
        from cat_implementation_obligations import aggregate, item
        skeleton={'items':[item('capability.closed-set','capability','demo.process','technology-inspector:capability-closed-set'),
                           item('interface-set.closed','interface','demo.process','technology-inspector:interface-closed-set')]}
        success={'technology':'example-pass','status':'passed','covered_obligation_ids':['capability.closed-set']}
        refutation={'technology':'example-refutation','status':'blocked','refuted_obligation_ids':['capability.closed-set']}
        evaluated=aggregate(skeleton,technology_results=[success,refutation])['items']
        self.assertEqual([x['status'] for x in evaluated],['failed','inconclusive'])
        self.assertIn('example-refutation',evaluated[0]['evidence'])
        self.assertEqual(aggregate(skeleton,technology_results=[{'technology':'candidate','status':'inconclusive','refuted_obligation_ids':['capability.closed-set']}])['items'][0]['status'],'inconclusive')

    def test_real_typescript_loaded_package_declarations_are_freshness_bound(self):
        import os
        import shutil
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from test_cat_compile_readable import write_v2
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            installed=repo/'node_modules'/'typescript';shutil.copytree(package,installed)
            version=json.loads((installed/'package.json').read_bytes())['version']
            (repo/'package-lock.json').write_bytes(flow.json_bytes({'packages':{'node_modules/typescript':{'version':version}}}))
            (repo/'package.json').write_text('{"type":"module"}',encoding='utf-8')
            (repo/'.gitignore').write_text('node_modules/\nignored/\n',encoding='utf-8')
            (repo/'tsconfig.json').write_bytes(flow.json_bytes({'compilerOptions':{'target':'ES2022','module':'NodeNext','moduleResolution':'NodeNext','strict':True},'files':['api.ts']}))
            dep=repo/'node_modules'/'dep';dep.mkdir()
            meta=dep/'package.json';meta.write_text('{"name":"dep","type":"module","types":"./index.d.ts"}',encoding='utf-8')
            declaration=dep/'index.d.ts';declaration.write_text('export declare function observe(): boolean;\n',encoding='utf-8')
            (repo/'api.ts').write_text("import {observe} from 'dep';\nexport function submit(enabled:boolean,ready:boolean){observe();return {accepted:enabled,ready:ready||enabled};}\n",encoding='utf-8')
            def git(*args):
                return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q');git('add','.');git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm','fixture')
            self.assertNotIn('node_modules/dep/index.d.ts',git('ls-files'))
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            binding=root/'Binding.json';binding.write_bytes(flow.json_bytes({'schema':'cat-typescript-conformance-binding/v1','repository':'app','source_globs':['api.ts'],'public_entrypoints':['api.ts'],'interface_symbols':{'submit':'submit_op'},'capabilities':{}}))
            work=base_work();work['technologies']=['TypeScript'];work['repositories']=[{'name':'app','path':'app','allowed_paths':['api.ts'],'production_paths':['api.ts'],'test_paths':[]}]
            work['compilation']={'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,'model':'Model.json','obligations':'Obligations.json','conformance_binding':binding.name,'allow_draft':False}
            wp=self.write_work(root,work)
            def cli(*args):
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                result=json.loads(out.getvalue() or err.getvalue());self.assertEqual(code,0,result);return result
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),('conformance','--kind','model-conformance'),('obligations',)]:
                self.assertEqual(cli(*args)['status'],'passed')
            gate='implementation-conformance';args=('conformance','--kind',gate)
            result=cli(*args);self.assertEqual(result['status'],'inconclusive',result)
            technology=result['technology_results'][0];discovery=technology['source_discovery']
            call=next(c for c in discovery['calls'] if c['callee']=='observe')
            self.assertEqual(call['origin'],'dependency')
            self.assertEqual(call['declaration']['path'],'node_modules/dep/index.d.ts')
            self.assertEqual(technology['covered_obligation_ids'],[])
            hashes=technology['observed_input_sha256'];library=installed/'lib/lib.es5.d.ts'
            state=lambda:flow.conformance_evidence_status(wp,work,gate)['status']
            self.assertEqual(state(),'inconclusive')
            for target in (declaration,meta,library):
                original=target.read_bytes();relative=target.relative_to(repo).as_posix()
                self.assertEqual(hashes[relative],flow.sha(original))
                target.write_bytes(original+b'\n');self.assertEqual(state(),'stale',relative)
                target.unlink();self.assertEqual(state(),'stale',relative)
                target.write_bytes(original);self.assertEqual(state(),'inconclusive',relative)
            (dep/'unused.d.ts').write_text('export type Unused = string;',encoding='utf-8')
            self.assertNotIn('node_modules/dep/unused.d.ts',hashes);self.assertEqual(state(),'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'process-closure')['status'],'passed')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'model-conformance')['status'],'passed')

    def test_real_typecheck_listed_dependencies_are_freshness_bound(self):
        import os
        import shutil
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from test_cat_compile_readable import write_v2
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'app';repo.mkdir()
            installed=repo/'node_modules'/'typescript';shutil.copytree(package,installed)
            version=json.loads((installed/'package.json').read_bytes())['version']
            (repo/'package-lock.json').write_bytes(flow.json_bytes({'packages':{'node_modules/typescript':{'version':version}}}))
            (repo/'package.json').write_text('{"type":"module"}',encoding='utf-8')
            (repo/'.gitignore').write_text('node_modules/\nignored/\n',encoding='utf-8')
            (repo/'tsconfig.json').write_bytes(flow.json_bytes({'compilerOptions':{'target':'ES2022','module':'NodeNext','moduleResolution':'NodeNext','strict':True},'files':['api.ts']}))
            dep=repo/'node_modules'/'dep';dep.mkdir()
            (dep/'package.json').write_text('{"name":"dep","type":"module","types":"./index.d.ts"}',encoding='utf-8')
            declaration=dep/'index.d.ts';original=b'export declare function observe(): boolean;\n';declaration.write_bytes(original)
            (repo/'api.ts').write_text("import {observe} from 'dep';\nexport function submit(enabled:boolean,ready:boolean){const result:boolean=observe();return {accepted:enabled,ready:ready||enabled};}\n",encoding='utf-8')
            def git(*args):
                return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q');git('add','.');git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm','fixture')
            self.assertNotIn('node_modules/dep/index.d.ts',git('ls-files'))
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            binding=root/'Typecheck.json';binding.write_bytes(flow.json_bytes({'schema':'cat-project-typecheck/v1','repository':'app','projects':[{'config':'tsconfig.json','compiler':'tsc'}]}))
            work=base_work();work['technologies']=['TypeScript','UnknownTool'];work['repositories']=[{'name':'app','path':'app','allowed_paths':['api.ts'],'production_paths':['api.ts'],'test_paths':[]}]
            work['compilation']={'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,'model':'Model.json','obligations':'Obligations.json','technology_constraints':binding.name,'allow_draft':False}
            wp=self.write_work(root,work)
            def cli(*args,exit_code=0):
                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()) as err:
                    code=flow.main([*args,'--work',str(wp)])
                result=json.loads(out.getvalue() or err.getvalue());self.assertEqual(code,exit_code,result);return result
            for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),('conformance','--kind','model-conformance'),('obligations',)]:
                self.assertEqual(cli(*args)['status'],'passed')
            gate='implementation-conformance';args=('conformance','--kind',gate)
            result=cli(*args);self.assertEqual(result['status'],'inconclusive',result)
            technology,=result['technology_results'];self.assertEqual(technology['status'],'passed')
            self.assertEqual(technology['covered_obligation_ids'],['implementation-constraint.typescript'])
            items=json.loads(Path(result['evaluated_obligations']).read_bytes())['items']
            self.assertTrue(all(i['status']=='inconclusive' for i in items if i['category'] in ('interface','capability')))
            state=lambda:flow.conformance_evidence_status(wp,work,gate)['status']
            receipt=Path(result['evidence']);saved=receipt.read_bytes()
            self.assertEqual(state(),'inconclusive')
            declaration.write_bytes(b'export declare function observe(): string;\n')
            self.assertEqual(state(),'stale')
            self.assertEqual(receipt.read_bytes(),saved)
            rejected=cli(*args,exit_code=2);self.assertEqual(rejected['status'],'blocked')
            self.assertEqual(rejected['technology_results'][0]['status'],'blocked')
            declaration.write_bytes(original)
            result=cli(*args);self.assertEqual(result['status'],'inconclusive')
            hashes=result['technology_results'][0]['observed_input_sha256']
            for target in (declaration,installed/'lib/lib.es5.d.ts'):
                content=target.read_bytes();relative=target.relative_to(repo).as_posix()
                self.assertEqual(hashes[relative],flow.sha(content))
                target.write_bytes(content+b'\n');self.assertEqual(state(),'stale',relative)
                target.unlink();self.assertEqual(state(),'stale',relative)
                target.write_bytes(content);self.assertEqual(state(),'inconclusive',relative)
            (dep/'unused.d.ts').write_text('export type Unused = string;',encoding='utf-8')
            self.assertNotIn('node_modules/dep/unused.d.ts',hashes);self.assertEqual(state(),'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'process-closure')['status'],'passed')
            self.assertEqual(flow.conformance_evidence_status(wp,work,'model-conformance')['status'],'passed')

    def test_implementation_gate_receipt_stales_when_git_head_changes_without_file_changes(self):
        """U06: identical checkout files at a different HEAD cannot reuse a Gate."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            repo.mkdir()
            def git(*args):
                return subprocess.run(['git', '-C', str(repo), *args], check=True,
                                      capture_output=True, text=True).stdout.strip()
            git('init', '-q')
            (repo / 'service.py').write_text('SERVICE = 1\n', encoding='utf-8')
            git('add', 'service.py')
            args = ('-c', 'user.email=cat@example.test', '-c', 'user.name=CAT Test')
            git(*args, 'commit', '-qm', 'first')
            first = git('rev-parse', 'HEAD')
            work = base_work()
            work['repositories'] = [{'name': 'source', 'path': 'repo',
                                     'allowed_paths': ['**']}]
            for name in ('Process.md', 'PI.md', 'TCE.md'):
                (root / name).write_text(name, encoding='utf-8')
            work['compilation'] = {'schema': 'cat-compile/v2',
                                   'process': 'Process.md', 'pi': 'PI.md',
                                   'tce': 'TCE.md', 'allow_draft': False}
            workpath = self.write_work(root, work)
            report = flow.record_conformance_evidence(workpath, work, 'implementation-conformance',
                        {'status': 'inconclusive', 'reason': 'bounded fixture'})
            self.assertEqual(flow.conformance_evidence_status(workpath, work,
                               'implementation-conformance')['status'], 'inconclusive')
            git(*args, 'commit', '--allow-empty', '-qm', 'same file bytes, new commit')
            self.assertNotEqual(first, git('rev-parse', 'HEAD'))
            self.assertEqual(git('show', 'HEAD:service.py'), 'SERVICE = 1')
            self.assertEqual(flow.conformance_evidence_status(workpath, work,
                               'implementation-conformance')['status'], 'stale')
            self.assertEqual(flow.conformance_evidence_status(workpath, work,
                               'implementation-conformance')['reason'],
                             'implementation repository state changed')

    def test_conformance_receipt_rejects_missing_extra_and_rebound_input_inventory(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            work=base_work()
            for name in ('Process.md','PI.md','TCE.md','Model.json'):
                (root/name).write_text('source:'+name,encoding='utf-8')
            work['compilation']={
                'schema':'cat-compile/v2','process':'Process.md','pi':'PI.md',
                'tce':'TCE.md','model':'Model.json','allow_draft':False}
            path=self.write_work(root,work)
            outcome=flow.record_conformance_evidence(path,work,'model-conformance',
                                                       {'status':'passed','reason':'synthetic fixture'})
            receipt=Path(outcome['evidence'])
            original=json.loads(receipt.read_text(encoding='utf-8'))
            self.assertEqual(flow.conformance_evidence_status(path,work,'model-conformance')['status'],
                             'passed')
            self.assertIn('tce:1',original['input_sha256'])
            missing=json.loads(json.dumps(original))
            del missing['input_sha256']['tce:1']
            receipt.write_bytes(flow.json_bytes(missing))
            self.assertEqual(flow.conformance_evidence_status(path,work,'model-conformance')['status'],
                             'stale')
            unexpected=json.loads(json.dumps(original))
            unexpected['input_sha256']['invented']={'path':str(root/'Model.json'),
                                                     'sha256':flow.sha((root/'Model.json').read_bytes())}
            receipt.write_bytes(flow.json_bytes(unexpected))
            self.assertEqual(flow.conformance_evidence_status(path,work,'model-conformance')['status'],
                             'stale')
            no_inventory=dict(original)
            del no_inventory['input_sha256']
            receipt.write_bytes(flow.json_bytes(no_inventory))
            self.assertEqual(flow.conformance_evidence_status(path,work,'model-conformance')['status'],
                             'stale')
            receipt.write_bytes(flow.json_bytes(original))
            (root/'TCE.md').write_text('changed source',encoding='utf-8')
            self.assertEqual(flow.conformance_evidence_status(path,work,'model-conformance')['status'],
                             'stale')

    def test_retired_verifier_evidence_cannot_be_added_to_fresh_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            work=base_work()
            for name in ('Process.md','PI.md','TCE.md'):
                (root/name).write_text('source:'+name,encoding='utf-8')
            (root/'fixture.json').write_text('{"ok":true}',encoding='utf-8')
            (root/'runner.py').write_text('print("ok")',encoding='utf-8')
            (root/'Registry.json').write_text(json.dumps({'entries':[
                {'fixture':{'path':'fixture.json','sha256':'0'*64},
                 'runner':{'path':'runner.py','sha256':'0'*64}}]}),encoding='utf-8')
            work['compilation']={
                'schema':'cat-compile/v2','process':'Process.md','pi':'PI.md','tce':'TCE.md',
                'allow_draft':False}
            path=self.write_work(root,work)
            outcome=flow.record_conformance_evidence(path,work,'process-closure',
                                                       {'status':'passed','reason':'synthetic fixture'})
            receipt=Path(outcome['evidence'])
            original=json.loads(receipt.read_text(encoding='utf-8'))
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],
                             'passed')
            removed=json.loads(json.dumps(original))
            removed['input_sha256']['verifier:1:runner']={'sha256':'0'*64}
            receipt.write_bytes(flow.json_bytes(removed))
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],
                             'stale')
            receipt.write_bytes(flow.json_bytes(original))
            (root/'runner.py').write_text('print("tampered")',encoding='utf-8')
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],
                             'passed')
            original['verifier_evidence']={'path':'fixture.json'}
            receipt.write_bytes(flow.json_bytes(original))
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],
                             'stale')


if __name__ == '__main__':
    unittest.main()
