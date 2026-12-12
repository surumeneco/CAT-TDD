"""One source-derived relation evaluator, independent of the test runner."""
import json
import os
import tempfile
import xml.etree.ElementTree as ET
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / '.cat-system'
sys.path.insert(0, str(ROOT / 'scripts'))
import cat_compile_v2 as compiler
from catlib import semantic_types as typed


def relation(carrier, source, expression, witness, value):
    fields = {'input.x': {'role': 'input', 'presence': 'required', 'domain': typed.parse(source)},
              'output.x': {'role': 'output', 'presence': 'required', 'domain': typed.parse(carrier)}}
    expr = compiler.parse_expr_text(f'result_where("{carrier}", "r", {expression}, {witness})')
    return compiler._constructive_result_descriptor({'target': 'output.x', 'expr': expr}, fields,
                                                    {'input.x': value}, {})


class ResultMembershipTransportTest(unittest.TestCase):
    def invoke(self, body, digest=None):
        return subprocess.run([sys.executable, str(ROOT / 'scripts/cat_compile_v2.py'),
                               'result-membership', '--runtime-sha256', digest or compiler.result_membership_runtime_sha256()],
                              input=body, text=True, capture_output=True, timeout=15)

    def test_original_relation_and_exact_value_transport(self):
        for descriptor, yes, no in (
            (relation('integer','integer','local.r >= input.x','input.x',10**40),
             [10**40,10**40+1], [10**40-1, True, 1.0]),
            (relation('sequence<integer>','integer','all_indices(local.r,"i",sequence_at(local.r,local.i)>=0)','[]',0),
             [[],[0,1],[10**40]], [[-1],[True],None]),
            (relation('record<n:integer>','record<n:integer>','record_get(local.r,"n") >= record_get(input.x,"n")','input.x',{'n':2}),
             [{'n':2},{'n':10**40}], [{'n':1},{'n':True},{'n':3,'extra':0},{}]),
        ):
            self.assertNotIn('witness',descriptor)
            for expected, values in ((True,yes),(False,no)):
                for value in values:
                    with self.subTest(carrier=descriptor['carrier'],value=value):
                        p=self.invoke(json.dumps({'relation':descriptor,'value':value}))
                        self.assertEqual(p.returncode,0,p.stderr)
                        self.assertEqual(json.loads(p.stdout),{'accepted':expected})

    def test_malformed_request_or_stale_runtime_is_not_a_negative_oracle(self):
        descriptor=relation('integer','integer','local.r >= input.x','input.x',2)
        good=json.dumps({'relation':descriptor,'value':3})
        for body,digest in ((good,'0'*64), (good[:-1]+',"value":4}',None),
                            (good.replace('"value": 3','"value": NaN'),None),
                            (json.dumps({'relation':{**descriptor,'context':{}},'value':3}),None),
                            (json.dumps({'relation':descriptor}),None)):
            p=self.invoke(body,digest)
            self.assertEqual(p.returncode,2,p.stdout+p.stderr)
            self.assertEqual(p.stdout,'')

    def test_exact_tagged_result_values(self):
        from fractions import Fraction
        from decimal import Decimal
        from catlib import semantic_json_instant as jt
        for carrier, value, other in (
            ('json', {'a':Decimal('1.0000000000000000000000001')}, {'a':Decimal('1.0000000000000000000000002')}),
            ('instant', jt.InstantValue(Fraction(1,10**20)), jt.InstantValue(Fraction(2,10**20))),
            ('rational', Fraction(1,3), Fraction(2,3)),
        ):
            with self.subTest(carrier=carrier):
                descriptor=relation(carrier,carrier,'true','input.x',value)
                for observed in (value,other):
                    wire=compiler._encode_vector_value(descriptor['carrier'],observed)
                    raw=compiler.decimal_integer.dumps({'relation':descriptor,'value':wire},allow_nan=False)
                    self.assertEqual(compiler.result_membership_request(raw,compiler.result_membership_runtime_sha256()),{'accepted':True})

    def test_actual_vitest_uses_same_oracle_for_distinct_implementations(self):
        entry = os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:
            self.skipTest('installed real Vitest runner not supplied')
        from test_cat_compile_readable import write_v2
        import cat_model_conformance as independent
        import cat_flow
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            p,pi,tce=write_v2(root,False)
            for source in (p,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                                  .replace("decision_ref: ''",'decision_ref: test-only-synthetic-decision'),encoding='utf-8')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | union<integer,string>'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true',
                           'output.accepted = result_where("integer", "r", local.r >= 0 and local.r <= '+str(10**41)+', 0)')
                           .replace('output.accepted = false','output.accepted = -1').replace('| demo.reject |',
                           '| demo.accept | submit | `input.enabled` | 2 | `state.ready = true; output.accepted = "🐈"` |\n| demo.reject |'),encoding='utf-8')
            model=compiler.load(p,pi,tce)
            vectors=compiler.selection_vectors(model)
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,f)['status'],'passed')
            work={'id':'demo.membership','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            binding=root/'Binding.json';binding.write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'./driver'}),encoding='utf-8')
            source=compiler.emit_vitest(model,vectors,binding)
            self.assertEqual(source,compiler.emit_vitest(model,vectors,binding))
            self.assertIn(compiler.result_membership_runtime_sha256(),source)
            self.assertIn(str(10**41),source)
            test=root/'relation.test.ts';test.write_text(source,encoding='utf-8')
            (root/'node_modules').symlink_to(Path(entry).resolve().parent.parent,target_is_directory=True)
            (root/'subject.ts').write_text("export function result(enabled: boolean) { return enabled ? 0 : -1; }",encoding='utf-8')
            (root/'driver.ts').write_text("""import {result} from './subject';
export function createDriver(){
  let state:Record<string,unknown>={};
  return {async prepare(before:Record<string,unknown>){state={...before};},
    async observeState(){return {...state};},
    async trigger(id:string,input:Record<string,unknown>){
      const enabled=input['input.enabled']===true;
      if(enabled)state['state.ready']=true;
      return {'output.accepted':result(enabled)};
    }};
}
""",encoding='utf-8')
            env={**os.environ,'CAT_RESULT_MEMBERSHIP_PYTHON':sys.executable,
                 'CAT_RESULT_MEMBERSHIP_COMPILER':str(ROOT/'scripts/cat_compile_v2.py')}
            for expression,expected,transport_failure in [('0',True,False),('5',True,False),('10n**40n',True,False),('"🐈"',True,False),
                                                            ('-2',False,False),('true',False,False),('10n**42n',False,False),('"🐕"',False,True),
                                                            ('Number.MAX_SAFE_INTEGER+1',False,True)]:
                with self.subTest(expression=expression):
                    (root/'subject.ts').write_text('export function result(enabled: boolean) { return enabled ? '+expression+' : -1; }',encoding='utf-8')
                    report=root/'result.xml'
                    run=subprocess.run(['node',entry,'run','relation.test.ts','--reporter=junit','--outputFile='+str(report)],
                                       cwd=root,env=env,text=True,capture_output=True,timeout=60)
                    self.assertEqual(run.returncode==0,expected,run.stdout+run.stderr)
                    cases=ET.parse(report).getroot().findall('.//testcase')
                    self.assertEqual(len(cases),2)
                    failures=[f for c in cases for f in c.findall('failure')]
                    self.assertEqual(len(failures),0 if expected else 1)
                    if failures:
                        message=failures[0].get('message','')+(failures[0].text or '')
                        self.assertIn('CAT result membership transport' if transport_failure else 'expected false to be true',message)
                    self.assertEqual(test.read_text(encoding='utf-8'),source)
            # Execute the same Source and actual application through the
            # canonical suite flow. The Work runner, not the product Driver,
            # supplies the canonical evaluator environment.
            from cat_spec_test_sync import main as sync_main
            from unittest.mock import patch
            test.unlink();report.unlink()
            target=root/'tests/generated';target.mkdir(parents=True)
            driver=target/'driver.ts'
            driver.write_text((root/'driver.ts').read_text(encoding='utf-8').replace("'./subject'","'../../subject'"),encoding='utf-8')
            (root/'driver.ts').unlink()
            (root/'subject.ts').write_text('export function result(enabled: boolean) { return enabled ? 5 : -1; }',encoding='utf-8')
            (root/'.gitignore').write_text('node_modules\n.cat-flow/\n',encoding='utf-8')
            (root/'Model.json').write_text(json.dumps(model,sort_keys=True,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            (root/'Vectors.json').write_text(json.dumps(vectors,sort_keys=True,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            b,renderer,_=compiler.resolve_test_renderer(binding,technologies=['Vitest'])
            ids=[renderer.suite_report_id(model,b,v['id']) for v in vectors['cases']]
            work={'schema':'cat-work/v1','id':'demo.membership','entry':'confirmed-spec','mode':'implementation',
                  'flow':'spec-test-sync','work_kind':'test-maintenance','issue_ref':'issue:synthetic',
                  'project_entry_ref':'https://example.org/fixture','normative':[{'uri':'https://example.org/fixture'}],
                  'evidence':[{'uri':'https://example.org/fixture'}],
                  'specification':{'status':'confirmed','decision_ref':'test-only-synthetic-decision','artifact_refs':[]},
                  'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
                  'technologies':['Vitest'],'repositories':[{'name':'app','path':str(root),'allowed_paths':['tests/generated/*','.cat-flow/*']}],
                  'checks':[{'id':'suite','stage':'suite-run','runner':'junit','cwd':'@repo:app',
                             'argv':['node',entry,'run','tests/generated','--reporter=junit','--outputFile={report}'],
                             'test_ids':ids,'input_paths':['tests/generated/driver.ts','subject.ts',binding.name]}],'gates':[],
                  'compilation':{'schema':'cat-compile/v2','process':p.name,'pi':pi.name,'tce':tce.name,
                                 'model':'Model.json','vectors':'Vectors.json','binding':binding.name,'allow_draft':False}}
            wp.write_bytes(cat_flow.json_bytes(work))
            self.assertEqual(cat_flow.validate(work),[])
            for gate in ('process-closure','model-conformance'):
                result=cat_flow.conformance_work(wp,work,gate)
                self.assertEqual(result['status'],'passed',result)
                cat_flow.record_conformance_evidence(wp,work,gate,result)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args],text=True).strip()
            git('init','-q');git('config','user.name','CAT test');git('config','user.email','cat@example.invalid')
            git('add','.');git('commit','-qm','fixture before suite synchronization')
            args=['--work',str(wp),'--repo',str(root),'--repo-revision',git('rev-parse','HEAD')]
            for phase in ('plan','sync','verify'):
                self.assertEqual(sync_main([phase,*args]),0,phase)
            with patch.dict(os.environ,{'CAT_RESULT_MEMBERSHIP_PYTHON':'invalid-python','CAT_RESULT_MEMBERSHIP_COMPILER':'invalid-compiler'}):
                self.assertEqual(sync_main(['run',*args,'--check-id','suite']),0)
                self.assertEqual(sync_main(['report',*args]),0)
            result=json.loads((root/'.cat-flow/evidence/test-suite-execution.json').read_text(encoding='utf-8'))
            self.assertEqual(result['test_execution']['status'],'test-execution-passed')
            self.assertEqual(result['test_execution']['observed_targets'],{i:'passed' for i in ids})

if __name__=='__main__': unittest.main()
