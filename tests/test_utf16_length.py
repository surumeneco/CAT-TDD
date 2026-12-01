"""UTF-16 unit counts are not code-point counts or arbitrary string proofs."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts')]
import cat_compile_v2 as compiler
from cat_model_conformance import validate
from catlib.semantic_interval_partition import utf16_length_values
from catlib.independent_coverage import _independent_utf16_lengths
import test_guarded_record_union as guarded


class UTF16Length(unittest.TestCase):
    def fixture(self, root, guard='utf16_length(input.text) <= 2000', domain='string'):
        p,pi,tce=guarded.GuardedRecordUnion().fixture(root,guard)
        s=pi.read_text(encoding='utf-8').replace('input.number | receive | integer |','input.text | receive | '+domain+' |')
        s=s.replace('union<record<kind:enum{ok},value:integer[0..10]>,record<kind:enum{error},reason:string>>','boolean')
        pi.write_text(s,encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').replace('{"kind":"ok","value":input.number}','true').replace('{"kind":"error","reason":"range"}','false'),encoding='utf-8')
        return p,pi,tce

    def test_count_not_normalized(self):
        for s,units in [('',0),('a',1),('漢',1),('😀',2),('a😀',3),('e\u0301',2),('\ud800',1),('\udfff',1),('😀'*1000,2000),('😀'*1001,2002)]:
            with self.subTest(units=units):
                fields={'input.text':{'role':'input','domain':{'type':'string'}}}
                expr=compiler.parse_expr_text('utf16_length(input.text)')
                self.assertEqual(compiler.inspect_expr(expr,fields,{}),'integer')
                self.assertEqual(compiler.eval_expr(expr,{'input.text':s},{}),units)
                old=compiler.parse_expr_text('length(input.text)')
                self.assertEqual(compiler.eval_expr(old,{'input.text':s},{}),len(s))
        for language in ('en','ja'):
            self.assertEqual(compiler.parse_expr_text(compiler.format_expr(expr,language=language)),expr)

    def test_nonstring_is_rejected(self):
        for text in ('utf16_length(2)','utf16_length([1,2])','utf16_length(true)','utf16_length()','utf16_length("a","b")'):
            with self.subTest(text=text), self.assertRaises(compiler.Blocked):
                compiler.inspect_expr(compiler.parse_expr_text(text),{}, {})

    def test_full_truth_partition_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=self.fixture(root)
            # Synthetic confirmed Source fixture, not a product promotion.
            for source in paths:
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/test-decision'),encoding='utf-8')
            model=compiler.load(*paths)
            cov=model['coverage_checks']['submit']
            self.assertEqual(cov['result'],'proved')
            self.assertEqual(cov['proof_method'],'utf16-length-literal-partition/v1')
            for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(data,encoding='utf-8')
                self.assertEqual(validate(*paths,out,allow_draft=True)['status'],'passed')
            cases=compiler.selection_vectors(model)['cases']
            self.assertEqual(len(cases),2)
            for c in cases:
                self.assertIn('input.text',c['input'])
            self.assertTrue(any(any(ord(ch)>0xffff for ch in c['input']['input.text']) for c in cases))

    def test_unproved_unrelated_reads_and_budget(self):
        d={'type':'string'}
        for expr in ('length(input.text) <= 3','utf16_length(input.text) <= 4096', 'utf16_length(input.text) <= 2000 and input.text != "a"', 'utf16_length(input.text) < input.other'):
            ast=compiler.parse_expr_text(expr)
            for partition in (utf16_length_values,_independent_utf16_lengths):
                self.assertIsNone(partition(d,'input.text',[ast]))
        for partition in (utf16_length_values,_independent_utf16_lengths):
            self.assertIsNone(partition({'type':'string','format':'safe-signed-integer'},'input.text',[compiler.parse_expr_text('utf16_length(input.text)<=5')]))

    def test_nonnegative_length_effect(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.result | send | boolean','output.result | send | integer[0..]'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.result = true','output.result = utf16_length(input.text)').replace('output.result = false','output.result = utf16_length(input.text)'),encoding='utf-8')
            model=compiler.load(p,pi,tce,allow_draft=True,allow_partial=True)
            self.assertEqual(model['unverified_effect_ids'],[])
            out=root/'Model.json';out.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,out,allow_draft=True)['status'],'passed')
            pi.write_text(pi.read_text(encoding='utf-8').replace('integer[0..]','integer[0..2000]'),encoding='utf-8')
            model=compiler.load(p,pi,tce,allow_draft=True,allow_partial=True)
            self.assertTrue(model['unverified_effect_ids'])

if __name__=='__main__':unittest.main()
