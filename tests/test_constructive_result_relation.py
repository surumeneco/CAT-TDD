"""J8: constructive existence is not an expected-value oracle."""
import json
import tempfile
import unittest
from pathlib import Path
from cat_compile_v2 import (Blocked, load, render_model_markdown, parse_expr_text,
    _effect_totality_checks, selection_vectors, expand_cases, effect_assignments, emit_vitest)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture

class ConstructiveResultRelation(unittest.TestCase):
    def proof(self, expression, expected, domain='string', presence='required'):
        fields={'input.x':{'role':'input','presence':presence,'domain':typed.parse('string')},
                'output.value':{'role':'output','domain':typed.parse(domain)}}
        write={'target':'output.value','expr':parse_expr_text(expression)}
        rule={'id':'test','source_artifact':'test','trigger':'test','when':parse_expr_text('true'),'allowed':[{'write':[write]}]}
        self.assertEqual(next(iter(_effect_totality_checks([rule],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(rule,write,fields,{}, {'input.x':presence}),expected)
    def test_witness_and_full_carrier(self):
        self.proof('result_where("string", "r", local.r != "forbidden", "ok")',True)
        self.proof('result_where("string", "r", local.r == input.x or local.r == "other", input.x)',True)
        self.proof('result_where("string", "r", local.r != "forbidden", "forbidden")',False)
        self.proof('result_where("string", "r", local.r != "forbidden", "ok")',False,domain='string<safe-signed-integer>')
    def test_unsafe_or_unavailable(self):
        self.proof('result_where("string", "r", local.r == local.r, local.r)',False)
        self.proof('result_where("string", "r", local.r == input.x, input.x)',False,presence='optional')
        self.proof('result_where("string", "r", length(local.r) > 0, "ok")',False)
        self.proof('result_where("string", "r", local.r == input.x, "ok")',False)
    def test_unicode_proof_does_not_guess_js_transport(self):
        self.proof('result_where("string", "r", local.r != "é", "ok")',True)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = result_where("string", "r", local.r != "é", "ok")').replace('output.accepted = false','output.accepted = "rejected"'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed')
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':m['process'],'driver':'./driver','output_operation_transport':'js-driver-provide/v1'}),encoding='utf-8')
            with self.assertRaisesRegex(Blocked,'exact Unicode transport'):emit_vitest(m,selection_vectors(m),binding)

    def test_model_vectors_and_renderer(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = result_where("string", "r", local.r != "forbidden", "ok")').replace('output.accepted = false','output.accepted = "rejected"'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                path=root/name;path.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,path)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m));accept=next(c for c in cases if c['input']['input.enabled'])
            alt=accept['allowed'][0];self.assertNotIn('output.accepted',alt['output']);self.assertIn('output.accepted',alt['relations']);self.assertTrue(alt['state']['state.ready'])
            self.assertNotIn('"ok"',json.dumps(alt['relations']))
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':m['process'],'driver':'./driver','output_operation_transport':'js-driver-provide/v1'}),encoding='utf-8')
            generated=emit_vitest(m,selection_vectors(m),binding);self.assertIn('relationAccept',generated);self.assertIn('"relations"',generated)
            with self.assertRaises(Blocked):effect_assignments({'write':[{'target':'output.accepted','expr':parse_expr_text('result_where("string", "r", local.r != "forbidden", "ok")')}]},{},{})
            m['rules'][0]['allowed'][0]['write'][1]['expr']['args'][3]={'literal':'forbidden'}
            path=root/'tampered.json';path.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,path)['status'],'passed')

if __name__=='__main__':unittest.main()
