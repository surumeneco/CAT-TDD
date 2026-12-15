"""UTF-16 prefix and explicit edge-unit removal preserve retained values."""
import json
import tempfile
import unittest
from pathlib import Path
from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof


class UTF16ValueTransform(unittest.TestCase):
    def test_exact_boundary_values(self):
        for text,n,want in [('😀a',0,''),('😀a',1,'\ud83d'),('😀a',2,'😀'),('😀a',3,'😀a'),('😀a',99,'😀a'),('\ud800x',1,'\ud800'),('\ud83d\ude00',2,'\ud83d\ude00'),('e\u0301',1,'e')]:
            expr=c.parse_expr_text('utf16_prefix(input.x,input.n)')
            self.assertEqual(c.eval_expr(expr,{'input.x':text,'input.n':n},{}),want)
            for lang in ('en','ja'):
                self.assertEqual(c.parse_expr_text(c.format_expr(expr,language=lang)),expr)
        expr=c.parse_expr_text('utf16_trim(input.x,[32,46,55357],[32,56832])')
        for text,want in [(' .a b  ','a b'),('😀a','\ude00a'),('a😀','a\ud83d'),('  ','')] :
            self.assertEqual(c.eval_expr(expr,{'input.x':text},{}),want)
        self.assertEqual(c.eval_expr(c.parse_expr_text('utf16_trim(input.x,[],[])'),{'input.x':'\ud83d\ude00'},{}),'\ud83d\ude00')

    def test_totality_and_containment(self):
        cases=[(['string','integer[0..]'],'utf16_prefix(x,n)','string'),(['string','integer'],'utf16_prefix(x,100)','string'),(['string','integer'],'utf16_trim(utf16_trim(x,[32],[32]),[46],[])','string'),(['string','integer'],'length(utf16_trim(x,[32],[32]))','integer[0..]'),(['string','integer'],'utf16_length(utf16_prefix(x,100))','integer[0..]'),(['string','integer'],'length(utf16_trim(x,[32],[32])) <= 100','boolean')]
        for domains,expr,result in cases:
            defs={'Value':definition('Value',['x','n'],domains,expr,result)}
            for sym in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(expr=expr,sym=sym):self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
        for domains,expr,result in [(['string','integer'],'utf16_prefix(x,n)','string'),(['string','integer'],'utf16_prefix(x,-1)','string'),(['string','integer'],'utf16_prefix(x,true)','string'),(['string','integer'],'utf16_trim(x,[65536],[])','string'),(['string','integer'],'utf16_trim(x,[true],[])','string'),(['nullable<string>','integer'],'utf16_trim(x,[],[])','string'),(['string','integer'],'utf16_prefix(x,100)','enum{"a"}')]:
            for sym in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(expr=expr,sym=sym),self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({'Value':definition('Value',['x','n'],domains,expr,result)},sym,c.inspect_expr)

    def test_source_closure_and_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'string','x: string','length(utf16_trim(x,[32],[32])) <= 100','Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = Value(input.value)').replace('output.accepted = false','output.accepted = ""'),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8')+'| Value | x: string | `utf16_prefix(utf16_trim(x,[32],[32]),100)` | string |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(model['coverage_claim'],'closed');self.assertFalse(model['unverified_effect_ids'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                dest=root/name;c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')
            self.assertEqual(len(c.expand_cases(model,c.selection_vectors(model))),2)
