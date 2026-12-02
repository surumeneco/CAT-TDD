"""Cyclic interval replacement composed from generic sequence relations.

The test's explicit linearization convention is only a synthetic fixture:
ordinary intervals preserve index zero; wrapping intervals start at the
retained end vertex. This does not select the product's return-list origin.
"""
import json,tempfile,unittest
from pathlib import Path
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture
from test_exact_geometry_relations import VALID,S,POINT_TYPE
P='input.request.vertices'
I='input.request.indices'
M='input.request.interior'
N=f'length({P})'
K=f'length({I})'
A=f'sequence_at({I},0)'
B=f'sequence_at({I},({K}-1)%{K})'
REQ=f'record<vertices:sequence<{POINT_TYPE}>,indices:sequence<integer[0..]>,interior:sequence<{POINT_TYPE}>>'
OUT=f'union<record<kind:enum{{ok}},value:sequence<{POINT_TYPE}>>,record<kind:enum{{invalid}}>>'
# Redundant explicit endpoint bounds are retained as proof premises; no
# additional restrictions on the actual valid cyclic selection.
BASE='('+' and '.join([
    f'{N}>=4',f'{K}>=2',f'{K}<={N}-2',
    f'all_indices({I},"k",sequence_at({I},local.k)<{N})',
    f'all_indices({I},"k",local.k=={K}-1 or sequence_at({I},(local.k+1)%{K})==(sequence_at({I},local.k)+1)%{N})',
    f'{A}>=0',f'{A}<{N}',f'{B}>=0',f'{B}<{N}',f'{A}!={B}',
])+')'
LINEAR=f'({A}<{B})'
T0=f'sequence_concat(sequence_slice({P},0,{A}+1),{M},sequence_slice({P},{B},{N}))'
T1=f'sequence_concat(sequence_slice({P},{B},{A}+1),{M})'
V0=VALID.replace(S,T0)
V1=VALID.replace(S,T1)
def result(t):return '{"kind":"ok","value":'+t+'}'
INVALID='{"kind":"invalid"}'
ROWS=[(f'not {BASE}',INVALID),
      (f'{BASE} and {LINEAR} and {V0}',result(T0)),
      (f'{BASE} and {LINEAR} and not {V0}',INVALID),
      (f'{BASE} and not {LINEAR} and {V1}',result(T1)),
      (f'{BASE} and not {LINEAR} and not {V1}',INVALID)]

class CyclicIntervalReplacement(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQ)}}
    def parse(self,text,f):
        e=c.parse_expr_text(text);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def test_concrete_order_and_invalid_results(self):
        f=self.fields();rules=[(self.parse(g,f),self.parse(v,f)) for g,v in ROWS]
        poly=[(0,0),(4,0),(4,4),(0,4)]
        def pts(points):return [dict(zip(('x','z'),v)) for v in points]
        for indices,mid,expected in [
            ([0,1],[(2,0)],[(0,0),(2,0),(4,0),(4,4),(0,4)]),
            ([3,0],[(0,2)],[(0,0),(4,0),(4,4),(0,4),(0,2)]),
            ([1,2],[],poly),
            ([3,0],[],poly),
            ([0,1],[(0,0)],None),
            ([3,0],[(0,4)],None),
            ([0,2],[],None),([0,0],[],None),([4,0],[],None),
            ([0,1,2,3],[],None),([0],[],None),([],[],None),
        ]:
            with self.subTest(indices=indices,mid=mid):
                env={'input.request':{'vertices':pts(poly),'indices':indices,'interior':pts(mid)}}
                hits=[v for g,v in rules if c.eval_expr(g,env,{})]
                self.assertEqual(len(hits),1)
                self.assertEqual(c.eval_expr(hits[0],env,{}),
                                 {'kind':'invalid'} if expected is None else {'kind':'ok','value':pts(expected)})
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}')
                .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {OUT}'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n' for i,(g,v) in enumerate(ROWS)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved',m['coverage_checks'])
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),5)
if __name__=='__main__':unittest.main()
