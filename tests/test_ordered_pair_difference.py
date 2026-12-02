"""Ordered comprehension preserving original indices and undirected pair identity."""
import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
A='input.request.approved';P='input.request.proposed'
POINT='record<x:integer[-9007199254740991..9007199254740991],z:integer[-9007199254740991..9007199254740991]>'
REQ=f'record<approved:sequence<{POINT}>,proposed:sequence<{POINT}>>'
RESULT=f'sequence<record<index:integer[0..],from:{POINT},to:{POINT}>>'
def vertex(s,i):return f'sequence_at({s},{i})'
def follow(s,i):return vertex(s,f'(({i}+1)%length({s}))')
def equal(a,b):
    return '('+' and '.join(f'record_get({a},"{k}")==record_get({b},"{k}")' for k in ('x','z'))+')'
p,q=vertex(P,'local.i'),follow(P,'local.i')
a,b=vertex(A,'local.j'),follow(A,'local.j')
same=f'(({equal(p,a)} and {equal(q,b)}) or ({equal(p,b)} and {equal(q,a)}))'
pred=f'not any_indices({A},"j",{same})'
body='{"index":local.i,"from":'+p+',"to":'+q+'}'
EXPR=f'filter_map_indices({P},"i",{pred},{body})'

class OrderedUndirectedPairDifference(unittest.TestCase):
    def test_exact_relation_and_typed_proof(self):
        f={'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse(REQ)},
           'output.value':{'id':'output.value','role':'output','domain':typed.parse(RESULT)}}
        e=c.parse_expr_text(EXPR);c._bind_member_refs(e,f)
        self.assertEqual(c.inspect_expr(e,f,{}),'sequence')
        w={'target':'output.value','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result'],'proved')
        self.assertTrue(_certifies(r,w,f,{}, {'input.request':'required'}))
        pts=lambda p:[dict(zip(('x','z'),v)) for v in p]
        old=pts([(0,0),(2,0),(2,2),(0,2)])
        proposed=pts([(0,0),(1,0),(2,0),(2,2),(0,2)])
        for before,after,indices in [(old,old,[]),(old,old[::-1],[]),(old,proposed,[0,1]),([],proposed,list(range(5))),(old,[],[])]:
            env={'input.request':{'approved':before,'proposed':after}}
            result=c.eval_expr(e,env,{})
            self.assertEqual(result,[{'index':i,'from':after[i],'to':after[(i+1)%len(after)]} for i in indices])

    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            out=f'union<record<kind:enum{{ok}},value:{RESULT}>,record<kind:enum{{invalid}}>>'
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}')
                          .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {out}'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+'| demo.accept | submit | `true` | 1 | `output.accepted = {"kind":"ok","value":'+EXPR+'}` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,text in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                model=root/name;model.write_text(text,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,model)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),1)
if __name__=='__main__':unittest.main()
