"""Exact short-circuit conditional values: closed finite recurrence states."""
import json
import itertools
import tempfile
import unittest
from pathlib import Path
from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
from catlib import typed_domain_rule as dr, independent_effect_proof as ip

SEQ='sequence<integer[0..255]>'
ACC='integer[0..255]'

class TypedConditionalValue(unittest.TestCase):
    def test_guarded_partial_read_and_closed_branch(self):
        body=f'if_value("{ACC}",length(x)>0,sequence_at(x,0),0)'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions({'First':definition('First',['x'],[SEQ],body,ACC)},sym,c.inspect_expr),{'First'})
            for bad in (body.replace('length(x)>0','true'),body.replace('length(x)>0','length(x)==0'),
                        body.replace('sequence_at(x,0)','sequence_at(x,1)'),body[:-2]+'256)'):
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions({'First':definition('First',['x'],[SEQ],bad,ACC)},sym,c.inspect_expr)
        reverse=f'if_value("{ACC}",length(x)<=0,0,sequence_at(x,0))'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions({'First':definition('First',['x'],[SEQ],reverse,ACC)},sym,c.inspect_expr),{'First'})
        defs={'First':definition('First',['x'],[SEQ],body,ACC)}
        self.assertEqual(dr.evaluate('First',[[]],defs,c.eval_expr),0)
        self.assertEqual(dr.evaluate('First',[[42]],defs,c.eval_expr),42)

    def test_boolean_condition_and_branch_domain_enforced(self):
        for body in ('if_value("integer",1,0,1)','if_value("integer",true,0,"0")',
                     'if_value("integer[0..1]",true,2,0)'):
            for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions({'Bad':definition('Bad',[],[],body,'integer')},sym,c.inspect_expr)
        self.assertEqual(c.eval_expr(c.parse_expr_text('if_value("integer",true,7,sequence_at([],0))'),{},{}),7)

    def test_closed_finite_grammar_and_structural_state(self):
        seq='sequence<enum{head,body,end,extra}>'
        acc='enum{start,open,done,reject}'
        def iff(q,a,b):return f'if_value("{acc}",{q},{a},{b})'
        step=iff('local.a=="start"',iff('local.b=="head"','"open"','"reject"'),
                 iff('local.a=="open"',iff('local.b=="body"','"open"',
                    iff('local.b=="end"','"done"','"reject"')),'"reject"'))
        body=f'exact_equal("{acc}",fold_sequence(x,"{seq}","start","{acc}","a","b",{step}),"done")'
        defs={'Grammar':definition('Grammar',['x'],[seq],body,'boolean')}
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Grammar'})
        for n in range(7):
            for word in itertools.product(('head','body','end','extra'),repeat=n):
                expected=len(word)>=2 and word[0]=='head' and word[-1]=='end' and all(x=='body' for x in word[1:-1])
                self.assertEqual(dr.evaluate('Grammar',[list(word)],defs,c.eval_expr),expected)
        state='record<open:boolean,count:integer[0..255]>'
        body=('fold_sequence(x,"'+SEQ+'",{"open":false,"count":0},"'+state+'","a","b",'
              'if_value("'+state+'",local.b==0,{"open":true,"count":0},'
              '{"open":record_get(local.a,"open"),"count":(record_get(local.a,"count")+local.b)%256}))')
        defs={'State':definition('State',['x'],[SEQ],body,state)}
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'State'})
        self.assertEqual(dr.evaluate('State',[[1,2,0,255,3]],defs,c.eval_expr),{'open':True,'count':2})

    def test_state_transition_and_formal_source_model_queue(self):
        body=f'fold_sequence(x,"{SEQ}",0,"{ACC}","a","b",if_value("{ACC}",local.b==0,0,(local.a+local.b)%256))'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            defs={'Fold':definition('Fold',['x'],[SEQ],body,ACC)}
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Fold'})
        self.assertEqual(dr.evaluate('Fold',[[1,2,0,255,3]],defs,c.eval_expr),2)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture.TypedSemanticRule().source(root,SEQ,'x: '+SEQ,body,'Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+ACC),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8').replace('| boolean |','| '+ACC+' |'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                           '| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule);self.assertEqual(model['status'],'confirmed')
            work={'id':'demo.fold','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);self.assertTrue(c.expand_cases(model,v))
            mb=json.dumps(model).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
