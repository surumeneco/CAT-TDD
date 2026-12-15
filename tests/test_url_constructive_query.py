"""An endpoint and multiset relation, not a particular URL serialization."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
from catlib import semantic_standard as std, semantic_types as types, independent_effect_proof as ip

P=std.PROFILE
Q=std.PAIRS
PREFIX='https://example.org/route?'
PARSED=f'whatwg_url_parse(local.r,null,"{P}")'
WITNESS=f'concat("{PREFIX}",whatwg_form_encode(input.value,"{P}"))'
EXPECTED=f'whatwg_form_usv(input.value,"{P}")'
PREDICATE=(f'{PARSED} != null and record_get({PARSED},"origin") == "https://example.org" '
           f'and record_get({PARSED},"pathname") == "/route" and record_get({PARSED},"hash") == "" '
           f'and record_get({PARSED},"username") == "" and record_get({PARSED},"password") == "" '
           f'and same_multiset("{Q}",record_get({PARSED},"query"),{EXPECTED})')

class URLConstructiveQuery(unittest.TestCase):
    def require_node(self):
        if not shutil.which('node') or subprocess.check_output(['node','--version'],text=True).strip()!='v22.16.0':
            if os.environ.get('CAT_TEST_STANDARD_RUNTIME')=='required':self.fail('fixed Node unavailable')
            self.skipTest('fixed Node unavailable')

    def test_normalized_endpoint_and_query_law(self):
        # Closed endpoint evaluation is independent of the dynamic pairs.
        # This test isolates the proof dispatch, not the WHATWG runtime.
        endpoint={'origin':'https://example.org','protocol':'https:', 'username':'','password':'',
                  'host':'example.org','hostname':'example.org','port':'','pathname':'/route',
                  'search':'','hash':'','href':PREFIX,'query':[]}
        parsed=c.parse_expr_text(PARSED.replace('local.r',WITNESS))
        with patch.object(std,'evaluate',return_value=endpoint):
            query={'op':'record-get','args':[parsed,{'literal':'query'}]}
            self.assertEqual(std.normalize_total_expression(query),c.parse_expr_text(EXPECTED))
            self.assertEqual(std.normalize_total_expression({'op':'record-get','args':[parsed,{'literal':'pathname'}]}),{'literal':'/route'})
            self.assertEqual(std.normalize_total_expression({'op':'ne','args':[parsed,{'literal':None}]}),{'literal':True})
            bad=c.parse_expr_text(PARSED.replace('local.r',WITNESS.replace('/route?', '/route#?')))
            self.assertEqual(std.normalize_total_expression({'op':'record-get','args':[bad,{'literal':'query'}]}),
                             {'op':'record-get','args':[bad,{'literal':'query'}]})

    def test_named_relation_proof(self):
        from test_typed_semantic_rule import definition
        fields={'input.value':{'id':'input.value','role':'input','presence':'required','domain':types.parse(Q)},
                'output.accepted':{'id':'output.accepted','role':'output','domain':types.parse('string')}}
        predicate=PREDICATE.replace('local.r','u').replace('input.value','x')
        defs={'Allowed':definition('Allowed',['x','u'],[Q,'string'],predicate,'boolean')}
        write={'target':'output.accepted','expr':c.parse_expr_text(f'result_where("string","r",Allowed(input.value,local.r),{WITNESS})')}
        row={'id':'r','source_artifact':'test','trigger':'t','when':{'literal':True},'allowed':[{'write':[write]}]}
        endpoint={'origin':'https://example.org','protocol':'https:', 'username':'','password':'',
                  'host':'example.org','hostname':'example.org','port':'','pathname':'/route',
                  'search':'','hash':'','href':PREFIX,'query':[]}
        with patch.object(std,'evaluate',return_value=endpoint):
            self.assertEqual(next(iter(c._effect_totality_checks([row],fields,defs).values()))['result'],'proved')
            self.assertTrue(ip._certifies(row,write,fields,defs,{}))

    def test_constructive_query_source_model_queue(self):
        self.require_node()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,Q,'x: '+Q,'true','Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
            relation=f'result_where("string","r",{PREDICATE},{WITNESS})'
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                           '| demo.accept | submit | `true` | 1 | `output.accepted = '+relation+'` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(model['status'],'confirmed')
            work={'id':'demo.query','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            vectors=c.selection_vectors(model);self.assertTrue(c.expand_cases(model,vectors))
            mb=json.dumps(model).encode();vb=json.dumps(vectors).encode()
            c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
            fields={f['id']:f for f in model['fields']};defs={f['id']:f for f in model['definitions']}
            write=model['rules'][0]['allowed'][0]['write'][0]
            pairs=[{'name':'q','value':'x y'},{'name':'q','value':'😀'},{'name':'x','value':'\ud800'}]
            descriptor=c._constructive_result_descriptor(write,fields,{'input.value':pairs},defs,model['rules'][0]['when'])
            self.assertNotIn('witness',descriptor)
            for q in ['q=x+y&q=%F0%9F%98%80&x=%EF%BF%BD','x=%ef%bf%bd&q=%F0%9F%98%80&q=x%20y']:
                self.assertTrue(c.result_relation_accept(descriptor,PREFIX+q))
            for u in [PREFIX+'q=x+y&q=%F0%9F%98%80',PREFIX+'q=x+y&q=x+y&x=%EF%BF%BD',
                      'https://other.org/route?q=x+y&q=%F0%9F%98%80&x=%EF%BF%BD',
                      PREFIX+'q=x+y&q=%F0%9F%98%80&x=%EF%BF%BD#x']:
                self.assertFalse(c.result_relation_accept(descriptor,u))
            # Raw input is not the USV-converted multiset for lone surrogates.
            for bad in (PREDICATE.replace(EXPECTED,'input.value'),PREDICATE.replace('/route','/other')):
                bad_write={'target':'output.accepted','expr':c.parse_expr_text(f'result_where("string","r",{bad},{WITNESS})')}
                row={'id':'r','source_artifact':'test','trigger':'t','when':{'literal':True},'allowed':[{'write':[bad_write]}]}
                self.assertEqual(next(iter(c._effect_totality_checks([row],fields,defs).values()))['result'],'unproven')
                self.assertFalse(ip._certifies(row,bad_write,fields,defs,{}))
