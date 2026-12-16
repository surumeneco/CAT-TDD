"""Source-bound projection of a required acquired Observation record."""
import json
import tempfile
import unittest
from pathlib import Path
from test_cat_compile_readable import write_v2
from cat_compile_v2 import Blocked, load, render_model_markdown
import cat_model_conformance as conformance


class ObservationRecordProjection(unittest.TestCase):
    def fixture(self, root, domain='record<id:string>', available='submit', member='id', target='string'):
        process,pi,tce=write_v2(root,False)
        process.write_text(process.read_text(encoding='utf-8').replace(
            '| ID | Source | Domain |\n| --- | --- | --- |\n',
            '| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n'
            f'| observation.response | same acquired response | {domain} | {available} |\n',1),encoding='utf-8')
        if available=='other':
            process.write_text(process.read_text(encoding='utf-8').replace('| submit | demo.process.pi |','| submit | demo.process.pi |\n| other | independent event |'),encoding='utf-8')
        pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean | required',f'output.accepted | send | {target} | required'),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true',f'output.accepted = record_get(observation.response, "{member}")').replace('output.accepted = false',f'output.accepted = record_get(observation.response, "{member}")'),encoding='utf-8')
        if available=='other':
            tce.write_text(tce.read_text(encoding='utf-8')+'\n| demo.other | other | `true` | 1 | `state.ready = false` |\n',encoding='utf-8')
        return process,pi,tce

    def test_required_observation_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p,pi,tce=self.fixture(root)
            for f in (p,pi,tce):
                f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
            model=load(p,pi,tce)
            self.assertEqual(model['status'],'confirmed')
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['unverified_effect_ids'],[])
            for name,content in [('Model.json',json.dumps(model)),('Model.md',render_model_markdown(model))]:
                dest=root/name;dest.write_text(content,encoding='utf-8')
                result=conformance.validate(p,pi,tce,dest)
                self.assertEqual(result['status'],'passed',result)

    def test_model_cannot_change_the_observed_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root,domain='record<id:string,other:string>')
            model=load(p,pi,tce,allow_draft=True)
            model['rules'][0]['allowed'][0]['write'][-1]['expr']['args'][1]={'literal':'other'}
            dest=root/'Model.json';dest.write_text(json.dumps(model),encoding='utf8')
            result=conformance.validate(p,pi,tce,dest,allow_draft=True)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('observed_transitions',str(result),result)

    def test_reject_unavailable_undeclared_optional_and_wrong_domain(self):
        for kwargs,reason in [({'available':'other'},'unavailable'),({'member':'unknown'},'record_get'),({'domain':'record<id[optional]:string>'},'record_get'),({'target':'boolean'},'projected member Domain mismatch')]:
            with self.subTest(kwargs=kwargs),tempfile.TemporaryDirectory() as tmp:
                p,pi,tce=self.fixture(Path(tmp),**kwargs)
                with self.assertRaisesRegex(Blocked,reason):load(p,pi,tce,allow_draft=True)

    def test_independent_source_rejects_unavailable_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,pi,tce=self.fixture(Path(tmp),available='other')
            with self.assertRaisesRegex(Blocked,'Observation unavailable'):
                conformance.source_semantics(p,pi,tce,allow_draft=True)

    def test_observation_is_not_a_pi_constraint_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,pi,tce=self.fixture(Path(tmp))
            pi.write_text(pi.read_text(encoding='utf-8')+'\n| `record_get(observation.response, "id") == "x"` |\n',encoding='utf-8')
            with self.assertRaises(Blocked):load(p,pi,tce,allow_draft=True)
            with self.assertRaises(Blocked):conformance.source_semantics(p,pi,tce,allow_draft=True)
