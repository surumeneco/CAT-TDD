"""Exact geometric relation controls built entirely from normative CAT ASTs.

These are generic mathematical fixtures, not a product's approved artifacts.
No polygon predicate, algorithm or coordinate cap is supplied by Core.
"""
import json, sys, tempfile, unittest
from fractions import Fraction
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as types
from test_domain_rule_responsibility import fixture

S='input.request.vertices'
def vertex(i):
    return f'sequence_at({S},{i})'
def cyclic(i,n=1):
    return f'(({i}+{n})%length({S}))'
def coord(p,k):
    return f'record_get({p},"{k}")'
def diff(a,b,k):
    return f'({coord(a,k)}-{coord(b,k)})'
def cross(a,b):
    return f'({coord(a,"x")}*{coord(b,"z")}-{coord(a,"z")}*{coord(b,"x")})'
def orient(a,b,p):
    return f'({diff(b,a,"x")}*{diff(p,a,"z")}-{diff(b,a,"z")}*{diff(p,a,"x")})'
def dot(a,b,p):
    return f'({diff(a,b,"x")}*{diff(p,b,"x")}+{diff(a,b,"z")}*{diff(p,b,"z")})'
def between(x,a,b):
    return f'(({a}<={x} and {x}<={b}) or ({b}<={x} and {x}<={a}))'
def on_segment(a,b,p):
    return f'({orient(a,b,p)}==0 and '+ ' and '.join(between(coord(p,k),coord(a,k),coord(b,k)) for k in ('x','z'))+')'
def intersects(a,b,p,q):
    return '('+' or '.join([
        f'({orient(a,b,p)}*{orient(a,b,q)}<0 and {orient(p,q,a)}*{orient(p,q,b)}<0)',
        on_segment(a,b,p),on_segment(a,b,q),on_segment(p,q,a),on_segment(p,q,b)])+')'
def quant(body,outer='i',universal=True):
    return f'{"all_indices" if universal else "any_indices"}({S},"{outer}",{body})'
def summation(body):
    return f'sum_indices({S},"i",0,{body})'
I,J='local.i','local.j'
A,B,C=vertex(I),vertex(cyclic(I)),vertex(cyclic(I,2))
P,Q=vertex(J),vertex(cyclic(J))
D=summation(cross(A,B))
DISTINCT=quant(quant(f'{I}=={J} or {coord(A,"x")}!={coord(P,"x")} or {coord(A,"z")}!={coord(P,"z")}','j'))
ADJACENT=quant(f'{orient(A,B,C)}!=0 or {dot(A,B,C)}<=0')
NONADJACENT=quant(quant(f'{I}=={J} or {J}=={cyclic(I)} or {I}=={cyclic(J)} or not {intersects(A,B,P,Q)}','j'))
VALID=f'(length({S})>=3 and {DISTINCT} and {ADJACENT} and {NONADJACENT} and {D}!=0)'
AREA=f'rational(abs({D}),2)'
def centroid(k):
    return f'rational({summation(f"({coord(A,k)}+{coord(B,k)})*{cross(A,B)}")},3*{D})'
POINT='record_get(input.request,"point")'
BOUNDARY=quant(on_segment(A,B,POINT),universal=False)
# Eliminate the division in the half-open ray relation by using the
# direction of the edge. Strict cross sign is equivalent to x<x_intersect
# for each corresponding sign of b.z-a.z; horizontal edges never qualify.
pz=coord(POINT,'z');az=coord(A,'z');bz=coord(B,'z');o=orient(A,B,POINT)
CROSSING=f'(({az}<={pz} and {pz}<{bz} and {o}>0) or ({bz}<={pz} and {pz}<{az} and {o}<0))'
PARITY=f'(sum_indices({S},"i",0,{CROSSING},1)%2!=0)'
POINT_IN=f'({BOUNDARY} or {PARITY})'
INT='integer[-9007199254740991..9007199254740991]'
POINT_TYPE=f'record<x:{INT},z:{INT}>'

class ExactGeometryRelations(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required',
                                  'domain':types.parse(f'record<vertices:sequence<{POINT_TYPE}>,point:{POINT_TYPE},phase:enum{{preview,submit}}>')}}
    def expr(self,text):
        e=c.parse_expr_text(text);c._bind_member_refs(e,self.fields());return e
    def env(self,vertices,point=(0,0)):
        return {'input.request':{'vertices':[dict(zip(('x','z'),v)) for v in vertices],
                                  'point':dict(zip(('x','z'),point)),'phase':'submit'}}
    def test_exact_predicate_and_measure_values(self):
        valid=self.expr(VALID);inside=self.expr(POINT_IN);area=self.expr(AREA);cx=self.expr(centroid('x'));cz=self.expr(centroid('z'))
        for poly,expected in [
            ([],False), ([(0,0),(1,0)],False),
            ([(0,0),(3,0),(0,4)],True),
            ([(0,0),(1,0),(2,0),(2,2),(0,2)],True),
            ([(0,0),(2,0),(1,0),(2,2),(0,2)],False),
            ([(0,0),(2,2),(0,2),(2,0)],False),
            ([(0,0),(2,0),(2,2),(0,0)],False),
            ([(0,0),(4,0),(4,4),(2,1),(0,4)],True),
            ([(9007199254740991,0),(0,9007199254740991),(0,0)],True),
        ]:
            with self.subTest(poly=poly):
                self.assertIs(c.eval_expr(valid,self.env(poly),{}),expected)
        for poly in ([(0,0),(3,0),(0,4)],[(0,4),(3,0),(0,0)]):
            env=self.env(poly)
            self.assertEqual(c.eval_expr(area,env,{}),Fraction(6))
            self.assertEqual(c.eval_expr(cx,env,{}),Fraction(1))
            self.assertEqual(c.eval_expr(cz,env,{}),Fraction(4,3))
            for point,expected in [((0,0),True),((1,1),True),((3,0),True),((1,0),True),((3,3),False),((-1,0),False)]:
                self.assertIs(c.eval_expr(inside,self.env(poly,point),{}),expected)

    def test_full_source_model_vectors_and_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            output='union<record<kind:enum{ok},value:record<area:rational,cx:rational,cz:rational,contains:boolean>>,record<kind:enum{invalid},reason:string>,record<kind:enum{deferred}>>'
            body=pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | record<vertices:sequence<{POINT_TYPE}>,point:{POINT_TYPE},phase:enum{{preview,submit}}>').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {output}')
            pi.write_text(body,encoding='utf-8')
            short=f'length({S})<3';long=f'not ({short})'
            success='{"kind":"ok","value":{"area":'+AREA+',"cx":'+centroid('x')+',"cz":'+centroid('z')+',"contains":'+POINT_IN+'}}'
            rows=[(f'{short} and input.request.phase == "preview"','{"kind":"deferred"}'),
                  (f'{short} and input.request.phase == "submit"','{"kind":"invalid","reason":"too-few"}'),
                  (f'{long} and {VALID}',success),
                  (f'{long} and not {VALID}','{"kind":"invalid","reason":"not-simple"}')]
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {value}` |\n' for i,(g,value) in enumerate(rows)),encoding='utf-8')
            model=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(model['coverage_checks']['submit']['result'],'proved',model['coverage_checks'])
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(model,c.selection_vectors(model))
            self.assertEqual(len(cases),4)
            self.assertEqual({case['allowed'][0]['output']['output.accepted']['kind'] for case in cases},{'ok','invalid','deferred'})

if __name__=='__main__':unittest.main()
