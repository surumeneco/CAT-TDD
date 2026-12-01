"""J6: exact quantified Boolean and short-circuit predicate closure."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
from cat_compile_v2 import parse_expr_text,inspect_expr,eval_expr,_effect_totality_checks
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed

class ShortCircuitExact(unittest.TestCase):
    def proof(self,text,expected=True,target='boolean'):
        fields={'input.values':{'id':'input.values','role':'input','presence':'required','domain':typed.parse('sequence<integer>')},
                'input.other':{'id':'input.other','role':'input','presence':'required','domain':typed.parse('sequence<integer>')},
                'output.value':{'id':'output.value','role':'output','domain':typed.parse(target)}}
        e=parse_expr_text(text);inspect_expr(e,fields,{})
        w={'target':'output.value','expr':e};r={'id':'test','source_artifact':'test','trigger':'test','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,fields,{}, {'input.values':'required','input.other':'required'}),expected)
        return e

    def test_short_circuit_order(self):
        value='sequence_at(input.values,local.i)'
        e=self.proof(f'any_indices(input.values,"i",{value} != 0 and rational(1,{value}) > rational(0,1))')
        self.assertTrue(eval_expr(e,{'input.values':[0,-2,2]},{}))
        self.assertFalse(eval_expr(e,{'input.values':[0,-2,0]},{}))
        self.proof(f'any_indices(input.values,"i",rational(1,{value}) > rational(0,1) and {value} != 0)',False)
        e=self.proof(f'all_indices(input.values,"i",{value} == 0 or rational(1,{value}) > rational(0,1))')
        self.assertTrue(eval_expr(e,{'input.values':[0,2]},{}))
        self.proof(f'all_indices(input.values,"i",rational(1,{value}) > rational(0,1) or {value} == 0)',False)

    def test_conditional_count_parity(self):
        value='sequence_at(input.values,local.i)'
        e=self.proof(f'sum_indices(input.values,"i",0,{value} != 0 and rational(1,{value}) > rational(0,1),1) % 2 == 1')
        for values,result in [([],False),([0,1,2],False),([1,0,2,3],True)]:
            self.assertEqual(eval_expr(e,{'input.values':values},{}),result)
        self.proof('sum_indices(input.values,"i",0,sequence_at(input.other,local.i)>0,1)%2==1',False)

    def test_record_boolean_result(self):
        e=self.proof('{"kind":"ok","value":sum_indices(input.values,"i",0,sequence_at(input.values,local.i)>0,1)%2==1}',target='union<record<kind:enum{ok},value:boolean>,record<kind:enum{invalid},reason:string>>')
        self.assertEqual(eval_expr(e,{'input.values':[1,2,-1]},{}),{'kind':'ok','value':False})
        self.proof('{"kind":"ok","value":sum_indices(input.values,"i",0,sequence_at(input.other,local.i)>0,1)%2==1}',False,target='union<record<kind:enum{ok},value:boolean>,record<kind:enum{invalid},reason:string>>')

if __name__=='__main__':unittest.main()
