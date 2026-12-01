"""Approved J1: no duplicated TCE runtime obligations in the current inventory."""
import json
import tempfile
import unittest
from pathlib import Path
from test_domain_rule_responsibility import fixture
import test_implementation_test_completion as completion
import cat_implementation_obligations as impl
import cat_flow
from catlib.common import json_bytes

class TceResponsibilitySeparation(unittest.TestCase):
    def test_generation_preserves_frames_and_separate_domain_obligations(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,domain=fixture(root)
            text=tce.read_text(encoding='utf-8')
            text += '| demo.accept | submit | `input.enabled` | 2 | `output.accepted = false` |\n'
            tce.write_text(text,encoding='utf-8')
            doc=impl.generate(p,pi,[tce],domain_specs=[domain])
            self.assertEqual({i['category'] for i in doc['items']}, {'interface','capability','cross-process','domain','implementation-constraint'})
            self.assertIn('normative-rule.demo.view',{i['id'] for i in doc['items']})
            frames=[f for f in doc['model_outcome_frames'] if f['rule_id']=='demo.accept']
            self.assertEqual([f['outcome'] for f in frames],[1,2])
            self.assertTrue(all('status' not in f and 'evidence' not in f for f in frames))
            result=impl.aggregate(doc,verified_green={'demo.accept':['receipt']},model_conformance={'status':'passed'})
            domain_ob=next(i for i in result['items'] if i['id']=='normative-rule.demo.view')
            self.assertEqual(domain_ob['status'],'inconclusive')

    def test_canonical_skeleton_rejects_legacy_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            w={'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'obligations':'Obligations.json','allow_draft':False},'technologies':[]}
            wp=root/'Work.json';wp.write_bytes(json_bytes(w))
            self.assertEqual(cat_flow.obligations_work(wp,w)['status'],'passed')
            self.assertEqual(cat_flow.obligations_work(wp,w,check=True)['status'],'passed')
            path=root/'Obligations.json';doc=json.loads(path.read_bytes())
            doc['items'].append(impl.item('behavior.demo.accept','behavior','demo.process.tce#demo.accept','generated-test'))
            path.write_bytes(json_bytes(doc))
            self.assertNotEqual(cat_flow.obligations_work(wp,w,check=True)['status'],'passed')

    def test_complete_test_evidence_and_structural_failure_are_independent(self):
        helper=completion.ImplementationTestCompletion()
        with tempfile.TemporaryDirectory() as td:
            wp,w,m,v=helper.prepare(Path(td))
            path=wp.parent/'Obligations.json';doc=json.loads(path.read_bytes())
            doc['items']=[i for i in doc['items'] if i['category'] not in ('behavior','invariant')]
            path.write_bytes(json_bytes(doc))
            helper.queue(wp,m,v,len(v['cases']))
            result=helper.gate(wp,w)
            self.assertEqual(result['status'],'passed',result)
            self.assertEqual(result['tce_test_evidence']['status'],'passed')
            # Inject a verified independent failure in the aggregate output;
            # a passing TCE execution must not replace it.
            from unittest.mock import patch
            original=impl.aggregate
            def failed(*args,**kwargs):
                result=original(*args,**kwargs)
                item=next(i for i in result['items'] if i['category']=='capability')
                item.update(status='failed',evidence='fixture:independent-capability-violation')
                return result
            with patch.object(impl,'aggregate',side_effect=failed):
                result=helper.gate(wp,w)
            self.assertEqual(result['status'],'blocked',result)
            self.assertEqual(result['tce_test_evidence']['status'],'passed')

if __name__=='__main__':unittest.main()
