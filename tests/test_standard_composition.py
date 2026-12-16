"""Existing standard results compose as typed values, not opaque success flags.

M1 R-D: no new product rules, no new standard operations or runtime dependencies.
Positive cases are restricted by the exact declared result carrier and the
same evaluated guard; negative cases retain every invalid/unproved/null arm.
"""
import json
import tempfile
import unittest
from pathlib import Path

from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from catlib import semantic_document as doc, semantic_standard as std

P = std.PROFILE
H = doc.HOCON
C = doc.CSS
R = doc.RASTER
X = doc.XML


class StandardComposition(unittest.TestCase):
    def test_composition_is_total_only_with_valid_operands_and_same_guard(self):
        h = lambda name: f'hocon_document({name},"{H}")'
        u = lambda name: f'whatwg_url_parse({name},null,"{P}")'
        css = lambda name: f'css_document({name},"declarations","{C}")'
        good = [
            ('Build', ['x'], [std.PAIRS], f'concat("https://example.org/path?",whatwg_form_encode(x,"{P}"))', 'string'),
            ('CSSNodes', ['x'], ['string'], f'record_get({css("x")},"nodes")', 'sequence<json-object>'),
            ('HoconKind', ['x'], ['string'], f'record_get({h("x")},"kind")', 'enum{ok,invalid,context-required,unproved}'),
            ('HoconValue', ['x','y'], ['string','string'], f'record_get({h("x")},"kind") == "ok" and record_get({h("y")},"kind") == "ok" and exact_equal("json-object",json_object_merge(record_get({h("x")},"value"),record_get({h("y")},"value")),record_get({h("x")},"value"))', 'boolean'),
            ('XMLKind', ['x'], ['bytes'], f'record_get(xml_document(x,"{X}"),"kind")', 'enum{ok,invalid,doctype,unproved}'),
            ('RasterKind', ['x'], ['bytes'], f'record_get(raster_decode(x,"PNG","{R}"),"kind")', 'enum{decoded,rejected,unproved}'),
            ('URLOrigin', ['x'], ['string'], f'{u("x")} != null and record_get({u("x")},"origin") == "https://example.org"', 'boolean'),
            ('URLOriginNegativeGuard', ['x'], ['string'], f'{u("x")} == null or record_get({u("x")},"origin") != "https://example.org"', 'boolean'),
        ]
        bad = [
            ('Build', ['x'], ['sequence<string>'], f'concat("https://example.org/path?",whatwg_form_encode(x,"{P}"))', 'string'),
            ('CSSNodes', ['x'], ['boolean'], f'record_get({css("x")},"nodes")', 'sequence<json-object>'),
            ('CSSMissing', ['x'], ['string'], f'record_get({css("x")},"missing")', 'string'),
            ('HoconValue', ['x'], ['string'], f'record_get({h("x")},"value")', 'json-object'),
            ('HoconOther', ['x','y'], ['string','string'], f'record_get({h("x")},"kind") == "ok" and exact_equal("json-object",record_get({h("y")},"value"),record_get({h("y")},"value"))', 'boolean'),
            ('HoconDisjunction', ['x'], ['string'], f'(record_get({h("x")},"kind") == "ok" or true) and exact_equal("json-object",record_get({h("x")},"value"),record_get({h("x")},"value"))', 'boolean'),
            ('URLOrigin', ['x'], ['string'], f'record_get({u("x")},"origin")', 'string'),
            ('URLOther', ['x','y'], ['string','string'], f'{u("x")} != null and record_get({u("y")},"origin") == "https://example.org"', 'boolean'),
            ('URLWrongPolarity', ['x'], ['string'], f'{u("x")} == null and record_get({u("x")},"origin") == "https://example.org"', 'boolean'),
        ]
        for sym in (c._typed_rule_symbolic, proof._typed_rule_symbolic):
            for name, params, domains, body, result in good:
                with self.subTest(symbolic=sym.__module__, name=name):
                    self.assertEqual(dr.verify_definitions({name: definition(name, params, domains, body, result)}, sym, c.inspect_expr), {name})
            for name, params, domains, body, result in bad:
                with self.subTest(symbolic=sym.__module__, negative=name), self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({name: definition(name, params, domains, body, result)}, sym, c.inspect_expr)

    def test_hocon_composition_values_preserve_parse_arms(self):
        h = lambda name: f'hocon_document({name},"{H}")'
        body = (f'record_get({h("a")},"kind") == "ok" and '
                f'record_get({h("b")},"kind") == "ok" and '
                f'record_get({h("w")},"kind") == "ok" and '
                f'exact_equal("json-object",record_get({h("w")},"value"),'
                f'json_object_merge(record_get({h("a")},"value"),record_get({h("b")},"value")))')
        defs={'Merged':definition('Merged',['a','b','w'],['string']*3,body)}
        for sym in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Merged'})
        import os
        if not os.environ.get('CAT_STANDARD_HOCON_JAR'):
            if os.environ.get('CAT_TEST_STANDARD_DOCUMENT_RUNTIME')=='required':self.fail('pinned HOCON dependency unavailable')
            self.skipTest('pinned HOCON dependency unavailable')
        a='x={old:1,same:2}'; b='x.same=3';
        for w,want in [('x {old=1,same=3}',True),('{"x":{"same":3,"old":1}}',True),('x={old:1,same:2}',False),('x={',False),('include "missing.conf"',False)]:
            with self.subTest(candidate=w):
                self.assertIs(dr.evaluate('Merged',[a,b,w],defs,c.eval_expr),want)

    def test_source_closure_model_vectors_queue(self):
        # Existing approved standard-operation semantics; this synthetic fixture
        # exercises membership of a fixed origin without changing product PI.
        source = f'whatwg_url_parse(x,null,"{P}")'
        body = f'{source} != null and record_get({source},"origin") == "https://example.org"'
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            domain='enum{"https://example.org/a?x=1","https://other.example/a","http://["}'
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,domain,'x: '+domain,body,'Predicate(input.value)')
            model=c.load(p,pi,tce,rule)
            self.assertFalse(model['unverified_effect_ids'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            vectors=c.selection_vectors(model)
            cases=c.expand_cases(model,vectors)
            expected={'https://example.org/a?x=1':True,'https://other.example/a':False,'http://[':False}
            definitions={d['id']:d for d in model['definitions']}
            for value,want in expected.items():
                self.assertIs(dr.evaluate('Predicate',[value],definitions,c.eval_expr),want)
            selected={case['input']['input.value']:case['allowed'][0]['output']['output.accepted'] for case in cases}
            self.assertEqual(set(selected.values()),{True,False})
            self.assertTrue(all(expected[value] is result for value,result in selected.items()))
            mb=json.dumps(model).encode();vb=json.dumps(vectors).encode()
            c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
