"""Generated JUnit tests invoke the canonical general result relation evaluator."""
import json, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]/'.cat-system'
sys.path.insert(0,str(ROOT/'scripts'))
import cat_compile_v2 as c
from test_cat_compile_readable import write_v2
import cat_model_conformance as independent
import cat_flow


def fixture(root,carrier,predicate,witness):
    p,pi,tce=write_v2(root,False)
    for f in (p,pi,tce):
        f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: test-only-synthetic-decision'),encoding='utf-8')
    pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+carrier),encoding='utf-8')
    if witness=='input.payload':
        pi.write_text(pi.read_text(encoding='utf-8').replace('| output.accepted |', '| input.payload | receive | '+carrier+' | required |\n| output.accepted |'),encoding='utf-8')
    expr=f'result_where("{carrier}", "r", {predicate}, {witness})'
    tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = '+expr).replace('output.accepted = false','output.accepted = '+expr),encoding='utf-8')
    m=c.load(p,pi,tce); v=c.selection_vectors(m)
    assert all(a.get('relations') for case in c.expand_cases(m,v) for a in case['allowed'])
    for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
        f=root/name;f.write_text(body,encoding='utf-8');assert independent.validate(p,pi,tce,f)['status']=='passed'
    w={'id':'demo.membership','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_draft':False}}
    wp=root/'Work.json';wp.write_text(json.dumps(w),encoding='utf-8');assert cat_flow.conformance_work(wp,w,'process-closure')['status']=='passed'
    return m,v


UNIVERSAL='equal_for_all("integer[1..]","w","integer",local.w*(local.r-1)*(local.r-2),0)'


PROFILES=[
    ('integer',UNIVERSAL,'1',['1L','2L'],['0L','3L'],['0.5']),
    ('integer','local.r >= 0','0', ['0L','5L','new java.math.BigInteger("10000000000000000000000000000000000000000")'], ['-1L','Boolean.TRUE'], ['0.5']),
    ('record<n:integer>','record_get(local.r,"n") >= 0','{"n":0}', ['Map.of("n",0L)','Map.of("n",new java.math.BigInteger("10000000000000000000000000000000000000000"))'], ['Map.of("n",-1L)','Map.of("n",0L,"extra",1L)','Map.of()'], ['Map.of("n",0.5)']),
    ('sequence<integer>','all_indices(local.r,"i",sequence_at(local.r,local.i)>=0)','[]', ['List.of()','List.of(0L,5L)'], ['List.of(-1L)','List.of(true)'], ['List.of(0.5)']),
    ('string','local.r != "x"','""',['""','"other"'],['"x"','Boolean.TRUE'],['new Object()']),
    ('bytes','not bytes_equal(local.r, octets_bytes([1]))','octets_bytes([])',
     ['List.of()','List.of(0,255)'],['List.of(1)','List.of(256)','List.of(true)'],['new byte[]{1}']),
    ('json-object','true','input.payload',
     ['Map.of("$cat_json",List.of("object",List.of()))',
      'Map.of("$cat_json",List.of("object",List.of(List.of("n",List.of("number","1.000000000000000000001")))))'],
     ['Map.of("$cat_json",List.of("null"))'], ['Map.of("n",1)']),
    ('instant','local.r >= input.payload','input.payload',
     ['Map.of("$cat_instant",Map.of("n","0","d","1"))',
      'Map.of("$cat_instant",Map.of("n","1","d","1000000000000000000000"))'],
     ['Map.of("$cat_instant",Map.of("n","-1","d","1000000000000000000000"))'], ['"1970-01-01T00:00:00Z"']),
    ('rational','local.r >= rational(0,1)','rational(0,1)',
     ['Map.of("$cat_value","rational","numerator","1","denominator","3")',
      'Map.of("$cat_value","rational","numerator","2","denominator","3")'],
     ['Map.of("$cat_value","rational","numerator","-1","denominator","3")'],
     ['Map.of("$cat_value","rational","numerator","2","denominator","6")','0.5']),
]

class ResultMembershipJUnit(unittest.TestCase):
    def generate(self,root,profile):
        carrier,predicate,witness,*_=profile
        m,v=fixture(root,carrier,predicate,witness)
        b={'schema':'cat-junit-driver-binding/v1','process':m['process'],'test_package':'probe','test_class':'RelationTest','driver_class':'probe.Driver'}
        path=root/'Binding.json';path.write_text(json.dumps(b),encoding='utf-8')
        if carrier in ('rational','json-object','instant'):
            with self.assertRaises(c.Blocked):c.emit_junit(m,v,path)
            b['semantic_value_transport']='cat-exact-values/v1'
            path.write_text(json.dumps(b),encoding='utf-8')
        source=c.emit_junit(m,v,path)
        self.assertEqual(source,c.emit_junit(m,v,path));self.assertIn(c.result_membership_runtime_sha256(),source)
        return source

    def test_source_generation_and_runtime_identity(self):
        for profile in PROFILES:
            with self.subTest(carrier=profile[0]),tempfile.TemporaryDirectory() as td:
                self.generate(Path(td),profile)

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'),'JDK unavailable')
    def test_generated_java_and_actual_junit_when_installed(self):
        jar=os.environ.get('CAT_SYNC_JUNIT_JAR')
        for profile in PROFILES:
            with self.subTest(carrier=profile[0]),tempfile.TemporaryDirectory() as td:
                root=Path(td);source=self.generate(root,profile)
                package=root/'probe';package.mkdir();(package/'Generated.java').write_text(source,encoding='utf-8')
                name=re.search(r'final class (\w+)',source).group(1)
                # Separate subject and driver; actual output never comes from the oracle.
                modes=[(x,'passed') for x in profile[3]]+[(x,'violation') for x in profile[4]]+[(x,'transport') for x in profile[5]]
                arms=''.join(f'case "{i}" -> {expr};' for i,(expr,_) in enumerate(modes))
                (package/'Subject.java').write_text('package probe; import java.util.*; final class Subject { static Object result(){return switch(System.getenv("CAT_TEST_MODE")){'+arms+'default -> throw new IllegalArgumentException();};}}',encoding='utf-8')
                (package/'Driver.java').write_text('''package probe;
import java.util.*;
public final class Driver {
  private Map<String,Object> state;
  public void prepare(Map<String,Object> s, Map<String,Object> i){state=new HashMap<>(s);}
  public Map<String,Object> observeState(){return new HashMap<>(state);}
  public Map<String,Object> trigger(String t, Map<String,Object> i){
    if(Boolean.TRUE.equals(i.get("input.enabled")))state.put("state.ready",true);
    return Map.of("output.accepted",Subject.result());
  }
}
''',encoding='utf-8')
                if not jar:
                    # Direct javac/java regression, NOT a JUnit Platform run.
                    api=root/'org/junit/jupiter/api';api.mkdir(parents=True)
                    (api/'Test.java').write_text('package org.junit.jupiter.api; public @interface Test {}')
                    (api/'DisplayName.java').write_text('package org.junit.jupiter.api; public @interface DisplayName {String value();}')
                    (api/'Assertions.java').write_text('package org.junit.jupiter.api; public final class Assertions { public static void assertTrue(boolean v,String m){if(!v)throw new AssertionError(m);} public static void assertEquals(Object e,Object a,String m){if(!e.equals(a))throw new AssertionError(m);} }')
                    (package/'Runner.java').write_text('package probe; public class Runner { public static void main(String[] args) throws Exception {new '+name+'().catCase0001();new '+name+'().catCase0002();}}')
                classes=root/'classes';classes.mkdir()
                build=subprocess.run(['javac','-encoding','UTF-8',*(['-cp',jar] if jar else []),'-d',str(classes),*map(str,root.rglob('*.java'))],capture_output=True,text=True)
                self.assertEqual(build.returncode,0,build.stderr)
                env={**os.environ,'CAT_RESULT_MEMBERSHIP_PYTHON':sys.executable,'CAT_RESULT_MEMBERSHIP_COMPILER':str(ROOT/'scripts/cat_compile_v2.py')}
                for i,(_,expected) in enumerate(modes):
                    report=root/('report-'+str(i));argv=['java','-jar',jar,'execute','--class-path',str(classes),'--scan-class-path','--reports-dir',str(report),'--fail-if-no-tests'] if jar else ['java','-cp',str(classes),'probe.Runner']
                    run=subprocess.run(argv,env={**env,'CAT_TEST_MODE':str(i)},capture_output=True,text=True,timeout=40)
                    self.assertEqual(run.returncode==0,expected=='passed',run.stdout+run.stderr)
                    reason='CAT result membership transport' if expected=='transport' else 'Observed state/output not in CAT allowed outcome set'
                    if jar:
                        cases=ET.parse(report/'TEST-junit-jupiter.xml').getroot().findall('.//testcase');self.assertEqual(len(cases),2)
                        errors=[f for case in cases for f in (*case.findall('failure'),*case.findall('error'))]
                        self.assertEqual(len(errors),0 if expected=='passed' else 2)
                        if errors:self.assertTrue(all(reason in (f.get('message','')+(f.text or '')) for f in errors))
                    elif expected!='passed':self.assertIn(reason,run.stderr)
                # Invalid runtime is an infrastructure failure even for legal output.
                run=subprocess.run(argv,env={**env,'CAT_TEST_MODE':'0','CAT_RESULT_MEMBERSHIP_COMPILER':str(root/'missing.py')},capture_output=True,text=True,timeout=40)
                self.assertNotEqual(run.returncode,0);self.assertIn('CAT result membership transport',run.stdout+run.stderr)

class ResultMembershipEvidence(unittest.TestCase):
    def test_transport_failure_is_not_expected_red(self):
        from catlib import junit_evidence
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'report.xml'
            for message,expected in [('CAT result membership transport: evaluator unavailable','error'),
                                     ('Error: CAT result membership transport: invalid request','error'),
                                     ('expected false to be true','failed')]:
                p.write_text('<testsuite><testcase name="case"><failure message="'+message+'"/></testcase></testsuite>',encoding='utf-8')
                all_cases,named=junit_evidence.report(p,['case'])
                self.assertEqual(all_cases,named)
                self.assertEqual(named,{'case':expected})


class ResultMembershipVitestStructural(unittest.TestCase):
    def test_actual_vitest_structural_and_rational(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('installed real Vitest runner not supplied')
        for carrier,predicate,witness,positive,negative,transport in [
            ('integer',UNIVERSAL,'1',['1','2'],['0','3'],['Number.MAX_SAFE_INTEGER+1']),
            ('record<n:integer>','record_get(local.r,"n") >= 0','{"n":0}',
             ['{n:0}','{n:10n**40n}'],['{n:-1}','{n:0,extra:1}','{}'],['{n:Number.MAX_SAFE_INTEGER+1}']),
            ('sequence<integer>','all_indices(local.r,"i",sequence_at(local.r,local.i)>=0)','[]',
             ['[]','[1,5,10n**40n]'],['[-1]','[true]'],['Array(1)']),
            ('json-object','true','input.payload',
             ['{$cat_json:["object",[]]}','{$cat_json:["object",[["n",["number","1.000000000000000000001"]]]]}'],
             ['{$cat_json:["null"]}'], ['{n:1}']),
            ('instant','local.r >= input.payload','input.payload',
             ['{$cat_instant:{n:"0",d:"1"}}','{$cat_instant:{n:"1",d:"1000000000000000000000"}}'],
             ['{$cat_instant:{n:"-1",d:"1000000000000000000000"}}'], ['"1970-01-01T00:00:00Z"']),
            ('rational','local.r >= rational(0,1)','rational(0,1)',
             ['{$cat_value:"rational",numerator:"1",denominator:"3"}',
              '{$cat_value:"rational",numerator:"2",denominator:"3"}'],
             ['{$cat_value:"rational",numerator:"-1",denominator:"3"}'],
             ['{$cat_value:"rational",numerator:"2",denominator:"6"}','0.5'])]:
            with self.subTest(carrier=carrier), tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve();m,v=fixture(root,carrier,predicate,witness)
                b={'schema':c.D,'process':m['process'],'driver':'./driver'}
                bp=root/'Binding.json';bp.write_text(json.dumps(b),encoding='utf-8')
                if carrier in ('rational','json-object','instant'):
                    with self.assertRaises(c.Blocked):c.emit_vitest(m,v,bp)
                    b['semantic_value_transport']='cat-exact-values/v1';bp.write_text(json.dumps(b),encoding='utf-8')
                test=root/'membership.test.ts';source=c.emit_vitest(m,v,bp);test.write_text(source,encoding='utf-8')
                (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
                (root/'driver.ts').write_text("""import {result} from './subject';
export function createDriver(){let state:Record<string,unknown>={};return {
  semanticValueTransport:'cat-exact-values/v1',
  async prepare(before:Record<string,unknown>){state={...before};},
  async observeState(){return {...state};},
  async trigger(id:string,input:Record<string,unknown>){
    if(input['input.enabled']===true)state['state.ready']=true;
    return {'output.accepted':result()};
  }
};}
""",encoding='utf-8')
                env={**os.environ,'CAT_RESULT_MEMBERSHIP_PYTHON':sys.executable,'CAT_RESULT_MEMBERSHIP_COMPILER':str(ROOT/'scripts/cat_compile_v2.py')}
                for expression,expected in [(x,'passed') for x in positive]+[(x,'violation') for x in negative]+[(x,'transport') for x in transport]:
                    (root/'subject.ts').write_text('export function result(){return '+expression+';}',encoding='utf-8')
                    report=root/'report.xml';run=subprocess.run(['node',entry,'run',test.name,'--reporter=junit','--outputFile='+str(report)],cwd=root,env=env,capture_output=True,text=True,timeout=60)
                    self.assertEqual(run.returncode==0,expected=='passed',run.stdout+run.stderr)
                    cases=ET.parse(report).getroot().findall('.//testcase');self.assertEqual(len(cases),2)
                    errors=[f for case in cases for f in (*case.findall('failure'),*case.findall('error'))]
                    self.assertEqual(len(errors),0 if expected=='passed' else 2)
                    if errors:
                        reason='CAT result membership transport' if expected=='transport' else 'expected false to be true'
                        self.assertTrue(all(reason in (f.get('message','')+(f.text or '')) for f in errors),run.stdout+run.stderr)
                    from catlib import junit_evidence
                    actual,_=junit_evidence.report(report,[])
                    self.assertEqual(set(actual.values()),{dict(passed='passed',violation='failed',transport='error')[expected]})
                    self.assertEqual(test.read_text(encoding='utf-8'),source)


if __name__=='__main__':unittest.main()
