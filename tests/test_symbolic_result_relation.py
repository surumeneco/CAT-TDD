"""J8: one compositional existence proof, independent of carrier cardinality."""
import json,tempfile,unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import independent_effect_proof as ip, semantic_types as types
import test_typed_domain_rule as fixture

class SymbolicResultRelation(unittest.TestCase):
    def proof(self,carrier,source,expr,expected,guard='true',target=None,presence='required'):
        fields={'input.x':{'id':'input.x','role':'input','presence':presence,'domain':types.parse(source)},
                'output.value':{'id':'output.value','role':'output','presence':'required','domain':types.parse(target or carrier)}}
        w={'target':'output.value','expr':c.parse_expr_text(f'result_where("{carrier}", "r", {expr})')}
        r={'id':'relation','source_artifact':'fixture','trigger':'submit','when':c.parse_expr_text(guard),'allowed':[{'write':[w]}]}
        proof=next(iter(c._effect_totality_checks([r],fields,{}).values()))
        self.assertEqual(proof['result']=='proved',expected,proof)
        self.assertEqual(ip._certifies(r,w,fields,{}, {'input.x':presence}),expected)
    def test_symbolic_carriers(self):
        self.proof('integer','integer','local.r >= input.x, input.x',True)
        self.proof('integer','integer','local.r >= input.x+1, input.x+1',True)
        self.proof('integer','integer','local.r != 0, input.x',True,guard='input.x != 0')
        self.proof('integer','integer','local.r >= 0, 0',True)
        self.proof('sequence<integer>','sequence<integer>','length(local.r) == length(input.x), input.x',True)
        self.proof('sequence<integer>','integer','all_indices(local.r,"i",sequence_at(local.r,local.i)>=0), []',True)
        self.proof('record<n:integer>','record<n:integer>','record_get(local.r,"n") == record_get(input.x,"n"), input.x',True)
    def test_reject_unproved_existence_totality_or_inclusion(self):
        self.proof('integer','integer','local.r > input.x, input.x',False)
        self.proof('integer','integer','local.r != 0, input.x',False)
        self.proof('integer','integer','local.r >= input.x, input.x',False,target='integer[0..]')
        self.proof('integer','integer','local.r >= input.x, input.x',False,presence='optional')
        self.proof('integer[0..]','integer','local.r >= 0, input.x',False)
        self.proof('integer','integer','local.r > input.x+1, input.x+1',False)
        self.proof('integer','integer','local.r >= 0, local.r',False)
        self.proof('sequence<integer>','sequence<integer>','sequence_at(local.r,0) == 0, input.x',False)
        self.proof('sequence<integer>','sequence<integer>','all_indices(local.r,"r",true), input.x',False)
    def test_predicate_restricts_allowed_set(self):
        self.proof('integer','integer','local.r >= 0, 0',True,target='integer[0..]')
        self.proof('integer','integer','local.r >= 0 and local.r <= 5, 2',True,target='integer[0..5]')
        self.proof('integer','integer','0 <= local.r, 0',True,target='integer[0..]')
        self.proof('integer','integer','local.r >= 0 or local.r == -1, 0',False,target='integer[0..]')
        self.proof('integer','integer','local.r >= 0, -1',False,target='integer[0..]')

    def test_typed_calls_under_true_guard(self):
        fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':types.parse('integer')},
                'output.value':{'id':'output.value','role':'output','presence':'required','domain':types.parse('integer')}}
        defs={'Allowed':{'id':'Allowed','params':['n'],'param_domains':[types.parse('integer')],
                         'result_domain':types.parse('boolean'),'body':c.parse_expr_text('param.n>=0')}}
        expr=c.parse_expr_text('result_where("integer", "r", Allowed(local.r) and local.r>=input.x, input.x)')
        w={'target':'output.value','expr':expr}
        for guard,expected in [('Allowed(input.x)',True),('not Allowed(input.x)',False),('true',False)]:
            with self.subTest(guard=guard):
                r={'id':'relation','source_artifact':'fixture','trigger':'submit','when':c.parse_expr_text(guard),'allowed':[{'write':[w]}]}
                self.assertEqual(next(iter(c._effect_totality_checks([r],fields,defs).values()))['result']=='proved',expected)
                self.assertEqual(ip._certifies(r,w,fields,defs,{}),expected)
        # Witness 2 does not replace all allowed values: 3 is also allowed.
        self.assertTrue(c.eval_expr(expr['args'][2],{'input.x':2,'local.r':3},defs))
        self.assertFalse(c.eval_expr(expr['args'][2],{'input.x':2,'local.r':1},defs))
        relation=c._constructive_result_descriptor(w,fields,{'input.x':2},defs,c.parse_expr_text('Allowed(input.x)'))
        self.assertTrue(c.result_relation_accept(relation,3))
        self.assertFalse(c.result_relation_accept(relation,1))
        self.assertFalse(c.result_relation_accept(relation,True))
        self.assertEqual(relation['predicate'],expr['args'][2])
        self.assertNotIn('witness',relation)

    def test_concrete_membership_roundtrip_and_scope(self):
        for carrier,source,body,witness,context,accepted,rejected in (
            ('integer','integer','local.r >= input.x','input.x',10**40,[10**40,10**40+1], [10**40-1, True, 1.0]),
            ('sequence<integer>','sequence<integer>','length(local.r) == length(input.x)','input.x',[1,2],[[0,0],[9,-10]],[[],[1,2,3],[True,2]]),
            ('sequence<integer>','integer','all_indices(local.r,"i",sequence_at(local.r,local.i)>=0)','[]',0,[[],[0,1],[10**30]],[[-1],[True]]),
            ('record<n:integer>','record<n:integer>','record_get(local.r,"n") >= record_get(input.x,"n")','input.x',{'n':2},[{'n':2},{'n':3}],[{'n':1},{'n':True},{'n':3,'extra':0}]),
        ):
            with self.subTest(carrier=carrier,body=body):
                fields={'input.x':{'role':'input','domain':types.parse(source),'presence':'required'},
                        'output.value':{'role':'output','domain':types.parse(carrier),'presence':'required'}}
                expr=c.parse_expr_text(f'result_where("{carrier}", "r", {body}, {witness})')
                rel=c._constructive_result_descriptor({'target':'output.value','expr':expr},fields,{'input.x':context},{})
                transported=json.loads(json.dumps(rel))
                self.assertEqual(transported['predicate'],expr['args'][2])
                self.assertEqual(set(transported['context']),c.used_refs(expr['args'][2],{})-{'local.r'})
                self.assertTrue(all(c.result_relation_accept(transported,v) for v in accepted))
                self.assertTrue(all(not c.result_relation_accept(transported,v) for v in rejected))
                if transported['context']:
                    self.assertFalse(c.result_relation_accept({**transported,'context':{}},accepted[0]))
                self.assertFalse(c.result_relation_accept({**transported,'context':{**transported['context'],'local.r':{'domain':types.parse('integer'),'value':0}}},accepted[0]))

    def test_source_model_restricted_inclusion(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=fixture.TypedDomainRule().source(root,
                'result_where("integer", "r", local.r >= 0, 0)','integer','integer[0..]')
            m=c.load(p,pi,tce,d,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
            expr=m['rules'][0]['allowed'][0]['write'][0]['expr']
            self.assertTrue(c.eval_expr(expr['args'][2],{'local.r':10**30},{}))
            self.assertFalse(c.eval_expr(expr['args'][2],{'local.r':-1},{}))
            vectors=c.selection_vectors(m)
            cases=c.expand_cases(m,vectors)
            relation=cases[0]['allowed'][0]['relations']['output.accepted']
            self.assertNotIn('output.accepted',cases[0]['allowed'][0]['output'])
            self.assertTrue(c.result_relation_accept(relation,10**30))
            self.assertFalse(c.result_relation_accept(relation,-1))
            # A general membership descriptor is not an instruction to the
            # legacy string/bytes renderer to interpret an unknown carrier.
            import sys
            sys.path.insert(0,str(Path(c.__file__).resolve().parent.parent/'skills'/'tech-vitest'/'scripts'))
            from cat_vitest_renderer import render_vitest
            with self.assertRaisesRegex(ValueError,'cannot transport general constructive result membership'):
                render_vitest(m,cases,{'driver':'./driver'})
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            tce.write_text(tce.read_text(encoding='utf-8').replace('local.r >= 0','local.r >= -1'),encoding='utf-8')
            self.assertNotEqual(independent.validate(p,pi,tce,root/'Model.json',d)['status'],'passed')
            self.assertNotEqual(c.load(p,pi,tce,d,allow_partial=True)['status'],'confirmed')

    def test_formal_closure_and_model_not_witness_oracle(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=fixture.TypedDomainRule().source(root,'0','integer','integer')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = 0','output.accepted = result_where("integer", "r", local.r >= input.value, input.value)',1),encoding='utf-8')
            m=c.load(p,pi,tce,d,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            self.assertTrue(any(w['expr'].get('op')=='result-where' for r in m['rules'] for out in r['allowed'] for w in out['write']))

if __name__=='__main__':unittest.main()
