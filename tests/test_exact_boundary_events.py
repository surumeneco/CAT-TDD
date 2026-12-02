"""Compose exact segment-pair events and strict cross sections using Core terms.

These are synthetic relation fixtures, not a product geometry implementation.
"""
import json,tempfile,unittest
from fractions import Fraction as F
from pathlib import Path
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
from test_cross_collection_distance import LEFT,RIGHT,POINT,vertex,following,sub

X='input.request.x'
A,B=vertex(LEFT,'i'),following(LEFT,'i')
C,D=vertex(RIGHT,'j'),following(RIGHT,'j')
def cross(a,b,p,q):
    return f'({sub(a,b,"x")}*{sub(p,q,"z")}-{sub(a,b,"z")}*{sub(p,q,"x")})'
DEN=cross(B,A,D,C)
T=f'rational({cross(C,A,D,C)},{DEN})'
U=f'rational({cross(C,A,B,A)},{DEN})'
CONDITION=f'({DEN}!=0 and {T}>=rational(0,1) and {T}<=rational(1,1) and {U}>=rational(0,1) and {U}<=rational(1,1))'
AT=f'(rational(record_get({A},"x"),1)+{T}*{sub(B,A,"x")})'
def vertex_events(s,i):
    return f'filter_map_indices({s},"{i}",true,rational(record_get({vertex(s,i)},"x"),1))'
def pair_events(condition=CONDITION):
    inner=f'filter_map_indices({RIGHT},"j",{condition},{AT})'
    return f'sequence_flatten(filter_map_indices({LEFT},"i",true,{inner}))'
EVENTS=f'sequence_concat({vertex_events(LEFT,"l")},{vertex_events(RIGHT,"r")},{pair_events()})'
def sections(s,i):
    a,b=vertex(s,i),following(s,i)
    ax,bx=(f'rational(record_get({v},"x"),1)' for v in (a,b))
    dx=sub(b,a,"x")
    # Explicit nonzero proof is required; strict straddling is not silently
    # treated as a denominator proof by the existing conservative fragment.
    cond=f'({dx}!=0 and (({ax}<{X} and {X}<{bx}) or ({bx}<{X} and {X}<{ax})))'
    at=f'(rational(record_get({a},"z"),1)+rational({sub(b,a,"z")},{dx})*({X}-{ax}))'
    return f'filter_map_indices({s},"{i}",{cond},{at})'
SECTIONS=sections(LEFT,'i')
REQUEST=f'record<left:sequence<{POINT}>,right:sequence<{POINT}>,x:rational>'
class ExactBoundaryEvents(unittest.TestCase):
    def proof(self,expr,expected=True):
        f={'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQUEST)},
           'output.value':{'id':'output.value','role':'output','domain':typed.parse('sequence<rational>')}}
        e=c.parse_expr_text(expr);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        r={'id':'demo','source_artifact':'demo','trigger':'submit','when':c.parse_expr_text('true'),
           'allowed':[{'write':[{'target':'output.value','expr':e}]}]}
        w=r['allowed'][0]['write'][0]
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def env(self,p,q,x=F(1)):
        return {'input.request':{'left':[{'x':a,'z':b} for a,b in p],
                                 'right':[{'x':a,'z':b} for a,b in q],'x':x}}
    def test_pair_events_and_parallel_rejection(self):
        e=self.proof(pair_events())
        env=self.env([(0,0),(3,3)],[(0,2),(3,0)])
        self.assertEqual(c.eval_expr(e,env,{}),[F(6,5)]*4)
        self.assertEqual(c.eval_expr(e,self.env([(0,0),(3,0)],[(1,0),(2,0)]),{}),[])
        self.assertEqual(c.eval_expr(e,self.env([],[(1,0),(2,0)]),{}),[])
        self.proof(pair_events(CONDITION.replace(f'{DEN}!=0 and ','')),False)
        self.proof(pair_events(CONDITION.replace(f'{DEN}!=0 and ',f'{DEN}==0 or ')),False)
    def test_events_and_strict_sections(self):
        e=self.proof(EVENTS);q=self.proof(SECTIONS)
        p=[(0,0),(3,0),(3,3),(0,3)]
        r=[(0,2),(3,0)]
        self.assertEqual(c.eval_expr(e,self.env(p,r),{})[:6],list(map(F,[0,3,3,0,0,3])))
        self.assertEqual(c.eval_expr(q,self.env(p,r),{}),[F(0),F(3)])
        self.assertEqual(c.eval_expr(q,self.env(p,r,F(0)),{}),[])
        self.assertEqual(c.eval_expr(q,self.env([(0,0),(3,3),(0,3)],r,F(1,2)),{}),[F(1,2),F(3)])
    def test_source_independent_model_and_vector(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQUEST}')
                .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | sequence<rational>'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+f'| demo.accept | submit | `true` | 1 | `output.accepted = {EVENTS}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),1)
if __name__=='__main__':unittest.main()
