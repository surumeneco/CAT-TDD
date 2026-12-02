"""A nullable structural value observed only through null equality."""
import json
import tempfile
import unittest
from pathlib import Path

from test_projection_unused_typed_sibling import fixture, closure, load, validate, Blocked
from cat_compile_v2 import selection_vectors, expand_cases, render_model_markdown


class NullableRecordPartitionTests(unittest.TestCase):
    def test_null_truth_classes_and_actual_vectors(self):
        for mode in ('complete', 'gap', 'overlap'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                p, pi, tce = fixture(root, 'string', guard='input.request == null', gap=mode=='gap')
                pi.write_text(pi.read_text(encoding='utf8').replace(
                    'record<version:integer,metadata:string>',
                    'nullable<record<a:integer[0..255],b:integer[0..255],c:integer[0..255]>>'), encoding='utf8')
                if mode == 'overlap':
                    tce.write_text(tce.read_text(encoding='utf8').replace(
                        'not (input.request == null)', 'true'), encoding='utf8')
                if mode == 'overlap':
                    with self.assertRaisesRegex(Blocked, 'overlapping TCE behaviors'):
                        load(p, pi, tce, allow_partial=True)
                    with self.assertRaises(AssertionError) as failure:
                        closure(root)
                    stdout, _ = failure.exception.args[0]
                    self.assertEqual(json.loads(stdout)['status'],'blocked')
                    self.assertIn('overlapping TCE behaviors',stdout)
                    continue
                model = load(p, pi, tce, allow_partial=True)
                check = model['coverage_checks']['compare']
                self.assertEqual(check['result'], {'complete':'proved','gap':'uncovered','overlap':'conflict'}[mode], check)
                self.assertEqual(check['proof_method'], 'nullable-null-partition/v1')
                self.assertEqual(check['abstract_state_count'], 2)
                for path, body in [('Model.json', json.dumps(model)), ('Model.md', render_model_markdown(model))]:
                    out = root / path
                    out.write_text(body, encoding='utf8')
                    self.assertEqual(validate(p, pi, tce, out)['status'], 'passed')
                self.assertEqual(closure(root)=='passed', mode=='complete')
                if mode == 'complete':
                    cases = expand_cases(model, selection_vectors(model))
                    values = [case['input']['input.request'] for case in cases]
                    self.assertEqual(len(values), 2)
                    self.assertIn(None, values)
                    actual = next(v for v in values if v is not None)
                    self.assertEqual(set(actual), {'a','b','c'})
                    self.assertTrue(all(type(v) is int and 0<=v<=255 for v in actual.values()))
                else:
                    check['result'] = 'proved'
                    out = root / 'tampered.json'
                    out.write_text(json.dumps(model), encoding='utf8')
                    self.assertNotEqual(validate(p, pi, tce, out)['status'], 'passed')

    def test_content_sensitive_guard_not_null_partition(self):
        from catlib.semantic_string_partition import nullable_null_partition
        from catlib.independent_coverage import _independent_null_cells
        domain = {'type':'nullable', 'of':{'type':'record','resolved':True,'fields':[
            {'id':'a','domain':{'type':'integer','min':0,'max':255},'presence':'required'}]}}
        ref = {'ref':'input.request'}
        predicates = [{'op':'eq','args':[ref,{'literal':None}]},
                      {'op':'eq','args':[{'op':'member','args':[ref,{'literal':'a'}]},{'literal':0}]}]
        self.assertIsNone(nullable_null_partition(domain,'input.request',predicates))
        self.assertIsNone(_independent_null_cells(domain,'input.request',predicates))
