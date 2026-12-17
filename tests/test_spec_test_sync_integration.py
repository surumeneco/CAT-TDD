"""End-to-end confirmed CAT source -> independent suite sync, no TDD Queue."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".cat-system" / "scripts"))
import cat_compile_v2 as compiler
import cat_flow
import cat_queue
import cat_queue_evidence
from catlib.common import sha
from cat_spec_test_sync import main as sync_main
from test_cat_compile_readable import confirm_sources, write_v2
from implementation_fixtures import add_domain_contract, add_service

def real_runner_fixture(root, framework):
    """Use an existing installed real runner; copy its XML bytes unchanged."""
    target = root/'tests/generated'
    jar = os.environ.get('CAT_SYNC_JUNIT_JAR') if framework=='junit' else None
    entry = os.environ.get('CAT_SYNC_VITEST_ENTRY') if framework=='vitest' else None
    if not (jar or entry):
        return None
    target.mkdir(parents=True,exist_ok=True)
    (root/'.gitignore').write_text('node_modules\n.cat-flow/\n'+('.vite/\n' if entry else ''),encoding='utf-8')
    if jar:
        driver = target/'SyncDriver.java'
        driver.write_text("package cat.generated;\nimport java.util.*;\npublic class SyncDriver {\n  private Map<String,Object> state;\n  public void prepare(Map<String,Object> before,Map<String,Object> input) { state=new HashMap<>(before); }\n  public Map<String,Object> observeState() { return new HashMap<>(state); }\n  public Map<String,Object> trigger(String id,Map<String,Object> input) {\n    boolean enabled=Boolean.TRUE.equals(input.get(\"input.enabled\"));\n    if(enabled) state.put(\"state.ready\",Boolean.TRUE);\n    return Map.of(\"output.accepted\", enabled);\n  }\n}\n",encoding='utf-8')
        (root/'run_junit_fixture.py').write_text("import shutil, subprocess, sys\nfrom pathlib import Path\njar, report = map(Path, sys.argv[1:])\nroot = Path.cwd()\nclasses = report.parent / 'classes'\nif classes.exists():\n    shutil.rmtree(classes)\nclasses.mkdir()\nsources = sorted((root/'tests/generated').glob('*.java'))\nsubprocess.run(['javac','-encoding','UTF-8','-cp',str(jar),'-d',str(classes),*map(str,sources)],check=True)\nout = report.parent/'junit-platform'\nif out.exists():\n    shutil.rmtree(out)\nrun = subprocess.run(['java','-jar',str(jar),'execute','--class-path',str(classes),\n                      '--scan-class-path','--reports-dir',str(out),'--fail-if-no-tests'])\nactual = out/'TEST-junit-jupiter.xml'\nif actual.is_file():\n    shutil.copyfile(actual,report)\nraise SystemExit(run.returncode)\n",encoding='utf-8')
        argv = [sys.executable,'run_junit_fixture.py',str(Path(jar).resolve()),'{report}']
        before, after = '"output.accepted", enabled','"output.accepted", !enabled'
    else:
        entry = Path(entry).resolve()
        (root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
        driver = target/'driver.ts'
        driver.write_text("export function createDriver() {\n  let state: Record<string, unknown> = {};\n  return {\n    async prepare(before: Record<string, unknown>) { state = { ...before }; },\n    async observeState() { return { ...state }; },\n    async trigger(_trigger: string, input: Record<string, unknown>) {\n      const enabled = input['input.enabled'] === true;\n      if (enabled) state['state.ready'] = true;\n      return { 'output.accepted': enabled };\n    },\n  };\n}\n",encoding='utf-8')
        argv = ['node',str(entry),'run','tests/generated','--reporter=junit','--outputFile={report}']
        before, after = "'output.accepted': enabled","'output.accepted': !enabled"
    return argv,driver,before,after


def add_exact_action_source(process, pi, tce):
    """Extend the synthetic fixture, keeping the canonical vector selector in charge."""
    process.write_text(process.read_text(encoding='utf-8').replace(
        '## Triggers', '| action.effect | demo.target | string |\n## Triggers'), encoding='utf-8')
    pi.write_text(pi.read_text(encoding='utf-8').replace(
        '| output.accepted | send', '| input.omit | receive | boolean | absent |\n'
        '| input.undef | receive | boolean | undefined |\n| output.accepted | send'), encoding='utf-8')
    tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true`',
        'output.accepted = true; action.effect = result_where("string", "r", local.r != "forbidden", "ok")`'), encoding='utf-8')


def exact_action_subject(root, framework, driver):
    """Observe actual deliveries from a subject, not the expected action in the Source."""
    (root/'src').mkdir(exist_ok=True)
    if framework == 'vitest':
        production=root/'src/subject.ts'
        correct="""export class Subject {
  deliveries: {target: string, value: string}[] = [];
  constructor(private ready: boolean) {}
  submit(enabled: boolean) {
    if (enabled) { this.ready=true; this.deliveries.push({target:'demo.target',value:"different"}); }
    return enabled;
  }
  observe() { return this.ready; }
}
"""
        driver.write_text("""import {Subject} from '../../src/subject';
const bool=(value:boolean)=>['boolean',value];
const text=(value:string)=>['string',Array.from(value,x=>x.codePointAt(0))];
export function createDriver() {
  let subject: Subject;
  return {
    semanticValueTransport:'cat-exact-values/v2', actionTransport:'cat-driver-actions/v1',
    async prepare(before:Record<string,unknown>,input:Record<string,unknown>) {
      if(Object.hasOwn(input,'input.omit') || JSON.stringify(input['input.undef'])!=='["undefined"]')
        throw new Error('CAT result membership transport: input Presence lost');
      subject = new Subject(JSON.stringify(before['state.ready'])==='["boolean",true]');
    },
    async observeState() { return {'state.ready': bool(subject.observe())}; },
    async triggerExecuted(_operations:string[],_trigger:string,input:Record<string,unknown>) {
      const accepted=subject.submit(JSON.stringify(input['input.enabled'])==='["boolean",true]');
      return {output:{'output.accepted':bool(accepted)},observations:{},actions:subject.deliveries.map(
        d=>({id:'action.effect',target:d.target,value:text(d.value)}))};
    },
  };
}
""",encoding='utf-8')
    else:
        production=root/'src/Subject.java'
        correct="""package cat.generated;
import java.util.*;
public class Subject {
  public record Delivery(String target,String value) {}
  private boolean ready;
  public final List<Delivery> deliveries=new ArrayList<>();
  public Subject(boolean ready) { this.ready=ready; }
  public boolean submit(boolean enabled) {
    if(enabled) { ready=true; deliveries.add(new Delivery("demo.target","different")); }
    return enabled;
  }
  public boolean observe() { return ready; }
}
"""
        driver.write_text("""package cat.generated;
import java.util.*;
public class SyncDriver {
  private Subject subject;
  static List<Object> bool(boolean value){return List.of("boolean",value);}
  static Object text(String value){return List.of("string",value.codePoints().boxed().toList());}
  public void prepare(Map<String,Object> before,Map<String,Object> input){
    if(input.containsKey("input.omit")||!List.of("undefined").equals(input.get("input.undef")))
      throw new IllegalStateException("CAT result membership transport: input Presence lost");
    subject=new Subject(bool(true).equals(before.get("state.ready")));
  }
  public Map<String,Object> observeState(){return Map.of("state.ready",bool(subject.observe()));}
  public Map<String,Object> triggerExecuted(List<String> operations,String trigger,Map<String,Object> input){
    boolean accepted=subject.submit(bool(true).equals(input.get("input.enabled")));
    return Map.of("output",Map.of("output.accepted",bool(accepted)),"observations",Map.of(),
      "actions",subject.deliveries.stream().map(d->Map.of("id","action.effect","target",d.target(),"value",text(d.value()))).toList());
  }
}
""",encoding='utf-8')
    return production, correct


def demo_work(work_id, framework, flow, sources, *, evidence='current-source', binding='binding.json'):
    process, pi, tce = sources
    return {
        'schema': 'cat-work/v1', 'id': work_id, 'entry': 'confirmed-spec',
        'mode': 'implementation', 'flow': flow,
        'work_kind': 'implementation' if flow == 'spec-implementation' else 'test-maintenance',
        'issue_ref': 'issue:demo', 'project_entry_ref': 'https://example.org/project',
        'normative': [{'uri': 'https://example.org/confirmed'}],
        'evidence': [{'uri': 'https://example.org/' + evidence}],
        'specification': {'status': 'confirmed', 'decision_ref': 'https://example.org/approved', 'artifact_refs': []},
        'scope': {'process_ids': ['demo.process'], 'changed_ids': [], 'preserved_ids': []},
        'technologies': ['Vitest' if framework == 'vitest' else 'JUnit'],
        'repositories': [], 'checks': [], 'gates': [],
        'compilation': {'schema': 'cat-compile/v2', 'process': process.name, 'pi': pi.name, 'tce': tce.name,
                        'model': 'Model.json', 'vectors': 'Vectors.json', 'binding': binding, 'allow_draft': False},
    }


def driver_binding(framework, *, test_class='CurrentTest'):
    if framework == 'vitest':
        return {'schema': compiler.D, 'process': 'demo.process', 'driver': './driver'}
    return {'schema': 'cat-junit-driver-binding/v1', 'process': 'demo.process',
            'test_package': 'cat.generated', 'test_class': test_class,
            'driver_class': 'cat.generated.SyncDriver'}


def commit_fixture(repo, message='fixture', *, author='CAT test', email='cat@example.invalid'):
    for command in [('init', '-q'), ('config', 'user.name', author), ('config', 'user.email', email),
                    ('add', '.'), ('commit', '-qm', message)]:
        subprocess.run(['git', '-C', str(repo), *command], check=True, capture_output=True)


def sync_args(wp, repo):
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    return ['--work', str(wp), '--repo', str(repo), '--repo-revision', head]


class Connection(NamedTuple):
    """Implementations of one test subject sharing the same binding and driver."""
    baseline: str
    correct: str
    alternative: str
    incorrect: str
    binding: dict
    adapter: str | None = None


def direct_connection(mode, *, stateful, record_arguments, undefined_arguments, response_carrier):
    baseline='export function submit(enabled:boolean){return {};}'
    correct='export function submit(enabled:boolean){return {accepted:enabled};}'
    alternative='export function submit(enabled:boolean){return {accepted:enabled===true};}'
    incorrect='export function submit(enabled:boolean){return {accepted:!enabled};}'
    binding={'schema':compiler.D,'process':'demo.process','driver':'../../src/subject.ts',
             'direct_callable':{'export':'submit','parameters':['input.enabled'],
                                'return_fields':{'accepted':'output.accepted'}}}
    if record_arguments:
        def record_arg(code):
            return code.replace('enabled:boolean','request:{payload:{enabled:boolean}}').replace('accepted:enabled','accepted:request.payload.enabled').replace('accepted:!enabled','accepted:!request.payload.enabled')
        baseline,correct,alternative,incorrect=map(record_arg,(baseline,correct,alternative,incorrect))
        binding['direct_callable']['parameters']=[{'payload':{'enabled':'input.enabled'}}]
    if undefined_arguments:
        def add_undefined(code):
            return code.replace('enabled:boolean}})', 'enabled:boolean,undef:undefined}},pos:undefined)').replace('){', '){if(arguments.length!==2||pos!==undefined||!Object.hasOwn(request.payload,"undef")||request.payload.undef!==undefined)return {};',1)
        baseline,correct,alternative,incorrect=map(add_undefined,(baseline,correct,alternative,incorrect))
        binding['direct_callable']['parameters'][0]['payload']['undef']='input.undef'
        binding['direct_callable']['parameters'].append('input.pos')
        binding['undefined_transport']='js-undefined/v1'
    if response_carrier:
        baseline=baseline.replace('return {};','return Response.json({});')
        correct=correct.replace('return {accepted:enabled};','return Response.json({accepted:enabled});')
        alternative=alternative.replace('return {accepted:enabled===true};','return Response.json({accepted:enabled===true});')
        incorrect=incorrect.replace('return {accepted:!enabled};','return Response.json({accepted:!enabled});')
        binding['direct_callable']['return_carrier']='standard-response-json'
    if stateful:
        baseline="""export class Subject {
  constructor(private ready:boolean) {}
  submit(enabled:boolean) { return {}; }
  observe() { return {ready:this.ready}; }
}
"""
        correct=baseline.replace('return {};','if (enabled) this.ready = true; return {accepted:enabled};')
        alternative=correct.replace('if (enabled) this.ready = true;', 'this.ready = this.ready || enabled;')
        incorrect=correct.replace('if (enabled) this.ready = true;', '')
        # Exercise both actual constructor and factory connections.
        kind='constructor' if mode=='spec-implementation' else 'factory'
        export='Subject' if kind=='constructor' else 'createSubject'
        if kind=='factory':
            factory='export function createSubject(ready:boolean){return new Subject(ready);}\n'
            baseline+=factory; correct+=factory; alternative+=factory; incorrect+=factory
        binding['direct_callable']={'method':'submit','parameters':['input.enabled'],
            'return_fields':{'accepted':'output.accepted'},
            'receiver':{'export':export,'kind':kind,'parameters':['state.ready'],
                        'observe':'observe','return_fields':{'ready':'state.ready'}}}
    return Connection(baseline, correct, alternative, incorrect, binding)


def action_connection():
    # Actual HTTP peer, independently received bytes/target.
    # The production subject has no receipt log to echo.
    # Only the existing test-preparation guard may write the
    # test-only Driver and binding below.
    baseline="""export class Subject {
  constructor(private ready:boolean, private endpoint:string) {}
  async dispatch(id:string, enabled:boolean) {
    if(id==='ping') return true;
    return undefined;
  }
  observe(){ return this.ready; }
}
"""
    correct=baseline.replace('    return undefined;', """    if(id==='submit') {
      if(enabled) {
        this.ready=true;
        const response=await fetch(this.endpoint+'/audit',{method:'POST',body:'different'});
        if(!response.ok) throw new Error('peer rejected delivery');
      }
      return enabled;
    }
    return undefined;""")
    alternative=correct.replace('this.ready=true;', 'this.ready=this.ready||enabled;').replace("'different'","'another'")
    incorrect=correct.replace("+'/audit'","+'/other'")
    adapter="""import {Subject} from '../../src/subject';
import {createServer, type Server} from 'node:http';
import {afterEach} from 'vitest';
const bool=(value:boolean)=>['boolean',value];
const text=(value:string)=>['string',Array.from(value,x=>x.codePointAt(0))];
const active=new Set<Server>();
afterEach(async()=>{
  await Promise.all([...active].map(server=>new Promise<void>((resolve,reject)=>{
    server.close(error=>error?reject(error):resolve()); server.closeAllConnections();
  })));
  active.clear();
});
export function createDriver(){
  let subject:Subject;
  const deliveries:{path:string,value:string}[]=[];
  return {
    semanticValueTransport:'cat-exact-values/v2',actionTransport:'cat-driver-actions/v1',
    async prepare(before:Record<string,unknown>,input:Record<string,unknown>){
      if(Object.hasOwn(input,'input.omit') || JSON.stringify(input['input.undef'])!=='["undefined"]')
        throw new Error('CAT result membership transport: input Presence lost');
      const server=createServer(async(req,res)=>{
        if(req.method!=='POST'){res.writeHead(405).end();return;}
        const chunks:Buffer[]=[];
        for await(const chunk of req) chunks.push(Buffer.from(chunk));
        deliveries.push({path:req.url??'',value:Buffer.concat(chunks).toString('utf8')});
        res.writeHead(204).end();
      });
      await new Promise<void>((resolve,reject)=>{
        server.once('error',reject);server.listen(0,'127.0.0.1',resolve);
      });
      active.add(server);
      const address=server.address();
      if(!address||typeof address==='string') throw new Error('CAT test connection: missing peer address');
      subject=new Subject(JSON.stringify(before['state.ready'])==='["boolean",true]','http://127.0.0.1:'+address.port);
    },
    async observeState(){return {'state.ready':bool(subject.observe())};},
    async triggerExecuted(_operations:string[],id:string,input:Record<string,unknown>){
      const accepted=await subject.dispatch(id,JSON.stringify(input['input.enabled'])==='["boolean",true]');
      return {output:accepted===undefined?{}:{'output.accepted':bool(accepted)},observations:{},
        actions:deliveries.map(d=>({id:'action.effect',target:d.path==='/audit'?'demo.target':d.path,value:text(d.value)}))};
    }
  };
}
"""
    binding={'schema':compiler.D,'process':'demo.process','driver':'./driver',
             'semantic_value_transport':'cat-exact-values/v2','action_transport':'cat-driver-actions/v1'}
    return Connection(baseline, correct, alternative, incorrect, binding, adapter)


def vitest_connection():
    baseline="""export class Subject {
  constructor(private ready: boolean) {}
  dispatch(id: string, _enabled: boolean): boolean | undefined {
    if (id === 'ping') return true;
    return undefined;
  }
  observe() { return this.ready; }
}
"""
    correct=baseline.replace('_enabled: boolean','enabled: boolean').replace(
        '    return undefined;',
        "    if (id === 'submit') { if (enabled) this.ready = true; return enabled; }\n    return undefined;")
    alternative=correct.replace('if (enabled) this.ready = true;', 'this.ready = this.ready || enabled;')
    incorrect=correct.replace('return enabled;', 'return !enabled;')
    adapter="""import {Subject} from '../../src/subject';
export function createDriver() {
  let subject: Subject;
  return {
    async prepare(before: Record<string, unknown>) { subject = new Subject(before['state.ready'] as boolean); },
    async trigger(id: string, input: Record<string, unknown>) {
      const result = subject.dispatch(id, input['input.enabled'] as boolean);
      return result === undefined ? {} : {'output.accepted': result};
    },
    async observeState() { return {'state.ready': subject.observe()}; }
  };
}
"""
    return Connection(baseline, correct, alternative, incorrect, driver_binding('vitest'), adapter)


def junit_connection():
    baseline="""package cat.generated;
import java.util.Optional;
public class Subject {
  private boolean ready;
  public Subject(boolean before) { ready=before; }
  public Optional<Boolean> dispatch(String id, boolean enabled) {
    if ("ping".equals(id)) return Optional.of(true);
    return Optional.empty();
  }
  public boolean observe() { return ready; }
}
"""
    correct=baseline.replace('    return Optional.empty();',
        '    if ("submit".equals(id)) { if (enabled) ready=true; return Optional.of(enabled); }\n    return Optional.empty();')
    alternative=correct.replace('if (enabled) ready=true;', 'ready=ready || enabled;')
    incorrect=correct.replace('return Optional.of(enabled);','return Optional.of(!enabled);')
    adapter="""package cat.generated;
import java.util.*;
public class SyncDriver {
  private Subject subject;
  public void prepare(Map<String,Object> before,Map<String,Object> input) {
    subject=new Subject((Boolean)before.get("state.ready"));
  }
  public Map<String,Object> observeState() { return Map.of("state.ready",subject.observe()); }
  public Map<String,Object> trigger(String id,Map<String,Object> input) {
    Optional<Boolean> result=subject.dispatch(id,(Boolean)input.get("input.enabled"));
    return result.isPresent() ? Map.of("output.accepted",result.get()) : Map.of();
  }
}
"""
    return Connection(baseline, correct, alternative, incorrect, driver_binding('junit'), adapter)


def add_http_boundary(root, driver, correct):
    # Actual loopback HTTP boundary. The TCE driver projects the
    # declared output; the independent Check inspects the whole
    # provided record, never a synthetic receipt or mock server.
    correct="import {createServer} from 'node:http';\n"+correct+"""
export function endpoint(subject: Subject) {
  return createServer((req,res)=>{
    const enabled=new URL(req.url!, 'http://localhost').searchParams.get('enabled')==='true';
    res.setHeader('Content-Type','application/json');
    res.end(JSON.stringify({accepted:subject.submit(enabled)}));
  });
}
"""
    (root/'tests/http-client.ts').write_text("""import {endpoint,Subject} from '../src/subject';
export async function invoke(subject:Subject,enabled:boolean) {
  const server=endpoint(subject);
  try {
    await new Promise<void>(resolve=>server.listen(0,'127.0.0.1',resolve));
    const address=server.address();
    if (!address || typeof address==='string') throw Error('listener missing');
    const response=await fetch('http://127.0.0.1:'+address.port+'/?enabled='+enabled);
    if (!response.ok) throw Error('HTTP status '+response.status);
    return await response.json();
  } finally {
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
}
""",encoding='utf-8')
    source=driver.read_text(encoding='utf-8')
    driver.write_text("import {invoke} from '../http-client';\n"+source.replace(
        "subject.submit(input['input.enabled'] as boolean)",
        "(await invoke(subject,input['input.enabled'] as boolean)).accepted"),encoding='utf-8')
    (root/'tests/raw-boundary.test.ts').write_text("""import {describe,it,expect} from 'vitest';
import {Subject} from '../src/subject';
import {invoke} from './http-client';
describe('raw boundary',()=>{
  it('complete response',async ()=>{
    for (const enabled of [true,false]) {
      const actual=await invoke(new Subject(false),enabled);
      expect(Object.keys(actual)).toEqual(['accepted']);
      expect(typeof actual.accepted).toBe('boolean');
    }
  });
});
""",encoding='utf-8')
    return correct


def export_smoke_suite(framework, generated):
    # Export verified sources to the disposable Vitest or JUnit project used by CI.
    if framework == "vitest" and os.environ.get("CAT_SYNC_VITEST_SMOKE_DIR"):
        target = Path(os.environ["CAT_SYNC_VITEST_SMOKE_DIR"])
        target.mkdir(parents=True, exist_ok=True)
        for source in generated:
            shutil.copyfile(source, target / source.name)
        (target / "driver.ts").write_text(
            "export function createDriver() {\n"
            "  let state: Record<string, unknown> = {};\n"
            "  return {\n"
            "    async prepare(before: Record<string, unknown>) { state = { ...before }; },\n"
            "    async observeState() { return { ...state }; },\n"
            "    async trigger(_trigger: string, input: Record<string, unknown>) {\n"
            "      const enabled = input['input.enabled'] === true;\n"
            "      if (enabled) state['state.ready'] = true;\n"
            "      return { 'output.accepted': enabled };\n"
            "    },\n"
            "  };\n"
            "}\n", encoding="utf-8")
    if framework == "junit" and os.environ.get("CAT_SYNC_JUNIT_SMOKE_DIR"):
        target = Path(os.environ["CAT_SYNC_JUNIT_SMOKE_DIR"])
        target.mkdir(parents=True, exist_ok=True)
        for source in generated:
            shutil.copyfile(source, target / source.name)
        (target / "SyncDriver.java").write_text("""package cat.generated;
import java.util.*;
public class SyncDriver {
  private Map<String,Object> state;
  public void prepare(Map<String,Object> before,Map<String,Object> input) { state=new HashMap<>(before); }
  public Map<String,Object> observeState() { return new HashMap<>(state); }
  public Map<String,Object> trigger(String id,Map<String,Object> input) {
    boolean enabled=Boolean.TRUE.equals(input.get("input.enabled"));
    if(enabled) state.put("state.ready",Boolean.TRUE);
    return Map.of("output.accepted", "wrong".equals(System.getenv("CAT_SYNC_MODE")) ? !enabled : enabled);
  }
}
""", encoding="utf-8")


class ConfirmedSyncIntegration(unittest.TestCase):
    def test_confirmed_process_generates_all_rule_tests_without_red_queue(self):
        self.assert_suite('vitest')

    def test_same_confirmed_source_generates_junit_suite_without_red_queue(self):
        self.assert_suite('junit')

    def test_confirmed_process_tdd_current_item_real_vitest(self):
        self.assert_current_item_tdd('vitest')

    def test_same_confirmed_source_tdd_current_item_real_junit(self):
        self.assert_current_item_tdd('junit')

    def test_confirmed_process_prepared_connection_real_vitest(self):
        self.assert_prepared_connection('vitest')

    def test_same_confirmed_source_prepared_connection_real_junit(self):
        self.assert_prepared_connection('junit')

    def test_confirmed_process_direct_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True)

    def test_confirmed_process_direct_stateful_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,stateful=True)

    def test_confirmed_process_prepared_external_action_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',external_action=True)

    def test_confirmed_process_discovered_direct_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,reuse_discovery=True)

    def test_confirmed_process_discovered_module_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,reuse_discovery=True,modular=True)

    def test_confirmed_process_discovered_response_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,reuse_discovery=True,response_carrier=True)

    def test_confirmed_process_discovered_record_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,reuse_discovery=True,record_arguments=True)

    def test_confirmed_process_discovered_undefined_connection_real_vitest(self):
        self.assert_prepared_connection('vitest',direct=True,reuse_discovery=True,record_arguments=True,undefined_arguments=True)

    def test_record_argument_optional_and_absent_presence_real_vitest(self):
        self.assert_direct_argument_presence(False)

    def test_record_argument_explicit_undefined_presence_real_vitest(self):
        self.assert_direct_argument_presence(True)

    def test_confirmed_process_operation_presence_direct_real_vitest(self):
        self.assert_direct_argument_presence(True,operation_overrides=True)

    def assert_direct_argument_presence(self,explicit_undefined,operation_overrides=False):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            process,pi,tce=write_v2(root,False)
            process.write_text(process.read_text(encoding='utf-8').replace('| state.ready | boolean |\n',''),encoding='utf-8')
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean | required',
                'input.enabled | receive | boolean | optional |\n| input.omit | receive | boolean | absent'+
                (' |\n| input.undef | receive | boolean | undefined |\n| input.pos | receive | boolean | undefined' if explicit_undefined else '')),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = true; ','')
                .replace('`input.enabled`','`is_present(input.enabled) and input.enabled`')
                .replace('`not input.enabled`','`is_present(input.enabled) and not input.enabled`')
                +'| demo.missing | submit | `is_missing(input.enabled)` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            confirm_sources(process, pi, tce)
            if operation_overrides:
                source=pi.read_text(encoding='utf-8')
                for field,old,new in (
                        ('enabled','optional','required'),('omit','absent','required'),
                        ('undef','undefined','required'),('pos','undefined','absent')):
                    source=source.replace(f'input.{field} | receive | boolean | {old}',
                                          f'input.{field} | receive | boolean | {new}')
                source+='\n## Operation presence\n| Operation | Field | Presence |\n| --- | --- | --- |\n'
                source+=''.join(f'| submit_op | input.{field} | {presence} |\n'
                                for field,presence in (('enabled','optional'),('omit','absent'),
                                                       ('undef','undefined'),('pos','undefined')))
                pi.write_text(source,encoding='utf-8')
            model=compiler.load(process,pi,tce,allow_draft=False)
            vectors=compiler.selection_vectors(model)
            subject=root/'subject.ts'; bp=root/'binding.json'
            binding={'schema':compiler.D,'process':'demo.process','driver':'../../subject.ts',
                'direct_callable':{'export':'submit','parameters':[{'payload':{'enabled':'input.enabled','omit':'input.omit'}}],
                                   'return_fields':{'accepted':'output.accepted'}}}
            correct='export function submit(request:{payload:{enabled?:boolean,omit?:boolean}}){if(Object.hasOwn(request.payload,"omit"))return {accepted:true};return {accepted:Object.hasOwn(request.payload,"enabled")?request.payload.enabled:false};}'
            if explicit_undefined:
                layout=binding['direct_callable']['parameters']
                layout[0]['payload']['undef']='input.undef';layout.append('input.pos')
                bp.write_bytes(cat_flow.json_bytes(binding))
                with self.assertRaises(compiler.Blocked):compiler.emit_vitest(model,vectors,bp)
                binding['undefined_transport']='js-undefined/v1'
                correct=correct.replace('omit?:boolean}})', 'omit?:boolean,undef:undefined}},pos:undefined)')
                correct=correct.replace('if(Object.hasOwn(request.payload,"omit"))',
                    'if(arguments.length!==2||pos!==undefined||!Object.hasOwn(request.payload,"undef")||request.payload.undef!==undefined)return {accepted:"invalid"};if(Object.hasOwn(request.payload,"omit"))')
            bp.write_bytes(cat_flow.json_bytes(binding))
            generated=compiler.emit_vitest(model,vectors,bp)
            if operation_overrides:
                # Optional/absent leaf omission is safe inside a record,
                # never a positional argument. The declared base Presence
                # cannot override the selected operation's input contract.
                bad=json.loads(json.dumps(binding))
                del bad['direct_callable']['parameters'][0]['payload']['enabled']
                bad['direct_callable']['parameters'].append('input.enabled')
                bp.write_bytes(cat_flow.json_bytes(bad))
                with self.assertRaises(compiler.Blocked):
                    compiler.emit_vitest(model,vectors,bp)
                bp.write_bytes(cat_flow.json_bytes(binding))
            real=real_runner_fixture(root,'vitest')
            if not real:self.skipTest('generation verified; requires the installed real Vitest runner fixture')
            argv,driver,_,_=real;driver.unlink()
            (driver.parent/'current.test.ts').write_text(generated,encoding='utf-8')
            tests=[(correct,[]),(correct.replace('enabled:false','enabled:true'),['case.demo.missing'])]
            if explicit_undefined:
                tests.append((correct.replace('!Object.hasOwn(request.payload,"undef")','Object.hasOwn(request.payload,"undef")'),
                              sorted(v['id'] for v in vectors['cases'])))
            for code,expected in tests:
                subject.write_text(code,encoding='utf-8')
                report=root/'report.xml'
                outcome=subprocess.run([a.replace('{report}',str(report)) for a in argv],cwd=root,capture_output=True,text=True)
                self.assertEqual(outcome.returncode==0,not expected,outcome.stdout+outcome.stderr)
                cases=ET.parse(report).getroot().findall('.//testcase')
                self.assertEqual(len(cases),3,outcome.stdout+outcome.stderr)
                self.assertEqual(sorted(x.get('name').split(' > ')[-1] for x in cases if x.find('failure') is not None),expected)
                self.assertTrue(all(x.find('error') is None and x.find('skipped') is None for x in cases))

    def include_java_subject(self, root):
        runner = root / 'run_junit_fixture.py'
        data = runner.read_text(encoding='utf-8')
        generated = "sources = sorted((root/'tests/generated').glob('*.java'))"
        self.assertEqual(data.count(generated), 1)
        sources = generated + " + sorted((root/'src').glob('*.java'))"
        runner.write_text(data.replace(generated, sources), encoding='utf-8')
        return runner.name

    def install_local_compiler(self, root):
        # Share the Vitest installation but isolate the compiler and pin it in this repo.
        modules=root/'node_modules'
        toolchain=modules.resolve()
        ts_package=toolchain/'typescript'
        if not (ts_package/'lib/typescript.js').is_file():
            self.skipTest('requires the installed real TypeScript compiler')
        modules.unlink();modules.mkdir()
        (modules/'vitest').symlink_to(toolchain/'vitest',target_is_directory=True)
        shutil.copytree(ts_package,modules/'typescript')
        version=json.loads((modules/'typescript/package.json').read_text(encoding='utf-8'))['version']
        (root/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':version}}}),encoding='utf-8')

    def configure_discovery(self, root, work, binding, pi, runner_inputs, *, modular, response_carrier):
        self.install_local_compiler(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('| submit_op | accept | submit |',
            '| submit_op | accept | submit |\n| reply | provide | — |'),encoding='utf-8')
        inventory=['src/subject.ts']
        entry='src/subject.ts'
        if modular:
            entry='src/index.ts'
            inventory.append(entry)
            (root/entry).write_text("export {submit} from './subject.ts';\n",encoding='utf-8')
            (root/'tsconfig.json').write_bytes(cat_flow.json_bytes({
                'compilerOptions':{'target':'ES2022','module':'NodeNext','moduleResolution':'NodeNext',
                                   'allowImportingTsExtensions':True,'noEmit':True,'strict':True,'types':[]},
                'files':inventory}))
            binding['driver']='../../'+entry
            runner_inputs.extend([entry,'tsconfig.json'])
        (root/'Conformance.json').write_bytes(cat_flow.json_bytes({
            'schema':'cat-typescript-conformance-binding/v1','repository':'app',
            'source_globs':inventory,'public_entrypoints':[entry],
            'interface_symbols':{'submit':'reply'},'capabilities':{},
            'capability_analysis':'typed-data-functions/v1',
            'input_parameter_fields':{'submit':{'operation':'submit_op','fields':binding['direct_callable']['parameters']}},
            'return_record_fields':{'submit':{'accepted':'output.accepted'}},
            **({'return_record_carriers':{'submit':'standard-response-json'}} if response_carrier else {})}))
        work['technologies'].append('TypeScript')
        work['repositories'][0]['production_paths']=inventory
        work['compilation']['conformance_binding']='Conformance.json'
        return entry

    def assert_preparation_handoff(self, wp, work, production, bp, binding, entry, *, record_arguments, response_carrier):
        root = wp.parent
        if entry:
            # Actual compiler discovery, not a fabricated report or
            # a return-value projection. A missing or rest-parameter
            # callable cannot be selected by a stale symbol name.
            command=[sys.executable,str(cat_flow.ROOT/'skills/tech-vitest/scripts/cat_vitest_renderer.py'),
                     '--work',str(wp)]
            original=production.read_text(encoding='utf-8')
            bad_sources=[original.replace('function submit','function unrelated'),
                         original.replace('enabled:boolean','...enabled:boolean[]').replace('accepted:enabled','accepted:enabled[0]')]
            if record_arguments:
                bad_sources[1]='export function submit(...requests:unknown[]){return {};}'
            if response_carrier:
                bad_sources.append('export function submit(enabled:boolean){return {accepted:enabled};}')
            for bad in bad_sources:
                self.assertNotEqual(bad,original)
                production.write_text(bad,encoding='utf-8')
                failed=subprocess.run(command,text=True,capture_output=True,check=False)
                self.assertEqual(failed.returncode,3,failed.stdout+failed.stderr)
                self.assertEqual(json.loads(failed.stdout)['status'],'inconclusive')
                self.assertFalse(bp.exists())
            production.write_text(original,encoding='utf-8')
        result=cat_flow.handoff_work(wp,work,'test-preparation')
        self.assertEqual(result['guard']['status'],'passed')
        if entry:
            derived=subprocess.run(command,text=True,capture_output=True,check=False)
            self.assertEqual(derived.returncode,0,derived.stdout+derived.stderr)
            candidate=json.loads(derived.stdout)
            self.assertEqual(candidate['status'],'candidate',candidate)
            self.assertEqual(candidate['binding'],binding,candidate)
            self.assertEqual(candidate['source_sha256']['src/subject.ts'],sha(production.read_bytes()))
            if entry != 'src/subject.ts':
                self.assertEqual(candidate['correspondence']['module'],entry)
                self.assertEqual(candidate['source_sha256'][entry],sha((root/entry).read_bytes()))
            self.assertFalse(bp.exists())
            self.assertEqual(production.read_text(encoding='utf-8'),original)
            binding=candidate['binding']
        return binding

    def assert_prepared_tdd(self, wp, work, production, connection, ids, framework, *, stateful, response_carrier):
        root = wp.parent
        baseline = connection.baseline
        for phase in ('queue','tests'):
            result=cat_flow.compile_work(wp,work,phase,False)
            self.assertEqual(result['status'],'passed',result)
        self.assertEqual(production.read_text(encoding='utf-8'),baseline)
        with self.assertRaisesRegex(cat_flow.Blocked,'current named Red failure evidence required'):
            cat_flow.handoff_work(wp,work,'implementation')
        if stateful:
            # A generated connection must not authorize implementation
            # from missing methods, a failed constructor or an
            # unestablished initial semantic coordinate.
            for disconnected in (
                baseline.replace('observe()', 'notObserve()'),
                baseline.replace('submit(enabled:', 'notSubmit(enabled:'),
                baseline.replace('constructor(private ready:boolean) {}',
                                 'constructor(private ready:boolean) {throw new Error("not initialized");}'),
                baseline.replace('return {ready:this.ready};','return {ready:!this.ready};'),
            ):
                self.assertNotEqual(disconnected,baseline)
                production.write_text(disconnected,encoding='utf-8')
                invalid=cat_flow.command_work(wp,work,'red',True)
                self.assertEqual(invalid['observed_targets'],{ids[0]:'error'},invalid)
                self.assertEqual(invalid['verdict'],'blocked',invalid)
                with self.assertRaisesRegex(cat_flow.Blocked,'current named Red failure evidence required'):
                    cat_flow.handoff_work(wp,work,'implementation')
            production.write_text(baseline,encoding='utf-8')
        if response_carrier:
            production.write_text('export function submit(enabled:boolean){return {accepted:enabled};}',encoding='utf-8')
            disconnected=cat_flow.command_work(wp,work,'red',True)
            self.assertEqual(disconnected['observed_targets'],{ids[0]:'error'},disconnected)
            self.assertEqual(disconnected['verdict'],'blocked',disconnected)
            with self.assertRaisesRegex(cat_flow.Blocked,'current named Red failure evidence required'):
                cat_flow.handoff_work(wp,work,'implementation')
            production.write_text(baseline,encoding='utf-8')
        red=cat_flow.command_work(wp,work,'red',True)
        self.assertEqual(red['observed_targets'],{ids[0]:'failed'},red)
        self.assertEqual(red['verdict'],'inconclusive',red)
        cases=ET.parse(root/'.cat-flow/reports/red.xml').getroot().findall('.//testcase')
        self.assertEqual(len(cases),1)
        failure=cases[0].find('failure')
        self.assertIsNotNone(failure)
        failure_text=failure.get('message','')+(failure.text or '')
        self.assertIn('expected false to be true' if framework=='vitest'
                      else 'Observed state/output not in CAT allowed outcome set',failure_text)
        self.assertIsNone(cases[0].find('error'))
        self.assertIsNone(cases[0].find('skipped'))
        # The observed failure belongs to the actual pre-change source.
        # A stale receipt cannot open implementation or cause review.
        production.write_text(baseline+'\n',encoding='utf-8')
        for stage,conditional in (('implementation',None),('red','inconclusive')):
            with self.assertRaisesRegex(cat_flow.Blocked,'current named Red failure evidence required'):
                cat_flow.handoff_work(wp,work,stage,conditional)
        production.write_text(baseline,encoding='utf-8')
        cat_flow.handoff_work(wp,work,'implementation')
        production.write_text(connection.correct,encoding='utf-8')
        self.assertEqual(cat_flow.guard_work(wp,work,'implementation','finish')['status'],'passed')
        green=cat_flow.command_work(wp,work,'green',True)
        self.assertEqual(green['observed_targets'],{ids[0]:'passed'},green)
        self.assertEqual(green['verdict'],'passed',green)
        cat_flow.queue_state_work(wp,work,green['evidence'])
        self.assertEqual(cat_queue.load(root/'Queue.json')[1]['items'][0]['status'],'done')

    def assert_prepared_sync(self, wp, production, connection, driver, *, external_action, stateful):
        root = wp.parent
        correct = connection.correct
        args = sync_args(wp, root)
        for phase in ('plan','sync','verify'):
            self.assertEqual(sync_main([phase,*args]),0,phase)
        self.assertEqual(sync_main(['run',*args,'--check-id','suite']),0)
        # Preserve the canonical suite, binding, Model and vectors
        # when a different implementation realizes the same behavior.
        generated_before={p:sha(p.read_bytes()) for p in (root/'tests/generated').glob('*')
                          if p.is_file() and p != driver}
        production.write_text(connection.alternative,encoding='utf-8')
        self.assertEqual(sync_main(['run',*args,'--check-id','suite']),0)
        self.assertEqual(generated_before,{p:sha(p.read_bytes()) for p in generated_before})
        production.write_text(connection.incorrect,encoding='utf-8')
        self.assertEqual(sync_main(['run',*args,'--check-id','suite']),2)
        if external_action:
            # Identical PI output/state; only actual delivery is
            # invalid. Neither sender-returned status nor a
            # synthesized expected action can turn this green.
            for bad in (correct.replace("'different'","'forbidden'"),
                        correct.replace("const response=await fetch(this.endpoint+'/audit',{method:'POST',body:'different'});",
                                        "const response={ok:true};"),
                        correct.replace("if(!response.ok) throw new Error('peer rejected delivery');",
                                        "await fetch(this.endpoint+'/audit',{method:'POST',body:'different'});")):
                self.assertNotEqual(bad,correct)
                production.write_text(bad,encoding='utf-8')
                self.assertEqual(sync_main(['run',*args,'--check-id','suite']),2)
            production.write_text(connection.alternative,encoding='utf-8')
            self.assertEqual(sync_main(['run',*args,'--check-id','suite']),0)
        if stateful:
            production.write_text(correct.replace('return {ready:this.ready};','return {};'),encoding='utf-8')
            self.assertEqual(sync_main(['run',*args,'--check-id','suite']),2)
            production.write_text(correct.replace('observe()', 'notObserve()'),encoding='utf-8')
            self.assertEqual(sync_main(['run',*args,'--check-id','suite']),2)
        self.assertFalse((root/'Queue.json').exists())

    def assert_prepared_connection(self, framework, *, direct=False, stateful=False, external_action=False,
                                   reuse_discovery=False, response_carrier=False, record_arguments=False,
                                   undefined_arguments=False, modular=False):
        # A thin driver delegates to the actual application dispatch boundary.
        # Before new TDD, that application has an existing ping operation but
        # no submit implementation. Missing submit output is a real semantic
        # failure, not a deliberately inverted answer or a broken import.
        for mode in ('spec-implementation','spec-test-sync'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root=Path(directory).resolve()
                real=real_runner_fixture(root,framework)
                if not real:
                    self.skipTest('requires the installed real runner fixture')
                argv,driver,_,_=real
                driver.unlink()
                (root/'src').mkdir()
                if direct:
                    connection = direct_connection(
                        mode, stateful=stateful, record_arguments=record_arguments,
                        undefined_arguments=undefined_arguments, response_carrier=response_carrier)
                elif external_action:
                    connection = action_connection()
                elif framework == 'vitest':
                    connection = vitest_connection()
                else:
                    connection = junit_connection()
                binding = connection.binding
                production = root / ('src/subject.ts' if framework == 'vitest' else 'src/Subject.java')
                generated = 'tests/generated/current.test.ts' if framework == 'vitest' else 'tests/generated/Current.java'
                runner_inputs = [] if framework == 'vitest' else [self.include_java_subject(root)]
                self.assertNotEqual(connection.incorrect, connection.correct)
                self.assertNotEqual(connection.alternative, connection.correct)
                if not direct:
                    self.assertNotIn('submit', connection.baseline)
                initial = connection.baseline if mode == 'spec-implementation' else connection.correct
                production.write_text(initial, encoding='utf-8')
                process,pi,tce=write_v2(root,False)
                if undefined_arguments:
                    pi.write_text(pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |',
                        '| input.enabled | receive | boolean | required |\n| input.undef | receive | boolean | undefined |\n| input.pos | receive | boolean | undefined |'),encoding='utf-8')
                if external_action:add_exact_action_source(process,pi,tce)
                if direct and not stateful:
                    process.write_text(process.read_text(encoding='utf-8').replace('| state.ready | boolean |\n',''),encoding='utf-8')
                    tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = true; ',''),encoding='utf-8')
                confirm_sources(process, pi, tce)
                driver_rel=driver.relative_to(root).as_posix()
                binding_rel='tests/Binding.json';bp=root/binding_rel
                wp=root/'Work.json'
                work = demo_work('demo.prepared', framework, mode, (process, pi, tce),
                                 evidence='fixture', binding=binding_rel)
                work['repositories'] = [{
                    'name': 'app', 'path': str(root), 'allowed_paths': ['src/**', 'tests/**', '.cat-flow/*', 'Queue.json'],
                    'production_paths': ['src/**'], 'test_paths': ['tests/**'],
                    'test_support_paths': [binding_rel] if direct else [binding_rel, driver_rel],
                }]
                if mode=='spec-implementation':
                    work['compilation'].update(queue='Queue.json',tests_output=generated)
                entry = None
                if reuse_discovery:
                    entry = self.configure_discovery(root, work, binding, pi, runner_inputs,
                                                     modular=modular, response_carrier=response_carrier)
                wp.write_bytes(cat_flow.json_bytes(work))
                for phase in ('process-closure','model','model-conformance','vectors'):
                    if phase in ('process-closure','model-conformance'):
                        outcome=cat_flow.conformance_work(wp,work,phase)
                        self.assertEqual(outcome['status'],'passed',outcome)
                        cat_flow.record_conformance_evidence(wp,work,phase,outcome)
                    else:
                        outcome=cat_flow.compile_work(wp,work,phase,False)
                        self.assertEqual(outcome['status'],'passed',outcome)
                model=compiler.decimal_integer.loads((root/'Model.json').read_bytes())
                vectors=compiler.decimal_integer.loads((root/'Vectors.json').read_bytes())
                name,row=cat_flow.test_renderers.select(cat_flow.ROOT,binding,technologies=work['technologies'])
                renderer,_=cat_flow.test_renderers.load(cat_flow.ROOT,name,row)
                ids=[renderer.suite_report_id(model,binding,v['id']) for v in vectors['cases']]
                inputs=[*([] if direct else [driver_rel]),binding_rel,production.relative_to(root).as_posix(),*runner_inputs]
                if mode=='spec-implementation':
                    for stage in ('red','green'):
                        work['checks'].append({'id':stage,'stage':stage,'runner':'junit','cwd':'@repo:app',
                                               'argv':argv,'test_ids':[ids[0]],'input_paths':inputs+[generated],
                                               'timeout_seconds':120})
                else:
                    work['checks'].append({'id':'suite','stage':'suite-run','runner':'junit','cwd':'@repo:app',
                                           'argv':argv,'test_ids':ids,'input_paths':inputs,'timeout_seconds':120})
                wp.write_bytes(cat_flow.json_bytes(work))
                self.assertEqual(cat_flow.validate(work),[])
                commit_fixture(root, 'fixture before connection preparation')
                self.assertFalse(bp.exists());self.assertFalse(driver.exists())
                binding = self.assert_preparation_handoff(
                    wp, work, production, bp, binding, entry,
                    record_arguments=record_arguments, response_carrier=response_carrier)
                bp.write_bytes(cat_flow.json_bytes(binding))
                if not direct:
                    driver.write_text(connection.adapter,encoding='utf-8')
                else:
                    # A test-support module cannot replace the actual source.
                    false_binding={**binding,'driver':'./driver.ts'}
                    with self.assertRaisesRegex(cat_flow.Blocked,'production scope'):
                        cat_flow.direct_callable_source(wp,work,false_binding,root/generated)
                finished=cat_flow.guard_work(wp,work,'test-preparation','finish')
                self.assertEqual(finished['status'],'passed',finished)
                pinned={p:sha(p.read_bytes()) for p in (bp,root/'Model.json',root/'Vectors.json',*(() if direct else (driver,)))}
                if mode=='spec-implementation':
                    self.assert_prepared_tdd(wp, work, production, connection, ids, framework,
                                             stateful=stateful, response_carrier=response_carrier)
                else:
                    self.assert_prepared_sync(wp, production, connection, driver,
                                              external_action=external_action, stateful=stateful)
                self.assertEqual(pinned,{p:sha(p.read_bytes()) for p in pinned})
                if direct:
                    self.assertFalse(driver.exists(),'direct generation must not require a handwritten Driver')

    def assert_current_item_tdd(self, framework):
        # Use exactly the existing real runner and Confirmed source fixture.
        # Unlike the independent suite-sync flow, this explicitly exercises
        # current-item generation, historical receipts and ordered transitions.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            real = real_runner_fixture(root, framework)
            if not real:
                self.skipTest('requires the installed real runner fixture')
            argv, driver, correct, incorrect = real
            original = driver.read_text(encoding='utf-8')
            self.assertEqual(original.count(correct),1)
            process,pi,tce = write_v2(root,False)
            confirm_sources(process, pi, tce)
            binding = driver_binding(framework)
            bp=root/'binding.json'
            bp.write_text(json.dumps(binding),encoding='utf-8')
            generated='tests/generated/current.test.ts' if framework=='vitest' else 'tests/generated/Current.java'
            wpath=root/'Work.json'
            work = demo_work('demo.tdd', framework, 'spec-implementation', (process, pi, tce))
            work['repositories'] = [{'name': 'app', 'path': str(root),
                                     'allowed_paths': ['tests/generated/*', '.cat-flow/*']}]
            work['compilation'].update(queue='Queue.json', tests_output=generated)
            # The inputs to the existing Compiler and independent model Gate
            # are Source files, not manually authored expected outcomes.
            wpath.write_text(json.dumps(work),encoding='utf-8')
            for gate in ('process-closure',):
                result=cat_flow.conformance_work(wpath,work,gate)
                self.assertEqual(result['status'],'passed',result)
            for phase in ('model','vectors','queue'):
                result=cat_flow.compile_work(wpath,work,phase,False)
                self.assertEqual(result['status'],'passed',result)
            result=cat_flow.conformance_work(wpath,work,'model-conformance')
            self.assertEqual(result['status'],'passed',result)
            m=root/'Model.json';v=root/'Vectors.json';q=root/'Queue.json'
            model=compiler.decimal_integer.loads(m.read_bytes())
            vectors=compiler.decimal_integer.loads(v.read_bytes())
            self.assertGreaterEqual(len(vectors['cases']),2)
            _,renderer,_=compiler.resolve_test_renderer(bp,technologies=work['technologies'])
            inputs=[generated,bp.name,driver.relative_to(root).as_posix()]
            if framework=='junit':
                inputs.append('run_junit_fixture.py')
            for index,item in enumerate(cat_queue.load(q)[1]['items']):
                target=renderer.suite_report_id(model,binding,item['vector_ref'])
                for stage in ('red','green'):
                    work['checks'].append({'id':f'{stage}-{index}','stage':stage,'runner':'junit',
                                           'cwd':'@repo:app','argv':argv,'test_ids':[target],
                                           'input_paths':inputs,'timeout_seconds':120})
            wpath.write_text(json.dumps(work),encoding='utf-8')
            commit_fixture(root)
            for index,item in enumerate(cat_queue.load(q)[1]['items']):
                result=cat_flow.compile_work(wpath,work,'tests',False)
                self.assertEqual(result['status'],'passed',result)
                if index==1:
                    # The old implementation allowed a redeclared check ID
                    # to destroy the accepted first item's real XML/receipt.
                    receipt=root/'.cat-flow/evidence/green-0.json'
                    report=root/'.cat-flow/reports/green-0.xml'
                    before={p:p.read_bytes() for p in (q,receipt,report)}
                    rerun=cat_flow.compile_work(wpath,work,'queue',False)
                    self.assertEqual(rerun['status'],'blocked',rerun)
                    self.assertIn('Queue contains completed items',rerun['stderr'])
                    old=next(c for c in work['checks'] if c['id']=='green-0')
                    original_target=old['test_ids']
                    old['test_ids']=[renderer.suite_report_id(model,binding,item['vector_ref'])]
                    wpath.write_text(json.dumps(work),encoding='utf-8')
                    with self.assertRaisesRegex(cat_flow.Blocked,'completed Queue item'):
                        cat_flow.command_work(wpath,work,'green-0',True)
                    old['test_ids']=original_target
                    wpath.write_text(json.dumps(work),encoding='utf-8')
                    self.assertEqual(before,{p:p.read_bytes() for p in before})
                driver.write_text(original.replace(correct,incorrect),encoding='utf-8')
                red=cat_flow.command_work(wpath,work,f'red-{index}',True)
                target=renderer.suite_report_id(model,binding,item['vector_ref'])
                self.assertEqual(red['observed_targets'],{target:'failed'},red)
                self.assertEqual(red['verdict'],'inconclusive',red)
                self.assertIn('target Red failure observed',red['reason'])
                driver.write_text(original,encoding='utf-8')
                green=cat_flow.command_work(wpath,work,f'green-{index}',True)
                self.assertEqual(green['verdict'],'passed',green)
                self.assertEqual(green['observed_targets'],{target:'passed'},green)
                self.assertEqual(green['input_sha256'][generated],sha((root/generated).read_bytes()))
                cat_flow.queue_state_work(wpath,work,green['evidence'])
            # Earlier generated bytes have now been replaced by the last
            # current item. Verify them by deterministic reconstruction.
            verified=cat_queue_evidence.verify(work['id'],q,m,v,
                root/'.cat-flow'/'evidence',binding_path=bp,technologies=work['technologies'])
            self.assertEqual(sum(map(len,verified.values())),len(vectors['cases']))
            self.assertTrue(all(item['status']=='done' for item in cat_queue.load(q)[1]['items']))

    def test_confirmed_process_tdd_final_regression_real_vitest(self):
        self.assert_final_regression('vitest')

    def test_same_confirmed_source_tdd_final_regression_real_junit(self):
        self.assert_final_regression('junit')

    def test_confirmed_process_exact_action_regression_real_vitest(self):
        self.assert_final_regression('vitest',exact_action=True)

    def test_same_confirmed_source_exact_action_regression_real_junit(self):
        self.assert_final_regression('junit',exact_action=True)

    def test_confirmed_process_exact_action_suite_real_vitest(self):
        self.assert_suite('vitest',exact_action=True)

    def test_same_confirmed_source_exact_action_suite_real_junit(self):
        self.assert_suite('junit',exact_action=True)

    def test_confirmed_process_independent_http_boundary_and_tce_aggregate(self):
        self.assert_final_regression('vitest',independent_boundary=True)

    def test_confirmed_process_real_structural_and_tce_aggregate(self):
        self.assert_final_regression('vitest',typed_boundary=True)

    def test_confirmed_process_complete_cli(self):
        for domain in (False, True):
            with self.subTest(domain=domain):
                self.assert_final_regression('vitest', typed_boundary=True, complete=True, domain=domain)

    @unittest.skipUnless(os.environ.get('CAT_LIVE_SERVICE_SMOKE_DIR') and os.environ.get('CAT_SYNC_VITEST_ENTRY'),
                         'requires isolated Nest and Vitest toolchains')
    def test_nest_composed_cli(self):
        from unittest.mock import patch
        with patch.dict(os.environ):
            os.environ.pop('DATABASE_URL',None)
            self.assert_final_regression('vitest',typed_boundary=True,complete=True,nest=True)

    def complete_cli(self, wp, production, correct, domain, nest):
        def cli(command, *args, exit_code=0):
            proc=subprocess.run([sys.executable,cat_flow.__file__,command,'--work',str(wp),*args],
                                capture_output=True,encoding='utf-8',timeout=150)
            self.assertEqual(proc.returncode,exit_code,(command,args,proc.stdout[-900:],proc.stderr[-900:]))
            return json.loads(proc.stdout)
        for key in ('process-closure','model','model-conformance','vectors','queue','obligations'):
            result=(cli('obligations') if key=='obligations' else
                    cli('conformance' if key in ('process-closure','model-conformance') else 'compile','--kind',key))
            self.assertEqual(result['status'],'passed',result)
        for index in range(2):
            cli('compile','--kind','tests')
            red=cli('run','--id',f'red-{index}','--execute')
            self.assertEqual(list(red['observed_targets'].values()),['failed'])
            cli('handoff','--stage','implementation')
            production.write_text(correct.replace('return enabled;', 'return true;') if index==0 else correct,encoding='utf-8')
            cli('guard','--stage','implementation','--phase','finish')
            green=cli('run','--id',f'green-{index}','--execute')
            self.assertEqual(green['verdict'],'passed',green)
            cli('queue-state','--evidence',green['evidence'])
        cli('compile','--kind','regression')
        cli('run','--id','final-regression','--execute')
        if domain:
            missing=cli('conformance','--kind','implementation-conformance')
            self.assertEqual(missing['status'],'inconclusive')
            pending=json.loads(Path(missing['evaluated_obligations']).read_bytes())['items']
            self.assertEqual(next(o['status'] for o in pending if o['id']=='normative-rule.isolation'),'not-run')
            cli('run','--id','isolation','--execute')
        if nest:
            cli('run','--id','service','--execute')
        gate=cli('conformance','--kind','implementation-conformance')
        self.assertEqual(gate['tce_test_evidence']['status'],'passed',gate['reason'])
        items=json.loads(Path(gate['evaluated_obligations']).read_bytes())['items']
        self.assertEqual({o['id']:o['status'] for o in items if o['status']!='passed'}, {})
        self.assertEqual(gate['status'],'passed',gate['reason'])
        self.assertEqual(cli('status')['gates']['implementation-conformance']['status'],'passed')
        self.assertEqual(cli('route','--stage','implementation-conformance')['on_result']['passed'],'integration')
        def evaluate(status):
            result=cli('conformance','--kind','implementation-conformance',exit_code=2 if status=='blocked' else 0)
            self.assertEqual(result['status'],status,result['reason'])
            return {o['id']:o for o in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
        if nest:
            adapter=wp.parent/'src/api.cjs'
            adapter.write_text(adapter.read_text(encoding='utf-8').replace('return submit','Date.now();return submit'),encoding='utf-8')
            cli('run','--id','final-regression','--execute')
            cli('run','--id','service','--execute')
            partial=evaluate('inconclusive')
            self.assertEqual(partial['interface-set.closed']['status'],'passed')
            self.assertEqual(partial['capability.closed-set']['status'],'inconclusive')
        elif domain:
            rule='normative-rule.isolation'
            self.assertEqual(next(o for o in items if o['id']==rule)['status'],'passed')
            # Replace only this fixture's link. Do not mutate the shared installation.
            runner=wp.parent/'node_modules/vitest'
            installed=runner.resolve()
            runner.unlink()
            runner.mkdir()
            shutil.copyfile(installed/'package.json',runner/'package.json')
            (runner/'vitest.mjs').write_bytes((installed/'vitest.mjs').read_bytes()+b'\n')
            self.assertEqual(cli('status')['gates']['implementation-conformance']['status'],'stale')
            shutil.rmtree(runner)
            runner.symlink_to(installed,target_is_directory=True)
            verifier=wp.parent/'tests/isolation.test.ts'
            approved=verifier.read_bytes()
            # Vitest matches file substrings. Equal target names from another
            # file must not discharge the approved verification contract.
            alias=wp.parent/'tests/other/tests/isolation.test.ts'
            alias.parent.mkdir(parents=True)
            alias.write_bytes(approved.replace(b"../src/subject",b"../../../src/subject"))
            config=wp.parent/'vitest.config.mjs'
            config.write_text("export default {test:{include:['tests/other/tests/isolation.test.ts']}}",encoding='utf-8')
            cli('run','--id','isolation','--execute')
            item=evaluate('inconclusive')[rule]
            self.assertEqual(item['domain_check']['status'],'passed')
            self.assertIn('another test module',item['reason'])
            config.unlink()
            alias.unlink()
            verifier.write_bytes(approved.replace(b'expect(submit(input)).not.toBe(submit(input))',b'expect(true).toBe(true)'))
            self.assertEqual(cli('status')['gates']['implementation-conformance']['status'],'stale')
            cli('run','--id','isolation','--execute')
            item=evaluate('inconclusive')[rule]
            self.assertEqual(item['domain_check']['status'],'passed')
            self.assertIn('unapproved domain verifier',item['reason'])
            verifier.write_bytes(approved)
            production.write_text('const fixed={accepted:true}; export function submit(enabled:boolean){'
                                  'return enabled ? fixed : {accepted:false};}',encoding='utf-8')
            cli('run','--id','final-regression','--execute')
            cli('run','--id','isolation','--execute',exit_code=2)
            item=evaluate('blocked')[rule]
            self.assertEqual(item['status'],'failed',item)
        else:
            alternate='export function submit(enabled:boolean){return {accepted:enabled===true};}'
            production.write_text(alternate,encoding='utf-8')
            self.assertEqual(cli('status')['gates']['implementation-conformance']['status'],'stale')
            cli('run','--id','final-regression','--execute')
            evaluate('passed')
            production.write_text(alternate+' export function extra(){return true;}',encoding='utf-8')
            cli('run','--id','final-regression','--execute')
            self.assertEqual(evaluate('blocked')['interface-set.closed']['status'],'failed')
            # Static counterexamples only. Never invoke the new external call.
            for body in ('return {accepted:Date.now()};',
                         'fetch("https://example.invalid/");return {accepted:enabled};'):
                production.write_text('export function submit(enabled:boolean){'+body+'}',encoding='utf-8')
                self.assertEqual(evaluate('blocked')['capability.closed-set']['status'],'failed')
            production.write_text('export function submit(enabled:boolean){return JSON.parse(JSON.stringify({accepted:enabled}));}',encoding='utf-8')
            cli('run','--id','final-regression','--execute')
            self.assertEqual(evaluate('inconclusive')['interface-set.closed']['status'],'inconclusive')

    def write_regression_subject(self, root, framework, driver, argv):
        binding = driver_binding(framework)
        runner_inputs = []
        if framework=='vitest':
            generated='tests/generated/current.test.ts'
            production=root/'src/subject.ts'
            correct="""export class Subject {
  constructor(private ready: boolean) {}
  submit(enabled: boolean) { if (enabled) this.ready=true; return enabled; }
  observe() { return this.ready; }
}
"""
            driver.write_text("""import {Subject} from '../../src/subject';
export function createDriver() {
  let subject: Subject;
  return {
    async prepare(before: Record<string, unknown>) { subject = new Subject(before['state.ready'] as boolean); },
    async trigger(_id: string, input: Record<string, unknown>) { return {'output.accepted': subject.submit(input['input.enabled'] as boolean)}; },
    async observeState() { return {'state.ready': subject.observe()}; },
  };
}
""",encoding='utf-8')
            # Exercise the existing bounded Vitest execution inspector too.
            argv=['node','node_modules/vitest/vitest.mjs','run',generated,'--reporter=junit','--outputFile={report}']
        else:
            generated='tests/generated/Current.java'
            production=root/'src/Subject.java'
            correct="""package cat.generated;
public class Subject {
  private boolean ready;
  public Subject(boolean ready) { this.ready=ready; }
  public boolean submit(boolean enabled) { if (enabled) ready=true; return enabled; }
  public boolean observe() { return ready; }
}
"""
            driver.write_text("""package cat.generated;
import java.util.*;
public class SyncDriver {
  private Subject subject;
  public void prepare(Map<String,Object> before,Map<String,Object> input) { subject=new Subject((Boolean)before.get("state.ready")); }
  public Map<String,Object> trigger(String id,Map<String,Object> input) { return Map.of("output.accepted",subject.submit((Boolean)input.get("input.enabled"))); }
  public Map<String,Object> observeState() { return Map.of("state.ready",subject.observe()); }
}
""",encoding='utf-8')
            runner_inputs.append(self.include_java_subject(root))
        return production, correct, generated, binding, runner_inputs, argv

    def write_typed_boundary(self, root, driver):
        self.install_local_compiler(root)
        (root/'tsconfig.json').write_text(json.dumps({'compilerOptions':{'strict':True},'files':['src/subject.ts']}),encoding='utf-8')
        correct="""function decide(enabled:boolean){return enabled;}
export function submit(enabled:boolean){return {accepted:decide(enabled)};}
"""
        driver.write_text("""import {submit} from '../../src/subject';
export function createDriver(){
  return {async prepare(){},async observeState(){return {};},
    async trigger(_id:string,input:Record<string,unknown>){
      return {'output.accepted':submit(input['input.enabled'] as boolean).accepted};
    }};
}
""",encoding='utf-8')
        # These are technical correspondences of the actual raw
        # callable, not an alternate Source or manufactured proof.
        (root/'Conformance.json').write_text(json.dumps({
            'schema':'cat-typescript-conformance-binding/v1','repository':'app',
            'source_globs':['src/subject.ts'],'public_entrypoints':['src/subject.ts'],
            'interface_symbols':{'submit':'reply'},'capabilities':{},
            'capability_analysis':'typed-data-functions/v1',
            'input_parameter_fields':{'submit':{'operation':'submit_op','fields':['input.enabled']}},
            'return_record_fields':{'submit':{'accepted':'output.accepted'}}}),encoding='utf-8')
        (root/'Typecheck.json').write_text(json.dumps({
            'schema':'cat-project-typecheck/v1','repository':'app',
            'projects':[{'config':'tsconfig.json','compiler':'tsc'}]}),encoding='utf-8')
        return correct

    def assert_action_regression(self, wp, work, production, correct, gate, targets):
        # The wrong action value alone invalidates the same outcome;
        # the output and state remain unchanged. The historical Green
        # receipts must not authorize this changed production source.
        production.write_text(correct.replace('"different"','"forbidden"'),encoding='utf-8')
        bad_action=cat_flow.command_work(wp,work,'final-regression',True)
        self.assertEqual(bad_action['verdict'],'blocked',bad_action)
        self.assertEqual(bad_action['observed_targets'],{targets[0]:'failed',targets[1]:'passed'},bad_action)
        self.assertEqual(gate('implementation-conformance')['tce_test_evidence']['status'],'blocked')
        cat_flow.handoff_work(wp,work,'implementation')
        production.write_text(correct.replace('"different"','"another"'),encoding='utf-8')
        self.assertEqual(cat_flow.guard_work(wp,work,'implementation','finish')['status'],'passed')
        self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],'passed')

    def assert_http_regression(self, wp, work, production, correct, gate, raw_check):
        self.assertEqual(cat_flow.command_work(wp,work,'raw-boundary',True)['verdict'],'passed')
        for value,tce_verdict in (
            ('{accepted:subject.submit(enabled),debug:true}','passed'),
            ('{}','blocked'),
            ('{accepted:"yes"}','blocked'),
        ):
            production.write_text(correct.replace('{accepted:subject.submit(enabled)}',value),encoding='utf-8')
            self.assertEqual(cat_flow.check_evidence_status(wp,work,raw_check)['status'],'stale')
            self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],tce_verdict)
            self.assertEqual(cat_flow.command_work(wp,work,'raw-boundary',True)['verdict'],'blocked')
            rejected=gate('implementation-conformance')
            self.assertEqual(rejected['tce_test_evidence']['status'],tce_verdict,rejected)
            self.assertEqual(rejected['implementation_checks']['raw-boundary']['status'],'blocked',rejected)
            self.assertEqual(rejected['status'],'blocked',rejected)
        # A different implementation of the same boundary must recover both checks.
        production.write_text(correct.replace('{accepted:subject.submit(enabled)}',
            '{accepted:!!subject.submit(enabled)}'),encoding='utf-8')
        self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],'passed')
        self.assertEqual(cat_flow.command_work(wp,work,'raw-boundary',True)['verdict'],'passed')

    def assert_typed_regression(self, wp, work, production, correct, gate):
        # Same actual TCE output, but extra raw return coordinate.
        production.write_text(correct.replace('{accepted:decide(enabled)}','{accepted:decide(enabled),debug:true}'),encoding='utf-8')
        stale=gate('implementation-conformance')
        self.assertNotEqual(stale['tce_test_evidence']['status'],'passed',stale)
        self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],'passed')
        excess=gate('implementation-conformance')
        self.assertEqual(excess['status'],'blocked',excess)
        self.assertEqual(excess['tce_test_evidence']['status'],'passed',excess)
        items={i['id']:i['status'] for i in json.loads(Path(excess['evaluated_obligations']).read_bytes())['items']}
        self.assertEqual(items['interface.reply'],'failed',excess)
        self.assertEqual(items['implementation-constraint.typescript'],'passed',excess)
        # The transpiling runtime can execute the same behavior
        # despite a real compiler error. Independent tech rejection
        # is not an Interface refutation or failed TCE.
        production.write_text(correct+'\nconst invalid:boolean="wrong";\n',encoding='utf-8')
        self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],'passed')
        rejected=gate('implementation-conformance')
        self.assertEqual(rejected['status'],'blocked',rejected)
        self.assertEqual(rejected['tce_test_evidence']['status'],'passed',rejected)
        self.assertTrue(any(x['technology']=='TypeScript' and x.get('constraint_contract')=='cat-project-typecheck/v1'
                            and x['status']=='blocked' for x in rejected['technology_results']),rejected)
        items={i['id']:i['status'] for i in json.loads(Path(rejected['evaluated_obligations']).read_bytes())['items']}
        self.assertEqual(items['interface.reply'],'inconclusive',rejected)
        self.assertEqual(items['implementation-constraint.typescript'],'inconclusive',rejected)
        production.write_text(correct,encoding='utf-8')
        self.assertEqual(cat_flow.command_work(wp,work,'final-regression',True)['verdict'],'passed')

    def assert_regression_evidence(self, wp, work, gate, framework, history, regression, dependency,
                                   *, independent_boundary, typed_boundary):
        root = wp.parent
        result=gate('implementation-conformance')
        if independent_boundary:
            self.assertEqual(result['implementation_checks']['raw-boundary']['status'],'passed',result)
        self.assertEqual(result['tce_test_evidence']['status'],'passed',result)
        self.assertEqual(result['tce_test_evidence']['verified'],2,result)
        self.assertEqual(result['status'],'inconclusive',result)  # remaining boundary obligations are unproved
        if typed_boundary:
            items={i['id']:i['status'] for i in json.loads(Path(result['evaluated_obligations']).read_bytes())['items']}
            self.assertEqual(items['interface.reply'],'passed',result)
            self.assertEqual(items['capability.closed-set'],'passed',result)
            self.assertEqual(items['implementation-constraint.typescript'],'passed',result)
            self.assertEqual(items['interface-set.closed'],'inconclusive',result)
        if framework=='vitest':
            tech=next(x for x in result['technology_results'] if x['technology']=='Vitest')
            self.assertEqual(tech['status'],'passed',tech)
        self.assertEqual(history,{p:p.read_bytes() for p in history})
        status=cat_flow.status_work(wp,work)
        self.assertEqual(status['applicable_checks'],['final-regression','raw-boundary'] if independent_boundary else ['final-regression'])
        self.assertEqual(cat_flow.check_evidence_status(wp,work,regression)['status'],'passed')
        # The regression must be fresh across declared repositories, even
        # when the test command runs in only one repository.
        if not typed_boundary:
            dependency.write_text('modified',encoding='utf-8')
            self.assertEqual(cat_flow.check_evidence_status(wp,work,regression)['status'],'stale')
            self.assertEqual(gate('implementation-conformance')['tce_test_evidence']['status'],'inconclusive')
            dependency.write_text('dependency',encoding='utf-8')
            self.assertEqual(cat_flow.check_evidence_status(wp,work,regression)['status'],'passed')
        result=gate('implementation-conformance')
        receipt=root/'.cat-flow/evidence/final-regression.json'
        report=root/'.cat-flow/reports/final-regression.xml'
        for path in (receipt,report):
            original=path.read_bytes();path.write_bytes(original+b' ')
            self.assertEqual(cat_flow.conformance_evidence_status(wp,work,'implementation-conformance')['status'],'stale')
            path.write_bytes(original)
        self.assertEqual(history,{p:p.read_bytes() for p in history})

    def assert_final_regression(self,framework,exact_action=False,independent_boundary=False,typed_boundary=False,
                                complete=False,domain=False,nest=False):
        # This is a synthetic Confirmed source and a real application subject.
        # The thin Driver only delegates; the oracle remains in generated code.
        with tempfile.TemporaryDirectory(dir=os.environ.get('CAT_LIVE_SERVICE_SMOKE_DIR') if nest else None) as directory:
            base=Path(directory).resolve();root=base/'app';root.mkdir()
            other=base/'other';other.mkdir();dependency=other/'subject.txt'
            dependency.write_text('dependency',encoding='utf-8')
            real=real_runner_fixture(root,framework)
            if not real:
                self.skipTest('requires the installed real runner fixture')
            argv,driver,_,_=real
            (root/'src').mkdir()
            production, correct, generated, binding, runner_inputs, argv = self.write_regression_subject(
                root, framework, driver, argv)
            needle = 'return enabled;'
            if typed_boundary:
                correct = self.write_typed_boundary(root, driver)
                if complete and not nest:
                    path=root/'Conformance.json'
                    mapping=json.loads(path.read_bytes())
                    mapping['module_boundary']={'entry':'src/subject.ts','peer':'demo.user'}
                    path.write_bytes(cat_flow.json_bytes(mapping))
                    binding.update(driver='../../src/subject.ts',direct_callable={
                        'export':'submit','parameters':['input.enabled'],'return_fields':{'accepted':'output.accepted'}})
                    if domain:
                        correct=correct.replace('accepted:decide(enabled)','accepted:decide(enabled) ? true : false')
            if independent_boundary:
                correct = add_http_boundary(root, driver, correct)
                runner_inputs.append('tests/http-client.ts')
            if exact_action:
                production,correct=exact_action_subject(root,framework,driver)
                binding.update(semantic_value_transport='cat-exact-values/v2',action_transport='cat-driver-actions/v1')
            production.write_text(correct.replace(needle,'return false;'),encoding='utf-8')
            process,pi,tce=write_v2(root,False)
            if exact_action:add_exact_action_source(process,pi,tce)
            if typed_boundary:
                process.write_text(process.read_text(encoding='utf-8').replace('| state.ready | boolean |\n',''),encoding='utf-8')
                tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = true; ',''),encoding='utf-8')
                pi.write_text(pi.read_text(encoding='utf-8').replace('| submit_op | accept | submit |',
                    '| submit_op | accept | submit |\n| reply | provide | — |'),encoding='utf-8')
            confirm_sources(process, pi, tce, decision_ref="https://example.org/synthetic-test-only")
            bp=root/'binding.json';bp.write_bytes(cat_flow.json_bytes(binding))
            wp=root/'Work.json'
            work={'schema':'cat-work/v1','id':'demo.regression','entry':'confirmed-spec','mode':'implementation',
                  'flow':'spec-implementation','work_kind':'implementation','issue_ref':'issue:synthetic-test-only',
                  'project_entry_ref':'https://example.org/fixture','normative':[{'uri':'https://example.org/synthetic-test-only'}],
                  'evidence':[{'uri':'https://example.org/fixture'}],
                  'specification':{'status':'confirmed','decision_ref':'https://example.org/synthetic-test-only','artifact_refs':[]},
                  'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
                  'technologies':['Vitest' if framework=='vitest' else 'JUnit'],
                  'repositories':[{'name':'app','path':str(root),'allowed_paths':['src/**','tests/**','Queue.json','.cat-flow/*'],
                                   'production_paths':['src/**'],'test_paths':['tests/**']},
                                  {'name':'other','path':str(other),'allowed_paths':['subject.txt'],'production_paths':['subject.txt']}],
                  'checks':[],'gates':[],
                  'compilation':{'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,
                                 'model':'Model.json','vectors':'Vectors.json','queue':'Queue.json','binding':bp.name,
                                 'tests_output':generated,'obligations':'Obligations.json','allow_draft':False}}
            if typed_boundary:
                work['technologies'].append('TypeScript')
                work['repositories']=work['repositories'][:1]
                work['repositories'][0]['production_paths']=['src/subject.ts']
                work['compilation'].update(conformance_binding='Conformance.json',technology_constraints='Typecheck.json')
            if domain:
                add_domain_contract(root,work)
            if nest:
                add_service(root,work,driver,runner_inputs)
            wp.write_bytes(cat_flow.json_bytes(work))
            def gate(kind):
                return cat_flow.record_conformance_evidence(wp,work,kind,cat_flow.conformance_work(wp,work,kind))
            for phase in ('process-closure','model','model-conformance','vectors','queue','obligations'):
                result=(gate(phase) if phase in ('process-closure','model-conformance') else
                        cat_flow.obligations_work(wp,work) if phase=='obligations' else
                        cat_flow.compile_work(wp,work,phase,False))
                self.assertEqual(result['status'],'passed',result)
            model=compiler.decimal_integer.loads((root/'Model.json').read_bytes())
            vectors=compiler.decimal_integer.loads((root/'Vectors.json').read_bytes())
            self.assertEqual(len(vectors['cases']),2)
            self.assertEqual([c['input']['input.enabled'] for c in vectors['cases']],[True,False])
            _,renderer,_=compiler.resolve_test_renderer(bp,technologies=work['technologies'])
            inputs=[generated,bp.name,driver.relative_to(root).as_posix(),production.relative_to(root).as_posix(),*runner_inputs]
            if complete and not nest:
                inputs.remove(driver.relative_to(root).as_posix())
            def check(key,stage,ids):
                return {'id':key,'stage':stage,'runner':'junit','cwd':'@repo:app','argv':argv,'test_ids':ids,
                        'input_paths':inputs,'timeout_seconds':120}
            for index,vector in enumerate(vectors['cases']):
                for stage in ('red','green'):
                    work['checks'].append(check(f'{stage}-{index}',stage,[renderer.suite_report_id(model,binding,vector['id'])]))
            targets=renderer.selected_report_ids(model,binding,[v['id'] for v in vectors['cases']])
            regression=check('final-regression','regression',targets)
            work['checks'].append(regression)
            if independent_boundary:
                raw_check={'id':'raw-boundary','stage':'implementation-conformance','runner':'junit',
                           'cwd':'@repo:app','argv':['node','node_modules/vitest/vitest.mjs','run',
                               'tests/raw-boundary.test.ts','--reporter=junit','--outputFile={report}'],
                           'test_ids':['raw boundary > complete response'],
                           'input_paths':['tests/raw-boundary.test.ts','tests/http-client.ts',
                                          production.relative_to(root).as_posix()],
                           'timeout_seconds':120}
                work['checks'].append(raw_check)
            wp.write_bytes(cat_flow.json_bytes(work));self.assertEqual(cat_flow.validate(work),[])
            for repo in (root,other):
                commit_fixture(repo)
            if complete:
                return self.complete_cli(wp,production,correct,domain,nest)
            q=root/'Queue.json'
            for index,vector in enumerate(vectors['cases']):
                result=cat_flow.compile_work(wp,work,'tests',False)
                self.assertEqual(result['status'],'passed',result)
                if index==0:
                    current=(root/generated).read_bytes()
                    self.assertEqual(cat_flow.compile_work(wp,work,'regression',False)['status'],'blocked')
                    self.assertEqual((root/generated).read_bytes(),current)
                    with self.assertRaisesRegex((cat_flow.Blocked,compiler.Blocked),'Queue items done'):
                        cat_flow.command_work(wp,work,'final-regression',True)
                red=cat_flow.command_work(wp,work,f'red-{index}',True)
                self.assertEqual(list(red['observed_targets'].values()),['failed'],red)
                self.assertEqual(red['verdict'],'inconclusive',red)
                handoff=cat_flow.handoff_work(wp,work,'implementation')
                self.assertEqual(handoff['guard']['status'],'passed',handoff)
                production.write_text(correct.replace(needle,'return '+('true' if index==0 else 'false')+';'),encoding='utf-8')
                self.assertEqual(cat_flow.guard_work(wp,work,'implementation','finish')['status'],'passed')
                green=cat_flow.command_work(wp,work,f'green-{index}',True)
                self.assertEqual(green['verdict'],'passed',green)
                moved=cat_flow.queue_state_work(wp,work,green['evidence'])
                self.assertEqual(moved['next_stage'],'tests' if index==0 else 'regression')
            history={p:p.read_bytes() for p in [q,*sorted((root/'.cat-flow/evidence').glob('green-*.json')),
                                                *sorted((root/'.cat-flow/reports').glob('green-*.xml'))]}
            missing=gate('implementation-conformance')
            self.assertEqual(missing['tce_test_evidence']['history_status'],'passed',missing)
            self.assertEqual(missing['tce_test_evidence']['regression']['status'],'not-run',missing)
            self.assertEqual(missing['tce_test_evidence']['status'],'inconclusive',missing)
            out=cat_flow.compile_work(wp,work,'regression',False)
            self.assertEqual(out['status'],'passed',out);self.assertEqual(out['test_ids'],targets)
            canonical=(root/generated).read_bytes()
            regression['test_ids']=targets[:1]
            with self.assertRaisesRegex(cat_flow.Blocked,'every canonical selected vector'):
                cat_flow.command_work(wp,work,'final-regression',True)
            regression['test_ids']=targets
            (root/generated).write_bytes(canonical+b' ')
            with self.assertRaisesRegex(cat_flow.Blocked,'differs from canonical full selection'):
                cat_flow.command_work(wp,work,'final-regression',True)
            (root/generated).write_bytes(canonical)
            bad=cat_flow.command_work(wp,work,'final-regression',True)
            self.assertEqual(bad['verdict'],'blocked',bad)
            self.assertEqual(bad['observed_targets'],{targets[0]:'failed',targets[1]:'passed'},bad)
            if independent_boundary:
                raw=cat_flow.command_work(wp,work,'raw-boundary',True)
                self.assertEqual(raw['verdict'],'passed',raw)
            failed=gate('implementation-conformance')
            if independent_boundary:
                self.assertEqual(failed['implementation_checks']['raw-boundary']['status'],'passed',failed)
            self.assertEqual(failed['tce_test_evidence']['status'],'blocked',failed)
            self.assertEqual(failed['tce_test_evidence']['history_status'],'passed',failed)
            self.assertEqual(failed['status'],'blocked',failed)
            if typed_boundary:
                items={i['id']:i['status'] for i in json.loads(Path(failed['evaluated_obligations']).read_bytes())['items']}
                self.assertEqual(items['interface.reply'],'passed',failed)
                self.assertEqual(items['capability.closed-set'],'passed',failed)
                self.assertEqual(items['implementation-constraint.typescript'],'passed',failed)
            # Repair the actual selected-vector failure with the existing
            # production-only Agent guard. The completed Queue is not reset.
            self.assertEqual(cat_flow.route(work,'regression')['on_result']['failed'],'implementation')
            handoff=cat_flow.handoff_work(wp,work,'implementation')
            self.assertIsNone(handoff['current_queue_item'])
            self.assertEqual(handoff['guard']['regression_baseline']['failed_test_ids'],[targets[0]])
            self.assertEqual(handoff['stale_inputs'],[])
            with self.assertRaisesRegex(cat_flow.Blocked,'finish pending Agent guard'):
                cat_flow.command_work(wp,work,'final-regression',True)
            production.write_text(correct,encoding='utf-8')
            finished=cat_flow.guard_work(wp,work,'implementation','finish')
            self.assertEqual(finished['status'],'passed',finished)
            self.assertEqual(finished['next_stage'],'regression')
            self.assertEqual(cat_flow.check_evidence_status(wp,work,regression)['status'],'stale')
            with self.assertRaisesRegex(cat_flow.Blocked,'current observed regression failure required'):
                cat_flow.handoff_work(wp,work,'implementation')
            good=cat_flow.command_work(wp,work,'final-regression',True)
            self.assertEqual(good['verdict'],'passed',good)
            self.assertEqual(good['observed_targets'],{t:'passed' for t in targets},good)
            if exact_action:
                self.assert_action_regression(wp, work, production, correct, gate, targets)
            if independent_boundary:
                self.assert_http_regression(wp, work, production, correct, gate, raw_check)
            if typed_boundary:
                self.assert_typed_regression(wp, work, production, correct, gate)
            self.assert_regression_evidence(wp, work, gate, framework, history, regression, dependency,
                                            independent_boundary=independent_boundary, typed_boundary=typed_boundary)


    def check_report_layout(self, args, root, workpath, work, layout):
        from unittest.mock import patch
        evidence = root / ".cat-flow/evidence"
        check = workpath.parent / ".cat-flow/evidence/suite.json"
        xml = workpath.parent / ".cat-flow/reports/suite.xml"
        if layout == "collision":
            for phase in ("plan", "sync", "verify"):
                self.assertEqual(sync_main([phase, *args]), 0)
            with patch("cat_spec_test_sync.run_declared_check", side_effect=AssertionError("runner called")):
                self.assertEqual(sync_main(["run", *args, "--check-id", "test-suite-execution"]), 2)
            options = ["--report-path", ".cat-flow/evidence/other.json"]
            self.assertEqual(sync_main(["run", *args, "--check-id", "test-suite-execution", *options]), 0)
            self.assertEqual(sync_main(["report", *args, *options]), 0)
            return
        for name in ("test-suite-execution", "custom"):
            options = [] if name == "test-suite-execution" else ["--report-path", ".cat-flow/evidence/custom.json"]
            for _ in range(2):
                for phase in ("plan", "sync", "verify"):
                    self.assertEqual(sync_main([phase, *args]), 0, phase)
                if layout == "colocated" and not options:
                    with patch("cat_spec_test_sync.run_declared_check", side_effect=AssertionError("runner called")):
                        self.assertEqual(sync_main(["run", *args, "--check-id", "suite",
                                                    "--report-path", ".cat-flow/evidence/suite.json"]), 2)
                self.assertEqual(sync_main(["run", *args, "--check-id", "suite", *options]), 0)
                self.assertEqual(sync_main(["report", *args, *options]), 0)
                report = evidence / (name + ".json")
                self.assertEqual(cat_flow.check_evidence_status(workpath, work, work["checks"][0])["status"], "passed")
                if layout == "external":
                    other = evidence / "another.py"
                    other.write_text("changed")
                    self.assertEqual(sync_main(["report", *args, *options]), 2)
                    other.unlink()
                for file in (report, check, xml, root / ".cat-flow/test-suite-manifest.json"):
                    saved = file.read_bytes()
                    file.write_bytes(b"{}")
                    self.assertEqual(sync_main(["report", *args, *options]), 2)
                    file.write_bytes(saved)
                self.assertEqual(sync_main(["report", *args, *options]), 0)
        protected = evidence / "foreign.json"
        protected.write_text("{}")
        before = [path.read_bytes() for path in (protected, check, xml, report)]
        with patch("cat_spec_test_sync.run_declared_check", side_effect=AssertionError("runner called")):
            self.assertEqual(sync_main(["run", *args, "--check-id", "suite",
                                        "--report-path", ".cat-flow/evidence/foreign.json"]), 2)
        self.assertEqual(before, [path.read_bytes() for path in (protected, check, xml, report)])
        subprocess.run(["git", "-C", str(root), "add", "-f", str(report)], check=True)
        with patch("cat_spec_test_sync.run_declared_check", side_effect=AssertionError("runner called")):
            self.assertEqual(sync_main(["run", *args, "--check-id", "suite", *options]), 2)
        self.assertEqual(before, [path.read_bytes() for path in (protected, check, xml, report)])
        subprocess.run(["git", "-C", str(root), "commit", "-qm", "changed HEAD"], check=True)
        self.assertEqual(sync_main(["report", *args, *options]), 2)

    def test_confirmed_process_suite_report_ownership_and_freshness(self):
        for layout in ("external", "colocated", "collision"):
            with self.subTest(layout=layout):
                self.assert_suite("vitest", report_layout=layout)

    def assert_failed_action_report(self, args, production, correct, report_path, report_ids, vectors):
        # A true subject-side action violation (not a malformed report)
        # fails only the enabled cases and invalidates earlier evidence.
        production.write_text(correct.replace('"different"','"forbidden"'),encoding='utf-8')
        self.assertEqual(sync_main(["report",*args]),2)
        self.assertEqual(sync_main(["run",*args,"--check-id","suite"]),2)
        failed=json.loads(report_path.read_bytes())
        self.assertEqual(failed['test_execution']['status'],'test-execution-failed')
        self.assertEqual(failed['test_execution']['observed_targets'],
            {report_ids[v['id']]:'failed' if v['input']['input.enabled'] else 'passed' for v in vectors['cases']})
        production.write_text(correct.replace('"different"','"another"'),encoding='utf-8')
        self.assertEqual(sync_main(["run",*args,"--check-id","suite"]),0)
        self.assertEqual(sync_main(["report",*args]),0)

    def assert_failed_driver_report(self, args, real, report_path, report_ids):
        _,driver,before,after=real
        original=driver.read_text(encoding='utf-8')
        self.assertEqual(original.count(before),1)
        driver.write_text(original.replace(before,after),encoding='utf-8')
        self.assertEqual(sync_main(["report",*args]),2)
        self.assertEqual(sync_main(["run",*args,"--check-id","suite"]),2)
        failed=json.loads(report_path.read_bytes())
        self.assertEqual(failed['test_execution']['status'],'test-execution-failed')
        self.assertEqual(failed['test_execution']['observed_targets'],
                         {target:'failed' for target in report_ids.values()})
        self.assertEqual(sync_main(["report",*args]),2)
        # A forged Green summary cannot reverse a real failed receipt.
        failed['test_execution']['status']='test-execution-passed'
        report_path.write_text(json.dumps(failed),encoding='utf-8')
        self.assertEqual(sync_main(["report",*args]),2)
        driver.write_text(original,encoding='utf-8')
        self.assertEqual(sync_main(["run",*args,"--check-id","suite"]),0)
        self.assertEqual(sync_main(["report",*args]),0)

    def assert_suite(self, framework, exact_action=False, report_layout=None):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            root = workspace / "app" if report_layout == "external" else workspace
            root.mkdir(exist_ok=True)
            process, pi, tce = write_v2(workspace, False)
            if exact_action:add_exact_action_source(process,pi,tce)
            confirm_sources(process, pi, tce)
            model = compiler.load(process, pi, [tce], None, False)
            (workspace / "Model.json").write_text(
                json.dumps(model, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            vectors = compiler.selection_vectors(model)
            (workspace / "Vectors.json").write_text(
                json.dumps(vectors, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            binding = driver_binding(framework, test_class='SyncTest')
            if exact_action:binding.update(semantic_value_transport='cat-exact-values/v2',action_transport='cat-driver-actions/v1')
            (workspace / "binding.json").write_text(json.dumps(binding), encoding="utf-8")
            work = demo_work('demo.sync', framework, 'spec-test-sync', (process, pi, tce))

            _, renderer, _ = compiler.resolve_test_renderer(workspace / 'binding.json', technologies=work['technologies'])
            report_ids = {case['id']: renderer.suite_report_id(model, binding, case['id']) for case in vectors['cases']}
            suite_xml = "<testsuite>" + "".join(
                ('<testcase classname="' + target.split('#',1)[0] + '" name="' + target.split('#',1)[1] + '"/>'
                 if '#' in target else '<testcase name="' + target + '"/>')
                for target in report_ids.values()) + "</testsuite>"
            command = ("from pathlib import Path;import sys;"
                       "Path(sys.argv[1]).write_text(" + repr(suite_xml) + ")")
            real = real_runner_fixture(root, framework)
            if exact_action and real:
                production,correct=exact_action_subject(root,framework,real[1])
                production.write_text(correct,encoding='utf-8')
                if framework=='junit':
                    self.include_java_subject(root)
            work["repositories"] = [{"name": "app", "path": str(root),
                                      "allowed_paths": ["tests/generated/*", ".cat-flow/*"]}]
            work["checks"] = [{
                "id": "suite", "stage": "suite-run", "runner": "junit",
                "cwd": "@repo:app",
                "argv": real[0] if real else [sys.executable, "-c", command, "{report}"],
                "test_ids": list(report_ids.values())}]
            if real:
                work['checks'][0]['input_paths']=[real[1].relative_to(root).as_posix()]
                if exact_action:
                    work['checks'][0]['input_paths'].append(production.relative_to(root).as_posix())
                    if framework=='junit':work['checks'][0]['input_paths'].append('run_junit_fixture.py')
            if report_layout is not None:
                # Leave the summary visible to Git, including with real Vitest.
                if real:
                    (root / ".gitignore").write_text("node_modules\n.vite/\n", encoding="utf-8")
                if report_layout == "collision":
                    work['checks'][0]['id'] = "test-suite-execution"
                (root / "app.py").write_text("initial")
            workpath = workspace / "Work.json"
            workpath.write_text(json.dumps(work), encoding="utf-8")
            self.assertEqual(cat_flow.validate(work), [])
            for gate in ("process-closure", "model-conformance"):
                outcome = cat_flow.conformance_work(workpath, work, gate)
                self.assertEqual(outcome["status"], "passed", outcome)
                cat_flow.record_conformance_evidence(workpath, work, gate, outcome)
            commit_fixture(root, author='Test', email='test@example.org')
            args = sync_args(workpath, root)
            if report_layout is not None:
                return self.check_report_layout(args, root, workpath, work, report_layout)
            for phase in ("plan", "sync", "verify"):
                self.assertEqual(sync_main([phase, *args]), 0, phase)
            generated = list((root / "tests/generated").glob("*.test.ts" if framework == "vitest" else "*.java"))
            if real:
                generated = [p for p in generated if p != real[1]]
            self.assertEqual(len(generated), 2)
            self.assertFalse((root / "TDD/Queue").exists())
            self.assertTrue(all(("isDeepStrictEqual" if framework == "vitest" else "accepts(after, output, allowed)") in p.read_text()
                                for p in generated))
            for p in generated:
                content = p.read_text(encoding="utf-8")
                if framework == "junit":
                    self.assertIn("final class " + p.stem + " {", content)
                self.assertTrue(any(case["id"] in content for case in vectors["cases"]))
            if exact_action:
                # No generated/fabricated XML is accepted as real runner evidence.
                self.assertTrue(all('triggerExecuted' in path.read_text(encoding='utf-8') for path in generated))
                if not real:self.skipTest('canonical exact-action suite plan/sync/verify passed; real runner unavailable')
            self.assertEqual(sync_main(["run", *args, "--check-id", "suite"]), 0)
            self.assertEqual(sync_main(["report", *args]), 0)
            execution = json.loads((root / ".cat-flow/evidence/test-suite-execution.json").read_text())
            self.assertEqual(execution["test_execution"]["status"], "test-execution-passed")
            scoped=cat_flow.status_work(workpath, work)
            self.assertEqual(scoped['checks']['suite']['status'],'passed')
            self.assertEqual(scoped['applicable_gates'],['process-closure','model-conformance'])
            self.assertEqual(scoped['overall'],'endpoint-required',scoped)
            self.assertEqual(scoped['endpoint'],'suite-result')
            self.assertFalse(scoped['independent_unverified_gates'])
            # A real out-of-scope change remains visible and blocks scoped readiness.
            extra=root/'unscoped.txt'
            extra.write_text('unexpected',encoding='utf-8')
            self.assertEqual(cat_flow.status_work(workpath,work)['overall'],'not-complete')
            extra.unlink()
            self.assertEqual(execution['vector_report_ids'],report_ids)
            self.assertEqual(set(execution['test_execution']['observed_targets']),set(report_ids.values()))
            # A stale/forged summary must not override the actual named receipt.
            report_path = root / ".cat-flow/evidence/test-suite-execution.json"
            altered = json.loads(report_path.read_bytes())
            altered['test_execution']['status']='test-execution-failed'
            report_path.write_text(json.dumps(altered),encoding='utf-8')
            self.assertEqual(sync_main(["report", *args]),2)
            report_path.write_text(json.dumps(execution),encoding='utf-8')
            self.assertEqual(sync_main(["report", *args]),0)
            if exact_action:
                self.assert_failed_action_report(args, production, correct, report_path, report_ids, vectors)
                self.assertFalse((root/'TDD/Queue').exists())
                return
            if real:
                self.assert_failed_driver_report(args, real, report_path, report_ids)
            export_smoke_suite(framework, generated)
            # The common Check can report the named tests passed even if an
            # undeclared generated suite input is overwritten by the invocation.
            # The suite-run boundary must reject that stale suite immediately.
            victim=generated[0]
            saved=victim.read_bytes()
            old_summary=report_path.read_bytes()
            old_work=workpath.read_bytes()
            work['checks'][0]['argv']=[sys.executable,'-c',
                command+";Path("+repr(str(victim))+").write_bytes(b'changed')",'{report}']
            work['checks'][0].pop('input_paths',None)
            workpath.write_bytes(cat_flow.json_bytes(work))
            self.assertEqual(sync_main(["run",*args,"--check-id","suite"]),2)
            self.assertEqual(report_path.read_bytes(),old_summary)
            self.assertEqual(sync_main(["report",*args]),2)
            victim.write_bytes(saved)
            workpath.write_bytes(old_work)
            (root / ".cat-flow/evidence/suite.json").write_text("{}")
            self.assertEqual(sync_main(["report", *args]), 2)
            # Mutating the source makes the earlier canonical Gate evidence stale.
            process.write_text(process.read_text() + "\n# changed\n")
            self.assertEqual(sync_main(["verify", *args]), 2)

if __name__ == "__main__":
    unittest.main()
