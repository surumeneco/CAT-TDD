"""Concrete Guard search must not multiply independent input coordinates."""
import json
import tempfile
import unittest
from pathlib import Path

import cat_compile_v2 as c
import cat_model_conformance as independent
from catlib import semantic_types as types


class GuardWitnessProjection(unittest.TestCase):
    def test_guard_witness_search_ignores_independent_coordinates(self):
        from unittest.mock import patch
        from catlib import logical_guard
        from test_domain_rule_responsibility import fixture as source
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=source(root)
            domain='sequence<record<n:integer>>'
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                '| input.enabled | receive | boolean | required |',
                '| input.value | receive | '+domain+' | required |\n'+
                '\n'.join(f'| input.a{i} | receive | boolean | required |' for i in range(5)))
                .replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
            guard='length(input.value) >= 3 and any_indices(input.value,"i",record_get(sequence_at(input.value,local.i),"n") == 2)'
            tce.write_text(tce.read_text(encoding='utf-8').replace('`input.enabled`','`'+guard+'`')
                .replace('`not input.enabled`','`not ('+guard+')`'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            self.assertEqual(m['coverage_checks']['submit']['proof_method'],logical_guard.METHOD)
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,f)['status'],'passed')
            # A deliberately small search budget exposes the product of
            # unrelated finite coordinates without making a long stress test.
            with patch.object(logical_guard,'LIMIT',32):
                vectors=c.selection_vectors(m)
                self.assertEqual(vectors,c.selection_vectors(m))
                cases=c.expand_cases(m,vectors)
                self.assertEqual({v['source_tce'] for v in cases},{'demo.accept','demo.reject'})
                for sample in vectors['cases']:
                    self.assertTrue(types.contains(types.parse(domain),sample['input']['input.value']))
                    self.assertTrue(all(type(sample['input'][f'input.a{i}']) is bool for i in range(5)))
                forged={**m,'effect_checks':{k:{'result':'unproven'} for k in m['effect_checks']}}
                with self.assertRaises(c.Blocked):c.selection_vectors(forged)

    def test_record_guard_truth_cells_are_reused_for_concrete_selection(self):
        from unittest.mock import patch
        from test_domain_rule_responsibility import fixture as source
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=source(root)
            domain='record<x[optional]:real>'
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                'input.enabled | receive | boolean', 'input.request | receive | '+domain)
                .replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
            member='record_get(input.request,"x")'
            rows=[('not is_present('+member+')','false'),
                  ('is_present('+member+') and '+member+' < 0.0','true'),
                  ('is_present('+member+') and '+member+' >= 0.0','true')]
            prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(prefix+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n'
                                         for i,(g,v) in enumerate(rows)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            proof=m['coverage_checks']['submit']
            self.assertEqual(proof['proof_method'],'required-record-member-partition/v1')
            guards={id(rule['when']) for rule in m['rules']}
            visits=[];original=c.eval_expr
            def evaluate(expr,*args,**kwargs):
                if id(expr) in guards:visits.append(expr)
                return original(expr,*args,**kwargs)
            with patch.object(c,'eval_expr',side_effect=evaluate):
                vectors=c.selection_vectors(m)
            self.assertEqual(len(visits),proof['abstract_state_count']*len(rows))
            cases=c.expand_cases(m,vectors)
            self.assertEqual({v['source_tce'] for v in cases},{'demo.r0','demo.r1','demo.r2'})
            for sample in vectors['cases']:
                self.assertTrue(types.contains(types.parse(domain),sample['input']['input.request']))


if __name__ == '__main__':
    unittest.main()
