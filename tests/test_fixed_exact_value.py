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


if __name__=='__main__':unittest.main()
