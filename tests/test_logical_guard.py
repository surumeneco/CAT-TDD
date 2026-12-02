"""Source-bound logical closure for content-dependent arbitrary-length Guards."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture

P='all_indices(input.s,"i",sequence_at(input.s,local.i)>0)'
Q='all_indices(input.s,"i",sequence_at(input.s,local.i)>=0)'
N='any_indices(input.s,"j",sequence_at(input.s,local.j)<0)'

class LogicalGuard(unittest.TestCase):
    def prepare(self,root,guards,constraints=()):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.s | receive | sequence<integer>')+
                      ''.join(f'| `{clause}` |\n' for clause in constraints),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {"true" if i==0 else "false"}` |\n'
                                      for i,g in enumerate(guards)),encoding='utf-8')
        return p,pi,tce

    def test_complement_and_nested(self):
        for guards in [(P,f'not ({P})'),(f'({P}) and ({Q})',f'({P}) and not ({Q})',f'not ({P})'),
                       (f'not ({N}) and ({P})',f'not ({N}) and not ({P})',N)]:
            # The second case includes a genuinely unreachable Rule; do not
            # promote its Boolean-only proof to confirmed.
            with self.subTest(guards=guards),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce=self.prepare(root,guards)
                m=c.load(p,pi,tce,allow_partial=True,allow_draft=True)
                if guards[1]==f'({P}) and not ({Q})':
                    self.assertEqual(m['coverage_checks']['submit']['result'],'unproven')
                    continue
                self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
                check=m['coverage_checks']['submit']
                self.assertEqual(check['proof_method'],'total-predicate-logic/v1')
                self.assertEqual(check['unreachable_rules'],[])
                for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
                cases=c.expand_cases(m,c.selection_vectors(m))
                self.assertEqual(len(cases),len(guards))
                self.assertTrue(any(x['input']['input.s'] for x in cases))
                check['abstract_state_count']+=1
                out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
                self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

    def test_actual_gap_overlap_and_impossible_abstract_assignment(self):
        for guards,expected in [((P,), 'uncovered'),((P,P,f'not ({P})'),'conflict'),
                                ((P,f'not ({Q})',f'({Q}) and not ({P})'),'unproven')]:
            with self.subTest(guards=guards),tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.prepare(Path(td),guards)
                m=c.load(p,pi,tce,allow_partial=True,allow_draft=True)
                check=m['coverage_checks']['submit']
                self.assertEqual(check['result'],expected)
                self.assertEqual(m['status'],'draft')
                if expected=='uncovered':
                    self.assertFalse(all(x>0 for x in check['uncovered'][0]['input.s']))
                if expected=='conflict':
                    self.assertEqual(len(check['overlaps'][0]['rules']),2)

    def test_short_circuit_common_partial_atom(self):
        active='(length(input.s)>0 and all_indices(input.s,"i",sequence_at(input.s,local.i)>=0))'
        partial='sequence_at(input.s,0)>0'
        guards=(f'not {active}',f'{active} and {partial}',f'{active} and not ({partial})')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.prepare(root,guards)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),3)
        for bad in [(f'not {active}',f'{partial} and {active}',f'{active} and not ({partial})'),
                    (f'not {active}',f'{active} and {partial}',f'{active} and {partial}')]:
            with tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.prepare(Path(td),bad)
                try:m=c.load(p,pi,tce,allow_partial=True,allow_draft=True)
                except c.Blocked:continue
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')

    def test_partial_and_unreachable_are_not_proved(self):
        unsafe='all_indices(input.s,"i",rational(1,sequence_at(input.s,local.i))>rational(0,1))'
        for guards,constraints in [((unsafe,f'not ({unsafe})'),()),((P,f'not ({P})'),(P,))]:
            with tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.prepare(Path(td),guards,constraints)
                try:m=c.load(p,pi,tce,allow_partial=True,allow_draft=True)
                except c.Blocked:continue
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')

    def test_finite_enum_with_unbounded_record_sequence(self):
        # Separate length strata and enum truth profiles must not be lost
        # when a required record contains an arbitrary-length sequence.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.request | receive | record<vertices:sequence<record<x:integer[-9007199254740991..9007199254740991],z:integer[-9007199254740991..9007199254740991]>>,phase:enum{preview,submit}>'),encoding='utf-8')
            s='input.request.vertices'
            def point(i,m):return f'record_get(sequence_at({s},{i}),"{m}")'
            i='local.i';j=f'((local.i + 1) % length({s}))'
            cross=f'({point(i,"x")} * {point(j,"z")} - {point(j,"x")} * {point(i,"z")})'
            area=f'sum_indices({s},"i",0,{cross}) != 0'
            short=f'length({s}) < 3';long=f'not ({short})'
            guards=[f'{short} and input.request.phase == "preview"',
                    f'{short} and input.request.phase == "submit"',
                    f'{long} and ({area})',f'{long} and not ({area})']
            prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(prefix+''.join(f'| demo.r{k} | submit | `{g}` | 1 | `output.accepted = {"true" if k==2 else "false"}` |\n'
                                       for k,g in enumerate(guards)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m['coverage_checks'])
            self.assertEqual(m['coverage_checks']['submit']['proof_method'],'total-predicate-logic/v1')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),4)
            self.assertTrue(any(case['allowed'][0]['output']['output.accepted'] for case in cases))
            # A real enum gap must not be hidden by abstract filtering.
            tce.write_text(tce.read_text(encoding='utf-8').replace('input.request.phase == "submit"','input.request.phase == "preview"'),encoding='utf-8')
            bad=c.load(p,pi,tce,allow_partial=True,allow_draft=True)
            self.assertNotEqual(bad['coverage_checks']['submit']['result'],'proved')

if __name__=='__main__':unittest.main()
