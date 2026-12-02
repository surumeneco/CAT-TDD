"""J12: exact scalar DomainRule signatures, independent proof and model preservation."""
import json
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction

import cat_compile_v2 as compiler
import cat_model_conformance as conformance
import cat_flow
from catlib import typed_domain_rule, independent_effect_proof, semantic_types as types
from test_domain_rule_responsibility import fixture, front


I={'type':'integer'}


def definition(name, params, domains, result, body):
    return {'id':name,'params':params,'param_domains':domains,'result_domain':result,
            'body':compiler.parse_expr_text(body,params)}


class TypedDomainRule(unittest.TestCase):
    def proof(self,definitions,expected):
        for check in (compiler._typed_rule_symbolic,independent_effect_proof._typed_rule_symbolic):
            with self.subTest(check=check.__name__):
                if expected:
                    self.assertEqual(typed_domain_rule.verify_definitions(definitions,check,compiler.inspect_expr),set(definitions))
                else:
                    with self.assertRaises((typed_domain_rule.RuleError,compiler.Blocked,types.DomainError)):
                        typed_domain_rule.verify_definitions(definitions,check,compiler.inspect_expr)

    def test_definitions_and_fail_closed(self):
        twice=definition('Twice',['x'],[I],I,'x+x')
        self.proof({'Twice':twice,'Four':definition('Four',['x'],[I],I,'Twice(x)+Twice(x)')},True)
        for body,domain,result in [('x+1',{'type':'boolean'},I),
                ('x+1',{'type':'integer','min':0,'max':9},{'type':'integer','min':0,'max':9}),
                ('input.secret+x',I,I),('Missing(x)',I,I),('Bad(x)',I,I),
                ('Twice(x,x)',I,I),('Twice(true)',I,I),('x/0',I,I)]:
            with self.subTest(body=body,domain=domain):
                self.proof({'Twice':twice,'Bad':definition('Bad',['x'],[domain],result,body)},False)
        self.proof({'A':definition('A',['x'],[I],I,'B(x)'),
                    'B':definition('B',['x'],[I],I,'A(x)')},False)

    def test_scalar_result_and_evaluation(self):
        defs={'Half':definition('Half',['x'],[I],{'type':'rational'},'rational(x,2)'),
              'Positive':definition('Positive',['x'],[I],{'type':'boolean'},'x>0')}
        self.proof(defs,True)
        self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('Half(3)'),{},defs),Fraction(3,2))
        self.assertIs(compiler.eval_expr(compiler.parse_expr_text('Positive(-3)'),{},defs),False)
        with self.assertRaises(compiler.Blocked):
            compiler.eval_expr(compiler.parse_expr_text('Half(true)'),{},defs)

    def test_shared_dag_and_evaluation(self):
        defs={'F0':definition('F0',['x'],[I],I,'x+1')}
        for n in range(1,21):
            defs[f'F{n}']=definition(f'F{n}',['x'],[I],I,f'F{n-1}(x)+F{n-1}(x)')
        self.proof(defs,True)
        calls=[]
        def counted(body,env,definitions,params):
            calls.append(body)
            return compiler.eval_expr(body,env,definitions,params)
        original=typed_domain_rule.evaluate
        def trace(name,args,definitions,evaluator):
            return original(name,args,definitions,counted)
        try:
            typed_domain_rule.evaluate=trace
            self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('F20(3)'),{},defs),2**20*4)
            self.assertEqual(len(calls),21)
            self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('F20(4)'),{},defs),2**20*5)
            self.assertEqual(len(calls),42)
        finally:
            typed_domain_rule.evaluate=original

    def source(self,root,body='Four(input.value)',input_domain='integer',target='integer'):
        p,pi,tce,rule=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.value | receive | {input_domain}')
            .replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {target}'),encoding='utf-8')
        h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0].replace('  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')
        tce.write_text(h+f'| demo.accept | submit | `true` | 1 | `output.accepted = {body}` |\n',encoding='utf-8')
        rule.write_text(front('domain-rule','demo.domain')+"""
# Domain Rule: scalar
## Definitions
| ID | Parameters | Expression | Result Domain |
| --- | --- | --- | --- |
| Twice | x: integer | x+x | integer |
| Four | x: integer | Twice(x)+Twice(x) | integer |
""",encoding='utf-8')
        return p,pi,tce,rule

    def test_source_model_vector_and_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=self.source(root)
            model=compiler.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            self.assertEqual(model['definitions'][1]['result_domain'],I)
            self.assertEqual(model['rules'][0]['allowed'][0]['write'][0]['expr']['op'],'call')
            self.assertEqual(len(compiler.expand_cases(model,compiler.selection_vectors(model))),1)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            gate=cat_flow.conformance_work(wp,work,'process-closure')
            self.assertEqual(gate['status'],'passed',gate)
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            model['definitions'][1]['param_domains']=[{'type':'integer','min':0}]
            out=root/'Model.json';out.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')
            out=root/'Model.md';out.write_text(out.read_text(encoding='utf-8').replace('x: integer','x: integer[0..]'),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')

    def test_structural_definitions_and_invariant_binder(self):
        seq=types.parse('sequence<integer>')
        point=types.parse('record<x:integer,y:integer>')
        defs={'Copy':definition('Copy',['xs'],[seq],seq,'xs'),
              'Join':definition('Join',['xs','ys'],[seq,seq],seq,'sequence_concat(xs,ys)'),
              'Sum':definition('Sum',['xs'],[seq],I,
                               'sum_indices(Copy(xs),"i",0,sequence_at(Copy(xs),local.i))'),
              'GetX':definition('GetX',['p'],[point],I,'record_get(p,"x")')}
        self.proof(defs,True)
        self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('Sum(input.value)'),{'input.value':[1,2,3]},defs),6)
        self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('Join(input.a,input.b)'),{'input.a':[1,2],'input.b':[3]},defs),[1,2,3])
        self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('GetX(input.value)'),{'input.value':{'x':4,'y':5}},defs),4)
        for result,body in [(I,'sequence_at(xs,0)'),(I,'sum_indices(Copy(xs),"i",0,sequence_at(xs,local.i))'),
                            (I,'sum_indices(xs,"i",0,GetX(local.i))'),
                            (I,'sum_indices(xs,"i",0,local.j)')]:
            with self.subTest(body=body):
                self.proof({**defs,'Bad':definition('Bad',['xs'],[seq],result,body)},False)
        self.proof({**defs,'Bad':definition('Bad',['xs'],[seq],seq,'sequence_concat(xs,Copy(xs))')},True)
        self.proof({**defs,'AddX':definition('AddX',['p','n'],[point,I],I,'record_get(p,"x")+n')},True)
        self.proof({**defs,'AddX':definition('AddX',['p','n'],[point,I],{'type':'integer','min':0},'record_get(p,"x")+n')},False)

    def test_pointwise_binder_body_invocations(self):
        seq=types.parse('sequence<integer>')
        B={'type':'boolean'}
        Q={'type':'rational'}
        defs={'Twice':definition('Twice',['x'],[I],I,'x+x'),
              'Positive':definition('Positive',['x'],[I],B,'x>0'),
              'KeepQ':definition('KeepQ',['q'],[Q],Q,'q'),
              'SumTwice':definition('SumTwice',['xs'],[seq],I,
                                    'sum_indices(xs,"i",0,Twice(sequence_at(xs,local.i)))'),
              'AllPositive':definition('AllPositive',['xs'],[seq],B,
                                       'all_indices(xs,"i",Positive(sequence_at(xs,local.i)))'),
              'Mapped':definition('Mapped',['xs'],[seq],seq,
                                  'filter_map_indices(xs,"i",true,Twice(sequence_at(xs,local.i)))'),
              'Reciprocal':definition('Reciprocal',['xs'],[seq],Q,
                                      'sum_indices(xs,"i",rational(0,1),local.i!=0,KeepQ(rational(1,local.i)))')}
        self.proof(defs,True)
        for xs in ([],[1],[1,2,-4],[3,-1,3,0]):
            env={'input.value':xs}
            for name,expected in [('SumTwice',sum(x*2 for x in xs)),
                                  ('AllPositive',all(x>0 for x in xs)),
                                  ('Mapped',[x*2 for x in xs]),
                                  ('Reciprocal',sum((Fraction(1,i) for i in range(1,len(xs))),Fraction(0)))]:
                self.assertEqual(compiler.eval_expr(compiler.parse_expr_text(name+'(input.value)'),env,defs),expected)
        for body,result in [('sum_indices(xs,"i",0,Twice(sequence_at(ys,local.i)))',I),
                            ('sum_indices(xs,"i",0,Twice(sequence_at(xs,local.i+1)))',I),
                            ('sum_indices(xs,"i",0,Twice(sequence_at(xs,local.j)))',I),
                            ('sum_indices(xs,"i",rational(0,1),KeepQ(rational(1,local.i)))',Q),
                            ('sum_indices(xs,"i",0,Twice(sequence_at(xs,local.i))+1)',I),
                            ('sum_indices(xs,"i",0,Twice(true))',I)]:
            with self.subTest(body=body):
                self.proof({**defs,'Bad':definition('Bad',['xs','ys'],[seq,seq],result,body)},False)

    def test_pointwise_source_model_vector(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=self.source(root,'SumTwice(input.value)','sequence<integer>','integer')
            rule.write_text(front('domain-rule','demo.domain')+"""
# Domain Rule: pointwise
## Definitions
| ID | Parameters | Expression | Result Domain |
| --- | --- | --- | --- |
| Twice | x: integer | x+x | integer |
| SumTwice | xs: sequence<integer> | sum_indices(xs,"i",0,Twice(sequence_at(xs,local.i))) | integer |
""",encoding='utf-8')
            model=compiler.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            self.assertEqual(len(compiler.expand_cases(model,compiler.selection_vectors(model))),1)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            # Compare a guaranteed semantic mutation in the JSON IR.
            model['definitions'][1]['body']['args'][-1]['args'][0]['args'][1]={'literal':0}
            out=root/'Model.json';out.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')

    def test_structural_signature_source_model_and_tampering(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=self.source(root,'GetX(input.value,1)','record<x:integer[0..2],y:integer[0..2]>','integer')
            rule.write_text(front('domain-rule','demo.domain')+"""
# Domain Rule: record
## Definitions
| ID | Parameters | Expression | Result Domain |
| --- | --- | --- | --- |
| GetX | p: record<x:integer,y:integer>, n: integer | record_get(p,"x")+n | integer |
""",encoding='utf-8')
            model=compiler.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            self.assertEqual(len(model['definitions'][0]['param_domains']),2)
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            out=root/'Model.md'
            out.write_text(out.read_text(encoding='utf-8').replace('p: record<x:integer,y:integer>','p: record<x:integer,z:integer>'),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')

    def test_source_negative_no_finite_fallback(self):
        for body,domain,target in [('Four(input.value)','boolean','integer'),
                                   ('Four(true)','integer','integer'),
                                   ('Four(input.value)','integer','integer[0..9]')]:
            with self.subTest(body=body,domain=domain,target=target),tempfile.TemporaryDirectory() as td:
                p,pi,tce,rule=self.source(Path(td),body,domain,target)
                try:model=compiler.load(p,pi,tce,rule,allow_partial=True)
                except compiler.Blocked:continue
                self.assertNotEqual(model['status'],'confirmed')
                self.assertTrue(model['unverified_effect_ids'])

    def test_typed_guard_coverage_and_real_reachability(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=self.source(root,'true','sequence<integer>','boolean')
            rule.write_text(front('domain-rule','demo.domain')+"""
# Domain Rule: predicates
## Definitions
| ID | Parameters | Expression | Result Domain |
| --- | --- | --- | --- |
| Positive | x: integer | x>0 | boolean |
| AllPositive | xs: sequence<integer> | all_indices(xs,"i",Positive(sequence_at(xs,local.i))) | boolean |
""",encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            rows='| demo.accept | submit | `AllPositive(input.value)` | 1 | `output.accepted = true` |\n| demo.reject | submit | `not AllPositive(input.value)` | 1 | `output.accepted = false` |\n'
            tce.write_text(h+rows,encoding='utf-8')
            model=compiler.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('coverage_checks'))
            self.assertEqual(model['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(len(compiler.expand_cases(model,compiler.selection_vectors(model))),2)
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            # No complement: an abstract Boolean assignment alone cannot
            # prove coverage, and a legal false predicate gives a real gap.
            tce.write_text(h+rows.splitlines()[0]+'\n',encoding='utf-8')
            try:bad=compiler.load(p,pi,tce,rule,allow_partial=True)
            except compiler.Blocked:pass
            else:self.assertNotEqual(bad['coverage_checks']['submit']['result'],'proved')
            # An invalid typed argument must not be licensed by finite
            # witnesses, even if another rule would mask its result.
            tce.write_text(h+rows.replace('AllPositive(input.value)','AllPositive(true)'),encoding='utf-8')
            with self.assertRaises(compiler.Blocked):
                compiler.load(p,pi,tce,rule,allow_partial=True)

    def test_conditional_domain_rule_definitions(self):
        seq=types.parse('sequence<integer>')
        Q={'type':'rational'}
        def with_pre(name,params,domains,result,body,condition):
            return {**definition(name,params,domains,result,body),
                    'precondition':compiler.parse_expr_text(condition,params)}
        at=with_pre('At',['xs','i'],[seq,I],I,'sequence_at(xs,i)','i>=0 and i<length(xs)')
        reciprocal=with_pre('Recip',['n'],[I],Q,'rational(1,n)','n!=0')
        defs={'At':at,'Recip':reciprocal,
              'Sum':definition('Sum',['xs'],[seq],I,'sum_indices(xs,"i",0,At(xs,local.i))'),
              'SumR':definition('SumR',['xs'],[seq],Q,'sum_indices(xs,"i",rational(0,1),local.i>0,Recip(local.i))')}
        self.proof(defs,True)
        for xs in ([],[1],[1,-3,4]):
            env={'input.value':xs}
            self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('Sum(input.value)'),env,defs),sum(xs))
            self.assertEqual(compiler.eval_expr(compiler.parse_expr_text('SumR(input.value)'),env,defs),
                             sum((Fraction(1,n) for n in range(1,len(xs))),Fraction(0)))
        for body in ('sum_indices(xs,"i",0,At(ys,local.i))',
                     'sum_indices(xs,"i",0,At(xs,local.i+1))',
                     'At(xs,0)'):
            self.proof({**defs,'Bad':definition('Bad',['xs','ys'],[seq,seq],I,body)},False)
        for condition in ('i>=0 and i<=length(xs)','i>=0','input.secret>0','At(xs,i)>0','rational(1,i)>0'):
            self.proof({'At':with_pre('At',['xs','i'],[seq,I],I,'sequence_at(xs,i)',condition)},False)
        for expr in ('At([],0)','At([1],-1)','Recip(0)'):
            with self.assertRaises(compiler.Blocked):
                compiler.eval_expr(compiler.parse_expr_text(expr),{},defs)
        # A Model must not hide a new condition in a legacy untyped
        # definition and have the independent display/IR comparison drop it.
        forged={'id':'Legacy','params':['x'],'body':{'ref':'param.x'},
                'precondition':{'literal':True}}
        self.proof({'Legacy':forged},False)
        with self.assertRaises(compiler.Blocked):
            conformance._definition_display(forged,'en')

    def test_conditional_effect_source_model_and_precondition_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=self.source(root,'At(input.value,0)','sequence<integer>','integer')
            rule.write_text(front('domain-rule','demo.domain')+"""
# Domain Rule: conditional
## Definitions
| ID | Parameters | Expression | Result Domain | Precondition |
| --- | --- | --- | --- | --- |
| At | xs: sequence<integer>, i: integer | sequence_at(xs,i) | integer | i>=0 and i<length(xs) |
""",encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            rows='| demo.accept | submit | `length(input.value)>0` | 1 | `output.accepted = At(input.value,0)` |\n| demo.reject | submit | `length(input.value)==0` | 1 | `output.accepted = 0` |\n'
            tce.write_text(h+rows,encoding='utf-8')
            model=compiler.load(p,pi,tce,rule,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            self.assertEqual(len(compiler.expand_cases(model,compiler.selection_vectors(model))),2)
            wp=root/'Work.json'
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
            wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')
            altered=dict(model['definitions'][0])
            altered['precondition']=compiler.parse_expr_text('i>=0 and i<=length(xs)',altered['params'])
            out=root/'Model.json';out.write_text(json.dumps({**model,'definitions':[altered]}),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')
            rendered=compiler.render_model_markdown(model)
            out=root/'Model.md'
            original=compiler.format_expr(model['definitions'][0]['precondition'],model['definitions'][0]['params'])
            replacement=compiler.format_expr(altered['precondition'],altered['params'])
            self.assertIn(original,rendered)
            out.write_text(rendered.replace(original,replacement),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'blocked')
            tce.write_text(h+rows.replace('At(input.value,0)','At(input.value,1)'),encoding='utf-8')
            try:bad=compiler.load(p,pi,tce,rule,allow_partial=True)
            except compiler.Blocked:pass
            else:self.assertNotEqual(bad['status'],'confirmed')

    def test_numeric_call_not_boolean_guard(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce,rule=self.source(Path(td))
            tce.write_text(tce.read_text(encoding='utf-8').replace('`true`','`Four(input.value)`'),encoding='utf-8')
            with self.assertRaises(compiler.Blocked):
                compiler.load(p,pi,tce,rule,allow_partial=True)


if __name__=='__main__':
    unittest.main()
