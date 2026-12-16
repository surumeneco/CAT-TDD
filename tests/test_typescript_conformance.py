from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cat-system' / 'scripts'))
sys.path.insert(0, str(ROOT / '.cat-system' / 'skills' / 'tech-typescript' / 'scripts'))

import cat_flow as flow
import cat_compile_v2 as compiler
import cat_implementation_obligations as obligations
import cat_typescript_conformance as inspector


CATEGORIES = ('interface','capability',
              'domain','implementation-constraint')


class TypeScriptImplementationConformanceTest(unittest.TestCase):
    def confirmed_sources(self, root: Path):
        fixture = ROOT / 'tests' / 'fixtures' / 'minimal'
        result = []
        for name in ('Process.md','PI.md','TCE.md'):
            dest = root / name
            text = (fixture / name).read_text(encoding='utf-8')
            text = text.replace('status: draft','status: confirmed')
            text = text.replace("decision_ref: ''",'decision_ref: https://example.org/decision')
            dest.write_text(text,encoding='utf-8')
            result.append(dest)
        return tuple(result)

    def binding(self, root: Path):
        data = {
            'schema':'cat-typescript-conformance-binding/v1',
            'repository':'app',
            'source_globs':['src/**/*.ts'],
            'public_entrypoints':['src/api.ts'],
            'interface_symbols':{
                'submit':'送信要求',
                'provideResult':'結果提供',
            },
            'capabilities':{},
        }
        path=root/'conformance-binding.json'
        path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        return path

    def work(self, root: Path, process, pi, tce, binding, obligation_path):
        return {
            'schema':'cat-work/v1','id':'demo.typescript.conformance',
            'entry':'confirmed-spec','mode':'implementation',
            'flow':'spec-implementation','work_kind':'implementation',
            'parent':'','depends_on':[],
            'issue_ref':'spec','project_entry_ref':'project',
            'normative':[{'uri':'spec'}],'evidence':[{'uri':'evidence'}],
            'specification':{'status':'confirmed','decision_ref':'decision','artifact_refs':['demo.process.tce']},
            'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
            'technologies':['TypeScript'],
            'repositories':[{
                'name':'app','path':'./app','allowed_paths':['src/**'],
                'production_paths':['src/**'],'test_paths':[]
            }],
            'checks':[],'gates':[],
            'compilation':{
                'schema':'cat-compile/v2',
                'process':str(process.name),'pi':str(pi.name),'tce':str(tce.name),
                'tces':[str(tce.name)],'model':'Model.md',
                'obligations':str(obligation_path.name),
                'conformance_binding':str(binding.name),
                'allow_draft':False,
            }
        }

    def write_api(self, repo: Path, extra='', capability=''):
        src=repo/'src';src.mkdir(parents=True,exist_ok=True)
        text='''export function submit() { return true; }
export function provideResult() { return false; }
'''
        if capability:
            text += capability + '\n'
        if extra:
            text += extra + '\n'
        (src/'api.ts').write_text(text,encoding='utf-8')

    def test_api_name_is_candidate_not_normative_violation_or_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(
                repo,capability='export async function internalNetwork() { return fetch("https://example.invalid"); }')
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            wp=root/'Work.json';wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
            result=flow.conformance_work(wp,w,'implementation-conformance')
            self.assertEqual(result['status'],'inconclusive',result)
            tech=result['technology_results'][0]
            self.assertEqual(tech['violations'],[])
            self.assertEqual(tech['covered_obligation_ids'],[])
            self.assertTrue(any(x.get('item')=='network' and x['status']=='candidate' for x in tech['checks']))

    def test_export_candidates_do_not_establish_public_interface(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(
                repo,extra='export function undocumentedInterface() { return 1; }')
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            wp=root/'Work.json';wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
            result=flow.conformance_work(wp,w,'implementation-conformance')
            self.assertEqual(result['status'],'inconclusive',result)
            tech=result['technology_results'][0]
            self.assertEqual(tech['violations'],[])
            self.assertEqual(tech['covered_obligation_ids'],[])
            self.assertTrue(any(x.get('item')=='undocumentedInterface' and x['status']=='candidate' for x in tech['checks']))
            # A malformed explicit semantic mapping remains a genuine violation.
            value=json.loads(binding.read_bytes())
            value['interface_symbols']['undocumentedInterface']='unknown-operation'
            binding.write_bytes(flow.json_bytes(value))
            result=flow.conformance_work(wp,w,'implementation-conformance')
            self.assertEqual(result['status'],'blocked',result)
            self.assertTrue(any(x['kind']=='binding' for x in result['technology_results'][0]['violations']))

    def test_symbol_binding_without_actual_boundary_evidence_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,_=self.confirmed_sources(root)
            binding=self.binding(root)
            result=inspector.inspect(repo,binding,process,pi)
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['covered_obligation_ids'],[])
            skeleton=obligations.generate(process,pi,[self.confirmed_sources(root)[2]],
                                          technologies=['TypeScript'])
            evaluated=obligations.aggregate(
                skeleton,technology_results=[{'technology':'TypeScript',**result}])
            interfaces=[x for x in evaluated['items'] if x['category']=='interface']
            self.assertTrue(interfaces)
            self.assertTrue(all(x['status']=='inconclusive' for x in interfaces),interfaces)
            self.assertTrue(all(x['status']=='inconclusive'
                                for x in evaluated['items'] if x['category'] in
                                ('implementation-constraint')))

    def test_inventory_does_not_create_independent_inspector_duties(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            wp=root/'Work.json'
            w['technologies']=['TypeScript','Docker','JUnit']
            wp.write_bytes(flow.json_bytes(w))
            result=flow.technology_conformance(wp,w,w['compilation'])
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual({x['technology'] for x in result['results']},{'TypeScript'})
            self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
            skeleton=json.loads(obs.read_text(encoding='utf-8'))
            self.assertFalse(any(x['category']=='implementation-constraint' for x in skeleton['items']))
            evaluated=obligations.aggregate(skeleton,technology_results=result['results'])
            self.assertEqual(next(x for x in evaluated['items'] if x['id']=='capability.closed-set')['status'],'inconclusive')
            self.assertEqual(flow.conformance_work(wp,w,'implementation-conformance')['status'],'inconclusive')

    def test_unadopted_typescript_profile_is_not_loaded_or_required(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            wp=root/'Work.json'
            w['technologies']=['Java','JUnit']
            w['compilation'].pop('conformance_binding')
            wp.write_bytes(flow.json_bytes(w))
            with patch.object(flow,'load_implementation_profile',side_effect=AssertionError('unadopted Inspector loaded')):
                self.assertEqual(flow.technology_conformance(wp,w,w['compilation'])['results'],[])
                self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
                w['compilation']['conformance_binding']=binding.name
                with self.assertRaisesRegex(flow.Blocked,'no matching adopted technology'):
                    flow.technology_conformance(wp,w,w['compilation'])

    def test_explicit_constraint_profile_retains_duty_and_missing_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            w['technologies']=['TypeScript','Docker']
            wp=root/'Work.json'
            profile=root/'typecheck.json'
            profile.write_text(json.dumps({'schema':'cat-project-typecheck/v1','repository':'app','projects':[{'config':'tsconfig.json','compiler':'tsc'}]}),encoding='utf-8')
            w['compilation']['technology_constraints']=profile.name
            wp.write_bytes(flow.json_bytes(w))
            self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
            skeleton=json.loads(obs.read_text(encoding='utf-8'))
            self.assertEqual([x['id'] for x in skeleton['items'] if x['category']=='implementation-constraint'],['implementation-constraint.typescript'])
            result=flow.technology_conformance(wp,w,w['compilation'])
            evaluated=obligations.aggregate(skeleton,technology_results=result['results'])
            self.assertEqual(next(x for x in evaluated['items'] if x['id']=='implementation-constraint.typescript')['status'],'inconclusive')
            w['technologies']=['Docker']
            with self.assertRaisesRegex(flow.Blocked,'no matching adopted technology'):
                flow.obligations_work(wp,w)

    def test_catalogue_selected_profile_drives_obligations_inspection_and_freshness(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root);obs=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,obs)
            wp=root/'Work.json';catalogue=root/'routing.json'
            profile=root/'typecheck.json'
            profile.write_text(json.dumps({'schema':'cat-project-typecheck/v1','repository':'app','projects':[{'config':'tsconfig.json','compiler':'tsc'}]}),encoding='utf-8')
            config=json.loads(flow.CATALOG.read_text(encoding='utf-8'))
            row=config['implementation_profiles'].pop('technology_constraints')
            config['implementation_profiles']['fixture_typecheck']=row
            catalogue.write_text(json.dumps(config),encoding='utf-8')
            w['compilation']['fixture_typecheck']=profile.name
            w['technologies']=['TypeScript','UnknownTool']
            wp.write_bytes(flow.json_bytes(w))
            with patch.object(flow,'CATALOG',catalogue):
                self.assertEqual(flow.declared_constraint_technologies(wp,w,w['compilation']),{'TypeScript'})
                self.assertEqual(flow.obligations_work(wp,w)['status'],'passed')
                actual=flow.technology_conformance(wp,w,w['compilation'])
                self.assertTrue(any(x.get('constraint_contract')=='cat-project-typecheck/v1' for x in actual['results']))
                self.assertEqual(flow.compile_work(wp,w,'model',False)['status'],'passed')
                self.assertIn('fixture_typecheck',flow.conformance_input_hashes(wp,w,'implementation-conformance'))
                w['technologies']=['UnknownTool']
                with self.assertRaisesRegex(flow.Blocked,'no matching adopted technology'):
                    flow.technology_conformance(wp,w,w['compilation'])

    def test_obligation_generator_derives_all_categories_and_starts_not_run(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);process,pi,tce=self.confirmed_sources(root)
            result=obligations.generate(process,pi,[tce],technologies=['TypeScript'])
            self.assertEqual(result['schema'],'cat-implementation-obligations/v1')
            self.assertEqual({x['category'] for x in result['items']},set(CATEGORIES))
            self.assertTrue(all(x['status']=='not-run' for x in result['items']))
            self.assertTrue(all(x['source_ref'] and x['method'] for x in result['items']))


    def test_flow_generates_obligation_skeleton_without_claiming_pass(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root)
            target=root/'obligations.json'
            w=self.work(root,process,pi,tce,binding,target)
            wp=root/'Work.json';wp.write_bytes(flow.json_bytes(w))
            result=flow.obligations_work(wp,w,False)
            self.assertEqual(result['status'],'passed',result)
            data=json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual({x['category'] for x in data['items']},set(CATEGORIES)-{'implementation-constraint'})
            self.assertTrue(all(x['status']=='not-run' for x in data['items']))

    def test_obligation_aggregator_does_not_reaggregate_tce_queue_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);process,pi,tce=self.confirmed_sources(root)
            model=compiler.load(process,pi,[tce],allow_draft=False)
            skeleton=obligations.generate(process,pi,[tce],technologies=['TypeScript'])
            queue={'schema':'cat-tdd-queue/v1','process':model['process'],'items':[
                {'id':'case.'+r['id'],'model_ref':r['id'],'vector_ref':'case.'+r['id'],
                 'order':i+1,'status':'done','evidence_ref':'evidence:green:'+r['id']}
                for i,r in enumerate(model['rules'])
            ]}
            tech=[{'technology':'TypeScript','status':'passed','checks':[]}]
            verified_green={r['id']:['evidence:green:'+r['id']] for r in model['rules']}
            evaluated=obligations.aggregate(
                skeleton,queue,tech,
                {'status':'passed','evidence':'evidence:model-conformance'},
                verified_green=verified_green)
            status_by_category={}
            for obligation in evaluated['items']:
                status_by_category.setdefault(obligation['category'],set()).add(obligation['status'])
            self.assertNotIn('behavior',status_by_category)
            self.assertNotIn('invariant',status_by_category)
            self.assertEqual(status_by_category['domain'],{'passed'})
            self.assertEqual(evaluated,obligations.aggregate(
                skeleton,queue,tech,{'status':'passed','evidence':'evidence:model-conformance'}))
            self.assertEqual(status_by_category['implementation-constraint'],{'inconclusive'})
            for category in ('interface','capability'):
                self.assertEqual(status_by_category[category],{'inconclusive'})
            self.assertTrue(all(x['limitation'] for x in evaluated['items']))
            self.assertTrue(all(x.get('evidence') for x in evaluated['items'] if x['status']=='passed'))
            self.assertTrue(all(x.get('reason') for x in evaluated['items'] if x['status']=='inconclusive'))

    def test_tampered_obligation_skeleton_is_blocked_before_gate_evaluation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'app';self.write_api(repo)
            process,pi,tce=self.confirmed_sources(root)
            binding=self.binding(root)
            target=root/'obligations.json'
            generated=obligations.generate(process,pi,[tce],technologies=['TypeScript'])
            generated['items'][0]['method']='manually-overridden'
            target.write_text(json.dumps(generated,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8')
            w=self.work(root,process,pi,tce,binding,target)
            wp=root/'Work.json';wp.write_bytes(flow.json_bytes(w))
            result=flow.conformance_work(wp,w,'implementation-conformance')
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('obligation',result['reason'].lower())


    def test_published_typescript_inspector_preserves_canonical_evidence_contract(self):
        # The distributable Skill and the runtime must not provide divergent
        # PI operation scopes or claim different covered obligations.
        import runpy
        canonical = ROOT / '.cat-system' / 'skills' / 'tech-typescript' / 'scripts' / 'cat_typescript_conformance.py'
        import cat_install as installer
        import shutil
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name)
        agents, skills, extension = installer.sources({'technologies':['TypeScript']}, None)
        for source,dest,state in installer.plan(target,agents,skills,False,extension,'copilot'):
            self.assertEqual(state,'create')
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
        distributed = target / '.github' / 'skills' / 'tech-typescript' / 'scripts' / 'cat_typescript_conformance.py'
        self.assertEqual(distributed.read_bytes(), canonical.read_bytes())
        self.assertEqual(distributed.with_name('cat_typed_data_capabilities.mjs').read_bytes(),
                         canonical.with_name('cat_typed_data_capabilities.mjs').read_bytes())
        # Direct invocation must resolve the core parser from the repository,
        # without relying on an inherited PYTHONPATH.
        import subprocess
        cli = subprocess.run(
            [sys.executable, '-I', str(distributed), '--help'],
            cwd=target, capture_output=True, text=True, check=False)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertIn('--pi-extra', cli.stdout)
        published = runpy.run_path(str(distributed), run_name='published_typescript_inspector')

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'app'
            process, pi, _ = self.confirmed_sources(root)
            binding = self.binding(root)
            self.write_api(repo)
            for source, expected_status in (
                ('', 'inconclusive'),
                ('export * from "./other";', 'inconclusive'),
                ('export async function internalNetwork() { return fetch("https://example.invalid"); }', 'inconclusive'),
            ):
                with self.subTest(expected_status=expected_status):
                    self.write_api(repo, extra=source)
                    actual = published['inspect'](repo, binding, process, pi, pi_extras=())
                    expected = inspector.inspect(repo, binding, process, pi, pi_extras=())
                    self.assertEqual(actual, expected)
                    self.assertEqual(actual['status'], expected_status)
                    if expected_status != 'passed':
                        self.assertEqual(actual['covered_obligation_ids'], [])


if __name__=='__main__':
    unittest.main()
