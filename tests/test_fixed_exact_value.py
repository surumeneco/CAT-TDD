"""Fixed typed equality shares the canonical result evaluator, not the driver."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from fractions import Fraction
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]/'.cat-system'
sys.path.insert(0,str(ROOT/'scripts'))
import cat_compile_v2 as c
from catlib import semantic_types as typed, semantic_json_instant as jt

class FixedExactValue(unittest.TestCase):
    def test_typed_fixed_comparison(self):
        for carrier, expected, equal, different in [
            ('rational',Fraction(1,3),Fraction(1,3),Fraction(2,3)),
            ('instant',jt.InstantValue(Fraction(1,10**30)),jt.InstantValue(Fraction(1,10**30)),jt.InstantValue(Fraction(2,10**30))),
            ('json-object',{'a':Decimal('1.000000000000000000001')},{'a':Decimal('1.0000000000000000000010')},{'a':Decimal('1.000000000000000000002')}),
            ('record<items:set<integer>>',{'items':[1,2]},{'items':[2,1]},{'items':[1,1]}),
            ('sequence<nullable<integer>>',[None,2],[None,2],[2,None]),
        ]:
            with self.subTest(carrier=carrier):
                d=typed.parse(carrier)
                for value,accepted in [(equal,True),(different,False)]:
                    packet={'comparison':{'domain':d,'expected':c._encode_vector_value(d,expected)},'value':c._encode_vector_value(d,value)}
                    self.assertEqual(c.result_membership_request(c.decimal_integer.dumps(packet),c.result_membership_runtime_sha256()),{'accepted':accepted})
        with self.assertRaises(c.Blocked):
            c.result_membership_request(json.dumps({'comparison':{'domain':{'type':'integer'},'expected':True},'value':1}),c.result_membership_runtime_sha256())



def fixture(root,carrier,expr):
    from test_cat_compile_readable import write_v2
    import cat_model_conformance as independent
    import cat_flow
    p,pi,tce=write_v2(root,False)
    for f in (p,pi,tce):
        f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: synthetic-test-only'),encoding='utf-8')
    p.write_text(p.read_text(encoding='utf-8').replace('| state.ready | boolean |',f'| state.ready | boolean |\n| state.q | {carrier} |'),encoding='utf-8')
    pi.write_text(pi.read_text(encoding='utf-8').replace('| output.accepted | send | boolean | required |',f'| input.q | receive | {carrier} | required |\n| output.accepted | send | {carrier} | required |'),encoding='utf-8')
    tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true',f'state.q = {expr}; output.accepted = {expr}').replace('output.accepted = false',f'state.q = {expr}; output.accepted = {expr}'),encoding='utf-8')
    model=c.load(p,pi,tce);vectors=c.selection_vectors(model)
    for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
        f=root/name;f.write_text(body,encoding='utf-8');assert independent.validate(p,pi,tce,f)['status']=='passed'
    w={'id':'demo.fixed','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_draft':False}}
    wp=root/'Work.json';wp.write_text(json.dumps(w),encoding='utf-8');assert cat_flow.conformance_work(wp,w,'process-closure')['status']=='passed'
    assert all(not alt.get('relations') for case in c.expand_cases(model,vectors) for alt in case['allowed'])
    return model,vectors


# Each fixture has a fixed state and output, not a result_where relation.
# The alternative Java representations come from the separate subject.
PROFILES=[
    ('rational','rational(1,3)',
     'Map.of("$cat_value","rational","numerator","1","denominator","3")',
     'Map.of("$cat_value","rational","numerator","1","denominator","3")',
     'Map.of("$cat_value","rational","numerator","2","denominator","3")'),
    ('record<items:set<integer>>','{"items":[1,2]}',
     'Map.of("items",List.of(1L,2L))','Map.of("items",List.of(2,1))','Map.of("items",List.of(1,1))'),
    ('json-object','input.q',
     'Map.of("$cat_json",List.of("object",List.of()))','Map.of("$cat_json",List.of("object",new ArrayList<>()))',
     'Map.of("$cat_json",List.of("object",List.of(List.of("n",List.of("number","0")))))'),
    ('instant','input.q',
     'Map.of("$cat_instant",Map.of("n","0","d","1"))','Map.of("$cat_instant",Map.of("n","0","d","2"))',
     'Map.of("$cat_instant",Map.of("n","1","d","1"))'),
    ('nullable<integer>','null','null','null','1L'),
]


def runtime_env():
    return {**os.environ,'CAT_RESULT_MEMBERSHIP_PYTHON':sys.executable,'CAT_RESULT_MEMBERSHIP_COMPILER':str(ROOT/'scripts/cat_compile_v2.py')}


class FixedRunner(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed(self):
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        if not jar:self.skipTest('installed real JUnit Platform runner not supplied')
        for carrier,expr,good,alternate,bad in PROFILES:
            with self.subTest(carrier=carrier),tempfile.TemporaryDirectory() as td:
                root=Path(td);model,vectors=fixture(root,carrier,expr)
                b={'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'FixedTest','driver_class':'probe.Driver'}
                bp=root/'Binding.json';bp.write_text(json.dumps(b),encoding='utf-8')
                with self.assertRaises(c.Blocked):c.emit_junit(model,vectors,bp)
                b['semantic_value_transport']='cat-exact-values/v1';bp.write_text(json.dumps(b),encoding='utf-8')
                source=c.emit_junit(model,vectors,bp);self.assertEqual(source,c.emit_junit(model,vectors,bp));self.assertIn(c.result_membership_runtime_sha256(),source)
                package=root/'probe';package.mkdir();(package/'Generated.java').write_text(source,encoding='utf-8')
                (package/'Subject.java').write_text('package probe; import java.util.*; final class Subject { static Object good(){return '+good+';} static Object alternate(){return '+alternate+';} static Object wrong(){return '+bad+';} }',encoding='utf-8')
                (package/'Driver.java').write_text("""package probe;
import java.util.*;
public final class Driver {
    Map<String,Object> state;
    String mode=System.getenv("CAT_FIXED_MODE");
    public void prepare(Map<String,Object> s, Map<String,Object> i){
      if(mode.equals("drift"))s.put("state.q",new Object());
      state=new HashMap<>(s);
      if(!i.containsKey("input.q"))throw new IllegalStateException("input missing");
    }
    public Map<String,Object> observeState(){return state;}
    public Map<String,Object> trigger(String t,Map<String,Object> i){
      if(Boolean.TRUE.equals(i.get("input.enabled")))state.put("state.ready",true);
      state.put("state.q",mode.equals("wrong-state")?Subject.wrong():Subject.alternate());
      Map<String,Object> out=new HashMap<>();
      out.put("output.accepted",mode.equals("wrong-output")?Subject.wrong():mode.equals("transport")?new Object():mode.equals("alternate")?Subject.alternate():Subject.good());
      return out;
    }
}
""",encoding='utf-8')
                classes=root/'classes';classes.mkdir()
                build=subprocess.run(['javac','-encoding','UTF-8','-cp',jar,'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
                self.assertEqual(build.returncode,0,build.stderr)
                for mode in ('direct','alternate','wrong-output','wrong-state','drift','transport'):
                    with self.subTest(mode=mode):
                        report=root/('report-'+mode)
                        argv=['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests']
                        run=subprocess.run(argv,env={**runtime_env(),'CAT_FIXED_MODE':mode},capture_output=True,text=True,timeout=50)
                        expected=mode in ('direct','alternate')
                        self.assertEqual(run.returncode==0,expected,run.stdout+run.stderr)
                        if not expected:
                            reason='CAT result membership transport' if mode in ('drift','transport') else 'Observed state/output not in CAT allowed outcome set'
                            self.assertIn(reason,run.stdout+run.stderr)
                        from catlib import junit_evidence
                        actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[])
                        self.assertEqual(len(actual),2)
                        self.assertEqual(set(actual.values()),{'passed' if expected else 'error' if mode in ('drift','transport') else 'failed'})

    def test_actual_vitest_fixed_rational(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();m,v=fixture(root,'rational','rational(1,3)')
            b={'schema':c.D,'process':m['process'],'driver':'./driver'}
            bp=root/'Binding.json';bp.write_text(json.dumps(b),encoding='utf-8')
            with self.assertRaises(c.Blocked):c.emit_vitest(m,v,bp)
            b['semantic_value_transport']='cat-exact-values/v1';bp.write_text(json.dumps(b),encoding='utf-8')
            source=c.emit_vitest(m,v,bp);self.assertIn(c.result_membership_runtime_sha256(),source)
            test=root/'fixed.test.ts';test.write_text(source,encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text("""const mode=process.env.CAT_FIXED_MODE;
const q=(numerator:string,denominator='3')=>({$cat_value:'rational',numerator,denominator});
export function createDriver(){let state:Record<string,unknown>={};return {
  semanticValueTransport:'cat-exact-values/v1',
  async prepare(before:Record<string,unknown>){state=before;if(mode==='drift')(state['state.q'] as any).numerator='1';},
  async observeState(){return structuredClone(state);},
  async trigger(id:string,input:Record<string,unknown>){
    if((input['input.q'] as any).numerator!=='0')throw new Error('wrong input transport');
    if(input['input.enabled']===true)state['state.ready']=true;
    state['state.q']=mode==='wrong-state'?q('2'):q('1');
    return {'output.accepted':mode==='wrong-output'?q('2'):mode==='transport'?q('2','6'):q('1')};
  }
};}
""",encoding='utf-8')
            from catlib import junit_evidence
            for mode in ('direct','wrong-output','wrong-state','drift','transport'):
                report=root/'result.xml';run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_FIXED_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='direct',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report,[])
                self.assertEqual(len(actual),2)
                self.assertEqual(set(actual.values()),{'passed' if mode=='direct' else 'error' if mode=='transport' else 'failed'})



class ExactRunnerV2(unittest.TestCase):
    def test_codec_and_canonical_evaluator(self):
        from catlib import runner_value as wire
        for value in (0,1,1.0,-0.0,5e-324,1.7976931348623157e308,10**5000,
                      '🐈','\ud83d\udc08','\ud800',None,False,[],{},
                      {'🐈':[1,1.0], '\ud83d\udc08':{'$cat_presence':'undefined'}}):
            encoded=wire.encode(value)
            self.assertEqual(wire.encode(wire.decode(json.loads(json.dumps(encoded)))),encoded)
        for carrier,expected,actual,accepted in [
            ('real',1.0,1,False),('real',1.0,1.0,True),
            ('real',10**5000,10**5000,True),('real',10**5000,10**5000+1,False),
            ('string','🐈','\ud83d\udc08',False),('string','\ud800','\ud800',True),
            ('record<n:real,s:string>',{'n':1.0,'s':'🐈'},{'n':1.0,'s':'🐈'},True),
            ('record<n:real,s:string>',{'n':1.0,'s':'🐈'},{'n':1,'s':'🐈'},False),
            ('set<real>',[1,1.0],[1.0,1],True),('nullable<string>',None,'',False),
        ]:
            packet={'transport':wire.VERSION,'comparison':{'domain':wire.encode(typed.parse(carrier)),
                    'expected':wire.encode(expected)},'value':wire.encode(actual)}
            self.assertEqual(c.result_membership_request(json.dumps(packet),c.result_membership_runtime_sha256()),{'accepted':accepted})
        descriptor={'schema':c.RESULT_MEMBERSHIP,'carrier':{'type':'real'},'local':'local.r',
                    'predicate':{'literal':True},'context':{},'definitions':{}}
        for actual,accepted in [(1,True),(1.0,True),(10**5000,True),(False,False)]:
            packet={'transport':wire.VERSION,'relation':wire.encode(descriptor),'value':wire.encode(actual)}
            self.assertEqual(c.result_membership_request(json.dumps(packet),c.result_membership_runtime_sha256()),{'accepted':accepted})
        for bad in (['integer','01'],['integer','-0'],['binary64','7ff0000000000000'],
                    ['string',[0x110000]],['string',[True]],['record',[[[97],['null']],[[97],['null']]]],
                    ['null',0],['undefined'],['boolean',1]):
            packet={'transport':wire.VERSION,'relation':wire.encode(descriptor),'value':bad}
            run=subprocess.run([sys.executable,str(ROOT/'scripts/cat_compile_v2.py'),'result-membership','--runtime-sha256',c.result_membership_runtime_sha256()],input=json.dumps(packet),text=True,capture_output=True)
            self.assertEqual(run.returncode,2,run.stderr);self.assertEqual(run.stdout,'')

    def generate(self,root,framework,relational):
        if relational:
            from test_result_membership_junit import fixture as relation_fixture
            model,vectors=relation_fixture(root,'string','local.r != "🐈"','""')
        else:
            model,vectors=fixture(root,'record<n:real,s:string>','{"n":1.0,"s":"🐈"}')
        binding={'schema':c.D,'process':model['process'],'driver':'./driver'} if framework=='vitest' else {
            'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'ExactTest','driver_class':'probe.Driver'}
        binding['semantic_value_transport']='cat-exact-values/v2';path=root/'Binding.json';path.write_text(json.dumps(binding),encoding='utf-8')
        emit=c.emit_vitest if framework=='vitest' else c.emit_junit
        source=emit(model,vectors,path);self.assertEqual(source,emit(model,vectors,path));self.assertIn(c.result_membership_runtime_sha256(),source)
        return source

    def test_generation_both_renderers(self):
        for framework in ('vitest','junit'):
            for relational in (False,True):
                with tempfile.TemporaryDirectory() as td:
                    self.generate(Path(td),framework,relational)

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed_and_relations_v2(self):
        import re
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        for relational in (False,True):
            with self.subTest(relational=relational),tempfile.TemporaryDirectory() as td:
                root=Path(td);source=self.generate(root,'junit',relational)
                package=root/'probe';package.mkdir();(package/'Generated.java').write_text(source,encoding='utf-8')
                name=re.search(r'final class (\w+)',source).group(1)
                body='''package probe;
import java.util.*;
public final class Driver {
    Map<String,Object> state;
    static Object string(int... points){List<Integer> p=new ArrayList<>();for(int x:points)p.add(x);return List.of("string",p);}
    public void prepare(Map<String,Object> s, Map<String,Object> i){state=new HashMap<>(s);}
    public Map<String,Object> observeState(){return new HashMap<>(state);}
    public Map<String,Object> trigger(String t,Map<String,Object> i){
        String mode=System.getenv("CAT_EXACT_MODE");
        if(List.of("boolean",true).equals(i.get("input.enabled")))state.put("state.ready",List.of("boolean",true));
        Object out;
        if(RELATIONAL){
            out=mode.equals("wrong")?string(128008):mode.equals("transport")?List.of("string",List.of(-1)):mode.equals("alternate")?string(0xd83d,0xdc08):string(65);
        } else {
            Object n=mode.equals("wrong")?List.of("integer","1"):List.of("binary64","3ff0000000000000");
            out=List.of("record",List.of(List.of(List.of(115),string(128008)),List.of(List.of(110),n)));
            state.put("state.q",out);
            if(mode.equals("transport"))out=List.of("binary64","oops");
        }
        return Map.of("output.accepted",out);
    }
}
'''.replace('RELATIONAL',str(relational).lower())
                (package/'Driver.java').write_text(body,encoding='utf-8')
                if not jar:
                    # Direct generated-method execution; no claim of a JUnit Platform run.
                    api=root/'org/junit/jupiter/api';api.mkdir(parents=True)
                    (api/'Test.java').write_text('package org.junit.jupiter.api; public @interface Test {}')
                    (api/'DisplayName.java').write_text('package org.junit.jupiter.api; public @interface DisplayName {String value();}')
                    (api/'Assertions.java').write_text('package org.junit.jupiter.api; public final class Assertions { public static void assertTrue(boolean v,String m){if(!v)throw new AssertionError(m);} public static void assertEquals(Object e,Object a,String m){if(!java.util.Objects.equals(e,a))throw new AssertionError(m);} }')
                    (package/'Runner.java').write_text('package probe; public class Runner { public static void main(String[] args) throws Exception {new '+name+'().catCase0001();new '+name+'().catCase0002();}}')
                classes=root/'classes';classes.mkdir()
                build=subprocess.run(['javac','-encoding','UTF-8',*(['-cp',jar] if jar else []),'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
                self.assertEqual(build.returncode,0,build.stderr)
                for mode in ('good','alternate','wrong','transport'):
                    report=root/('report-'+mode)
                    argv=['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'] if jar else ['java','-cp',str(classes),'probe.Runner']
                    run=subprocess.run(argv,env={**runtime_env(),'CAT_EXACT_MODE':mode},capture_output=True,text=True,timeout=60)
                    self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                    if mode=='transport':self.assertIn('CAT result membership transport',run.stdout+run.stderr)
                    if jar:
                        from catlib import junit_evidence
                        actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[])
                        self.assertEqual(set(actual.values()),{'passed' if mode in ('good','alternate') else 'error' if mode=='transport' else 'failed'})

    def test_actual_vitest_fixed_and_relations_v2(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        for relational in (False,True):
            with self.subTest(relational=relational),tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve();test=root/'exact.test.ts';test.write_text(self.generate(root,'vitest',relational),encoding='utf-8')
                (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
                (root/'driver.ts').write_text('''const string=(...points:number[])=>['string',points];
export function createDriver(){let state:Record<string,unknown>={};const mode=process.env.CAT_EXACT_MODE;return {
    semanticValueTransport:'cat-exact-values/v2',
    async prepare(before:Record<string,unknown>){state=before;},
    async observeState(){return structuredClone(state);},
    async trigger(id:string,input:Record<string,unknown>){
        if(JSON.stringify(input['input.enabled'])==='["boolean",true]')state['state.ready']=['boolean',true];
        let out:unknown;
        if(RELATIONAL)out=mode==='wrong'?string(128008):mode==='transport'?string(-1):mode==='alternate'?string(0xd83d,0xdc08):string(65);
        else {out=['record',[[[115],string(128008)],[[110],mode==='wrong'?['integer','1']:['binary64','3ff0000000000000']]]];state['state.q']=out;if(mode==='transport')out=['binary64','oops'];}
        return {'output.accepted':out};
    }
};}
'''.replace('RELATIONAL',str(relational).lower()),encoding='utf-8')
                from catlib import junit_evidence
                for mode in ('good','alternate','wrong','transport'):
                    report=root/'result.xml';run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_EXACT_MODE':mode},capture_output=True,text=True,timeout=60)
                    self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                    actual,_=junit_evidence.report(report,[])
                    self.assertEqual(set(actual.values()),{'passed' if mode in ('good','alternate') else 'error' if mode=='transport' else 'failed'})



class ActionExecutionV2(unittest.TestCase):
    def generate(self,root,framework,framed=False):
        import cat_model_conformance as independent
        import cat_flow
        if framed:
            from test_explicit_output_frames import fixture as frame_fixture
            p,pi,tce=frame_fixture(root)
            p.write_text(p.read_text(encoding='utf-8').replace('## Triggers','| action.effect | demo.target | string |\n## Triggers'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.value = true`','output.value = true; action.effect = result_where("string", "r", local.r != "forbidden", "ok")`'),encoding='utf-8')
        else:
            from test_action_result_relations import ActionResultRelations
            p,pi,tce=ActionResultRelations().build(root,'string','result_where("string", "r", local.r != "forbidden", "ok")')
            pi.write_text(pi.read_text(encoding='utf-8').replace('| output.accepted | send',
                '| input.maybe | receive | nullable<integer> | optional |\n| input.omit | receive | boolean | absent |\n| input.undef | receive | boolean | undefined |\n| output.accepted | send'),encoding='utf-8')
        model=c.load(p,pi,tce);self.assertEqual(model['status'],'confirmed')
        vectors=c.selection_vectors(model)
        for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
            file=root/name;file.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,file)['status'],'passed')
        w={'id':'demo.action','scope':{'process_ids':[model['process']]},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_draft':False}}
        wp=root/'Work.json';wp.write_text(json.dumps(w),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,w,'process-closure')['status'],'passed')
        if not framed:
            # A further legal concrete vector distinguishes null from absence.
            from copy import deepcopy
            vector=deepcopy(vectors['cases'][0]);vector['id']+='.present-null';vector['input']['input.maybe']=None;vectors['cases'].append(vector)
            projected=c.exact_runner_cases(model,vectors,c.expand_cases(model,vectors))
            self.assertNotIn('input.maybe',projected[0]['input']);self.assertNotIn('input.omit',projected[-1]['input'])
            self.assertEqual(projected[-1]['input']['input.maybe'],['null']);self.assertEqual(projected[-1]['input']['input.undef'],['undefined'])
        binding={'schema':c.D,'process':model['process'],'driver':'./driver'} if framework=='vitest' else {
            'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'ActionTest','driver_class':'probe.Driver'}
        if framed:binding['output_operation_transport']='js-driver-provides/v1' if framework=='vitest' else 'java-driver-provides/v1'
        binding.update(semantic_value_transport='cat-exact-values/v2',action_transport='cat-driver-actions/v1')
        path=root/'Binding.json';path.write_text(json.dumps(binding),encoding='utf-8')
        source=(c.emit_vitest if framework=='vitest' else c.emit_junit)(model,vectors,path)
        self.assertIn('triggerExecuted',source)
        self.assertNotIn('driver.trigger(',source)
        if framed:self.assertIn('flattenProvidedOperations',source)
        return source

    def test_source_action_presence_and_frames(self):
        for framework in ('vitest','junit'):
            for framed in (False,True):
                with tempfile.TemporaryDirectory() as td:self.generate(Path(td),framework,framed)

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed_action_v2(self):
        import re
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);source=self.generate(root,'junit');package=root/'probe';package.mkdir();(package/'Generated.java').write_text(source,encoding='utf-8')
            name=re.search(r'final class (\w+)',source).group(1)
            (package/'Driver.java').write_text('''package probe;
import java.util.*;
public final class Driver {
    Map<String,Object> state;
    private final Sink sink=new Sink();
    static Object text(String s){return List.of("string",s.codePoints().boxed().toList());}
    static final class Sink {final List<Map<String,Object>> receipts=new ArrayList<>();
        void deliver(String target,String value){receipts.add(Map.of("id","action.effect","target",target,"value",text(value)));}}
    public void prepare(Map<String,Object> s, Map<String,Object> i){
        if(i.containsKey("input.omit")||!List.of("undefined").equals(i.get("input.undef"))||i.containsKey("input.maybe")&&!List.of("null").equals(i.get("input.maybe")))throw new IllegalStateException("CAT result membership transport: input Presence lost");
        state=new HashMap<>(s);
    }
    public Map<String,Object> observeState(){return new HashMap<>(state);}
    public Map<String,Object> triggerExecuted(List<String> operations,String trigger,Map<String,Object> i){
        String mode=System.getenv("CAT_EXACT_MODE");boolean enabled=List.of("boolean",true).equals(i.get("input.enabled"));
        if(enabled){state.put("state.ready",List.of("boolean",true));
            if(!mode.equals("missing"))sink.deliver(mode.equals("target")?"other.target":"demo.target",mode.equals("wrong")?"forbidden":mode.equals("alternate")?"different":"ok");
            if(mode.equals("duplicate"))sink.deliver("demo.target","ok");
            if(mode.equals("transport"))sink.receipts.add(Map.of("id","action.effect"));
        }else if(mode.equals("unexpected"))sink.deliver("demo.target","ok");
        return Map.of("observations",Map.of(),"output",Map.of("output.accepted",List.of("boolean",enabled)),"actions",sink.receipts);
    }
}
''',encoding='utf-8')
            if not jar:
                api=root/'org/junit/jupiter/api';api.mkdir(parents=True)
                (api/'Test.java').write_text('package org.junit.jupiter.api; public @interface Test {}')
                (api/'DisplayName.java').write_text('package org.junit.jupiter.api; public @interface DisplayName {String value();}')
                (api/'Assertions.java').write_text('package org.junit.jupiter.api; public final class Assertions { public static void assertTrue(boolean v,String m){if(!v)throw new AssertionError(m);} public static void assertEquals(Object e,Object a,String m){if(!java.util.Objects.equals(e,a))throw new AssertionError(m);} }')
                (package/'Runner.java').write_text('package probe; public class Runner { public static void main(String[] args) throws Exception {'+''.join('new '+name+'().catCase'+str(i).zfill(4)+'();' for i in range(1,4))+'}}')
            classes=root/'classes';classes.mkdir()
            build=subprocess.run(['javac','-encoding','UTF-8',*(['-cp',jar] if jar else []),'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True);self.assertEqual(build.returncode,0,build.stderr)
            for mode in ('good','alternate','wrong','missing','target','duplicate','unexpected','transport'):
                report=root/('report-'+mode);argv=['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'] if jar else ['java','-cp',str(classes),'probe.Runner']
                run=subprocess.run(argv,env={**runtime_env(),'CAT_EXACT_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                if mode=='transport':self.assertIn('CAT result membership transport',run.stdout+run.stderr)
                if jar:
                    from catlib import junit_evidence
                    actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[])
                    self.assertEqual(len(actual),3)
                    self.assertEqual(set(actual.values()),{'passed'} if mode in ('good','alternate') else {'passed','error' if mode=='transport' else 'failed'})

    def test_actual_vitest_fixed_action_v2(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();test=root/'action.test.ts';test.write_text(self.generate(root,'vitest'),encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text('''class Sink {receipts: Record<string,unknown>[]=[];deliver(target:string,value:string){this.receipts.push({id:'action.effect',target,value:['string',Array.from(value).map(x=>x.codePointAt(0))]});}}
export function createDriver(){let state:Record<string,unknown>={};const mode=process.env.CAT_EXACT_MODE,sink=new Sink();return {
    semanticValueTransport:'cat-exact-values/v2',actionTransport:'cat-driver-actions/v1',
    async prepare(before:Record<string,unknown>,input:Record<string,unknown>){
        if(Object.hasOwn(input,'input.omit')||JSON.stringify(input['input.undef'])!=='["undefined"]'||Object.hasOwn(input,'input.maybe')&&JSON.stringify(input['input.maybe'])!=='["null"]')throw new Error('CAT result membership transport: input Presence lost');
        state=before;},
    async observeState(){return structuredClone(state);},
    async triggerExecuted(operations:string[],trigger:string,input:Record<string,unknown>){
        const enabled=JSON.stringify(input['input.enabled'])==='["boolean",true]';
        if(enabled){state['state.ready']=['boolean',true];if(mode!=='missing')sink.deliver(mode==='target'?'other.target':'demo.target',mode==='wrong'?'forbidden':mode==='alternate'?'different':'ok');if(mode==='duplicate')sink.deliver('demo.target','ok');if(mode==='transport')sink.receipts.push({id:'action.effect'});}
        else if(mode==='unexpected')sink.deliver('demo.target','ok');
        return {observations:{},output:{'output.accepted':['boolean',enabled]},actions:sink.receipts};
    }
};}
''',encoding='utf-8')
            from catlib import junit_evidence
            for mode in ('good','alternate','wrong','missing','target','duplicate','unexpected','transport'):
                report=root/'result.xml';run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_EXACT_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                actual,_=junit_evidence.report(report,[]);self.assertEqual(len(actual),3)
                self.assertEqual(set(actual.values()),{'passed'} if mode in ('good','alternate') else {'passed','error' if mode=='transport' else 'failed'})


def observation_drivers(scenario):
    from test_observed_transport import JS_OBS_SUBJECT, JS_DRIVER, JAVA_OBS_DRIVER
    if scenario=='choice':
        return JS_DRIVER,JS_OBS_SUBJECT,JAVA_OBS_DRIVER
    # Read the provider in the same invocation as the result. Only the
    # preparation value is provided by the test, never a comparison class.
    subject=JS_OBS_SUBJECT.replace('non-boolean','non-string').replace("typeof actual!=='boolean'","typeof actual!=='string'").replace(
        '?!actual:actual',"?actual==='empty':actual!=='empty'")
    js=JS_DRIVER.replace("const configured=values['observation.received'];", """const mode=process.env.CAT_OBS_MODE;
      const configured=decode(values['observation.received']);""").replace(
        "process.env.CAT_OBS_MODE==='wrong-observation'?!configured:configured",
        "configured!=='a'?configured:mode==='wrong-observation'?'empty':mode==='invalid'?'unknown':mode==='direct'?'a':'b'").replace(
        'reads[id]=JSON.parse(body)','reads[id]=encode(JSON.parse(body))')
    java=JAVA_OBS_DRIVER.replace('boolean environment, called','boolean called; private String environment').replace(
        '(Boolean)values.get("observation.received")','decode(values.get("observation.received"))').replace(
        'boolean actual = mode.equals("wrong-observation") ? !environment : environment;',
        '''String actual = !environment.equals("a") ? environment : switch(mode) {
            case "wrong-observation" -> "empty"; case "invalid" -> "unknown"; case "direct" -> "a"; default -> "b";
        };
        boolean answer = mode.equals("wrong-output") == actual.equals("empty");''').replace(
        'received",actual','received",encode(actual)').replace('mode.equals("wrong-output") ? !actual : actual','encode(answer)')
    if scenario=='echo':
        subject=subject.replace("return mode==='wrong-output'?actual==='empty':actual!=='empty';",
            "return mode==='swap' && actual==='a'?'b':actual;")
        js=js.replace("mode==='direct'?'a'", "mode==='direct'||mode==='swap'?'a'")
        java=java.replace('case "direct"','case "direct","swap"').replace('encode(answer)',
            'encode(mode.equals("swap") && actual.equals("a")?"b":actual)')
    if scenario!='actions':
        js+='\nfunction encode(x:unknown){return x;} function decode(x:unknown){return x;}\n'
        java=java.replace('private Map<String,Object> state;', '''private Map<String,Object> state;
    private String decode(Object x){ return (String)x; }
    private Object encode(Object x){ return x; }''')
        return js,subject,java
    js+='''\nfunction encode(x:any){return typeof x==='boolean'?['boolean',x]:['string',Array.from(x as string,c=>c.codePointAt(0))];}
function decode(x:any){return String.fromCodePoint(...x[1]);}\n'''
    js=js.replace('observationTransport:',"semanticValueTransport:'cat-exact-values/v2',actionTransport:'cat-driver-actions/v1',observationTransport:").replace(
        'triggerObserved','triggerExecuted').replace("'output.answer':actual}","""'output.answer':encode(actual)},
        actions:actual?[{id:'action.effect',target:process.env.CAT_OBS_MODE==='target'?'other':'demo.target',value:encode(true)}]:[]""")
    java=java.replace('private Map<String,Object> state;', '''private Map<String,Object> state;
    private String decode(Object x){StringBuilder out=new StringBuilder(); for(Object n:(List<?>)((List<?>)x).get(1))out.appendCodePoint(((Number)n).intValue());return out.toString();}
    private Object encode(Object x){return x instanceof Boolean ? List.of("boolean",x):List.of("string",((String)x).codePoints().boxed().toList());}''').replace(
        'triggerObserved','triggerExecuted').replace('"observations",observed,','''"observations",observed,"actions",answer?List.of(Map.of("id","action.effect","target",mode.equals("target")?"other":"demo.target","value",encode(true))):List.of(),''')
    return js,subject,java


class ObservationChoices(unittest.TestCase):
    def test_actual_vitest_fixed_observation_choices(self):
        self.check_observations('CAT_SYNC_VITEST_ENTRY')

    def test_generated_java_fixed_observation_choices(self):
        self.check_observations('CAT_SYNC_JUNIT_JAR')

    def check_observations(self, key):
        from test_observed_transport import enum_source, source, OBS, bindings, render
        from catlib import junit_evidence
        runner=os.getenv(key)
        if not runner:self.skipTest('requires '+key)
        js=key=='CAT_SYNC_VITEST_ENTRY'
        for scenario in ('basic','actions','echo','choice'):
            with self.subTest(runner=key,scenario=scenario),tempfile.TemporaryDirectory() as td:
                root=Path(td);actions=scenario=='actions'
                if scenario=='choice':p,pi,t,r=source(root,OBS,'nondeterministic')
                elif scenario=='basic':
                    # Exercise the last value across multiple Java data builders.
                    names=['empty','a',*(f'a{i}' for i in range(64)),'b']
                    p,pi,t,r=enum_source(root,','.join(names))
                else:p,pi,t,r=enum_source(root,actions=actions,echo=scenario=='echo')
                model=c.load(p,pi,t,domain_specs=[r]);vectors=c.selection_vectors(model)
                binding=bindings(model)[0 if js else 1]
                binding['observation_transport']=('js' if js else 'java')+'-driver-observed/v1'
                if actions:binding.update(action_transport='cat-driver-actions/v1',semantic_value_transport='cat-exact-values/v2')
                driver,subject,java=observation_drivers(scenario)
                report=root/('report.xml' if js else 'TEST-junit-jupiter.xml')
                if js:
                    (root/'node_modules').symlink_to(Path(runner).resolve().parent.parent,target_is_directory=True)
                    (root/'driver.ts').write_text(driver,encoding='utf8')
                    (root/'subject.ts').write_text(subject,encoding='utf8')
                    cmd=['node',runner,'run','generated.test.ts','--reporter=junit','--outputFile='+str(report)]
                else:
                    (root/'ProbeDriver.java').write_text(java,encoding='utf8')
                    cmd=['java','-jar',runner,'execute','--class-path',td,'--scan-class-path','--reports-dir',td,'--fail-if-no-tests']
                for fixed in ((False,True) if scenario in ('basic','actions') else (False,)):
                    if fixed:vectors.pop('selection_rule')
                    code=render(root,model,vectors,binding,c.emit_vitest if js else c.emit_junit)
                    path=root/('generated.test.ts' if js else 'Generated.java')
                    path.write_text(code,encoding='utf8')
                    if not js:
                        subprocess.run(['javac','-encoding','UTF-8','-cp',runner,'-d',td,str(path),str(root/'ProbeDriver.java')],check=True)
                    modes={'alternate':['error','passed']} if fixed else {
                        'direct':['passed']*2,'alternate':['passed']*2,'wrong-observation':['error','passed'],
                        'wrong-output':['failed']*2,'invalid':['error','passed'],'missing':['error']*2,'extra':['error']*2}
                    if actions and not fixed:modes['target']=['failed','passed']
                    if scenario=='echo':
                        modes={'direct':['passed']*2,'swap':['failed','passed'],'alternate':['error','passed']}
                    if scenario=='choice':
                        modes={m:['passed'] for m in ('direct','wrong-output','wrong-observation')}
                    for mode,want in modes.items():
                        with self.subTest(mode=mode,fixed=fixed):
                            report.unlink(missing_ok=True)
                            run=subprocess.run(cmd,cwd=root,env={**runtime_env(),'CAT_OBS_MODE':mode},capture_output=True,text=True,timeout=60)
                            self.assertTrue(report.is_file(),run.stdout+run.stderr)
                            outcomes,_=junit_evidence.report(report,[])
                            self.assertCountEqual(outcomes.values(),want,(outcomes,run.stdout[-1000:],run.stderr[-500:]))
                            self.assertEqual(run.returncode==0,set(want)=={'passed'})


class CombinedExecutionV2(unittest.TestCase):
    """Existing observation, operation-frame, Presence and action contracts compose."""
    MODES=('good','alternate','wrong-action','missing-action','wrong-target','extra-action',
           'wrong-owner','missing-output','wrong-observation','wrong-state','inactive-output')

    def generate(self, root, framework):
        from test_multi_owner_output_presence import build, run_gate
        from cat_model_conformance import validate
        p,pis,tce,rule=build(root,'positive')
        origin={'trigger':'first','pi':'probe.presence.pi','operation':'request_first',
                'peer':'probe.caller','cut':'trigger-entry','source':'synthetic.received-result'}
        scope={**{k:origin[k] for k in ('trigger','pi','operation','peer')},'when':'true',
               'fields':['state.anchor'],'observations':['observation.received'],
               'relation':'after.state.anchor == observation.received'}
        p.write_text(p.read_text(encoding='utf8').replace(
            '| ID | Source | Domain |\n| --- | --- | --- |',
            '| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n'
            '| observation.received | same-execution-observation '+json.dumps(origin,separators=(',',':'))+' | boolean | first |').replace(
            '## Triggers','| action.effect | demo.target | string |\n## Triggers'),encoding='utf8')
        body=tce.read_text(encoding='utf8').replace('output.answer = true; output.notice = false',
            'state.anchor = observation.received; output.answer = observation.received; '
            'output.notice = not observation.received; action.effect = result_where("string", "r", local.r != "forbidden", "ok")')
        first=next(line for line in body.splitlines() if line.startswith('| first.reply |'))
        tce.write_text(body.replace(first,first.replace('first.reply','first.false').replace('`true`','`not observation.received`')+'\n'+
            first.replace('first.reply','first.true').replace('`true`','`observation.received`')),encoding='utf8')
        rule.write_text(rule.read_text(encoding='utf8')+'| relation.rule | observed-transition-relation '+
            json.dumps(scope,separators=(',',':'))+' | @cat:observed-transition-relation/v1 | cat:intrinsic-model/v1 |\n',encoding='utf8')
        model=c.load(p,pis,tce,domain_specs=[rule]);self.assertEqual(model['status'],'confirmed')
        gate=run_gate(root);self.assertEqual(gate.returncode,0,gate.stderr);self.assertEqual(json.loads(gate.stdout)['status'],'passed')
        for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
            path=root/name;path.write_text(body,encoding='utf8');self.assertEqual(validate(p,pis,tce,path,domain_specs=[rule])['status'],'passed')
        vectors=c.selection_vectors(model)
        self.assertEqual({x['observations']['observation.received'] for x in vectors['cases'] if x['trigger']=='first'},{False,True})
        self.assertEqual(len(vectors['cases']),3)
        mb=json.dumps(model).encode();vb=json.dumps(vectors).encode()
        c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
        binding={'schema':c.D,'process':model['process'],'driver':'./driver'} if framework=='vitest' else {
            'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe',
            'test_class':'CombinedTest','driver_class':'probe.Driver'}
        prefix='js' if framework=='vitest' else 'java'
        binding.update(semantic_value_transport='cat-exact-values/v2',action_transport='cat-driver-actions/v1',
                       observation_transport=prefix+'-driver-observed/v1',output_operation_transport=prefix+'-driver-provides/v1')
        bp=root/'Binding.json';bp.write_text(json.dumps(binding),encoding='utf8')
        return (c.emit_vitest if framework=='vitest' else c.emit_junit)(model,vectors,bp)

    def test_combined_source_generation(self):
        for framework in ('junit','vitest'):
            with self.subTest(framework=framework),tempfile.TemporaryDirectory() as td:
                self.assertIn('triggerExecuted',self.generate(Path(td),framework))

    def check_receipt(self, report, mode):
        from catlib import junit_evidence
        actual,_=junit_evidence.report(report,[])
        self.assertEqual(len(actual),3)
        expected=0 if mode in ('good','alternate') else 1 if mode=='inactive-output' else 2
        self.assertEqual(list(actual.values()).count('error' if mode=='wrong-observation' else 'failed'),expected,actual)
        self.assertEqual(list(actual.values()).count('passed'),3-expected,actual)

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed_combined_execution_v2(self):
        import re
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);source=self.generate(root,'junit');package=root/'probe';package.mkdir()
            (package/'Generated.java').write_text(source,encoding='utf8');name=re.search(r'final class (\w+)',source).group(1)
            (package/'Driver.java').write_text('''package probe;
import java.util.*;
public class Driver {
    static List<Object> bool(boolean v){return List.of("boolean",v);}
    static Object text(String v){return List.of("string",v.codePoints().boxed().toList());}
    static final class Provider {boolean value; boolean read(){return value;}}
    static final class Sink {final List<Map<String,Object>> deliveries=new ArrayList<>();
        void deliver(String target,String value){deliveries.add(Map.of("id","action.effect","target",target,"value",text(value)));}}
    final Provider provider=new Provider();final Sink sink=new Sink();boolean anchor,called;
    public void prepare(Map<String,Object> s,Map<String,Object> i){anchor=bool(true).equals(s.get("state.anchor"));}
    public void prepareObservations(Map<String,Object> scope,Map<String,Object> v){provider.value=bool(true).equals(v.get("observation.received"));}
    public Map<String,Object> observeState(){return Map.of("state.anchor",bool(anchor));}
    public Map<String,Object> triggerExecuted(List<String> operations,String trigger,Map<String,Object> input){
        if(called)throw new IllegalStateException("executed twice");called=true;
        String mode=System.getenv("CAT_COMBINED_MODE");
        if(trigger.equals("second"))return Map.of("output",Map.of("reply_second",mode.equals("inactive-output")?Map.of("output.answer",bool(false)):Map.of()),"observations",Map.of(),"actions",List.of());
        boolean value=provider.read();anchor=mode.equals("wrong-state")?!value:value;
        if(!mode.equals("missing-action"))sink.deliver(mode.equals("wrong-target")?"other.target":"demo.target",mode.equals("wrong-action")?"forbidden":mode.equals("alternate")?"another":"ok");
        if(mode.equals("extra-action"))sink.deliver("demo.target","ok");
        Map<String,Object> output=new HashMap<>();
        output.put("reply_first",Map.of(mode.equals("wrong-owner")?"output.notice":"output.answer",bool(value)));
        if(!mode.equals("missing-output"))output.put("publish",Map.of("output.notice",bool(!value)));
        return Map.of("output",output,"observations",Map.of("observation.received",bool(mode.equals("wrong-observation")?!value:value)),"actions",sink.deliveries);
    }
}
''',encoding='utf8')
            if not jar:
                api=root/'org/junit/jupiter/api';api.mkdir(parents=True)
                (api/'Test.java').write_text('package org.junit.jupiter.api; public @interface Test {}')
                (api/'DisplayName.java').write_text('package org.junit.jupiter.api; public @interface DisplayName {String value();}')
                (api/'Assertions.java').write_text('package org.junit.jupiter.api; public final class Assertions { public static void assertTrue(boolean v,String m){if(!v)throw new AssertionError(m);} public static void assertEquals(Object e,Object a,String m){if(!java.util.Objects.equals(e,a))throw new AssertionError(m);} }')
                (package/'Runner.java').write_text('package probe; public class Runner { public static void main(String[] args) throws Exception {'+
                    ''.join('try {new '+name+'().catCase'+str(i).zfill(4)+'();System.out.println("passed");} catch(AssertionError e){System.out.println("failed");}' for i in range(1,4))+'}}')
            classes=root/'classes';classes.mkdir()
            build=subprocess.run(['javac','-encoding','UTF-8',*(['-cp',jar] if jar else []),'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            for mode in self.MODES:
                with self.subTest(mode=mode):
                    report=root/('report-'+mode);argv=['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'] if jar else ['java','-cp',str(classes),'probe.Runner']
                    run=subprocess.run(argv,env={**runtime_env(),'CAT_COMBINED_MODE':mode},capture_output=True,text=True,timeout=60)
                    if jar:
                        self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                        self.check_receipt(report/'TEST-junit-jupiter.xml',mode)
                    else:
                        self.assertEqual(run.returncode,0,run.stderr)
                        self.assertEqual(run.stdout.splitlines(),['passed']*3 if mode in ('good','alternate') else ['passed','passed','failed'] if mode=='inactive-output' else ['failed','failed','passed'],run.stdout)

    def test_actual_vitest_fixed_combined_execution_v2(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();test=root/'combined.test.ts';test.write_text(self.generate(root,'vitest'),encoding='utf8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text('''const bool=(v:boolean)=>['boolean',v];
const text=(v:string)=>['string',Array.from(v,x=>x.codePointAt(0))];
class Provider {value=false;read(){return this.value;}}
class Sink {deliveries: Record<string,unknown>[]=[];deliver(target:string,value:string){this.deliveries.push({id:'action.effect',target,value:text(value)});}}
export function createDriver(){const provider=new Provider(),sink=new Sink(),mode=process.env.CAT_COMBINED_MODE;let anchor=false,called=false;return {
    semanticValueTransport:'cat-exact-values/v2',actionTransport:'cat-driver-actions/v1',
    observationTransport:'js-driver-observed/v1',outputOperationTransport:'js-driver-provides/v1',
    async prepare(s:Record<string,unknown>,i:Record<string,unknown>){anchor=JSON.stringify(s['state.anchor'])==='["boolean",true]';},
    async prepareObservations(scope:Record<string,unknown>,v:Record<string,unknown>){provider.value=JSON.stringify(v['observation.received'])==='["boolean",true]';},
    async observeState(){return {'state.anchor':bool(anchor)};},
    async triggerExecuted(operations:string[],trigger:string,input:Record<string,unknown>){
        if(called)throw new Error('executed twice');called=true;
        if(trigger==='second')return {output:{reply_second:mode==='inactive-output'?{'output.answer':bool(false)}:{}},observations:{},actions:[]};
        const value=provider.read();anchor=mode==='wrong-state'?!value:value;
        if(mode!=='missing-action')sink.deliver(mode==='wrong-target'?'other.target':'demo.target',mode==='wrong-action'?'forbidden':mode==='alternate'?'another':'ok');
        if(mode==='extra-action')sink.deliver('demo.target','ok');
        const output:Record<string,unknown>={reply_first:{[mode==='wrong-owner'?'output.notice':'output.answer']:bool(value)}};
        if(mode!=='missing-output')output.publish={'output.notice':bool(!value)};
        return {output,observations:{'observation.received':bool(mode==='wrong-observation'?!value:value)},actions:sink.deliveries};
    }
};}
''',encoding='utf8')
            for mode in self.MODES:
                with self.subTest(mode=mode):
                    report=root/'result.xml';report.unlink(missing_ok=True)
                    run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_COMBINED_MODE':mode},capture_output=True,text=True,timeout=60)
                    self.assertEqual(run.returncode==0,mode in ('good','alternate'),run.stdout+run.stderr)
                    self.check_receipt(report,mode)



# Source-equivalent boundary shapes. All values and rule names are synthetic;
# no product-specific implementation or approval is introduced by this test.
class Utf16TransformAcceptance(unittest.TestCase):
    UNITS = [9,10,11,12,13,32,160,5760,*range(8192,8203),8232,8233,8239,8287,12288,65279]
    RAW = ' '+('a'*98)+'😀'+' '
    CUT = ' '+('a'*98)+'\ud83d'

    def source_case(self, root, value, expression, carrier, expected):
        from test_typed_semantic_rule import TypedSemanticRule
        from catlib import decimal_integer
        import cat_flow
        import cat_model_conformance as independent
        literal=json.dumps(value,ensure_ascii=False).encode('utf-8','backslashreplace').decode('utf-8')
        p,pi,tce,rule=TypedSemanticRule().source(root,'string','x: string','x == '+literal,'Predicate(input.value)')
        pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+carrier),encoding='utf-8')
        fallback='""' if carrier=='string' else '0'
        tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = Value(input.value)').replace('output.accepted = false','output.accepted = '+fallback),encoding='utf-8')
        rule.write_text(rule.read_text(encoding='utf-8')+'| Value | x: string | '+chr(96)+expression+chr(96)+' | '+carrier+' |\n',encoding='utf-8')
        model=c.load(p,pi,tce,rule,allow_partial=False)
        self.assertEqual(model['status'],'confirmed')
        self.assertEqual(model['coverage_claim'],'closed')
        self.assertFalse(model['unverified_effect_ids'])
        work={'id':'demo.utf16','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
        wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
        self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
        for name in ('Model.json','Model.md'):
            dest=root/name;c.write(dest,c._model_content(model,dest),False)
            self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')
        vectors=c.selection_vectors(model)
        mb=(root/'Model.json').read_bytes()
        vb=decimal_integer.dumps(vectors,ensure_ascii=False).encode('utf-8')
        self.assertEqual(decimal_integer.loads(vb.decode('utf-8')),vectors)
        c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
        cases=c.expand_cases(model,vectors)
        matching=[case for case in cases if case['input']['input.value']==value]
        self.assertEqual(len(matching),1)
        self.assertEqual(matching[0]['allowed'][0]['output']['output.accepted'],expected)
        return model,vectors

    def test_source_model_vector_queue_preserve_value_and_unit(self):
        units=json.dumps(self.UNITS)
        trim=f'utf16_trim(x,{units},{units})'
        cases=[
            (self.RAW,'utf16_prefix(x,100)','string',self.CUT),
            ('\ufeff  ... a b \u3000',f'utf16_trim(utf16_trim({trim},[46],[]),{units},{units})','string','a b'),
            ('\u00a0'+'😀'*100+'\u3000',f'length({trim})','integer[0..]',100),
            ('\u00a0'+'😀'*100+'\u3000',f'utf16_length({trim})','integer[0..]',200),
            (' \ttext/plain\u00a0\t ','utf16_trim(x,[32,9],[32,9])','string','text/plain\u00a0'),
            ('😀'*999+'a ','utf16_length(x)','integer[0..]',2000),
            ('😀'*999+'a  ','utf16_length(x)','integer[0..]',2001),
        ]
        for value,expression,carrier,expected in cases:
            with self.subTest(expression=expression,expected=repr(expected)),tempfile.TemporaryDirectory() as td:
                self.source_case(Path(td),value,expression,carrier,expected)

    def test_actual_vitest_fixed_utf16_transform(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            model,vectors=self.source_case(root,self.RAW,'utf16_prefix(x,100)','string',self.CUT)
            binding=root/'Binding.json'
            binding.write_text(json.dumps({'schema':c.D,'process':model['process'],'driver':'./driver','semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
            test=root/'utf16.test.ts';test.write_text(c.emit_vitest(model,vectors,binding),encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text("""const sample=' '+'a'.repeat(98)+'😀'+' ';
export function createDriver(){let state:Record<string,unknown>={};return {
semanticValueTransport:'cat-exact-values/v2',
async prepare(s:Record<string,unknown>){state=structuredClone(s);},
async observeState(){return structuredClone(state);},
async trigger(_t:string,i:Record<string,any>){
  const x=String.fromCodePoint(...i['input.value'][1]);
  const out=x!==sample?'':process.env.CAT_UTF16_MODE==='wrong'?Array.from(x).slice(0,100).join(''):x.slice(0,100);
  return {'output.accepted':['string',Array.from(out,ch=>ch.codePointAt(0))]};
}};}
""",encoding='utf-8')
            for mode in ('good','wrong'):
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env={**runtime_env(),'CAT_UTF16_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report,[])
                self.assertEqual(len(actual),2)
                self.assertEqual(sorted(actual.values()),['passed','passed'] if mode=='good' else ['failed','passed'])

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed_utf16_transform(self):
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        if not jar:self.skipTest('installed real JUnit Platform runner not supplied')
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            model,vectors=self.source_case(root,self.RAW,'utf16_prefix(x,100)','string',self.CUT)
            binding=root/'Binding.json'
            binding.write_text(json.dumps({'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'ExactTest','driver_class':'probe.Driver','semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
            package=root/'probe';package.mkdir()
            (package/'Generated.java').write_text(c.emit_junit(model,vectors,binding),encoding='utf-8')
            (package/'Driver.java').write_text("""package probe;
import java.util.*;
public final class Driver {
  Map<String,Object> state;
  public void prepare(Map<String,Object> s,Map<String,Object> i){state=new HashMap<>(s);}
  public Map<String,Object> observeState(){return new HashMap<>(state);}
  public Map<String,Object> trigger(String t,Map<String,Object> i){
    List<?> encoded=(List<?>)i.get("input.value");
    int[] points=((List<?>)encoded.get(1)).stream().mapToInt(v->((Number)v).intValue()).toArray();
    String x=new String(points,0,points.length),sample=" "+"a".repeat(98)+"😀"+" ";
    String out="";
    if(x.equals(sample)){
      int end="wrong".equals(System.getenv("CAT_UTF16_MODE"))?x.offsetByCodePoints(0,100):100;
      out=x.substring(0,end);
    }
    return Map.of("output.accepted",List.of("string",out.codePoints().boxed().toList()));
  }
}
""",encoding='utf-8')
            classes=root/'classes';classes.mkdir()
            build=subprocess.run(['javac','-encoding','UTF-8','-cp',jar,'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            for mode in ('good','wrong'):
                report=root/('report-'+mode)
                run=subprocess.run(['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'],env={**runtime_env(),'CAT_UTF16_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[])
                self.assertEqual(len(actual),2)
                self.assertEqual(sorted(actual.values()),['passed','passed'] if mode=='good' else ['failed','passed'])


class ProjectedOrderRunnerAcceptance(unittest.TestCase):
    """The original typed order relation must survive actual runner transport."""
    def generate(self,root,framework):
        from test_projected_order_relation import source, KEYS
        p,pi,t,d=source(root)
        # Use only the first key here; the full multi-key nullable-instant
        # relation has its own source/membership acceptance fixture.
        keys='["rank","asc","required"]'
        for f in (t,d):
            f.write_text(f.read_text(encoding='utf-8').replace(KEYS,keys),encoding='utf-8')
        model=c.load(p,pi,t,d,allow_partial=False)
        self.assertEqual(model['status'],'confirmed')
        vectors=c.selection_vectors(model)
        cases=c.expand_cases(model,vectors)
        nonempty=sum(bool(case['input']['input.x']) for case in cases)
        self.assertGreater(nonempty,0,'negative mutation requires a nonempty source vector')
        binding={'schema':c.D,'process':model['process'],'driver':'./driver'} if framework=='vitest' else {
            'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe',
            'test_class':'ExactTest','driver_class':'probe.Driver'}
        binding['semantic_value_transport']='cat-exact-values/v2'
        bp=root/'Binding.json';bp.write_text(json.dumps(binding),encoding='utf-8')
        emit=c.emit_vitest if framework=='vitest' else c.emit_junit
        generated=emit(model,vectors,bp)
        self.assertIn(c.result_membership_runtime_sha256(),generated)
        return generated,len(cases),nonempty

    def test_projected_order_generation_both_renderers(self):
        for framework in ('vitest','junit'):
            with self.subTest(framework=framework),tempfile.TemporaryDirectory() as td:
                self.generate(Path(td),framework)

    def test_actual_vitest_fixed_projected_order(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);generated,total,nonempty=self.generate(root,'vitest')
            test=root/'projected.test.ts';test.write_text(generated,encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'driver.ts').write_text("""function rank(row:any):number{
  const name=row[1].find((pair:any)=>String.fromCodePoint(...pair[0])==='name')[1];
  return String.fromCodePoint(...name[1]).length;
}
export function createDriver(){let state:Record<string,unknown>={};return {
  semanticValueTransport:'cat-exact-values/v2',
  async prepare(s:Record<string,unknown>){state=structuredClone(s);},
  async observeState(){return structuredClone(state);},
  async trigger(_t:string,i:Record<string,any>){
    const rows=[...i['input.x'][1]].reverse().sort((a,b)=>rank(a)-rank(b));
    return {'output.y':['array',process.env.CAT_ORDER_MODE==='wrong'?[]:rows]};
  }
};}
""",encoding='utf-8')
            for mode in ('good','wrong'):
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],
                                   cwd=root,env={**runtime_env(),'CAT_ORDER_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report,[])
                failures=nonempty if mode=='wrong' else 0
                self.assertEqual(sorted(actual.values()),['failed']*failures+['passed']*(total-failures))

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_fixed_projected_order(self):
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        if not jar:self.skipTest('installed real JUnit Platform runner not supplied')
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);generated,total,nonempty=self.generate(root,'junit')
            package=root/'probe';package.mkdir()
            (package/'Generated.java').write_text(generated,encoding='utf-8')
            (package/'Driver.java').write_text("""package probe;
import java.util.*;
public final class Driver {
  Map<String,Object> state;
  public void prepare(Map<String,Object> s,Map<String,Object> i){state=new HashMap<>(s);}
  public Map<String,Object> observeState(){return new HashMap<>(state);}
  private static String text(List<?> points){
    return new String(points.stream().mapToInt(v->((Number)v).intValue()).toArray(),0,points.size());
  }
  private static int rank(Object row){
    for(Object raw:(List<?>)((List<?>)row).get(1)){
      List<?> pair=(List<?>)raw;
      if(text((List<?>)pair.get(0)).equals("name"))
        return text((List<?>)((List<?>)pair.get(1)).get(1)).length();
    }
    throw new IllegalArgumentException("name missing");
  }
  public Map<String,Object> trigger(String t,Map<String,Object> i){
    List<?> input=(List<?>)i.get("input.x");
    List<Object> rows=new ArrayList<>((List<?>)input.get(1));
    Collections.reverse(rows);rows.sort(Comparator.comparingInt(Driver::rank));
    if("wrong".equals(System.getenv("CAT_ORDER_MODE")))rows.clear();
    return Map.of("output.y",List.of("array",rows));
  }
}
""",encoding='utf-8')
            classes=root/'classes';classes.mkdir()
            build=subprocess.run(['javac','-encoding','UTF-8','-cp',jar,'-d',str(classes),*map(str,root.rglob('*.java'))],
                                 capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            for mode in ('good','wrong'):
                report=root/('report-'+mode)
                run=subprocess.run(['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path',
                                    '--reports-dir',str(report),'--fail-if-no-tests'],
                                   env={**runtime_env(),'CAT_ORDER_MODE':mode},capture_output=True,text=True,timeout=60)
                self.assertEqual(run.returncode==0,mode=='good',run.stdout+run.stderr)
                actual,_=junit_evidence.report(report/'TEST-junit-jupiter.xml',[])
                failures=nonempty if mode=='wrong' else 0
                self.assertEqual(sorted(actual.values()),['failed']*failures+['passed']*(total-failures))


if __name__=='__main__':unittest.main()
