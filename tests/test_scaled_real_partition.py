"""Positive integral scaling order cells and same-expression numeric bounds."""
import json, math, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as types
from catlib import semantic_interval_partition as part
from catlib.independent_coverage import _independent_real_cells
from test_domain_rule_responsibility import fixture
from test_bounded_numeric_effect import BoundedNumericEffect

class ScaledReal(unittest.TestCase):
    def test_rounded_transitions(self):
        d=types.parse('real')
        es=[c.parse_expr_text(x) for x in ('359 * input.x < 60.0','359 * input.x >= 60.0','input.x >= 0.0 and input.x <= 1.0')]
        vs=part.real_partition_values(d,'input.x',es)
        self.assertEqual(vs,_independent_real_cells(d,'input.x',es))
        self.assertTrue(all(types.contains(d,x) for x in vs))
        profile=lambda x:tuple(c.eval_expr(e,{'input.x':x},{}) for e in es)
        b=60/359
        self.assertTrue({profile(x) for x in [-10**400,10**400,-sys.float_info.max,sys.float_info.max,0,1,math.nextafter(b,-math.inf),b,math.nextafter(b,math.inf)]}<={profile(x) for x in vs})
        for e in ('3 * input.x == 1','input.x * input.x < 1'):
            es=[c.parse_expr_text(e)]
            self.assertIsNone(part.real_partition_values(d,'input.x',es))
            self.assertIsNone(_independent_real_cells(d,'input.x',es))
        self.assertEqual((1/3)*3,1.0)

    def prepare(self,root,mutation=None):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.request | receive | record<position:real>').replace('output.accepted | send | boolean','output.accepted | send | integer[0..255]'),encoding='utf-8')
        prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        x='input.request.position';h=f'(359 * {x})';valid=f'{x} >= 0.0 and {x} <= 1.0'
        rows=[]
        for k in range(6):
            lo,hi=60*k,60*(k+1)
            op='>' if mutation=='gap' and k==1 else '>='
            top='<=' if mutation=='overlap' and k==0 else '<'
            guard=f'{valid} and {h} {op} {lo}.0 and {h} {top} {hi}.0'
            effect=f'floor(255 * ({h}/60 - {k}) + 0.5)'
            rows.append(f'| demo.r{k} | submit | `{guard}` | 1 | `output.accepted = {effect}` |\n')
        rows.append(f'| demo.invalid | submit | `not ({valid})` | 1 | `output.accepted = 0` |\n')
        tce.write_text(prefix+''.join(rows),encoding='utf-8')
        return p,pi,tce

    def test_source_model_vector(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.prepare(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m['coverage_checks'])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),7)

    def test_gap_overlap(self):
        for mutation,expected in [('gap','uncovered'),('overlap','conflict')]:
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.prepare(Path(td),mutation)
                m=c.load(p,pi,tce,allow_draft=True,allow_partial=True)
                self.assertEqual(m['coverage_checks']['submit']['result'],expected)

    def test_wrong_product_or_disjunction(self):
        test=BoundedNumericEffect()
        g='input.position>=0.0 and input.position<=1.0'
        expr='floor(255 * ((359 * input.position)/60) + 0.5)'
        for condition,ok in [(g+' and 359 * input.position < 60.0',True),(g+' and 358 * input.position < 60.0',False),(g+' and (359 * input.position < 60.0 or input.position > 0.5)',False)]:
            self.assertEqual(test.proof(expr,condition,'integer[0..255]'),(ok,ok))
