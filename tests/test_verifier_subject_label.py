"""Fixture subject labels never establish normative responsibility."""
import hashlib,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_verifier_contracts as verifier

def sha(data):return hashlib.sha256(data).hexdigest()

class VerifierSubjectLabel(unittest.TestCase):
    def prepare(self,root,subject,observed_subject=None):
        model={'schema':'cat-test-model/v2','process':'demo.process',
               'normative_rule_inputs':[{'id':'demo.spec','kind':'domain-spec','process':'demo.process','sha256':'a'*64}],
               'rule_obligations':[{'id':'demo.rule','source_artifact':'demo.spec','source_sha256':'a'*64,'source_kind':'domain-spec',
                                    'condition':'when complete','verification_contract':'Not a Discord delivery check'}]}
        mp=root/'model.json';mp.write_text(json.dumps(model),encoding='utf-8')
        fixture=b'{"value":true}';(root/'fixture.json').write_bytes(fixture)
        packet={'schema':'cat-verifier-observation/v1','rule_id':'demo.rule','subject':subject if observed_subject is None else observed_subject,'fixture_sha256':sha(fixture),'observed':{'value':True}}
        script=('print('+repr(json.dumps(packet))+')\n').encode();(root/'runner.py').write_bytes(script)
        registry={'schema':verifier.SCHEMA,'model_sha256':sha(mp.read_bytes()),'entries':[{'rule_id':'demo.rule','source_artifact':'demo.spec','source_sha256':'a'*64,'subject':subject,'verifier_id':'fixture-check','fixture':{'path':'fixture.json','sha256':sha(fixture)},'runner':{'type':'python-json-v1','path':'runner.py','sha256':sha(script)},'assertions':[{'id':'value','path':'value','op':'eq','expected':True}]}]}
        rp=root/'registry.json';rp.write_text(json.dumps(registry),encoding='utf-8');return mp,rp
    def test_no_domain_allowlist_or_prose_inference(self):
        for label in ('dom','another-domain','任意の領域'):
            with self.subTest(label=label),tempfile.TemporaryDirectory() as td:
                result=verifier.evaluate(*self.prepare(Path(td),label))
                self.assertEqual(result['status'],'passed')
                self.assertEqual(result['normative_status'],'inconclusive')
                self.assertEqual(result['verification_scope'],'fixture-assertions-only')
    def test_invalid_labels_rejected(self):
        for label in ('','   ',None,123):
            with self.subTest(label=label),tempfile.TemporaryDirectory() as td,self.assertRaisesRegex(verifier.VerifierError,'invalid verifier'):
                verifier.evaluate(*self.prepare(Path(td),label))
    def test_runner_label_must_match_registry(self):
        with tempfile.TemporaryDirectory() as td,self.assertRaisesRegex(verifier.VerifierError,'output identity mismatch'):
            verifier.evaluate(*self.prepare(Path(td),'another-domain','different-domain'))

if __name__=='__main__':unittest.main()
