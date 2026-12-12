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


if __name__=='__main__':unittest.main()
