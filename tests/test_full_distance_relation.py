"""Compose exact polygon validity, contact/containment and squared distance.

Synthetic Source controls for the existing mathematical relation, not product
authority. No geometry-specific evaluator or implementation algorithm.
"""
import json,tempfile,unittest
from pathlib import Path
from fractions import Fraction
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
from test_exact_geometry_relations import VALID,S,coord,orient,on_segment,intersects,POINT_IN,POINT as POINT_EXPR
from test_cross_collection_distance import LEFT,RIGHT,REQUEST,BOUNDARY_MIN,G

def vertex(s,i):
    return f'sequence_at({s},{i})'
def following(s,i):
    return vertex(s,f'(({i}+1)%length({s}))')
def inside(s,point):
    return POINT_IN.replace(POINT_EXPR,point).replace(S,s)
A,B=vertex(LEFT,'local.i'),following(LEFT,'local.i')
P,Q=vertex(RIGHT,'local.j'),following(RIGHT,'local.j')
CONTACT=f'any_indices({LEFT},"i",any_indices({RIGHT},"j",{intersects(A,B,P,Q)}))'
ZERO=f'({inside(LEFT,vertex(RIGHT,0))} or {inside(RIGHT,vertex(LEFT,0))} or {CONTACT})'
# G is redundant for Valid polygons (all vertices distinct implies each
# edge has strictly positive squared length). Spell it out so the existing
# universal-denominator proof can reconstruct the exact obligation.
V=f'({G} and {VALID.replace(S,LEFT)} and {VALID.replace(S,RIGHT)})'
ROWS=[(f'not {V}','{"kind":"invalid"}'),
      (f'{V} and {ZERO}','{"kind":"ok","value":rational(0,1)}'),
      (f'{V} and not {ZERO}','{"kind":"ok","value":'+BOUNDARY_MIN+'}')]
OUT='union<record<kind:enum{ok},value:rational>,record<kind:enum{invalid}>>'

class FullDistanceRelation(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQUEST)},
                'output.accepted':{'id':'output.accepted','role':'output','domain':typed.parse(OUT)}}
    def parse(self,text,f):
        e=c.parse_expr_text(text);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQUEST}')
                .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {OUT}'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n' for i,(g,v) in enumerate(ROWS)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved',m['coverage_checks'])
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),3)
    def test_exact_concrete_cases(self):
        f=self.fields();rules=[(self.parse(g,f),self.parse(v,f)) for g,v in ROWS]
        def pts(p):return [dict(zip(('x','z'),v)) for v in p]
        square=[(0,0),(4,0),(4,4),(0,4)]
        for left,right,expected in [
            (square,[(1,1),(2,1),(1,2)],Fraction(0)),
            (square,square,Fraction(0)),
            (square,[(4,4),(5,4),(5,5)],Fraction(0)),
            (square,[(2,-2),(6,-2),(6,2),(2,2)],Fraction(0)),
            (square,[(6,0),(8,0),(8,2),(6,2)],Fraction(4)),
            (square,[(5,5),(6,5),(5,6)],Fraction(2)),
            (square,[(0,0),(2,2),(0,2),(2,0)],None),
            ([],square,None),
        ]:
            for a,b in ((left,right),(right,left)):
                env={'input.request':{'left':pts(a),'right':pts(b)}}
                hit=[v for g,v in rules if c.eval_expr(g,env,{})]
                self.assertEqual(len(hit),1)
                self.assertEqual(c.eval_expr(hit[0],env,{}),
                                 {'kind':'invalid'} if expected is None else {'kind':'ok','value':expected})
    def test_denominator_proof_not_replaced_by_sampling(self):
        f=self.fields();e=self.parse(ROWS[2][1],f)
        g=self.parse(f'length({LEFT})>=3 and length({RIGHT})>=3 and not {ZERO}',f)
        w={'target':'output.accepted','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertNotEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result'],'proved')
        self.assertFalse(_certifies(r,w,f,{}, {'input.request':'required'}))
if __name__=='__main__':unittest.main()
