from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_test_technology as tech
import cat_flow as flow
import cat_queue
import cat_queue_evidence
import cat_compile_v2 as compiler
from catlib.common import Blocked,json_bytes,sha
from test_queue_evidence import spec
from test_cat_compile_readable import write_v2


class TestTechnologyTests(unittest.TestCase):
    def test_only_standard_unfiltered_runner(self):
        cmd=['node','node_modules/vitest/vitest.mjs','run','one.test.ts','--maxWorkers=1','--reporter=junit','--outputFile={report}']
        self.assertEqual(tech.command_kind(cmd),('vitest','one.test.ts'))
        for args in (cmd+['--testNamePattern=one'],cmd+['--config=custom.mjs'],['node','fake.mjs',*cmd[2:]],cmd[:-1]):
            self.assertEqual(tech.command_kind(args),(None,None))

    def test_browser_launch_requires_corresponding_clean_exit(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td)/'report.xml'
            r.write_text('<testsuites><testsuite><system-err>pw:browser &lt;launched&gt; pid=12\npw:browser [pid=12] &lt;process did exit: exitCode=0, signal=null&gt;</system-err></testsuite></testsuites>')
            self.assertEqual(tech.browser_events('','',r),{'launched':['12'],'clean_exit':['12']})
            r.unlink()
            self.assertEqual(tech.browser_events('','pw:browser <launched> pid=12\npw:browser [pid=13] <process did exit: exitCode=0, signal=null>',r),{'launched':['12'],'clean_exit':['13']})
            self.assertEqual(tech.browser_events('','pw:browser [pid=12] <process did exit: exitCode=1, signal=null>',r)['clean_exit'],[])

    def test_junit_wrong_inventory_or_skip_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'report.xml'
            for xml in ('<testsuite><testcase name="other"/></testsuite>', '<testsuite><testcase name="case"><skipped/></testcase></testsuite>', '<testsuite><testcase name="case"/><testcase name="case"/></testsuite>'):
                p.write_text(xml)
                with self.assertRaises(Blocked):tech.verify_report(p,['case'],{'junit_sha256':sha(p.read_bytes()),'observed_targets':{'case':'passed'}})

    def test_independent_browser_check_does_not_depend_on_vitest_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve(); wp=root/'Work.json'
            app=root/'app'; app.mkdir()
            browser=root/'browser'; browser.mkdir()
            binding=root/'binding.json'
            binding.write_bytes(json_bytes({'schema':'cat-junit-driver-binding/v1','process':'demo.process',
                                            'test_package':'cat.generated','test_class':'DemoTest',
                                            'driver_class':'cat.generated.Driver'}))
            (app/'generated.java').touch()
            check={'id':'browser-real','stage':'implementation-conformance','runner':'junit',
                   'cwd':'@repo:browser','argv':['node','--test','--test-reporter=junit',
                    '--test-reporter-destination={report}','--test-reporter=spec',
                    '--test-reporter-destination=stdout','browser.mjs'],
                   'test_ids':['browser'],'input_paths':['browser.mjs']}
            w={'id':'demo.work','technologies':['JUnit','Playwright'],'checks':[check],
               'repositories':[{'name':'app','path':str(app)},
                               {'name':'browser','path':str(browser),'test_paths':['browser.mjs']}],
               'compilation':{'binding':'binding.json','tests_output':'@repo:app/generated.java'}}
            wp.write_bytes(json_bytes(w))
            # The bounded receipt reader is independently tested against actual
            # runner evidence; here isolate the selection and scope boundary.
            with patch.object(tech,'checked_receipt',return_value={'browser':True}) as observed:
                self.assertEqual(flow.declared_constraint_technologies(wp,w,w['compilation']),{'Playwright'})
                result=flow.test_execution_conformance(wp,w,w['compilation'],None)
                self.assertEqual([(x['technology'],x['status']) for x in result],[('Playwright','passed')])
                self.assertEqual(observed.call_args.args[2],browser)
                w['repositories'][1]['test_paths']=[]
                self.assertEqual(flow.test_execution_conformance(wp,w,w['compilation'],None)[0]['status'],'inconclusive')
                self.assertEqual(observed.call_count,1)
                w['technologies']=['JUnit']
                self.assertEqual(flow.test_execution_conformance(wp,w,w['compilation'],None),[])

    def test_real_independent_browser_check_and_freshness(self):
        modules=os.environ.get('CAT_TEST_PLAYWRIGHT_MODULES')
        if not modules:
            self.skipTest('requires installed Playwright and Chromium in the runner fixture')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve(); wp=root/'Work.json'
            app=root/'app';app.mkdir()
            browser=root/'browser';browser.mkdir()
            (browser/'node_modules').symlink_to(Path(modules).resolve(),target_is_directory=True)
            # Git treats a directory symlink as a file, so the slash-suffixed
            # ignore pattern would incorrectly track the external toolchain.
            (browser/'.gitignore').write_text('node_modules\n',encoding='utf-8')
            shutil.copyfile(Path(modules).resolve().parent/'package-lock.json',browser/'package-lock.json')
            script=browser/'browser.mjs'
            script.write_text("""import test from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
test('browser',async ()=>{
  const instance=await chromium.launch({headless:true});
  try {
    const page=await instance.newPage();
    await page.setContent('<button>ready</button>');
    assert.equal(await page.getByRole('button').textContent(),'ready');
  } finally { await instance.close(); }
});
""",encoding='utf-8')
            subprocess.run(['git','init','-q',str(browser)],check=True)
            subprocess.run(['git','-C',str(browser),'add','.'],check=True)
            subprocess.run(['git','-C',str(browser),'-c','user.name=CAT test','-c','user.email=cat@example.invalid',
                            'commit','-qm','fixture'],check=True)
            process,pi,tce=write_v2(root,False)
            for source in (process,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace(
                    'status: draft','status: confirmed').replace(
                    "decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            binding=root/'binding.json'
            binding.write_bytes(json_bytes({'schema':'cat-junit-driver-binding/v1','process':'demo.process',
                                            'test_package':'cat.generated','test_class':'DemoTest',
                                            'driver_class':'cat.generated.Driver'}))
            check={'id':'browser-real','stage':'implementation-conformance','runner':'junit',
                   'cwd':'@repo:browser','argv':['node','--test','--test-reporter=junit',
                    '--test-reporter-destination={report}','--test-reporter=spec',
                    '--test-reporter-destination=stdout','browser.mjs'],
                   'test_ids':['browser'],'input_paths':['browser.mjs'],'timeout_seconds':120}
            w={'schema':'cat-work/v1','id':'demo.browser','entry':'confirmed-spec','mode':'implementation',
               'flow':'spec-implementation','work_kind':'implementation',
               'specification':{'status':'confirmed','decision_ref':'https://example.org/approved','artifact_refs':[]},
               'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
               'technologies':['JUnit','Playwright'],'checks':[check],'gates':[],
               'repositories':[{'name':'app','path':str(app),'allowed_paths':['generated.java']},
                               {'name':'browser','path':str(browser),'test_paths':['browser.mjs']}],
               'compilation':{'schema':'cat-compile/v2','process':process.name,'pi':pi.name,'tce':tce.name,
                              'model':'Model.json','vectors':'Vectors.json','queue':'Queue.json',
                              'binding':'binding.json','tests_output':'@repo:app/generated.java',
                              'obligations':'Obligations.json','allow_draft':False}}
            wp.write_bytes(json_bytes(w))
            for phase in ('model','vectors','queue','tests'):
                result=flow.compile_work(wp,w,phase,False)
                self.assertEqual(result['status'],'passed',result)
            self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
            receipt=flow.command_work(wp,w,'browser-real',True)
            self.assertEqual(receipt['verdict'],'passed',receipt)
            self.assertTrue(receipt['test_technology']['browser']['launched'],receipt)
            self.assertEqual(receipt['test_technology']['browser']['launched'],
                             receipt['test_technology']['browser']['clean_exit'])
            def gate():
                result=flow.conformance_work(wp,w,'implementation-conformance')
                self.assertNotEqual(result['status'],'passed',result) # TCE Queue is not complete
                return result
            def browser_status(result):
                return next(x['status'] for x in result['technology_results'] if x['technology']=='Playwright')
            original=gate()
            self.assertEqual(browser_status(original),'passed',original)
            self.assertNotEqual(original['tce_test_evidence']['status'],'passed')
            flow.record_conformance_evidence(wp,w,'implementation-conformance',original)
            self.assertEqual(flow.conformance_evidence_status(wp,w,'implementation-conformance')['status'],original['status'])
            report=root/'.cat-flow'/'reports'/'browser-real.xml'
            saved=report.read_bytes()
            report.write_bytes(saved+b'\n')
            self.assertEqual(flow.conformance_evidence_status(wp,w,'implementation-conformance')['status'],'stale')
            self.assertEqual(browser_status(gate()),'inconclusive')
            report.write_bytes(saved)
            self.assertEqual(browser_status(gate()),'passed')
            # A real test which never launches a browser may pass its named
            # assertions, but cannot prove the Playwright execution constraint.
            script.write_text("import test from 'node:test'; test('browser',()=>{});\n",encoding='utf-8')
            receipt=flow.command_work(wp,w,'browser-real',True)
            self.assertEqual(receipt['verdict'],'passed',receipt)
            self.assertEqual(browser_status(gate()),'inconclusive')

    def test_real_generated_vitest_current_item_and_stale_source(self):
        modules=os.environ.get('CAT_TEST_VITEST_MODULES')
        if not modules or not shutil.which('node') or not shutil.which('git'):
            self.skipTest('set CAT_TEST_VITEST_MODULES to verified installed toolchain')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();wpath=root/'work.json';binding=root/'binding.json';test=root/'current.test.ts'
            subprocess.run(['git','init','-q',str(root)],check=True)
            (root/'.gitignore').write_text('node_modules\n.cat-flow/\n')
            shutil.copytree(Path(modules).resolve(),root/'node_modules',symlinks=True)
            shutil.copyfile(Path(modules).resolve().parent/'package.json',root/'package.json')
            shutil.copyfile(Path(modules).resolve().parent/'package-lock.json',root/'package-lock.json')
            (root/'driver.ts').write_text('export function createDriver(){let ready=false;return {async prepare(pre){ready=pre["state.ready"]},async trigger(){return {"output.ok":true}},async observeState(){return {"state.ready":ready}}}}\n')
            binding.write_bytes(json_bytes({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
            model,vectors=spec();m=root/'model.json';v=root/'vectors.json';q=root/'queue.json'
            m.write_bytes(json_bytes(model));v.write_bytes(json_bytes(vectors));q.write_bytes(json_bytes(compiler.make_queue(model,vectors,m.read_bytes(),v.read_bytes())))
            compiler.write(test,compiler.emit_vitest(model,vectors,binding),False)
            check={'id':'green','stage':'green','runner':'junit','cwd':'@repo:demo','argv':['node','node_modules/vitest/vitest.mjs','run','current.test.ts','--reporter=junit','--outputFile={report}'],'input_paths':['current.test.ts','binding.json','driver.ts'],'test_ids':['demo.process CAT symbolic contract > case.demo.rule'],'timeout_seconds':60}
            # A second declared repository adopts Playwright but Vitest's
            # repository deliberately has only its own runner installed.
            other=root.parent/(root.name+'-browser')
            other.mkdir()
            self.addCleanup(shutil.rmtree,other)
            w={'id':'demo.work','mode':'implementation','specification':{'status':'confirmed'},
               'technologies':['Vitest','Playwright'],'checks':[check],
               'repositories':[{'name':'browser','path':str(other)},{'name':'demo','path':str(root)}],
               'compilation':{'queue':'queue.json','model':'model.json','vectors':'vectors.json','binding':'binding.json','tests_output':'current.test.ts'}}
            wpath.write_bytes(json_bytes(w));subprocess.run(['git','-C',str(root),'add','.'],check=True);subprocess.run(['git','-C',str(root),'-c','user.name=CAT test','-c','user.email=cat@example.invalid','commit','-qm','fixture'],check=True)
            # This is actual runner execution of the canonical generated test.
            ev=flow.command_work(wpath,w,'green',execute=True)
            report=root/'.cat-flow'/'reports'/'green.xml'
            self.assertEqual(ev['verdict'],'passed',(ev,report.read_text(encoding='utf-8') if report.exists() else 'no report'))
            ep=Path(ev['evidence'])
            cat_queue.done_from_green(q,ep,expected_work_id=w['id'],allowed_evidence_root=ep.parent)
            cat_queue_evidence.verify(w['id'],q,m,v,ep.parent,binding_path=binding,technologies=w['technologies'])
            def inspect():
                return {x['technology']:x for x in flow.test_execution_conformance(
                    wpath,w,w['compilation'],json.loads(q.read_text()))}
            result=inspect()
            self.assertEqual(result['Vitest']['covered_obligation_ids'],['implementation-constraint.vitest'],result)
            self.assertEqual(result['Playwright']['status'],'inconclusive',result)
            (root/'driver.ts').write_text('// changed source\n')
            self.assertEqual(inspect()['Vitest']['status'],'inconclusive')

if __name__=='__main__':unittest.main()
