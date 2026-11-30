#!/usr/bin/env python3
"""Trust-boundary regressions for rule-level deterministic verifier evidence."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_verifier_contracts as verifier

def sha(data):return hashlib.sha256(data).hexdigest()

class RuleVerifierTests(unittest.TestCase):
    def prepare(self,root,subject='static',runner=False):
        model={'schema':'cat-test-model/v2',
            'normative_rule_inputs':[{'id':'demo.spec','kind':'domain-spec','sha256':'a'*64}],
            'rule_obligations':[{'id':'demo.rule','source_artifact':'demo.spec',
                                 'source_sha256':'a'*64,'source_kind':'domain-spec',
                                 'verification_contract':'静的な構造検査' if subject=='static' else 'Discord配送確認'}]}
        model_path=root/'model.json'
        model_path.write_text(json.dumps(model),encoding='utf-8')
        fixture_data=b'{"message":{"delivered":true},"count":0}'
        fixture_path=root/'fixture.json'
        fixture_path.write_bytes(fixture_data)
        entry={'rule_id':'demo.rule','source_artifact':'demo.spec','source_sha256':'a'*64,
               'subject':subject,'verifier_id':'fixture-checker',
               'fixture':{'path':'fixture.json','sha256':sha(fixture_data)},
               'assertions':[{'id':'delivery','path':'message.delivered','op':'eq','expected':True}]}
        if runner:
            code="import json,sys,hashlib\np=sys.argv[1]\na=open(p,'rb').read()\nprint(json.dumps({'schema':'cat-verifier-observation/v1','rule_id':'demo.rule','subject':"+repr(subject)+",'fixture_sha256':hashlib.sha256(a).hexdigest(),'observed':json.loads(a)}))\n"
            (root/'runner.py').write_bytes(code.encode('utf-8'))
            entry['runner']={'type':'python-json-v1','path':'runner.py',
                             'sha256':sha(code.encode())}
        registry={'schema':verifier.SCHEMA,'model_sha256':sha(model_path.read_bytes()),'entries':[entry]}
        registry_path=root/'registry.json'
        registry_path.write_text(json.dumps(registry),encoding='utf-8')
        return model_path,registry_path

    def test_unscoped_rule_cannot_lose_or_rebind_source_identity_with_rehashed_registry(self):
        # The current verifier checks explicit-scope Rule fingerprints, but
        # free-text Rule obligations must be equally Source-bound before any
        # fixture result may be reported as matching a particular Rule.
        for case in ('missing-sha','wrong-sha','missing-kind','wrong-kind'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                model_path,registry_path=self.prepare(root,runner=True)
                model=json.loads(model_path.read_text(encoding='utf-8'))
                rule=model['rule_obligations'][0]
                if case=='missing-sha':rule.pop('source_sha256')
                if case=='wrong-sha':rule['source_sha256']='0'*64
                if case=='missing-kind':rule.pop('source_kind')
                if case=='wrong-kind':rule['source_kind']='common-rule'
                model_path.write_text(json.dumps(model),encoding='utf-8')
                registry=json.loads(registry_path.read_text(encoding='utf-8'))
                registry['model_sha256']=sha(model_path.read_bytes())
                registry_path.write_text(json.dumps(registry),encoding='utf-8')
                with self.assertRaisesRegex(verifier.VerifierError,'normative rule source (SHA|kind) mismatch'):
                    verifier.evaluate(model_path,registry_path)

    def test_unscoped_rule_receipt_cannot_cross_declared_process_boundary(self):
        # The Rule has no syntactic Process target list. Its owning Source
        # still limits which Process may claim its fixture evidence.
        cases = (
            ('demo.process', 'demo.process', True),
            ('demo.process', 'demo.process.child', True),
            ('demo.process', 'demo.process-other', False),
            ('demo.process', 'foreign.process', False),
            ('foreign.process', 'demo.process', False),
        )
        for source_process, evaluated_process, allowed in cases:
            with self.subTest(source=source_process, evaluated=evaluated_process):
                with tempfile.TemporaryDirectory() as temp:
                    root=Path(temp)
                    model_path,registry_path=self.prepare(root,runner=True)
                    model=json.loads(model_path.read_text(encoding='utf-8'))
                    model['process']=evaluated_process
                    model['normative_rule_inputs'][0]['process']=source_process
                    model['rule_obligations'][0]['condition']='when action completes'
                    model_path.write_text(json.dumps(model),encoding='utf-8')
                    registry=json.loads(registry_path.read_text(encoding='utf-8'))
                    registry['model_sha256']=sha(model_path.read_bytes())
                    registry_path.write_text(json.dumps(registry),encoding='utf-8')
                    if allowed:
                        self.assertEqual(verifier.evaluate(model_path,registry_path)['status'],'passed')
                    else:
                        with self.assertRaisesRegex(verifier.VerifierError,
                                                    'normative rule Process scope mismatch'):
                            verifier.evaluate(model_path,registry_path)

    def test_static_fixture_run_produces_traceable_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'passed')
            self.assertEqual(result['results'][0]['checks'][0]['status'],'passed')
            self.assertEqual(result['model_sha256'],sha(model.read_bytes()))

    def test_runner_assertion_success_does_not_claim_normative_equivalence(self):
        for subject in ('static','discord'):
            with self.subTest(subject=subject), tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                model,registry=self.prepare(root,subject,True)
                observed=verifier.evaluate(model,registry)
                self.assertEqual(observed['status'],'passed')
                self.assertEqual(observed['results'][0]['status'],'passed')
                self.assertEqual(observed['normative_status'],'inconclusive')
                self.assertEqual(observed['verification_scope'],'fixture-assertions-only')
                self.assertEqual(observed['results'][0]['normative_status'],'inconclusive')
                self.assertEqual(observed['results'][0]['verification_scope'],'fixture-assertions-only')

    def test_failed_registered_assertion_cannot_by_itself_disprove_free_text_rule(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,'discord',True)
            data=json.loads(registry.read_text(encoding='utf-8'))
            data['entries'][0]['assertions'][0]['expected']=False
            registry.write_text(json.dumps(data),encoding='utf-8')
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'failed')
            self.assertEqual(result['normative_status'],'inconclusive')
            self.assertEqual(result['results'][0]['status'],'failed')
            self.assertEqual(result['results'][0]['normative_status'],'inconclusive')

    def test_static_fixture_without_runner_is_not_execution_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp),'static')
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'inconclusive')
            self.assertEqual(result['results'][0]['status'],'not-run')
            self.assertEqual(result['results'][0]['checks'],[])

    def test_external_verifier_without_runner_is_never_passed(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp),'discord')
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'inconclusive')
            self.assertEqual(result['results'][0]['status'],'not-run')

    def test_external_runner_executes_and_binds_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp),'discord',True)
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'passed')
            self.assertEqual(result['results'][0]['subject'],'discord')

    def test_external_runner_hash_tamper_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,'discord',True)
            (root/'runner.py').write_text('print("forgery")',encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerifierError,'hash mismatch'):
                verifier.evaluate(model,registry)

    def test_model_source_hash_mismatch_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root)
            data=json.loads(registry.read_text())
            data['entries'][0]['source_sha256']='0'*64
            registry.write_text(json.dumps(data))
            with self.assertRaisesRegex(verifier.VerifierError,'rule/source hash'):
                verifier.evaluate(model,registry)

    def test_missing_rule_registration_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp))
            data=json.loads(registry.read_text());data['entries']=[]
            registry.write_text(json.dumps(data))
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'inconclusive')
            self.assertEqual(result['results'][0]['status'],'not-run')

    def test_subject_label_cannot_prove_external_action(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp),'dom',True)
            result=verifier.evaluate(model,registry)
            self.assertEqual(result['status'],'passed')
            self.assertEqual(result['normative_status'],'inconclusive')
            self.assertEqual(result['verification_scope'],'fixture-assertions-only')

    def test_fixture_changes_are_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root)
            (root/'fixture.json').write_text('{"message":{"delivered":false}}')
            with self.assertRaisesRegex(verifier.VerifierError,'fixture hash mismatch'):
                verifier.evaluate(model,registry)

    def test_duplicate_normative_rule_id_is_rejected_even_with_rebound_registry_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            data=json.loads(model.read_text(encoding='utf-8'))
            data['rule_obligations'].append(dict(data['rule_obligations'][0]))
            model.write_text(json.dumps(data),encoding='utf-8')
            entries=json.loads(registry.read_text(encoding='utf-8'))
            entries['model_sha256']=sha(model.read_bytes())
            registry.write_text(json.dumps(entries),encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerifierError,'duplicate normative rule ID'):
                verifier.evaluate(model,registry)

    def test_duplicate_source_id_is_rejected_even_with_rebound_registry_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            data=json.loads(model.read_text(encoding='utf-8'))
            data['normative_rule_inputs'].append(dict(data['normative_rule_inputs'][0]))
            model.write_text(json.dumps(data),encoding='utf-8')
            entries=json.loads(registry.read_text(encoding='utf-8'))
            entries['model_sha256']=sha(model.read_bytes())
            registry.write_text(json.dumps(entries),encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerifierError,'duplicate normative source ID'):
                verifier.evaluate(model,registry)

    def test_source_record_hash_cannot_contradict_normative_rule_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            data=json.loads(model.read_text(encoding='utf-8'))
            data['source_records']=[{'id':'demo.spec','kind':'domain-spec','sha256':'f'*64}]
            model.write_text(json.dumps(data),encoding='utf-8')
            entries=json.loads(registry.read_text(encoding='utf-8'))
            entries['model_sha256']=sha(model.read_bytes())
            registry.write_text(json.dumps(entries),encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerifierError,'source record hash mismatch'):
                verifier.evaluate(model,registry)

    def test_symlinked_fixture_or_runner_cannot_bypass_registry_path_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            metadata=json.loads(registry.read_text())
            (root/'linked.json').symlink_to(root/'fixture.json')
            metadata['entries'][0]['fixture']['path']='linked.json'
            registry.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(verifier.VerifierError,'symlink'):
                verifier.evaluate(model,registry)
            metadata['entries'][0]['fixture']['path']='fixture.json'
            (root/'runner-alias.py').symlink_to(root/'runner.py')
            metadata['entries'][0]['runner']['path']='runner-alias.py'
            registry.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(verifier.VerifierError,'symlink'):
                verifier.evaluate(model,registry)
            # The same file via a symlinked parent must also fail closed.
            (root/'shortcut').symlink_to(root,target_is_directory=True)
            metadata['entries'][0]['runner']['path']='shortcut/runner.py'
            registry.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(verifier.VerifierError,'symlink'):
                verifier.evaluate(model,registry)

    def test_absolute_and_dotdot_verifier_file_paths_are_disallowed(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            model,registry=self.prepare(root,runner=True)
            metadata=json.loads(registry.read_text())
            for path in ('./../'+root.name+'/fixture.json',str(root/'fixture.json')):
                with self.subTest(path=path):
                    metadata['entries'][0]['fixture']['path']=path
                    registry.write_text(json.dumps(metadata))
                    with self.assertRaisesRegex(verifier.VerifierError,'path'):
                        verifier.evaluate(model,registry)

    def test_nested_presence_and_null_are_distinct(self):
        observed={'missing':{},'null':None,'zero':0,'false':False}
        self.assertEqual(verifier.assertion({'id':'m','path':'missing.a','op':'absent'},observed)['status'],'passed')
        self.assertEqual(verifier.assertion({'id':'n','path':'null','op':'eq','expected':None},observed)['status'],'passed')
        self.assertEqual(verifier.assertion({'id':'z','path':'zero','op':'eq','expected':False},observed)['status'],'failed')

    def test_path_escape_and_duplicate_assertions_block(self):
        with tempfile.TemporaryDirectory() as temp:
            model,registry=self.prepare(Path(temp))
            data=json.loads(registry.read_text())
            entry=data['entries'][0]
            entry['assertions'].append(entry['assertions'][0])
            registry.write_text(json.dumps(data))
            with self.assertRaisesRegex(verifier.VerifierError,'duplicate assertion'):
                verifier.evaluate(model,registry)

if __name__=='__main__':unittest.main()
