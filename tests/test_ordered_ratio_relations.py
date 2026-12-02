"""Finite order partition with guarded real ratios, independent of implementation."""
import colorsys,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture

R,G,B=('input.request.'+k for k in ('r','g','b'))
FIELDS={'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse('record<r:integer[0..255],g:integer[0..255],b:integer[0..255]>')}}
def normalized(x):return f'({x}/255)'
def value(h,s,v):return '{"kind":"ok","value":{"h":'+h+',"s":'+s+',"v":'+v+'}}'
rows=[(f'{R}=={G} and {G}=={B}',value('0.0','0.0',normalized(R)))]
# Explicit disjoint weak orders; the max tie priority is R, then G, then B.
# For the R maximum, the negative ratio gets the mathematical modulo-6
# branch by addition of 6. No floating remainder or extra normalization.
for maximum,minimum,guard,delta_num,offset in (
    (R,B,f'{R}>={G} and {G}>={B}',(G,B),0),
    (R,G,f'{R}>={B} and {B}>{G}',(G,B),6),
    (G,B,f'{G}>{R} and {R}>={B}',(B,R),2),
    (G,R,f'{G}>={B} and {B}>{R}',(B,R),2),
    (B,G,f'{B}>{R} and {R}>={G}',(R,G),4),
    (B,R,f'{B}>{G} and {G}>{R}',(R,G),4),
):
    d=f'({normalized(maximum)}-{normalized(minimum)})'
    n=f'({normalized(delta_num[0])}-{normalized(delta_num[1])})'
    guard=f'{guard} and {maximum}>{minimum} and {maximum}>0'
    rows.append((guard,value(f'60*({n}/{d}+{offset})',f'{d}/{normalized(maximum)}',normalized(maximum))))

class OrderedRatioRelations(unittest.TestCase):
    def expressions(self):
        result=[]
        for g,e in rows:
            guard=c.parse_expr_text(g);expr=c.parse_expr_text(e)
            c._bind_member_refs(guard,FIELDS);c._bind_member_refs(expr,FIELDS)
            result.append((guard,expr))
        return result
    def test_concrete_numeric_controls(self):
        exprs=self.expressions()
        points=[(0,0,0),(255,255,255),(123,123,123),(255,0,0),(255,255,0),
                (0,255,0),(0,255,255),(0,0,255),(255,0,255),(100,23,120),
                (100,120,23),(120,100,23),(23,120,100),(23,100,120),(120,23,100),
                (254,254,255),(255,254,254),(255,0,1),(1,0,255)]
        for rgb in points:
            with self.subTest(rgb=rgb):
                env={'input.request':dict(zip(('r','g','b'),rgb))}
                hits=[e for g,e in exprs if c.eval_expr(g,env,{})]
                self.assertEqual(len(hits),1)
                actual=c.eval_expr(hits[0],env,{})['value']
                h,s,v=colorsys.rgb_to_hsv(*(x/255 for x in rgb))
                for k,expected in [('h',360*h),('s',s),('v',v)]:
                    self.assertAlmostEqual(actual[k],expected,places=10)

    def test_complete_source_partition_and_effects(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.request | receive | record<r:integer[0..255],g:integer[0..255],b:integer[0..255]>')
                          .replace('| input.extra | receive | boolean | optional |\n','')
                          .replace('output.accepted | send | boolean','output.accepted | send | record<kind:enum{ok},value:record<h:real,s:real,v:real>>'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+''.join(f'| demo.r{k} | submit | `{g}` | 1 | `output.accepted = {e}` |\n' for k,(g,e) in enumerate(rows)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved',m['coverage_checks'])
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),7)

if __name__=='__main__':unittest.main()
