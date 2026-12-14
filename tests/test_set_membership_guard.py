"""J9: preserve total Guard partitions over a typed scalar set membership."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import logical_guard, semantic_types as typed
from catlib.independent_effect_proof import _index_predicate
from test_domain_rule_responsibility import fixture

MEMBER='set_add(state.sent, input.day) == state.sent'

class SetMembershipGuard(unittest.TestCase):
    def fields(self, element='string', item='string', presence='required'):
        return {'state.sent':{'role':'state','presence':'required','domain':typed.parse('set<'+element+'>')},
                'state.other':{'role':'state','presence':'required','domain':typed.parse('set<'+element+'>')},
                'input.day':{'role':'input','presence':presence,'domain':typed.parse(item)}}

    def test_unordered_membership_and_complement(self):
        for values,day,expected in [([], 'a',False),(['a'],'a',True),(['b','a'],'a',True),(['b','a'],'c',False)]:
            env={'state.sent':values,'input.day':day}
            self.assertIs(c.eval_expr(c.parse_expr_text(MEMBER),env,{}),expected)
            self.assertIs(c.eval_expr(c.parse_expr_text('state.sent != set_add(state.sent, input.day)'),env,{}),not expected)
        self.assertTrue(c.eval_expr(c.parse_expr_text(MEMBER),{'state.sent':[2,1],'input.day':1},{}))
        self.assertFalse(c.eval_expr(c.parse_expr_text('state.seq1 == state.seq2'),{'state.seq1':['a','b'],'state.seq2':['b','a']},{}))

    def test_independent_totality_and_rejection(self):
        for proof in (c._total_index_predicate,_index_predicate):
            self.assertTrue(proof(c.parse_expr_text(MEMBER),self.fields(),{'literal':True}))
            self.assertTrue(proof(c.parse_expr_text('state.sent != set_add(state.sent, input.day)'),self.fields(),{'literal':True}))
            self.assertTrue(proof(c.parse_expr_text(MEMBER),self.fields(element='integer',item='integer'),{'literal':True}))
            for expression,fields in [(MEMBER,self.fields(item='integer')),(MEMBER,self.fields(element='integer[0..2]',item='integer[0..3]')),(MEMBER,self.fields(presence='optional')),('set_add(state.sent, input.day) == state.other',self.fields())]:
                self.assertFalse(proof(c.parse_expr_text(expression),fields,{'literal':True}))

    def test_different_order_coordinates_remain_distinct(self):
        fields=self.fields()
        del fields['state.other']
        for ref in ('input.a','input.b','input.c'):
            fields[ref]={'role':'input','presence':'required','domain':typed.parse('integer[0..2]')}
        rules=[{'id':'first','when':c.parse_expr_text('input.a < input.b and ('+MEMBER+')')},
               {'id':'second','when':c.parse_expr_text('input.a >= input.c or not ('+MEMBER+')')}]
        for proof in (c._total_index_predicate,_index_predicate):
            result=logical_guard.prove(fields,[],rules,{},proof,c.eval_expr,c.Blocked)
            self.assertIsNotNone(result)
            self.assertEqual(result['result'],'conflict')
            self.assertTrue(result['overlaps'])

    def build(self,root,*,gap=False):
        p,pi,tce,_=fixture(root)
        p.write_text(p.read_text().replace('| state.ready | boolean |','| state.running | boolean |\n| state.sent | set<string> |'),encoding='utf-8')
        pi.write_text(pi.read_text().replace('| input.enabled | receive | boolean | required |','| input.enabled | receive | boolean | required |\n| input.minute | receive | integer[0..1439] | required |\n| input.due | receive | integer[0..1439] | required |\n| input.day | receive | string | required |'),encoding='utf-8')
        before='input.minute < input.due';after='input.minute >= input.due';idle=after+' and not state.running';eligible=idle+' and input.enabled'
        rules=[('early',before),('running',after+' and state.running'),('sent',eligible+' and ('+MEMBER+')'),('deliver',eligible+' and not ('+MEMBER+')'),('disabled',idle+' and not input.enabled')]
        if gap:rules.pop()
        tce.write_text(tce.read_text().split('| demo.accept')[0]+''.join(f'| demo.{ident} | submit | `{expr}` | 1 | `output.accepted = true` |\n' for ident,expr in rules),encoding='utf-8')
        return p,pi,tce

    def test_formal_five_branch_partition_and_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.build(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved',m['coverage_checks'])
            self.assertEqual(m['coverage_checks']['submit']['proof_method'],logical_guard.METHOD)
            self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')

    def test_missing_branch_not_proved(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.build(Path(td),gap=True)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')

if __name__=='__main__':unittest.main()
