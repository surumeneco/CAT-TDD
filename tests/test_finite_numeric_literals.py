"""The finite numeric contract rejects non-finite literal values without coercion."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from cat_compile_v2 import Blocked, parse_expr_text, inspect_expr, eval_expr

class FiniteNumericLiterals(unittest.TestCase):
    def test_source_rejects_overflow(self):
        for source in ('1e400','-1e400','+1e400','{"n":1e400}','1e400 == 1e400'):
            with self.subTest(source=source), self.assertRaisesRegex(Blocked,'non-finite numeric literal'):
                parse_expr_text(source)
    def test_machine_literal_rejects_nonfinite(self):
        for value in (float('inf'),float('-inf'),float('nan'),{'n':[float('inf')]}):
            for run in (inspect_expr,eval_expr):
                with self.subTest(value=value,run=run.__name__), self.assertRaisesRegex(Blocked,'non-finite numeric literal'):
                    run({'literal':value},{},{})
    def test_existing_finite_semantics_preserved(self):
        for text,value in [('1e308',1e308),('-1e308',-1e308),('0.1',0.1),('9007199254740993',9007199254740993),('true',True)]:
            expr=parse_expr_text(text)
            self.assertEqual(type(expr['literal']),type(value))
            self.assertEqual(eval_expr(expr,{},{}),value)
            inspect_expr(expr,{},{})

if __name__=='__main__':unittest.main()
