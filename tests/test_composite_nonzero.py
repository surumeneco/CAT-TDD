"""J6: nonzero proof for total composite exact expressions."""
import unittest
from fractions import Fraction
from cat_compile_v2 import (parse_expr_text, inspect_expr, eval_expr, _bind_member_refs,
                            _effect_totality_checks)
from catlib.independent_effect_proof import _certifies
import test_modulo_sequence_index as fixture_fields
from test_sum_indices import SUM, S, X

class CompositeNonzero(unittest.TestCase):
    def proof(self,expr,guard,expected,fields=None):
        fields=fields or fixture_fields.ModuloSequenceIndex().fields()
        e=parse_expr_text(expr);g=parse_expr_text(guard)
        _bind_member_refs(e,fields);_bind_member_refs(g,fields)
        self.assertEqual(inspect_expr(e,fields,{}),'rational')
        w={'target':'output.q','expr':e}
        r={'id':'test','source_artifact':'test','trigger':'test','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],fields,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,fields,{}, {'input.request':'required'}),expected)
        return e
    def test_same_aggregate_nonzero_and_product(self):
        for d in (SUM,f'3 * {SUM}'):
            e=self.proof(f'rational(1,1) / ({d})',f'{SUM} != 0',True)
            env={'input.request':{'vertices':[{'x':Fraction(2,3),'z':Fraction(3,5)}]}}
            self.assertEqual(eval_expr(e,env,{}),Fraction(5,2) if d==SUM else Fraction(5,6))
    def test_guard_requires_same_total_expression(self):
        for g in ('true',f'{SUM} != 0 or true',f'length({S}) > 0',f'{SUM} >= 0',f'{SUM.replace(chr(34)+"x"+chr(34),chr(34)+"z"+chr(34))} != 0'):
            self.proof(f'rational(1,1) / (3 * {SUM})',g,False)
    def test_direct_composite_and_abs(self):
        d='input.request.index + 1'
        self.proof(f'rational(1, {d})',f'{d} != 0',True)
        self.proof(f'rational(1,1) / abs({d})',f'{d} != 0',True)
        self.proof(f'rational(1,1) / (0 * ({d}))',f'{d} != 0',False)
    def test_nonzero_does_not_replace_totality(self):
        inner='rational(1,input.request.index)'
        self.proof(f'rational(1,1) / {inner}',f'{inner} != 0',False)
        self.proof(f'rational(1,1) / {inner}',f'input.request.index != 0 and {inner} != 0',True)
        unsafe=f'record_get(sequence_at({S},0),"x")'
        self.proof(f'rational(1,1) / {unsafe}',f'{unsafe} != 0',False)
        self.proof(f'rational(1,1) / {unsafe}',f'length({S}) > 0 and {unsafe} != 0',True)

if __name__=='__main__':unittest.main()
