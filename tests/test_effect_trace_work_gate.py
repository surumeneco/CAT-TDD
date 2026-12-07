"""Legacy request/response trace packet diagnostics, isolated from CAT Gates."""
from __future__ import annotations
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system'/'scripts'))
from cat_effect_trace_correlation import correlate, CorrelationError
from test_effect_trace_correlation import data,DRIVER,BINDING


def setup(root):
    raw,trace,packet=data(root)
    (root/'Model.json').write_bytes(raw)
    (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
    (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
    (root/'runner.py').write_bytes(DRIVER)
    for name in ('process.md','pi.md','tce.md'):
        (root/name).write_text('fixture')
    (root/'obligations.json').write_text(json.dumps({'schema':'cat-implementation-obligations/v1','items':[]}),encoding='utf-8')
    workpath=root/'work.json'
    conf={'schema':'cat-compile/v2','process':'process.md','pi':'pi.md','tce':'tce.md',
          'model':'Model.json','obligations':'obligations.json',
          'effect_trace':'Trace.json','effect_packet':'Packet.json',
          'effect_driver':'runner.py','allow_draft':False}
    w={'id':'demo.effect.work','flow':'spec-implementation','entry':'confirmed-spec',
       'specification':{'status':'confirmed','decision_ref':'spec','artifact_refs':['demo.tce']},
       'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
       'repositories':[],'technologies':[], 'checks':[], 'compilation':conf}
    workpath.write_text(json.dumps(w),encoding='utf-8')
    return w,workpath


def diagnose(root):
    try:
        return correlate((root/'Model.json').read_bytes(),
                         json.loads((root/'Trace.json').read_bytes()),
                         json.loads((root/'Packet.json').read_bytes()),
                         (root/'runner.py').read_bytes(),root)
    except CorrelationError as exc:
        return {'status':'blocked','reason':'Effect/trace evidence invalid: '+str(exc)}


class EffectDiagnosticRegression(unittest.TestCase):
    def test_structurally_consistent_receipt_is_diagnostic_only(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);setup(root)
            result=diagnose(root)
            self.assertEqual(result['normative_status'],'inconclusive')
            self.assertEqual(result['formal_gate_status'],'not-run')

    def test_fake_cross_run_effect_rejected_by_diagnostic(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            packet=json.loads((root/'Packet.json').read_text())
            packet['observations'][0]['effect_event_id']='result'
            (root/'Packet.json').write_text(json.dumps(packet))
            result=diagnose(root)
            self.assertEqual(result['status'],'blocked')
            self.assertIn('Effect/trace evidence invalid',result['reason'])

    def test_mixed_transaction_in_single_execution_rejected_by_diagnostic(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            packet=json.loads((root/'Packet.json').read_text(encoding='utf-8'))
            trace['runs'][0]['correlation']=dict(BINDING)
            trace['events'][4]['correlation']=dict(BINDING)
            trace['events'][5]['correlation']=dict(BINDING)
            packet['observations'][0]['correlation']=dict(BINDING)
            packet['observations'][0]['correlation']['transaction_id']='unrelated-tx'
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
            verdict=diagnose(root)
            self.assertEqual(verdict['status'],'blocked',verdict)
            self.assertIn('correlation',verdict['reason'])

    def test_consistent_transaction_identity_remains_non_normative_in_diagnostic(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            packet=json.loads((root/'Packet.json').read_text(encoding='utf-8'))
            trace['runs'][0]['correlation']=dict(BINDING)
            trace['events'][4]['correlation']=dict(BINDING)
            trace['events'][5]['correlation']=dict(BINDING)
            packet['observations'][0]['correlation']=dict(BINDING)
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
            verdict=diagnose(root)
            self.assertEqual(verdict['normative_status'],'inconclusive',verdict)
            self.assertEqual(verdict['formal_gate_status'],'not-run',verdict)

    def test_observation_file_cannot_claim_other_transaction_under_matching_sha(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            packet=json.loads((root/'Packet.json').read_text(encoding='utf-8'))
            trace['runs'][0]['correlation']=dict(BINDING)
            trace['events'][4]['correlation']=dict(BINDING)
            trace['events'][5]['correlation']=dict(BINDING)
            packet['observations'][0]['correlation']=dict(BINDING)
            observed=json.loads((root/'observation.json').read_bytes())
            observed['correlation']={**BINDING,'transaction_id':'another-tx'}
            content=json.dumps(observed,sort_keys=True).encode()
            (root/'observation.json').write_bytes(content)
            packet['observations'][0]['observation_sha256']=hashlib.sha256(content).hexdigest()
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
            result=diagnose(root)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('observation correlation',result['reason'])

    def test_unobserved_effect_with_other_terminal_outcome_rejected_by_diagnostic(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            packet=json.loads((root/'Packet.json').read_text(encoding='utf-8'))
            record=packet['observations'][0]
            record.update(reported_status='not-observed',observation_file=None,
                          observation_sha256=None,effect_event_id=None)
            trace['events'][5]['outcome_index']=2
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
            verdict=diagnose(root)
            self.assertEqual(verdict['status'],'blocked',verdict)
            self.assertIn('terminal allowed Outcome',verdict['reason'])

    def test_unobserved_effect_with_conflicting_terminal_transaction_rejected_by_diagnostic(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);work,wp=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            packet=json.loads((root/'Packet.json').read_text(encoding='utf-8'))
            trace['runs'][0]['correlation']=dict(BINDING)
            trace['events'][5]['correlation']={**BINDING,'transaction_id':'other-tx'}
            record=packet['observations'][0]
            record['correlation']=dict(BINDING)
            record.update(reported_status='not-observed',observation_file=None,
                          observation_sha256=None,effect_event_id=None)
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            (root/'Packet.json').write_text(json.dumps(packet),encoding='utf-8')
            verdict=diagnose(root)
            self.assertEqual(verdict['status'],'blocked',verdict)
            self.assertIn('correlation',verdict['reason'])

    def test_boolean_terminal_outcome_index_rejected_by_diagnostic(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);work,workpath=setup(root)
            trace=json.loads((root/'Trace.json').read_text(encoding='utf-8'))
            trace['events'][5]['outcome_index']=True
            (root/'Trace.json').write_text(json.dumps(trace),encoding='utf-8')
            result=diagnose(root)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('outcome index',result['reason'])

    def test_wrong_observation_path_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w,wp=setup(root)
            packet=json.loads((root/'Packet.json').read_text())
            packet['observations'][0]['observation_file']='../outside.json'
            (root/'Packet.json').write_text(json.dumps(packet))
            self.assertEqual(diagnose(root)['status'],'blocked')
            packet['observations'][0]['observation_file']='linked.json'
            (root/'Packet.json').write_text(json.dumps(packet))
            (root/'linked.json').symlink_to(root/'observation.json')
            self.assertIn('symlink',diagnose(root)['reason'])

if __name__=='__main__':unittest.main()
