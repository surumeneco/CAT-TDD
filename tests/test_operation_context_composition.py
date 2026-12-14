"""Operation Presence belongs to every recursive Effect proof, not only a read check."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cat_compile_v2 import load, render_model_markdown
from cat_model_conformance import validate
import cat_flow
import test_effect_totality


class OperationContextCompositionTests(unittest.TestCase):
    def fixture(self, root, base, override, effect, domain):
        p, pi, tce = test_effect_totality.EffectTotalityTests().fixture(
            root, score_domain='string', output_domain=domain, effect=effect)
        pi.write_text(pi.read_text(encoding='utf-8').replace(
            '| input.score | receive | string | required |',
            '| input.score | receive | string | '+base+' |\n'
            '| input.items | receive | sequence<record<context:string>> | required |')+
            '\n## Operation presence\n| Operation | Field | Presence |\n'
            '| --- | --- | --- |\n| submit_op | input.score | '+override+' |\n', encoding='utf-8')
        return p, pi, tce

    def test_recursive_effects_use_operation_not_base_presence(self):
        cases = (
            ('concat(input.score, "!")', 'string'),
            ('filter_map_indices(input.items, "i", record_get(sequence_at(input.items, local.i), "context") != input.score, sequence_at(input.items, local.i))', 'sequence<record<context:string>>'),
        )
        for effect, domain in cases:
            with self.subTest(effect=effect), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                p, pi, tce = self.fixture(root, 'optional', 'required', effect, domain)
                m = load(p, pi, tce, allow_partial=True)
                self.assertEqual(m['status'], 'confirmed', m['effect_checks'])
                work = {'id': 'demo.work', 'scope': {'process_ids': ['demo.process']},
                        'compilation': {'process': p.name, 'pi': pi.name, 'tce': tce.name,
                                        'allow_partial': False, 'allow_draft': False}}
                wp = root / 'Work.json'
                wp.write_text(json.dumps(work), encoding='utf-8')
                gate = cat_flow.conformance_work(wp, work, 'process-closure')
                self.assertEqual(gate['status'], 'passed', gate)
                for name, body in [('Model.json', json.dumps(m)), ('Model.md', render_model_markdown(m))]:
                    dest = root / name
                    dest.write_text(body, encoding='utf-8')
                    result = validate(p, pi, tce, dest)
                    self.assertEqual(result['status'], 'passed', result)

    def test_guard_independent_structural_vector_witness(self):
        import cat_compile_v2 as c
        from catlib import semantic_types as ty
        with tempfile.TemporaryDirectory() as td:
            p, pi, tce = self.fixture(Path(td), 'optional', 'required',
                'filter_map_indices(input.items, "i", record_get(sequence_at(input.items, local.i), "context") != input.score, sequence_at(input.items, local.i))',
                'sequence<record<context:string>>')
            m = load(p, pi, tce, allow_partial=True)
            self.assertEqual(m['status'], 'confirmed')
            vectors = c.selection_vectors(m)
            self.assertEqual(vectors, c.selection_vectors(m))
            cases = c.expand_cases(m, vectors)
            self.assertEqual({v['source_tce'] for v in cases}, {'demo.accept', 'demo.reject'})
            for v in vectors['cases']:
                self.assertTrue(ty.contains(ty.parse('sequence<record<context:string>>'), v['input']['input.items']))
            forged = {**m, 'effect_checks': {k: {'result': 'unproven'} for k in m['effect_checks']}}
            with self.assertRaises(c.Blocked):
                c.selection_vectors(forged)

    def test_nonrequired_operation_cannot_certify_forged_recursive_effect(self):
        for override in ('optional', 'absent', 'undefined'):
            with self.subTest(override=override), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                p, pi, tce = self.fixture(root, 'required', override, 'concat(input.score, "!")', 'string')
                m = load(p, pi, tce, allow_partial=True)
                self.assertTrue(m['unverified_effect_ids'])
                forged = {k: {'result': 'proved'} for k in m['effect_checks']}
                m.update(status='confirmed', unverified_effect_ids=[], effect_checks=forged)
                dest = root / 'Forged.json'
                dest.write_text(json.dumps(m), encoding='utf-8')
                with patch('cat_model_conformance._effect_totality_checks', return_value=forged):
                    result = validate(p, pi, tce, dest)
                self.assertEqual(result['status'], 'blocked', result)
                self.assertIn('effect_totality_independent', result['mismatches'])


if __name__ == '__main__':
    unittest.main()
