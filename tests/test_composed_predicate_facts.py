"""The exact semantics of typed predicates survive composition, not just direct syntax."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as model_check
from catlib import independent_effect_proof as ip, semantic_types as types


def definition(name, params, domains, result, expr, pre=None):
    d={'id':name,'params':params,'param_domains':domains,'result_domain':result,
       'body':c.parse_expr_text(expr,params)}
    if pre:d['precondition']=c.parse_expr_text(pre,params)
    return d


I=types.parse('integer')
B=types.parse('boolean')
S=types.parse('sequence<integer>')


class PredicateComposition(unittest.TestCase):
    def proof(self, expr, guard, defs, source, target, expected):
        fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':source},
                'output.y':{'id':'output.y','role':'output','presence':'required','domain':target}}
        write={'target':'output.y','expr':c.parse_expr_text(expr)}
        rule={'id':'r','source_artifact':'fixture','trigger':'submit',
              'when':c.parse_expr_text(guard),'allowed':[{'write':[write]}]}
        with self.subTest(expr=expr,guard=guard):
            self.assertEqual(next(iter(c._effect_totality_checks([rule],fields,defs).values()))['result']=='proved',expected)
            self.assertEqual(ip._certifies(rule,write,fields,defs,{}),expected)

    def test_result_inclusion(self):
        defs={'Nonnegative':definition('Nonnegative',['x'],[I],B,'x>=0'),
              'Admitted':definition('Admitted',['x'],[I],B,'Nonnegative(x) and x!=7')}
        target=types.parse('integer[0..]')
        for pred,witness,guard,expected in [
            ('local.r >= 0 and local.r != 7','0','true',True),
            ('Admitted(local.r)','0','true',True),
            ('Nonnegative(local.r) or local.r == -1','0','true',False),
            ('Admitted(local.r)','7','true',False),
            ('local.r >= input.x','input.x','Nonnegative(input.x)',True),
            ('local.r >= input.x','input.x','Nonnegative(input.x) or input.x == -1',False),
            ('local.r >= input.x','input.x','not Nonnegative(input.x)',False),
            ('local.r <= input.x','input.x','Nonnegative(input.x)',False)]:
            self.proof(f'result_where("integer", "r", {pred}, {witness})',guard,defs,I,target,expected)

    def test_guard_and_precondition(self):
        defs={'Nonempty':definition('Nonempty',['xs'],[S],B,'length(xs)>0'),
              'Wrapped':definition('Wrapped',['xs'],[S],B,'Nonempty(xs)'),
              'First':definition('First',['xs'],[S],I,'sequence_at(xs,0)','length(xs)>0')}
        for guard,expected in [('length(input.x)>0',True),('Nonempty(input.x)',True),
                               ('Wrapped(input.x)',True),
                               ('not Nonempty(input.x)',False),('true',False),
                               ('Nonempty(input.x) or true',False)]:
            self.proof('First(input.x)',guard,defs,S,I,expected)
        for expr,expected in [('Nonempty(input.x) and First(input.x)>0',True),
                              ('not Nonempty(input.x) or First(input.x)>0',True),
                              ('Nonempty(input.x) or First(input.x)>0',False)]:
            self.proof(expr,'true',defs,S,B,expected)


def front(kind,ident,refs=()):
    lines='\n'+'\n'.join('  - '+r for r in refs) if refs else ' []'
    return f'''---
cat_version: '0.3'
kind: {kind}
id: {ident}
status: confirmed
process: demo.process
source_refs:
  - https://example.org/spec
refs:{lines}
decision_ref: https://example.org/decision
semantic_contract: markdown-v2
language: en
---
'''


def fixture(root):
    p,pi,tce,d=[root/n for n in ('Process.md','PI.md','TCE.md','Domain.md')]
    p.write_text(front('process','demo.process.contract')+'''
# Process: demo
## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| demo.process.pi |
## State
| ID | Domain |
| --- | --- |
| state.ready | boolean |
## Observations
| ID | Source | Domain |
| --- | --- | --- |
## Actions
| ID | Target | Domain |
| --- | --- | --- |
## Triggers
| ID | Source |
| --- | --- |
| submit | demo.process.pi |
''',encoding='utf-8')
    pi.write_text(front('pi','demo.process.pi',['demo.process.contract'])+'''
# PI: demo
## Boundary
| Peer process | Direction |
| --- | --- |
| demo.user | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| input.x | receive | integer | required |
| output.y | send | integer[0..] | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| submit_op | accept | submit |
## Constraints
| Expression |
| --- |
''',encoding='utf-8')
    tce.write_text(front('tce','demo.process.tce',['demo.process.pi','demo.domain'])+'''
# TCE: demo
Coverage requirement: closed
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | ---: | --- |
| demo.accept | submit | `Nonnegative(input.x)` | 1 | `output.y = result_where("integer", "r", local.r >= input.x, input.x)` |
| demo.reject | submit | `not Nonnegative(input.x)` | 1 | `output.y = result_where("integer", "r", Admitted(local.r), 0)` |
''',encoding='utf-8')
    d.write_text(front('domain-rule','demo.domain')+'''
# Domain Rule: composition
## Definitions
| ID | Parameters | Expression | Result Domain | Precondition |
| --- | --- | --- | --- | --- |
| Nonnegative | x: integer | x>=0 | boolean | — |
| Admitted | x: integer | Nonnegative(x) and x!=7 | boolean | — |
''',encoding='utf-8')
    return p,pi,tce,d


class ArtifactComposition(unittest.TestCase):
    def test_source_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=fixture(root)
            m=c.load(p,pi,tce,d,allow_partial=False)
            self.assertEqual(m['status'],'confirmed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            gate=cat_flow.conformance_work(wp,work,'process-closure')
            self.assertEqual(gate['status'],'passed',gate)
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(model_check.validate(p,pi,tce,f,d)['status'],'passed')
            v=c.selection_vectors(m);self.assertEqual(v,c.selection_vectors(m))
            mb=json.dumps(m).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            cases=c.expand_cases(m,v)
            self.assertEqual({case['source_tce'] for case in cases},{'demo.accept','demo.reject'})
            for case in cases:
                x=case['input']['input.x'];relation=case['allowed'][0]['relations']['output.y']
                self.assertNotIn('output.y',case['allowed'][0]['output'])
                if x>=0:
                    self.assertTrue(c.result_relation_accept(relation,x+10**30))
                    self.assertFalse(c.result_relation_accept(relation,x-1))
                else:
                    self.assertTrue(c.result_relation_accept(relation,10**30))
                    self.assertFalse(c.result_relation_accept(relation,7))
                self.assertFalse(c.result_relation_accept(relation,-1))
            d.write_text(d.read_text(encoding='utf-8').replace('Nonnegative(x) and x!=7','x!=7'),encoding='utf-8')
            self.assertNotEqual(model_check.validate(p,pi,tce,root/'Model.json',d)['status'],'passed')
            self.assertNotEqual(c.load(p,pi,tce,d,allow_partial=True)['status'],'confirmed')


if __name__=='__main__':unittest.main()
