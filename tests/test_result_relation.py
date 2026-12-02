"""J8 finite relational outcomes: exhaustive existence and containment."""
import json
import tempfile
import unittest
from pathlib import Path
from cat_compile_v2 import (Blocked, load, render_model_markdown, parse_expr_text,
                            inspect_expr, _effect_totality_checks, selection_vectors, expand_cases)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture

class FiniteResultRelation(unittest.TestCase):
    def proof(self, expression, expected, guard='true', input_domain='boolean'):
        fields={'input.enabled':{'role':'input','presence':'required','domain':typed.parse(input_domain)},
                'output.value':{'role':'output','domain':typed.parse('integer[0..2]')}}
        write={'target':'output.value','expr':parse_expr_text(expression)}
        rule={'id':'test','source_artifact':'test','trigger':'test','when':parse_expr_text(guard),'allowed':[{'write':[write]}]}
        self.assertEqual(next(iter(_effect_totality_checks([rule],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(rule,write,fields,{}, {'input.enabled':'required'}),expected)

    def test_existence_and_full_containment(self):
        self.proof('result_where("integer[0..3]", "r", local.r <= 2 and (not input.enabled or local.r >= 1))',True)
        self.proof('result_where("integer[0..3]", "r", true)',False)
        self.proof('result_where("integer[0..2]", "r", not input.enabled)',False)
        self.proof('result_where("integer[0..2]", "r", not input.enabled)',True,guard='not input.enabled')

    def test_unproved_domains_and_undefined_predicate(self):
        self.proof('result_where("integer", "r", local.r == 0)',False)
        self.proof('result_where("integer[0..2]", "r", rational(1,local.r) > rational(0,1))',False)
        self.proof('result_where("integer[0..2]", "r", input.enabled == 0)',False,input_domain='integer')

    def model(self,root,expression='result_where("boolean", "r", true)'):
        p,pi,tce,_=fixture(root)
        tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = '+expression),encoding='utf-8')
        return p,pi,tce

    def test_model_and_all_allowed_results(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.model(root)
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=expand_cases(m,selection_vectors(m));self.assertEqual(len(cases),2)
            accept=next(c for c in cases if c['input']['input.enabled'])
            self.assertEqual({a['output']['output.accepted'] for a in accept['allowed']},{False,True})
            self.assertTrue(all(a['state']['state.ready'] for a in accept['allowed']))
            self.assertEqual(len(accept['allowed']),2)
            m['rules'][0]['allowed'][0]['write'][1]['expr']['args'][2]={'literal':False}
            out=root/'tampered.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

    def test_renderer_keeps_every_allowed_result(self):
        from cat_compile_v2 import emit_vitest
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.model(root)
            m=load(p,pi,tce,allow_partial=True)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':m['process'],'driver':'./driver','output_operation_transport':'js-driver-provide/v1'}),encoding='utf-8')
            text=emit_vitest(m,selection_vectors(m),binding)
            self.assertIn('"output.accepted":false',text)
            self.assertIn('"output.accepted":true',text)

    def test_composition_and_runtime_preserve_full_tuple(self):
        from cat_process_composition import _check_finite_connection
        from cat_runtime_boundary import _allowed
        b={'type':'boolean'}
        sf={'id':'output.accepted','role':'output','domain':b,'source_pi':'a.pi','presence':'required'}
        tf={'id':'input.accepted','role':'input','domain':b,'source_pi':'b.pi','presence':'required'}
        so={'id':'a.op','source_pi':'a.pi','direction':'provide','trigger':'submit'}
        to={'id':'b.op','source_pi':'b.pi','direction':'accept','trigger':'submit'}
        relation=parse_expr_text('result_where("boolean", "r", true)')
        source={'fields':[sf],'pi_operations':[so],'rules':[{'id':'a.r','trigger':'submit','when':{'literal':True},'allowed':[{'write':[{'target':sf['id'],'expr':relation}]}]}]}
        target={'fields':[tf],'pi_operations':[to],'pi_constraints':[parse_expr_text('input.accepted')]}
        link={'status':'structurally-matched','source_process':'a','target_process':'b','source_pi':'a.pi','target_pi':'b.pi','source_operation':'a.op','target_operation':'b.op','field_links':[{'source_field':sf['id'],'target_field':tf['id']}],'unprovided_target_fields':[]}
        self.assertEqual(_check_finite_connection(link,{'a':source,'b':target})['relation_status'],'refuted')
        target['pi_constraints']=[]
        proof=_check_finite_connection(link,{'a':source,'b':target})
        self.assertEqual(proof['relation_status'],'proved');self.assertEqual(proof['relation_outcomes_checked'],2)
        self.assertEqual(_allowed(source,(None,so,{}, {sf['id']:sf},'submit'),{}),[{sf['id']:False},{sf['id']:True}])

    def test_bad_scope_rejected(self):
        for expression in ('result_where("boolean", "r", local.missing)',
                           'result_where("boolean", "r", output.accepted)',
                           'result_where("boolean", "r", 1)',
                           'not result_where("boolean", "r", true)',
                           'result_where("boolean", "r", result_where("boolean", "s", true))'):
            with self.subTest(expression=expression), tempfile.TemporaryDirectory() as td:
                with self.assertRaises(Blocked):load(*self.model(Path(td),expression),allow_partial=True)
        with self.assertRaises(Blocked):inspect_expr(parse_expr_text('result_where("boolean", "r", true)'),{}, {})

if __name__=='__main__':unittest.main()
