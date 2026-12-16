"""M1 R-D: explicit standard values, independent proof, and fail-closed binding."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof, semantic_types as types

PROFILE='node-22.16.0'
PAIRS='sequence<record<name:string,value:string>>'
URL='nullable<record<href:string,origin:string,protocol:string,username:string,password:string,host:string,hostname:string,port:string,pathname:string,search:string,hash:string,query:'+PAIRS+'>>'

def expr(op,*args):
    return {'op':op,'args':[{'literal':v} for v in args]}

class StandardValue(unittest.TestCase):
    def test_typed_contracts(self):
        good=[('N',['x'],['string'],'unicode_nfkc(x,"'+PROFILE+'")','string'),
              ('L',['x'],['string'],'unicode_lower(unicode_nfkc(x,"'+PROFILE+'"),"'+PROFILE+'")','string'),
              ('P',['x'],['string'],'whatwg_form_parse(x,"'+PROFILE+'")',PAIRS),
              ('E',['x'],[PAIRS],'whatwg_form_encode(x,"'+PROFILE+'")','string'),
              ('U',['x','b'],['string','nullable<string>'],'whatwg_url_parse(x,b,"'+PROFILE+'")',URL),
              ('S',['x'],['string'],'whatwg_usv_string(x,"'+PROFILE+'")','string'),
              ('M',['x','y'],['json-object','json-object'],'json_object_merge(x,y)','json-object'),
              ('Q',['x','y'],['json','json'],'exact_equal("json",x,y)','boolean'),
              ('C',['x'],['json'],'json_encode(x)','string')]
        bad=[('N',['x'],['nullable<string>'],'unicode_nfkc(x,"'+PROFILE+'")','string'),
             ('N',['x'],['string'],'unicode_nfkc(x,"latest")','string'),
             ('N',['x','v'],['string','string'],'unicode_nfkc(x,v)','string'),
             ('U',['x'],['string'],'whatwg_url_parse(x,null,"'+PROFILE+'")','string'),
             ('E',['x'],['sequence<string>'],'whatwg_form_encode(x,"'+PROFILE+'")','string'),
             ('M',['x','y'],['json','json-object'],'json_object_merge(x,y)','json-object'),
             ('Q',['x','y'],['json','json'],'exact_equal("string",x,y)','boolean')]
        for sym in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            for name,params,ds,body,rd in good:
                with self.subTest(body=body,sym=sym):
                    self.assertEqual(dr.verify_definitions({name:definition(name,params,ds,body,rd)},sym,c.inspect_expr),{name})
            for name,params,ds,body,rd in bad:
                with self.subTest(body=body,sym=sym),self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({name:definition(name,params,ds,body,rd)},sym,c.inspect_expr)

    def test_exact_recursive_merge(self):
        a={'a':{'old':Decimal('1.000000000000000000001'),'same':[1,2]},'scalar':{'v':1},'only':True}
        b={'a':{'same':[],'new':False},'scalar':None}
        want={'a':{'old':Decimal('1.000000000000000000001'),'same':[],'new':False},'scalar':None,'only':True}
        self.assertEqual(c.eval_expr(expr('json-object-merge',a,b),{},{}),want)
        self.assertEqual(a['a']['same'],[1,2]);self.assertEqual(b['scalar'],None)
        self.assertTrue(c.eval_expr(expr('exact-equal','json',{'n':Decimal('1.00')},{'n':1}),{},{}))
        self.assertFalse(c.eval_expr(expr('exact-equal','json',{'n':True},{'n':1}),{},{}))
        from catlib import semantic_json_instant as jt
        self.assertTrue(jt.json_equal(want,jt.json_loads_exact(c.eval_expr(expr('json-encode',want),{},{}))))
        x,y={'x':1},{'y':2}
        for _ in range(1500):x,y={'nested':x},{'nested':y}
        merged=c.eval_expr(c.parse_expr_text('json_object_merge(input.x,input.y)'),{'input.x':x,'input.y':y},{})
        for _ in range(1500):merged=merged['nested']
        self.assertEqual(merged,{'x':1,'y':2})

    def require_node(self):
        node=shutil.which('node')
        if not node or subprocess.check_output([node,'--version'],text=True).strip()!='v22.16.0':
            if os.environ.get('CAT_TEST_STANDARD_RUNTIME')=='required':self.fail('fixed Node 22.16.0 unavailable')
            self.skipTest('fixed Node 22.16.0 unavailable')

    def test_whatwg_and_unicode_exact_values(self):
        self.require_node()
        from catlib import semantic_standard as std
        def call(op,*xs):return std.evaluate(op,[*xs,PROFILE])
        self.assertEqual(call('unicode-nfkc','Ａﬃｅ\u0301'),'Affié')
        self.assertEqual(call('unicode-lower','ΟΣ İß'),'ος i\u0307ß')
        self.assertEqual(call('unicode-lower','ΟΣİß'),'οσi\u0307ß')
        self.assertEqual(call('unicode-nfkc','\ud800'),'\ud800')
        self.assertEqual(call('whatwg-usv-string','\ud800😀\udfff'),'�😀�')
        pairs=[{'name':'a','value':'x y'},{'name':'a','value':'😀'},{'name':'?','value':'~*'}]
        encoded=call('whatwg-form-encode',pairs)
        self.assertEqual(encoded,'a=x+y&a=%F0%9F%98%80&%3F=%7E*')
        self.assertEqual(call('whatwg-form-parse',encoded),pairs)
        self.assertEqual(call('whatwg-form-parse','a=x%20y&a=%F0%9F%98%80&%3f=%7e*'),pairs)
        self.assertEqual(call('whatwg-form-parse','?=x&&bare&x=%FF'),[{'name':'?','value':'x'},{'name':'bare','value':''},{'name':'x','value':'�'}])
        self.assertEqual(call('whatwg-form-parse',call('whatwg-form-encode',[{'name':'x','value':'\ud800'}])),[{'name':'x','value':'�'}])
        u=call('whatwg-url-parse','../a?x=1&x=2#h','https://EXAMPLE.org:443/b/c')
        self.assertTrue(types.contains(types.parse(URL),u));self.assertEqual(u['href'],'https://example.org/a?x=1&x=2#h')
        self.assertEqual(u['query'],[{'name':'x','value':'1'},{'name':'x','value':'2'}])
        self.assertIsNone(call('whatwg-url-parse','http://[',None))
        with patch.object(std.shutil,'which',return_value=None):
            with self.assertRaises(c.Blocked):c.eval_expr(expr('whatwg-url-parse','http://[',None,PROFILE),{},{})
        with self.assertRaises(c.Blocked):c.eval_expr(expr('unicode-nfkc','x','latest'),{},{})

    def test_source_model_vectors_queue(self):
        self.require_node()
        for signature,body,result in [('x: string','unicode_lower(unicode_nfkc(x,"'+PROFILE+'"),"'+PROFILE+'")','string'),('x: string','whatwg_form_parse(x,"'+PROFILE+'")',PAIRS),('x: string','whatwg_url_parse(x,null,"'+PROFILE+'")',URL)]:
            with self.subTest(body=body),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'string',signature,body,'Predicate(input.value)')
                pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+result),encoding='utf-8')
                tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+'| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
                rule.write_text(rule.read_text(encoding='utf-8').replace('| boolean |','| '+result+' |'),encoding='utf-8')
                model=c.load(p,pi,tce,rule);self.assertFalse(model['unverified_effect_ids'])
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name in ('Model.json','Model.md'):
                    out=root/name;c.write(out,c._model_content(model,out),False);self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
                v=c.selection_vectors(model);cases=c.expand_cases(model,v);mb=json.dumps(model).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
                self.assertTrue(cases)
                for case in cases:
                    value=case['input']['input.value'];want=dr.evaluate('Predicate',[value],{d['id']:d for d in model['definitions']},c.eval_expr)
                    self.assertEqual(case['allowed'][0]['output']['output.accepted'],want)

    def relation_fixture(self,root):
        p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'string','x: string','x == "q=a+b"','Predicate(input.value)')
        pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
        relation=f'result_where("string","r",exact_equal("{PAIRS}",whatwg_form_parse(local.r,"{PROFILE}"),whatwg_form_parse(input.value,"{PROFILE}")),input.value)'
        tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = '+relation).replace('output.accepted = false','output.accepted = ""'),encoding='utf-8')
        model=c.load(p,pi,tce,rule);self.assertFalse(model['unverified_effect_ids'])
        for name in ('Model.json','Model.md'):
            out=root/name;c.write(out,c._model_content(model,out),False);self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
        work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
        wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
        vectors=c.selection_vectors(model);cases=c.expand_cases(model,vectors);self.assertEqual(len(cases),2)
        mb=json.dumps(model).encode();vb=json.dumps(vectors).encode();c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
        accept=next(case for case in cases if case['input']['input.value']=='q=a+b')
        oracle=accept['allowed'][0]['relations']['output.accepted'];self.assertNotIn('witness',oracle)
        for value,expected in [('q=a+b',True),('q=a%20b',True),('q=a%20b&q=a%20b',False),('q=a&b',False)]:
            self.assertEqual(c.result_relation_accept(oracle,value),expected)
        return model,vectors

    def test_constructive_form_relation_and_renderers(self):
        self.require_node()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);model,vectors=self.relation_fixture(root)
            for emit,b in [(c.emit_vitest,{'schema':c.D,'process':model['process'],'driver':'./driver'}),(c.emit_junit,{'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'StandardTest','driver_class':'probe.Driver'})]:
                binding=root/'Binding.json';binding.write_text(json.dumps({**b,'semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
                self.assertIn(c.result_membership_runtime_sha256(),emit(model,vectors,binding))
        # Raw CAT string allows lone surrogates. An encode/parse witness may
        # not establish equality to every untransformed original tuple.
        fields={'input.x':{'role':'input','presence':'required','domain':types.parse(PAIRS)},'output.y':{'role':'output','domain':types.parse('string')}}
        witness=f'whatwg_form_encode(input.x,"{PROFILE}")'
        pred=f'exact_equal("{PAIRS}",whatwg_form_parse(local.r,"{PROFILE}"),input.x)'
        write={'target':'output.y','expr':c.parse_expr_text(f'result_where("string","r",{pred},{witness})')}
        rule={'id':'r','source_artifact':'test','trigger':'t','when':{'literal':True},'allowed':[{'write':[write]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([rule],fields,{}).values()))['result'],'unproven')
        self.assertFalse(proof._certifies(rule,write,fields,{},{}))

    def test_real_vitest_standard_relation(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('real Vitest runner unavailable')
        self.require_node()
        from test_fixed_exact_value import runtime_env
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);model,vectors=self.relation_fixture(root)
            binding=root/'Binding.json';binding.write_text(json.dumps({'schema':c.D,'process':model['process'],'driver':'./driver','semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
            test=root/'standard.test.ts';test.write_text(c.emit_vitest(model,vectors,binding),encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text("""export function createDriver(){let state:Record<string,unknown>={};return {
semanticValueTransport:'cat-exact-values/v2',
async prepare(s:Record<string,unknown>){state=structuredClone(s);},
async observeState(){return structuredClone(state);},
async trigger(_t:string,i:Record<string,any>){
 const x=String.fromCodePoint(...i['input.value'][1]);
 const out=x==='q=a+b'?(process.env.CAT_STANDARD_MODE==='wrong'?'q=a%20b&q=a%20b':'q=a%20b'):'';
 return {'output.accepted':['string',Array.from(out,ch=>ch.codePointAt(0))]};
}};}
""",encoding='utf-8')
            for mode in ('good','wrong'):
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_STANDARD_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report,[]);self.assertEqual(sorted(actual.values()),['passed','passed'] if mode=='good' else ['failed','passed'])

    def test_real_junit_standard_relation(self):
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        if not jar:self.skipTest('real JUnit runner unavailable')
        self.require_node()
        from test_fixed_exact_value import runtime_env
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);model,vectors=self.relation_fixture(root)
            binding=root/'Binding.json';binding.write_text(json.dumps({'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'StandardTest','driver_class':'probe.Driver','semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
            package=root/'probe';package.mkdir();(package/'Generated.java').write_text(c.emit_junit(model,vectors,binding),encoding='utf-8')
            (package/'Driver.java').write_text("""package probe;
import java.util.*;
public final class Driver {
  Map<String,Object> state;
  public void prepare(Map<String,Object> s,Map<String,Object> i){state=new HashMap<>(s);}
  public Map<String,Object> observeState(){return new HashMap<>(state);}
  public Map<String,Object> trigger(String t,Map<String,Object> i){
    List<?> encoded=(List<?>)i.get("input.value");
    int[] points=((List<?>)encoded.get(1)).stream().mapToInt(v->((Number)v).intValue()).toArray();
    String x=new String(points,0,points.length);
    String out=x.equals("q=a+b")?("wrong".equals(System.getenv("CAT_STANDARD_MODE"))?"q=a%20b&q=a%20b":"q=a%20b"):"";
    return Map.of("output.accepted",List.of("string",out.codePoints().boxed().toList()));
  }
}
""",encoding='utf-8')
            classes=root/'classes';classes.mkdir()
            build=subprocess.run(['javac','-encoding','UTF-8','-cp',jar,'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            for mode in ('good','wrong'):
                report=root/('report-'+mode)
                run=subprocess.run(['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'],env={**runtime_env(),'CAT_STANDARD_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[]);self.assertEqual(sorted(actual.values()),['passed','passed'] if mode=='good' else ['failed','passed'])

    def test_form_roundtrip_normalization_existence(self):
        self.require_node()
        values=[{'name':'q','value':'a b'},{'name':'q','value':'\ud800'},{'name':'😀','value':'\ud83d\ude00'}]
        encoded=c.eval_expr(expr('whatwg-form-encode',values,PROFILE),{}, {})
        normalized=c.eval_expr(expr('whatwg-form-usv',values,PROFILE),{}, {})
        self.assertEqual(normalized,[{'name':'q','value':'a b'},{'name':'q','value':'\ufffd'},{'name':'😀','value':'😀'}])
        self.assertEqual(c.eval_expr(expr('whatwg-form-parse',encoded,PROFILE),{}, {}),normalized)
        fields={'input.x':{'role':'input','presence':'required','domain':types.parse(PAIRS)},'output.y':{'role':'output','domain':types.parse('string')}}
        witness=f'whatwg_form_encode(input.x,"{PROFILE}")'
        pred=f'exact_equal("{PAIRS}",whatwg_form_parse(local.r,"{PROFILE}"),whatwg_form_usv(input.x,"{PROFILE}"))'
        write={'target':'output.y','expr':c.parse_expr_text(f'result_where("string","r",{pred},{witness})')}
        rule={'id':'r','source_artifact':'test','trigger':'t','when':{'literal':True},'allowed':[{'write':[write]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([rule],fields,{}).values()))['result'],'proved')
        self.assertTrue(proof._certifies(rule,write,fields,{},{}))
        # Removing the explicit USV transformation is not sound over CAT string.
        write['expr']=c.parse_expr_text(f'result_where("string","r",exact_equal("{PAIRS}",whatwg_form_parse(local.r,"{PROFILE}"),input.x),{witness})')
        self.assertEqual(next(iter(c._effect_totality_checks([rule],fields,{}).values()))['result'],'unproven')
        self.assertFalse(proof._certifies(rule,write,fields,{},{}))
