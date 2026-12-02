"""Retired trace diagnostics must neither discharge nor block CAT obligations."""
import json,sys,tempfile,unittest
from pathlib import Path
from test_runtime_boundary import fixture,flow,cat_flow,work_file

class TraceRetirementTest(unittest.TestCase):
    def test_legacy_fields_are_rejected_and_normal_gate_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            wp=fixture(Path(td))['producer'];p,w=work_file(wp)
            for key in ('effect_trace','effect_packet','effect_driver','effect_repo','effect_repo_path'):
                with self.subTest(key=key):
                    w['compilation'][key]='retired.json'
                    wp.write_text(json.dumps(w),encoding='utf8')
                    _,result=flow(wp,'validate')
                    del w['compilation'][key]
                    self.assertNotEqual(result['status'],'passed',result)
                    self.assertIn('retired',json.dumps(result))
                    self.assertIn(key,json.dumps(result))
            wp.write_text(json.dumps(w),encoding='utf8')
            _,result=flow(wp,'conformance','--kind','implementation-conformance')
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['tce_test_evidence']['status'],'not-run')
            self.assertNotIn('effect_correlation_evidence',result)
            (Path(td)/'unrelated-trace.json').write_text('not a trace')
            p,w=work_file(wp)
            self.assertEqual(cat_flow.conformance_evidence_status(p,w,'implementation-conformance')['status'],'inconclusive')

if __name__=='__main__':unittest.main()
