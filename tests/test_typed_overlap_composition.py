"""J12 exact Overlap composition using only existing typed CAT expressions.

Synthetic mathematical control, not a product's authoritative triangulation
contract. The predicate is false for non-simple inputs in this fixture.
No polygon operator, algorithm, or coordinate limit is added to Core.
"""
import json
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction as F

import cat_compile_v2 as c
import cat_model_conformance as conformance
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as independent
from catlib import semantic_types as types
from test_domain_rule_responsibility import fixture, front
from test_exact_boundary_events import EVENTS, LEFT, RIGHT, X, sections
from test_exact_geometry_relations import VALID, S, POINT_TYPE

POLYGON=f'sequence<{POINT_TYPE}>'
Q='rational'
QS='sequence<rational>'
REQUEST=f'record<left:{POLYGON},right:{POLYGON}>'
# Adjacent x events are included among every pair of distinct event values.
A='sequence_at(events,local.a)'
B='sequence_at(events,local.b)'
MIDPOINTS=(f'sequence_flatten(filter_map_indices(events,"a",true,'
           f'filter_map_indices(events,"b",{A}!={B},({A}+{B})*rational(1,2))))')
CROSSINGS='sequence_concat(s,t)'
Z=f'sequence_at({CROSSINGS},local.z)'
def parity(seq,name):
    return f'(sum_indices({seq},"{name}",0,sequence_at({seq},local.{name})<={Z},1)%2!=0)'
COMMON=f'any_indices({CROSSINGS},"z",{parity("s","u")} and {parity("t","v")})'
OFF='not any_indices(events,"e",sequence_at(events,local.e)==x)'
EV='Events(p,q)'
MID=f'Midpoints({EV})'
OVERLAP=f'ValidPolygon(p) and ValidPolygon(q) and any_indices({MID},"k",AtX(p,q,{EV},sequence_at({MID},local.k)))'
ROWS=[
    ('ValidPolygon',[('p',POLYGON)],'boolean',VALID.replace(S,'p')),
    ('Events',[('p',POLYGON),('q',POLYGON)],QS,EVENTS.replace(LEFT,'p').replace(RIGHT,'q')),
    ('Sections',[('p',POLYGON),('x',Q)],QS,sections('p','edge').replace(X,'x')),
    ('Midpoints',[('events',QS)],QS,MIDPOINTS),
    ('CommonSection',[('s',QS),('t',QS)],'boolean',COMMON),
    ('AtX',[('p',POLYGON),('q',POLYGON),('events',QS),('x',Q)],'boolean',
     f'{OFF} and CommonSection(Sections(p,x),Sections(q,x))'),
    ('Overlap',[('p',POLYGON),('q',POLYGON)],'boolean',OVERLAP),
]
CALL='Overlap(record_get(input.request,"left"),record_get(input.request,"right"))'

def definitions(rows=ROWS):
    out={}
    for name,params,result,body in rows:
        names=[p for p,_ in params]
        out[name]={'id':name,'params':names,'param_domains':[types.parse(d) for _,d in params],
                   'result_domain':types.parse(result),'body':c.parse_expr_text(body,names)}
    return out


def source_rows(rows=ROWS):
    return ''.join('| '+name+' | '+', '.join(p+': '+d for p,d in params)
                   +' | `'+body+'` | '+result+' |\n'
                   for name,params,result,body in rows)


def rectangle(x,z,w,h):
    return [(x,z),(x+w,z),(x+w,z+h),(x,z+h)]


class TypedOverlapComposition(unittest.TestCase):
    def env(self,p,q):
        return {'input.request':{'left':[{'x':x,'z':z} for x,z in p],
                                 'right':[{'x':x,'z':z} for x,z in q]}}

    def test_composition_and_negative_index(self):
        defs=definitions()
        for checker in (c._typed_rule_symbolic,independent._typed_rule_symbolic):
            with self.subTest(checker=checker.__name__):
                self.assertEqual(dr.verify_definitions(defs,checker,c.inspect_expr),set(defs))
                altered=definitions([*ROWS[:-1],(*ROWS[-1][:-1],
                    OVERLAP.replace('sequence_at('+MID+',local.k)','sequence_at('+MID+',local.k+1)'))])
                with self.assertRaises((c.Blocked,dr.RuleError,types.DomainError)):
                    dr.verify_definitions(altered,checker,c.inspect_expr)
        # The mathematical controls are compact reusable definitions, not
        # a full expanded tree. Definition IDs remain visible in Source.
        self.assertLess(len(source_rows()),50000)
        self.assertEqual(len(defs),7)

    def test_exact_positive_area_not_contact(self):
        defs=definitions()
        expr=c.parse_expr_text(CALL)
        p=rectangle(0,0,4,4)
        concave=[(0,0),(4,0),(4,1),(1,1),(1,4),(0,4)]
        cases=[
            (p,p,True),
            (p,rectangle(0,4,4,4),False),
            (p,rectangle(4,4,2,2),False),
            (p,rectangle(3,3,3,3),True),
            (p,rectangle(1,1,2,2),True),
            (p,rectangle(5,0,2,4),False),
            (concave,rectangle(2,2,1,1),False),
            (concave,rectangle(0,2,2,1),True),
            ([(0,0),(4,0),(2,4)],[(0,3),(4,3),(2,-1)],True),
            ([(0,0),(4,4),(0,4),(4,0)],p,False),
            ([],p,False),
        ]
        for left,right,expected in cases:
            with self.subTest(left=left,right=right):
                self.assertIs(c.eval_expr(expr,self.env(left,right),defs),expected)
                self.assertIs(c.eval_expr(expr,self.env(right[::-1],left[::-1]),defs),expected)
        edge=9007199254740991
        shift=lambda points:[(x+edge-8,z-edge+8) for x,z in points]
        self.assertIs(c.eval_expr(expr,self.env(shift(p),shift(rectangle(3,3,3,3))),defs),True)
        self.assertIs(c.eval_expr(expr,self.env(shift(p),shift(rectangle(4,0,3,3))),defs),False)

    def test_source_closure_independent_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                'input.enabled | receive | boolean',f'input.request | receive | {REQUEST}')
                .replace('| input.extra | receive | boolean | optional |\n',''),encoding='utf-8')
            rule.write_text(front('domain-rule','demo.domain')+
                '\n# Domain Rule: exact overlap\n## Definitions\n'
                '| ID | Parameters | Expression | Result Domain |\n| --- | --- | --- | --- |\n'
                +source_rows(),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0].replace(
                '  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')
            tce.write_text(h+f'| demo.accept | submit | `{CALL}` | 1 | `output.accepted = true` |\n'
                f'| demo.reject | submit | `not {CALL}` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('coverage_checks'))
            self.assertEqual(model['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(len(model['definitions']),7)
            cases=c.expand_cases(model,c.selection_vectors(model))
            self.assertEqual(len(cases),2)
            self.assertEqual({case['allowed'][0]['output']['output.accepted'] for case in cases},{True,False})
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            altered={**model,'definitions':[dict(d) for d in model['definitions']]}
            next(d for d in altered['definitions'] if d['id']=='Overlap')['body']={'literal':True}
            out=root/'Model.json';out.write_text(json.dumps(altered),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')

if __name__=='__main__':unittest.main()
