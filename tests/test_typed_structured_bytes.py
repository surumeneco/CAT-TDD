"""J11 deterministic structure/retention relation over raw bytes.

A synthetic tag-length grammar (0 retained, 1 removed) tests composition.
No JPEG/PNG/WebP/SVG rule is added to Core or approved for a product.
"""
import itertools
import json
import tempfile
import unittest
from pathlib import Path

import cat_compile_v2 as c
import cat_model_conformance as conformance
import cat_flow
from catlib import semantic_types as types, typed_domain_rule as dr
from catlib import independent_effect_proof as independent
from test_domain_rule_responsibility import fixture, front

S='sequence<integer[0..255]>'
I='integer'
IS='sequence<integer>'
RESULT='record<valid:boolean,data:bytes>'
A='sequence_at(boundaries,local.k)'
B='sequence_at(boundaries,local.k+1)'
# The next header byte is selected by a finite sum over exactly one
# candidate index, or no index if the header is incomplete or tag invalid.
STEP='sum_indices(s,"j",0,local.j==i+1 and sequence_at(s,i)<=1,2+sequence_at(s,local.j))'
GUARD=f'local.k+1>=0 and local.k+1<length(boundaries) and {A}>=0 and {A}<{B} and {B}<=length(s) and {A}<length(s) and sequence_at(s,{A})==0'
KEEP=f'sequence_flatten(filter_map_indices(boundaries,"k",{GUARD},sequence_slice(s,{A},{B})))'
ROWS=[
    ('Step',[('s',S),('i',I)],I,STEP,'i>=0 and i<length(s)'),
    ('Lengths',[('s',S)],IS,'filter_map_indices(s,"i",true,Step(s,local.i))',None),
    ('Offsets',[('s',S)],IS,'partition_offsets(Lengths(s))',None),
    ('Kept',[('s',S),('boundaries',IS)],S,KEEP,None),
    ('Valid',[('b','bytes')],'boolean','length(Offsets(bytes_octets(b)))>0',None),
    ('Transform',[('b','bytes')],'bytes',
     'octets_bytes(Kept(bytes_octets(b),Offsets(bytes_octets(b))))',None),
    ('Result',[('b','bytes')],RESULT,'{"valid":Valid(b),"data":Transform(b)}',None),
]


def definitions(rows=ROWS):
    out={}
    for name,params,result,body,pre in rows:
        names=[p for p,_ in params]
        item={'id':name,'params':names,'param_domains':[types.parse(d) for _,d in params],
              'result_domain':types.parse(result),'body':c.parse_expr_text(body,names)}
        if pre is not None:item['precondition']=c.parse_expr_text(pre,names)
        out[name]=item
    return out


def source_rows():
    return ''.join('| '+name+' | '+', '.join(p+': '+d for p,d in params)
                   +' | `'+body+'` | '+result+' | '+(pre or '—')+' |\n'
                   for name,params,result,body,pre in ROWS)


def oracle(raw):
    # Independent finite cut enumeration: all possible positive
    # interval partitions, not the deterministic start-to-end scan.
    if not raw:return {'valid':True,'data':[]}
    found=[]
    for mask in range(1<<(len(raw)-1)):
        cuts=[0]+[i for i in range(1,len(raw)) if mask&(1<<(i-1))]+[len(raw)]
        if all(b-a>=2 and raw[a] in (0,1) and raw[a+1]==b-a-2
               for a,b in zip(cuts,cuts[1:])):
            found.append([x for a,b in zip(cuts,cuts[1:]) if raw[a]==0 for x in raw[a:b]])
    if len(found)>1:raise AssertionError('ambiguous deterministic grammar')
    return {'valid':bool(found),'data':found[0] if found else []}


class TypedStructuredBytes(unittest.TestCase):
    def test_independent_typed_composition(self):
        defs=definitions()
        for check in (c._typed_rule_symbolic,independent._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,check,c.inspect_expr),set(defs))
            # Different/out-of-range index and loss of the slice's bound
            # must not be accepted through the typed return annotation.
            for name,bad in [('Step',STEP.replace('sequence_at(s,i)','sequence_at(s,i+1)')),
                             ('Kept',KEEP.replace(f' and {B}<=length(s)',''))]:
                rows=[(n,p,r,bad if n==name else body,pre) for n,p,r,body,pre in ROWS]
                with self.assertRaises((c.Blocked,dr.RuleError,types.DomainError)):
                    dr.verify_definitions(definitions(rows),check,c.inspect_expr)
        expr=c.parse_expr_text('Result(input.value)')
        # Full actual AST evaluation on a manageable exhaustive subset;
        # full 21,845 input relation is also checked by the isolated oracle.
        for n in range(6):
            for raw in itertools.product(range(4),repeat=n):
                self.assertEqual(c.eval_expr(expr,{'input.value':list(raw)},defs),oracle(raw))
        for raw in ([0,2,255,0,1,0],[1,3,4,5,6,0,0],[0,1],[],[2,0],
                    [0,0,0,0],[1,0,1,0]):
            self.assertEqual(c.eval_expr(expr,{'input.value':raw},defs),oracle(raw))
            self.assertEqual(c.eval_expr(expr,{'input.value':bytes(raw)},defs),oracle(raw))
        with self.assertRaises(c.Blocked):
            c.eval_expr(expr,{'input.value':[True]},defs)

    def test_source_closure_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',
                'input.value | receive | bytes').replace('| input.extra | receive | boolean | optional |\n','')
                .replace('output.accepted | send | boolean',f'output.accepted | send | {RESULT}'),encoding='utf-8')
            rule.write_text(front('domain-rule','demo.domain')+
                '\n# Domain Rule: typed partition\n## Definitions\n'
                '| ID | Parameters | Expression | Result Domain | Precondition |\n'
                '| --- | --- | --- | --- | --- |\n'+source_rows(),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0].replace(
                '  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')
            tce.write_text(h+'| demo.accept | submit | `Valid(input.value)` | 1 | `output.accepted = Result(input.value)` |\n'
                '| demo.reject | submit | `not Valid(input.value)` | 1 | `output.accepted = Result(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            cases=c.expand_cases(model,c.selection_vectors(model))
            self.assertEqual(len(cases),2)
            self.assertEqual({case['allowed'][0]['output']['output.accepted']['valid'] for case in cases},{True,False})
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')

if __name__=='__main__':unittest.main()
