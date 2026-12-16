"""Compose required nullable projections and pinned UTF-8 length under exact guards."""
import unittest
import json
import tempfile
from pathlib import Path
import cat_flow
import cat_model_conformance as independent
import test_typed_semantic_rule as fixture
from test_typed_semantic_rule import definition
import cat_compile_v2 as c
from catlib import typed_domain_rule as dr, independent_effect_proof as ip, semantic_standard as std

P = std.PROFILE
W = [9,10,11,12,13,32,160,5760,*range(8192,8203),8232,8233,8239,8287,12288,65279]
D = 'record<url:nullable<string>,secret:nullable<string>>'
U = 'record_get(x,"url")'
K = 'record_get(x,"secret")'
def trim(term):return f'utf16_trim({term},{W},{W})'
T, S = trim(U),trim(K)
URL = f'whatwg_url_parse("/internal/example",{T},"{P}")'
valid = (f'{U} != null and {K} != null and not exact_equal("string",{T},"") '
         f'and utf8_byte_length({S},"{P}") >= 32 and {URL} != null '
         f'and (record_get({URL},"protocol") == "https:" or record_get({URL},"protocol") == "http:") '
         f'and record_get({URL},"username") == "" and record_get({URL},"password") == ""')

class GuardedStandardValues(unittest.TestCase):
    def test_guarded_values(self):
        good=[(f'{U} != null','boolean'),(f'{U} != null and exact_equal("string",{T},"a")','boolean'),(f'{U} == null or exact_equal("string",{T},"a")','boolean'),(valid,'boolean')]
        bad=[(T,'string'),(f'{K} != null and exact_equal("string",{T},"a")','boolean'),(f'({U} != null or true) and exact_equal("string",{T},"a")','boolean'),(f'{U} == null and exact_equal("string",{T},"a")','boolean'),(f'{K} != null and utf8_byte_length({S},"latest") >= 32','boolean')]
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for body,target in good:
                with self.subTest(engine=sym.__module__,body=body):
                    self.assertEqual(dr.verify_definitions({'Valid':definition('Valid',['x'],[D],body,target)},sym,c.inspect_expr),{'Valid'})
            for body,target in bad:
                with self.subTest(engine=sym.__module__,body=body),self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({'Bad':definition('Bad',['x'],[D],body,target)},sym,c.inspect_expr)

    def test_utf8_byte_length_and_configuration(self):
        # Fixed profile availability is checked by the existing evaluator.
        import shutil,subprocess,os
        if not shutil.which('node') or subprocess.check_output(['node','--version'],text=True).strip()!='v22.16.0':
            if os.environ.get('CAT_TEST_STANDARD_RUNTIME')=='required':self.fail('fixed Node unavailable')
            self.skipTest('fixed Node unavailable')
        for value,want in [('',0),('a',1),('é',2),('漢',3),('😀',4),('\ud800',3),('\ud800\udc00',4),('\udc00\ud800',6)]:
            self.assertEqual(std.evaluate('utf8-byte-length',[value,P]),want)
        defs={'Valid':definition('Valid',['x'],[D],valid)}
        for u,k,want in [('https://example.org','a'*32,True),(' http://example.org/a?x=1 ','😀'*8,True),('https://example.org','😀'*7,False),('https://example.org','a'*31+' ',False),('http://user@example.org','a'*32,False),('http://[','a'*32,False),(None,'a'*32,False),('https://example.org',None,False)]:
            self.assertIs(dr.evaluate('Valid',[{'url':u,'secret':k}],defs,c.eval_expr),want)

    def test_source_model_queue(self):
        # The input carrier remains the full nullable record. The predicate
        # value is deterministic, not an independent success flag.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,D,'x: '+D,valid,'Predicate(input.value)')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                           '| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertFalse(model['unverified_effect_ids'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);cases=c.expand_cases(model,v);self.assertTrue(cases)
            mb=json.dumps(model).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
