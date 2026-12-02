"""Exact positive common interior of a non-event cross section.

A diagnostic mathematical relation using the existing boundary-event and
finite-comprehension primitives. No Core geometry operator or product
linearization/algorithm choice.
"""
import json,tempfile,unittest
from pathlib import Path
from fractions import Fraction as F
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
from test_exact_boundary_events import LEFT,RIGHT,X,EVENTS,REQUEST,sections

L=sections(LEFT,'edge_l')
R=sections(RIGHT,'edge_r')
CROSSINGS=f'sequence_concat({L},{R})'
Z=f'sequence_at({CROSSINGS},local.z)'
def above_inside(s,i):
    # For a simple polygon away from all x events, crossing its boundary
    # changes interior parity. Counting <= Z describes the open interval
    # immediately above Z, not membership of the boundary point itself.
    return f'(sum_indices({s},"{i}",0,sequence_at({s},local.{i})<={Z},1)%2!=0)'
SECTION=f'any_indices({CROSSINGS},"z",{above_inside(L,"count_l")} and {above_inside(R,"count_r")})'
OFF_EVENT=f'not any_indices({EVENTS},"ev",sequence_at({EVENTS},local.ev)=={X})'
GUARD=f'({OFF_EVENT} and {SECTION})'
class CommonInteriorSection(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQUEST)},
                'output.accepted':{'id':'output.accepted','role':'output','domain':typed.parse('boolean')}}
    def parse(self,text):
        e=c.parse_expr_text(text);f=self.fields();c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def env(self,p,q,x):
        return {'input.request':{'left':[{'x':a,'z':b} for a,b in p],
                                 'right':[{'x':a,'z':b} for a,b in q],'x':F(x)}}
    def test_positive_interval_not_just_touch(self):
        e=self.parse(GUARD);f=self.fields()
        w={'target':'output.accepted','expr':e}
        r={'id':'demo','source_artifact':'demo','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result'],'proved')
        self.assertTrue(_certifies(r,w,f,{}, {'input.request':'required'}))
        p=[(0,0),(4,0),(4,4),(0,4)]
        for q,x,expected in [
            (p,2,True),
            ([(0,4),(4,4),(4,8),(0,8)],2,False),
            ([(0,3),(4,3),(4,7),(0,7)],2,True),
            ([(1,1),(3,1),(3,3),(1,3)],2,True),
            ([(0,5),(4,5),(4,6),(0,6)],2,False),
            ([(4,0),(8,0),(8,4),(4,4)],4,False),
            ([(0,0),(4,0),(4,1),(1,1),(1,4),(0,4)],2,True),
            (p,0,False),
        ]:
            for a,b in ((p,q),(q,p),(p[::-1],q[::-1])):
                self.assertEqual(c.eval_expr(e,self.env(a,b,x),{}),expected)
        concave=[(0,0),(4,0),(4,1),(1,1),(1,4),(0,4)]
        hole=[(2,2),(3,2),(3,3),(2,3)]
        self.assertFalse(c.eval_expr(e,self.env(concave,hole,F(5,2)),{}))
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQUEST}')
                .replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+f'| demo.accept | submit | `{GUARD}` | 1 | `output.accepted = true` |\n| demo.reject | submit | `not ({GUARD})` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
if __name__=='__main__':unittest.main()
