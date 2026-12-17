from __future__ import annotations
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_flow as flow
import cat_compile_v2 as compiler
import cat_spec_test_sync as sync
from test_cat_compile_readable import write_v2


class TestPreparation(unittest.TestCase):
    def fixture(self,root,mode):
        app=root/'app';(app/'tests').mkdir(parents=True)
        (app/'src').mkdir()
        (app/'src/main.ts').write_text('export const actual = true;\n')
        (app/'tests/manual.ts').write_text('// existing handwritten test\n')
        for args in (['init','-q'],['add','.'],['-c','user.name=test','-c','user.email=test@example.invalid',
                                                 'commit','-qm','fixture']):
            subprocess.run(['git','-C',str(app),*args],check=True)
        process,pi,tce=write_v2(root,False)
        for p in (process,pi,tce):
            p.write_text(p.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
        w={'id':'demo.prep','mode':'implementation','flow':mode,'entry':'confirmed-spec',
           'specification':{'status':'confirmed','decision_ref':'https://example.org/approved','artifact_refs':[]},
           'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
           'technologies':['Vitest'],'repositories':[{'name':'app','path':str(app),
              'allowed_paths':['src/**','tests/**'],'production_paths':['src/**'],
              'test_paths':['tests/**'],'test_support_paths':['tests/driver.ts']}],
           'checks':[],'gates':[],'evidence':[],
           'compilation':{'process':process.name,'pi':pi.name,'tce':tce.name,
                'model':'Model.json','vectors':'Vectors.json','queue':'Queue.json',
                'binding':'Binding.json','tests_output':'@repo:app/tests/current.test.ts','allow_draft':False}}
        if mode=='spec-test-sync':
            w['compilation'].pop('queue');w['compilation'].pop('tests_output')
        wp=root/'Work.json';wp.write_bytes(flow.json_bytes(w))
        for kind in ('process-closure','model','model-conformance','vectors'):
            if kind in ('process-closure','model-conformance'):
                result=flow.conformance_work(wp,w,kind)
                self.assertEqual(result['status'],'passed',result)
                flow.record_conformance_evidence(wp,w,kind,result)
            else:
                result=flow.compile_work(wp,w,kind,False)
                self.assertEqual(result['status'],'passed',result)
        return app,wp,w

    def test_missing_connection_preparation_is_scoped_and_does_not_write_oracle(self):
        for mode in ('spec-implementation','spec-test-sync'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve()
                app,wp,w=self.fixture(root,mode)
                model=root/'Model.json';vectors=root/'Vectors.json'
                before=(model.read_bytes(),vectors.read_bytes())
                self.assertEqual(flow.route(w,'test-preparation')['on_result']['passed'],
                                 'queue' if mode=='spec-implementation' else 'suite-plan')
                handoff=flow.handoff_work(wp,w,'test-preparation')
                self.assertEqual(handoff['guard']['status'],'passed')
                self.assertEqual(handoff['work_path'],str(wp))
                self.assertEqual(handoff['repositories'][0]['path'],str(app))
                self.assertEqual(handoff['repositories'][0]['test_support_paths'],['tests/driver.ts'])
                self.assertIn({'kind':'binding','ref':'Binding.json','path':str(root/'Binding.json'),'status':'missing-or-unresolved'},
                              handoff['source_state'])
                if mode=='spec-implementation':
                    with self.assertRaisesRegex(flow.Blocked,'test preparation guard'):
                        flow.compile_work(wp,w,'queue',False)
                else:
                    with self.assertRaisesRegex(flow.Blocked,'test preparation guard'):
                        sync.source_paths(wp,w)
                binding=root/'Binding.json'
                binding.write_bytes(flow.json_bytes({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
                driver=app/'tests/driver.ts'
                driver.write_text("import {actual} from '../src/main'; export function createDriver(){ return { prepare(){}, trigger(){return { 'output.accepted': actual };}, observeState(){return {};}}; }\n")
                manual=app/'tests/manual.ts'
                original=manual.read_bytes()
                manual.write_bytes(b'// changed')
                result=flow.guard_work(wp,w,'test-preparation','finish')
                self.assertEqual(result['status'],'blocked',result)
                manual.write_bytes(original)
                receipt=root/'.cat-flow/conformance/process-closure.json'
                receipt_bytes=receipt.read_bytes()
                receipt.write_bytes(receipt_bytes+b' ')
                self.assertEqual(flow.guard_work(wp,w,'test-preparation','finish')['status'],'blocked')
                receipt.write_bytes(receipt_bytes)
                source=app/'src/main.ts';saved=source.read_bytes()
                source.write_bytes(b'// changed')
                self.assertEqual(flow.guard_work(wp,w,'test-preparation','finish')['status'],'blocked')
                source.write_bytes(saved)
                generated=app/'tests/current.test.ts'
                generated.write_bytes(b'// unauthorized')
                self.assertEqual(flow.guard_work(wp,w,'test-preparation','finish')['status'],'blocked')
                generated.unlink()
                binding.write_bytes(flow.json_bytes({'schema':'unsupported','process':'demo.process'}))
                self.assertEqual(flow.guard_work(wp,w,'test-preparation','finish')['status'],'blocked')
                binding.write_bytes(flow.json_bytes({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
                result=flow.guard_work(wp,w,'test-preparation','finish')
                self.assertEqual(result['status'],'passed',result)
                self.assertEqual(before,(model.read_bytes(),vectors.read_bytes()))
                self.assertFalse(generated.exists())
                self.assertFalse((root/'Queue.json').exists())
                if mode=='spec-implementation':
                    for kind in ('queue','tests'):
                        result=flow.compile_work(wp,w,kind,False)
                        self.assertEqual(result['status'],'passed',result)
                    self.assertTrue(generated.is_file())
                else:
                    desired,_,_,_=sync.render_suite(wp,w,'cat.')
                    self.assertTrue(desired)
                    self.assertFalse((root/'Queue.json').exists())

    def test_prepared_connection_freshness_at_both_flow_consumers(self):
        for mode in ('spec-implementation','spec-test-sync'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root=Path(td).resolve()
                app,wp,w=self.fixture(root,mode)
                flow.handoff_work(wp,w,'test-preparation')
                binding=root/'Binding.json'
                binding.write_bytes(flow.json_bytes({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
                driver=app/'tests/driver.ts'
                driver.write_text('export function createDriver() {}',encoding='utf-8')
                result=flow.guard_work(wp,w,'test-preparation','finish')
                self.assertEqual(result['status'],'passed',result)
                def consume():
                    if mode=='spec-implementation':
                        self.assertEqual(flow.compile_work(wp,w,'queue',False)['status'],'passed')
                    else:
                        sync.source_paths(wp,w)
                consume()
                for path in (binding,driver):
                    original=path.read_bytes()
                    path.write_bytes(original+b' ')
                    with self.assertRaisesRegex(flow.Blocked,'test preparation guard is stale'):
                        consume()
                    path.write_bytes(original)
                    consume()
                original=driver.read_bytes()
                driver.unlink()
                with self.assertRaisesRegex(flow.Blocked,'prepared binding/support file missing'):
                    consume()
                driver.write_bytes(original)
                # Production changes are not a preparation receipt dependency.
                (app/'src/main.ts').write_text('export const actual = false;\n',encoding='utf-8')
                consume()
                # An unrelated Work change must not invalidate the connection.
                w['evidence'].append({'uri':'https://example.org/another'})
                wp.write_bytes(flow.json_bytes(w))
                consume()

    def test_scope_cannot_alias_production_or_generated_test(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();app,wp,w=self.fixture(root,'spec-implementation')
            for raw in ('src/main.ts','tests/**','tests/current.test.ts','../outside.ts'):
                w['repositories'][0]['test_support_paths']=[raw]
                with self.subTest(raw=raw), self.assertRaises(flow.Blocked):
                    flow.preparation_paths(wp,w)
            w['repositories'][0]['test_support_paths']=[]
            w['compilation']['binding']='Model.json'
            with self.assertRaises(flow.Blocked):
                flow.preparation_paths(wp,w)

if __name__=='__main__':unittest.main()
