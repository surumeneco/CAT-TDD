"""Finite Effect values may inhabit more than one target Union variant."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts')]
from cat_compile_v2 import Blocked, load, render_model_markdown, parse_expr_text
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
import test_guarded_record_union as guarded


class FiniteEffectUnion(unittest.TestCase):
    def fixture(self,root,*,guard='input.number >= 0 and input.number <= 10',first='0..4',second='5..10',source='integer'):
        p,pi,tce=guarded.GuardedRecordUnion().fixture(root,guard)
        s=pi.read_text(encoding='utf-8').replace('input.number | receive | integer |','input.number | receive | '+source+' |')
        s=s.replace('record<kind:enum{ok},value:integer[0..10]>',f'record<kind:enum{{ok}},value:integer[{first}]>,record<kind:enum{{ok}},value:integer[{second}]>')
        pi.write_text(s,encoding='utf-8')
        return p,pi,tce

    def test_spanning_variants(self):
        for source in ('integer','integer[-1..11]'):
            with self.subTest(source=source),tempfile.TemporaryDirectory() as td:
                root=Path(td); paths=self.fixture(root,source=source)
                m=load(*paths,allow_draft=True,allow_partial=True)
                self.assertEqual(m['unverified_effect_ids'],[])
                for name,data in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                    out=root/name;out.write_text(data,encoding='utf-8')
                    self.assertEqual(validate(*paths,out,allow_draft=True)['status'],'passed')

    def test_gap_or_unbounded_source_cannot_pass(self):
        for options in ({'second':'6..10'},{'guard':'input.number >= 0'},{'guard':'input.number >= 0 and input.number <= 4096','first':'0..2047','second':'2048..4096'}):
            with self.subTest(options=options),tempfile.TemporaryDirectory() as td:
                with self.assertRaisesRegex(Blocked,'Domain inclusion unproved'):
                    load(*self.fixture(Path(td),**options),allow_draft=True,allow_partial=True)

    def test_exact_correlated_values_not_independent_field_samples(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.fixture(root,guard='input.number >= 0 and input.number <= 1')
            s=pi.read_text(encoding='utf-8').replace('record<kind:enum{ok},value:integer[0..4]>,record<kind:enum{ok},value:integer[5..10]>',
                'record<kind:enum{ok},value:integer[0..0],other:integer[0..0]>,record<kind:enum{ok},value:integer[1..1],other:integer[1..1]>')
            pi.write_text(s,encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('"value":input.number}', '"value":input.number,"other":input.number}'),encoding='utf-8')
            m=load(p,pi,tce,allow_draft=True,allow_partial=True)
            self.assertEqual(m['unverified_effect_ids'],[])
            out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,out,allow_draft=True)['status'],'passed')
            tce.write_text(tce.read_text(encoding='utf-8').replace('"other":input.number','"other":1 - input.number'),encoding='utf-8')
            with self.assertRaisesRegex(Blocked,'Domain inclusion unproved'):
                load(p,pi,tce,allow_draft=True,allow_partial=True)

    def test_nullable_guard_whole_union_agrees_with_compiler(self):
        from cat_compile_v2 import _effect_totality_checks
        from catlib.semantic_types import parse
        fields={'input.number':{'id':'input.number','role':'input','presence':'required','domain':parse('nullable<integer[0..9]>')},
                'output.result':{'id':'output.result','role':'output','domain':parse('union<record<value:integer[0..4]>,record<value:integer[5..9]>>')}}
        write={'target':'output.result','expr':parse_expr_text('{"value":input.number}')}
        for guard,expected in [('input.number != null',True),('true',False),('input.number != null or true',False)]:
            with self.subTest(guard=guard):
                rule={'id':'test','source_artifact':'test','trigger':'test','when':parse_expr_text(guard),'allowed':[{'write':[write]}]}
                checks=_effect_totality_checks([rule],fields,{})
                self.assertEqual(next(iter(checks.values()))['result']=='proved',expected)
                self.assertEqual(_certifies(rule,write,fields,{}, {'input.number':'required'}),expected)

    def test_independent_refuses_missing_value(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.fixture(Path(td))
            from catlib.semantic_types import parse
            fields={'input.number':{'role':'input','presence':'required','domain':{'type':'integer'}},
                    'output.result':{'role':'output','domain':parse('union<record<kind:enum{ok},value:integer[0..4]>,record<kind:enum{ok},value:integer[6..10]>>')}}
            self.assertFalse(_certifies({'when':parse_expr_text('input.number >= 0 and input.number <= 10')},
                {'target':'output.result','expr':parse_expr_text('{"kind":"ok","value":input.number}')},fields,{}, {'input.number':'required'}))

if __name__=='__main__':unittest.main()
