"""Cross-collection exact extrema and universal nonzero edge denominators."""
import json,sys,tempfile,unittest
from fractions import Fraction
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
LEFT='input.request.left';RIGHT='input.request.right'
def vertex(s,i):return f'sequence_at({s},local.{i})'
def following(s,i):return f'sequence_at({s},(local.{i}+1)%length({s}))'
def sub(a,b,k):return f'(record_get({a},"{k}")-record_get({b},"{k}"))'
def dot(a,b,p,q):
    return '('+'+'.join(f'{sub(a,b,k)}*{sub(p,q,k)}' for k in ('x','z'))+')'
def norm(s,i):
    a,b=vertex(s,i),following(s,i)
    return dot(b,a,b,a)
def guard(s,i):
    return f'length({s})>0 and all_indices({s},"{i}",{norm(s,i)}>0)'
def distance(p,a,b):
    # Clamp exact t to [0,1] without real conversion:
    # t=(L+|q|-|q-L|)/(2L), L=|b-a|², q=(p-a)·(b-a).
    L=dot(b,a,b,a);q=dot(p,a,b,a)
    t=f'rational({L}+abs({q})-abs({q}-{L}),2*{L})'
    terms=[f'({sub(p,a,k)}-{t}*{sub(b,a,k)})' for k in ('x','z')]
    return '('+'+'.join(f'{term}*{term}' for term in terms)+')'
def directed(s,t,i,j):
    e=distance(vertex(s,i),vertex(t,j),following(t,j))
    return f'min_indices({s},"{i}",min_indices({t},"{j}",{e}))'
FORWARD=directed(LEFT,RIGHT,'i','j')
BACKWARD=directed(RIGHT,LEFT,'j','i')
BOUNDARY_MIN=f'(({FORWARD}+{BACKWARD}-abs({FORWARD}-{BACKWARD}))/2)'
G=f'({guard(LEFT,"edge_a")} and {guard(RIGHT,"edge_b")})'
POINT='record<x:integer[-9007199254740991..9007199254740991],z:integer[-9007199254740991..9007199254740991]>'
REQUEST=f'record<left:sequence<{POINT}>,right:sequence<{POINT}>>'
class CrossCollectionExactDistance(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQUEST)},
                'output.value':{'id':'output.value','role':'output','domain':typed.parse('rational')}}
    def parse(self,text,f):
        e=c.parse_expr_text(text);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def proof(self,expr,condition,expected):
        f=self.fields();e=self.parse(expr,f);g=self.parse(condition,f)
        w={'target':'output.value','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def env(self,left,right):
        return {'input.request':{k:[dict(zip(('x','z'),p)) for p in points]
                                 for k,points in [('left',left),('right',right)]}}
    def test_exact_clamp_and_boundary_min(self):
        e=self.proof(BOUNDARY_MIN,G,True)
        self.assertEqual(c.used_refs(e,{}),{'input.request'})
        for left,right,expected in [
            ([(0,0),(0,1)],[(2,0),(2,1)],Fraction(4)),
            ([(0,0),(0,1)],[(2,3),(2,4)],Fraction(8)),
            ([(1,1),(1,2)],[(0,0),(2,2)],Fraction(0)),
            ([(0,1),(0,2)],[(0,0),(2,1)],Fraction(4,5)),
        ]:
            with self.subTest(left=left,right=right):
                self.assertEqual(c.eval_expr(e,self.env(left,right),{}),expected)
                self.assertEqual(c.eval_expr(e,self.env(right,left),{}),expected)
        for condition in (guard(LEFT,'edge_a'),guard(RIGHT,'edge_b'),
                          f'length({LEFT})>0 and length({RIGHT})>0',
                          G.replace('>0)', '>=0)')):
            self.proof(BOUNDARY_MIN,condition,False)

    def test_source_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            out_domain='union<record<kind:enum{ok},value:rational>,record<kind:enum{invalid}>>'
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQUEST}')
                          .replace('| input.extra | receive | boolean | optional |\n','')
                          .replace('output.accepted | send | boolean',f'output.accepted | send | {out_domain}'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            result='{"kind":"ok","value":'+BOUNDARY_MIN+'}'
            tce.write_text(header+f'| demo.accept | submit | `{G}` | 1 | `output.accepted = {result}` |\n| demo.reject | submit | `not {G}` | 1 | `output.accepted = {{"kind":"invalid"}}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
if __name__=='__main__':unittest.main()
