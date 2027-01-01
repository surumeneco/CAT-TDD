"""Contract, adversarial and read-only pilot tests for cat_flow.py."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.cat-system' / 'scripts'))
import cat_flow as flow


class CatFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workpath = Path(self.tmp.name) / 'work.json'
        self.work = {'schema': 'cat-work/v1', 'id': 'demo.test.work',
            'entry': 'issue', 'mode': 'shadow',
            'issue_ref': 'user-message-ref', 'project_entry_ref': 'https://example.org/entry',
            'normative': [{'uri': 'https://example.org/spec'}],
            'evidence': [{'uri': 'https://example.org/code'}],
            'specification': {'status': 'candidate', 'decision_ref': None, 'artifact_refs': []},
            'scope': {'process_ids': ['demo.test'], 'changed_ids': [], 'preserved_ids': []},
            'technologies': ['TypeScript', 'Vitest'], 'repositories': [], 'checks': [], 'gates': []}
        self.save()

    def save(self):
        self.workpath.write_bytes(flow.json_bytes(self.work))

    def test_source_order_and_missing_inputs_are_shared_by_all_consumers(self):
        self.work['flow'] = 'spec-implementation'
        conf = self.work['compilation'] = {'process': 'p.md', 'pi': 'old.md'}
        root = self.workpath.parent
        (root / 'p.md').write_text('process', encoding='utf-8')
        groups = [('pis', 'pi'), ('tces', 'tce'), ('common_rules', 'common_rule'),
                  ('domain_specs', 'domain_spec')]
        for plural, key in groups:
            refs = [key + '1.md', key + '2.md']
            conf[plural] = refs
            for ref in refs:
                (root / ref).write_text(ref, encoding='utf-8')
        def hashes():
            return flow.conformance_input_hashes(self.workpath, self.work, 'process-closure')
        initial = hashes()
        self.assertEqual(initial['pi'], initial['pi:1'])
        for plural, key in groups:
            refs = conf[plural]
            refs.reverse()
            changed = hashes()
            self.assertEqual(changed[key + ':1'], initial[key + ':2'])
            self.assertEqual(changed[key + ':2'], initial[key + ':1'])
            output = flow.handoff_work(self.workpath, self.work, 'tests')
            rows = [row for row in output['source_state'] if row['kind'] == key]
            self.assertEqual([row['ref'] for row in rows], refs)
            self.assertEqual([row['path'] for row in rows],
                             flow.compilation_paths(self.workpath, self.work, conf, plural, key, True))
            refs.append('missing.md')
            with self.assertRaises(flow.Blocked):
                hashes()
            with self.assertRaises(flow.Blocked):
                flow.compile_work(self.workpath, self.work, 'model', False)
            refs.pop()
            refs.reverse()

    def test_valid_contract(self):
        self.assertEqual(flow.validate(self.work), [])

    def test_missing_reference(self):
        self.work['normative'] = []
        self.assertTrue(any('normative:' in x for x in flow.validate(self.work)))

    def test_confirmed_cannot_omit_decision_ref(self):
        self.work['specification']['status'] = 'confirmed'
        self.assertTrue(any('decision_ref' in x for x in flow.validate(self.work)))

    def test_code_cannot_promote_candidate_to_spec(self):
        self.assertEqual(flow.status_work(self.workpath, self.work)['specification'], 'candidate')
        self.assertEqual(flow.status_work(self.workpath, self.work)['overall'], 'not-complete')

    def test_routing_uses_declared_technologies(self):
        self.work['flow'] = 'spec-implementation'
        r = flow.route(self.work, 'tests')
        self.assertEqual(r['executor'], {'type': 'compiler', 'id': 'cat_compile_v2:tests-current'})
        self.assertIn('tech-vitest', r['skills'])
        self.assertNotIn('tech-postgresql', r['skills'])
        self.assertNotIn('tech-playwright', r['skills'])
        review = flow.route(self.work, 'test-review')
        self.assertEqual(review['executor']['type'], 'validator')
        self.assertEqual(review['conditional']['inconclusive']['id'], 'tdd-reviewer')
        self.work['flow'] = 'refactor'
        self.assertEqual(flow.route(self.work, 'refactor-scope')['executor']['id'], 'ref-scoper')

    def test_handoff_contains_current_route_skills_and_no_blocked_action(self):
        self.work['flow']='spec-implementation'
        self.work['technologies']=['JUnit','UnknownTool']
        self.save()
        expected=flow.route(self.work,'tests')
        out=flow.handoff_work(self.workpath,self.work,'tests')
        self.assertEqual(out['route_status'],'ready')
        self.assertEqual(out['skills'],expected['skills'])
        self.assertIn('tech-junit',out['skills'])
        self.assertNotIn('tech-vitest',out['skills'])
        self.assertEqual(out['unknown_technologies'],['UnknownTool'])
        self.assertEqual(out['next_permitted_action'],expected['executor'])
        self.assertIsNone(out['guard'])
        self.work['flow']='issue-work'
        self.save()
        out=flow.handoff_work(self.workpath,self.work,'tests')
        self.assertEqual(out['route_status'],'blocked')
        self.assertIsNone(out['next_permitted_action'])
        self.assertIsNone(out['guard'])
        # Exercise the actual CLI rather than interpreting blocked JSON as success.
        p=subprocess.run([sys.executable,str(flow.ROOT/'scripts/cat_flow.py'),
                          'handoff','--work',str(self.workpath),'--stage','tests'],
                         text=True,capture_output=True)
        self.assertEqual(p.returncode,2,p.stderr)
        self.assertIsNone(json.loads(p.stdout)['next_permitted_action'])

    def test_handoff_preserves_all_compiler_inputs_and_exact_runner_scope(self):
        root=self.workpath.parent.resolve()
        repo=root/'app';repo.mkdir()
        files=['p.md','pi1.md','pi2.md','tce1.md','common1.md','domain1.md','domain2.md','binding.json']
        for name in files:
            (root/name).write_text(name,encoding='utf-8')
        (repo/'tce2.md').write_text('second TCE',encoding='utf-8')
        self.work.update(flow='spec-implementation',technologies=['TypeScript','JUnit'],
            repositories=[{'name':'app','path':str(repo),'allowed_paths':['**']}],
            compilation={'schema':'cat-compile/v2','process':'p.md',
                'pi':'obsolete.md','pis':['pi1.md','pi2.md'],'tces':['tce1.md','@repo:app/tce2.md','missing.md'],
                'common_rules':['common1.md'],'domain_specs':['domain1.md','domain2.md'],
                'binding':'binding.json','conformance_binding':'missing-inspector.json'},
            checks=[{'id':'suite','stage':'green','cwd':'@repo:app','runner':'junit',
                'argv':['runner','{report}'],'test_ids':['case.actual'],'input_paths':['input'],
                'output_paths':['output'],'timeout_seconds':90}])
        self.save()
        out=flow.handoff_work(self.workpath,self.work,'tests')
        inventory={(row['kind'],row['ref']):row for row in out['source_state']}
        self.assertNotIn(('pi','obsolete.md'),inventory)
        expected={'process':['p.md'],'pi':['pi1.md','pi2.md'],'tce':['tce1.md','@repo:app/tce2.md','missing.md'],
                  'common_rule':['common1.md'],'domain_spec':['domain1.md','domain2.md'],
                  'binding':['binding.json'],'conformance_binding':['missing-inspector.json']}
        self.assertEqual(set(inventory),{(kind,ref) for kind,refs in expected.items() for ref in refs})
        for (kind,ref),row in inventory.items():
            if ref.startswith('missing'):
                self.assertEqual(row['status'],'missing-or-unresolved')
                self.assertNotIn('sha256',row)
            else:
                self.assertEqual(row['sha256'],flow.sha(Path(row['path']).read_bytes()))
        self.assertEqual(inventory[('tce','@repo:app/tce2.md')]['path'],str((repo/'tce2.md').resolve()))
        self.assertEqual(out['checks'][0]['runner'],'junit')
        self.assertEqual(out['checks'][0]['test_ids'],['case.actual'])
        self.assertEqual(out['checks'][0]['output_paths'],['output'])
        self.assertEqual(out['checks'][0]['timeout_seconds'],90)
        self.work['technologies']=['JUnit']
        out=flow.handoff_work(self.workpath,self.work,'tests')
        self.assertFalse(any(row['kind']=='conformance_binding' for row in out['source_state']))

    def test_readonly_discovery_is_only_for_observation_and_connection_preparation(self):
        self.work['technologies']=['TypeScript']
        self.work['flow']='code-to-spec'
        reverse=flow.route(self.work,'reverse')
        self.assertIn('technology-inspector:discovery',reverse['permissions']['commands'])
        self.assertIn('tech-typescript',reverse['skills'])
        self.assertIn('production-source',reverse['permissions']['prohibited'])
        self.work['flow']='spec-implementation'
        prepare=flow.route(self.work,'test-preparation')
        self.assertIn('technology-inspector:discovery',prepare['permissions']['commands'])
        self.assertIn('tech-typescript',prepare['skills'])
        self.assertIn('production-source',prepare['permissions']['prohibited'])
        for stage in ('process-closure','model','model-conformance'):
            route=flow.route(self.work,stage)
            self.assertNotIn('technology-inspector:discovery',route['permissions']['commands'])
            self.assertNotIn('tech-typescript',route['skills'])
        self.work['technologies']=['Java']
        self.assertNotIn('tech-typescript',flow.route(self.work,'test-preparation')['skills'])

    def test_handoff_preserves_observed_git_worktree_identity(self):
        root=self.workpath.parent.resolve()
        def git(path,*args):
            return subprocess.check_output(['git','-C',str(path),*args],text=True).strip()
        repos=[]
        expected={}
        for name in ('one','two'):
            origin=root/'Room0'/name
            origin.mkdir(parents=True)
            git(origin,'init','-q')
            git(origin,'config','user.name','CAT test')
            git(origin,'config','user.email','cat@example.invalid')
            (origin/'source.txt').write_text(name,encoding='utf-8')
            git(origin,'add','source.txt')
            git(origin,'commit','-qm','base')
            target=root/'Room3'/name
            target.parent.mkdir(exist_ok=True)
            branch='work-'+name
            git(origin,'worktree','add','-qb',branch,str(target))
            repos.append({'name':name,'path':str(target),'allowed_paths':['source.txt']})
            expected[name]=(str(target.resolve()),branch,git(target,'rev-parse','HEAD'))
        unavailable=root/'Room3'/'unavailable'
        unavailable.mkdir()
        repos.append({'name':'unavailable','path':str(unavailable),'allowed_paths':[]})
        self.work.update(flow='spec-implementation',repositories=repos)
        self.save()
        out=flow.handoff_work(self.workpath,self.work,'tests')
        by_name={item['name']:item for item in out['git']}
        for name,(path,branch,head) in expected.items():
            with self.subTest(name=name):
                item=by_name[name]
                self.assertEqual(item['status'],'passed')
                self.assertEqual((item['path'],item['branch'],item['head']),(path,branch,head))
                self.assertEqual(git(Path(item['path']),'rev-parse','HEAD'),head)
        self.assertEqual(by_name['unavailable']['status'],'not-run')
        self.assertNotIn('head',by_name['unavailable'])
        self.assertNotIn('branch',by_name['unavailable'])

    def test_focus_follows_explicit_scope_without_expanding_permissions(self):
        root = self.workpath.parent
        app = root / 'app'
        app.mkdir()
        repo = {'name': 'app', 'path': str(app), 'allowed_paths': ['src/**'],
                'production_paths': ['src/**']}
        self.work.update(flow='spec-implementation', technologies=['Docker', 'Vue', 'Vitest'],
                         repositories=[repo])
        def route(*targets, focus=()):
            return flow.route(self.work, 'implementation', wpath=self.workpath,
                              targets=targets, focus=focus)
        vue = '@repo:app/src/Form.vue'
        docker = '@repo:app/Dockerfile'
        initial = route(vue)
        def names(result):
            return [row['skill'] for row in result['technology_reading']['required']]
        self.assertEqual(names(initial), ['tech-vue'])
        self.assertEqual(names(route()), [])
        self.assertIn('docker-destructive-guardrails', initial['skills'])
        with self.assertRaises(flow.Blocked):
            route(vue, docker)
        repo['allowed_paths'].append('Dockerfile')
        repo['production_paths'].append('Dockerfile')
        expanded = route(vue, docker)
        self.assertEqual(expanded['status'], 'ready')
        self.assertEqual(names(expanded), ['docker-build-strategies', 'tech-vue'])
        for field in ('permissions', 'skills', 'executor', 'on_result', 'guard_required'):
            self.assertEqual(initial[field], expanded[field])
        with self.assertRaises(flow.Blocked):
            route('@repo:app/src/../Dockerfile')
        with self.assertRaises(flow.Blocked):
            route(vue, focus=['tech-python'])
        self.work['technologies'] = ['Vue']
        with self.assertRaises(flow.Blocked):
            route(focus=['docker-build-strategies'])
        with self.assertRaises(flow.Blocked):
            flow.route(self.work, 'model', focus=['tech-vue'])

    def test_target_mismatch_stops_before_work_is_handed_off(self):
        root = self.workpath.parent
        (root / 'app').mkdir()
        paths = ['src/**', 'Dockerfile']
        self.work.update(flow='spec-implementation', repositories=[
            {'name': 'app', 'path': 'app', 'allowed_paths': paths, 'production_paths': paths}])
        vue, docker = '@repo:app/src/Form.vue', '@repo:app/Dockerfile'
        for adopted, targets, missing, expected in (
            (['Vue'], [vue, docker, docker], 'docker-build-strategies', ['tech-vue']),
            (['Docker'], [docker, vue], 'tech-vue', ['docker-build-strategies']),
            ([], [docker], 'docker-build-strategies', []),
        ):
            with self.subTest(adopted=adopted):
                self.work['technologies'] = adopted
                result = flow.route(self.work, 'implementation', wpath=self.workpath, targets=targets)
                self.assertEqual(result['status'], 'blocked')
                reading = result['technology_reading']
                self.assertEqual(reading['clarify'], ['target-outside-candidates'])
                self.assertEqual(reading['outside_candidates'],
                                 [{'skill': missing, 'reasons': [targets[-1]]}])
                self.assertEqual([item['skill'] for item in reading['required']], expected)
                self.assertNotIn(missing, result['skills'])
                self.assertNotIn(missing, reading['candidates'])
                self.assertEqual(result['missing_skills'], [])
        self.work['technologies'] = ['Vue']
        self.save()
        for command in ('route', 'handoff'):
            run = subprocess.run([sys.executable, str(flow.ROOT / 'scripts/cat_flow.py'),
                                  command, '--stage', 'implementation', '--work', str(self.workpath),
                                  '--target', vue, '--target', docker], capture_output=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            data = json.loads(run.stdout)
            self.assertEqual(data['technology_reading']['outside_candidates'][0]['reasons'], [docker])
            if command == 'handoff':
                self.assertEqual(data['route_status'], 'blocked')
                self.assertIsNone(data['next_permitted_action'])
                self.assertIsNone(data['guard'])
        self.assertEqual(flow.route(self.work, 'implementation', wpath=self.workpath,
                                    targets=[vue, '@repo:app/src/Notes.txt'])['status'], 'ready')

    def test_check_outside_candidates_does_not_authorize_an_operation(self):
        self.work.update(flow='spec-implementation', checks=[
            {'id': 'image', 'stage': 'tests', 'cwd': '@work', 'runner': 'exit-zero',
             'argv': ['docker', 'build', '--help']}])
        for techs in (['Vue'], []):
            with self.subTest(technologies=techs):
                self.work['technologies'] = techs
                result = flow.route(self.work, 'tests', check_id='image')
                self.assertEqual(result['status'], 'blocked')
                reading = result['technology_reading']
                self.assertIn('docker-operation-outside-candidates', reading['clarify'])
                self.assertEqual(reading['outside_candidates'],
                                 [{'skill': 'docker-build-strategies', 'reasons': ['image']}])
                self.assertEqual(reading['required'], [])
        self.work['technologies'] = ['Docker']
        self.assertEqual(flow.route(self.work, 'tests', check_id='image')['status'], 'ready')
        self.work['checks'].append({'id': 'unit', 'stage': 'tests', 'cwd': '@work',
                                    'runner': 'exit-zero', 'argv': ['node', 'node_modules/vitest/vitest.mjs', 'run']})
        self.assertEqual(flow.route(self.work, 'tests')['technology_reading']['clarify'], ['check-id'])
        self.assertEqual(flow.route(self.work, 'tests', check_id='image')['status'], 'ready')
        self.assertEqual(flow.route(self.work, 'tests', check_id='unit')['status'], 'blocked')
        self.work['mode'] = 'implementation'
        with mock.patch.object(flow.subprocess, 'run', side_effect=AssertionError('ran unadopted Check')):
            with self.assertRaisesRegex(flow.Blocked, 'tech-vitest'):
                flow.command_work(self.workpath, self.work, 'unit', execute=True)
        self.work['technologies'].append('Vitest')
        self.assertEqual(flow.route(self.work, 'tests', check_id='unit')['status'], 'ready')

    def test_check_safety_and_renderer_are_scoped_separately(self):
        self.work.update(flow='spec-implementation',
                         technologies=['Docker', 'TypeScript', 'Vitest', 'JUnit'])
        self.work['checks'] = [
            {'id': 'drop', 'stage': 'green', 'cwd': '@work', 'runner': 'command', 'argv': ['docker', 'volume', 'rm', 'data']},
            {'id': 'compose', 'stage': 'green', 'cwd': '@work', 'runner': 'command', 'argv': ['docker', 'compose', 'down', '-v']}]
        def required(stage, **kwargs):
            result = flow.route(self.work, stage, wpath=self.workpath, **kwargs)
            return {item['skill'] for item in result['technology_reading']['required']}
        self.assertEqual(required('green', check_id='drop'), {'docker-destructive-guardrails'})
        self.assertEqual(required('green', check_id='compose'), {'docker-compose-patterns'})
        with self.assertRaises(flow.Blocked):
            required('tests', check_id='drop')
        self.work['compilation'] = {'binding': 'driver.json', 'conformance_binding': 'api.json'}
        binding = self.workpath.parent / 'driver.json'
        binding.write_text('{"schema":"cat-test-driver/v2"}', encoding='utf-8')
        self.assertEqual(required('tests'), {'tech-vitest'})
        binding.write_text('{"schema":"cat-junit-driver-binding/v1"}', encoding='utf-8')
        self.assertEqual(required('tests'), {'tech-junit'})
        self.assertIn('tech-typescript', required('implementation-conformance'))
        handoff = flow.handoff_work(self.workpath, self.work, 'tests')
        row, = handoff['technology_reading']['required']
        self.assertEqual(row['skill'], 'tech-junit')
        self.assertEqual(row['sha256'], flow.sha((flow.ROOT / row['path']).read_bytes()))
        self.assertEqual(handoff['technology_reading']['candidates'],
                         sorted(set(handoff['skills']) - {'tdd-execution'}))

    def test_routing_flattens_multi_skill_technology(self):
        self.work['flow']='spec-implementation'
        self.work['technologies']=['Docker']
        r=flow.route(self.work,'tests')
        self.assertEqual(r['status'],'ready')
        for name in ('docker-project-foundations','docker-build-strategies',
                     'docker-compose-patterns','docker-destructive-guardrails'):
            self.assertIn(name,r['skills'])

    def test_routing_schema_uses_boolean_technology_selection(self):
        catalogue=flow.read_json(flow.CATALOG)
        self.assertEqual(catalogue['schema'],'cat-routing/v2')
        self.assertTrue(catalogue['stages']['tests']['include_technology_skills'])
        self.assertFalse(catalogue['stages']['model']['include_technology_skills'])
        self.assertEqual(catalogue['stages']['model']['executor']['type'],'compiler')
        self.assertEqual(catalogue['stages']['green']['executor']['type'],'script')

    def test_unknown_technology_does_not_block_common_routing(self):
        self.work['flow']='spec-implementation'
        self.work['technologies'] = ['Rust']
        r = flow.route(self.work, 'tests')
        self.assertEqual(r['status'], 'ready')
        self.assertEqual(r['unknown_technologies'], ['Rust'])
        self.assertNotIn('tech-typescript',r['skills'])
        self.work['technologies'].append('Vitest')
        r = flow.route(self.work, 'tests')
        self.assertEqual(r['status'], 'ready')
        self.assertEqual(r['unknown_technologies'], ['Rust'])
        self.assertIn('tech-vitest',r['skills'])
        self.assertNotIn('tech-typescript',r['skills'])
        self.assertEqual(flow.route(self.work,'model')['status'],'ready')

    def test_technology_inventory_without_selected_profile_is_not_an_inspector_duty(self):
        for adopted in (['Java','JUnit'], ['Java','TypeScript'], ['JUnit'], ['unknown']):
            with self.subTest(adopted=adopted):
                self.work['technologies'] = adopted
                result = flow.technology_conformance(self.workpath, self.work, {})
                self.assertEqual(result['status'], 'passed')
                self.assertEqual(result['results'], [])
                self.assertEqual(flow.declared_constraint_technologies(self.workpath,self.work,{}),set())

    def test_no_declared_technology_requires_no_inspector(self):
        self.work['technologies'] = []
        result = flow.technology_conformance(self.workpath, self.work, {})
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['results'], [])

    def test_no_git_checkout_is_not_run(self):
        self.work['repositories'] = [{'name': 'webapp', 'path': './missing-repo',
                                      'allowed_paths': ['apps/backend/test/*']}]
        self.assertEqual(flow.git_snapshot(self.workpath, self.work)[0]['status'], 'not-run')

    def test_git_diff_scope_and_branch_are_inspected(self):
        repo = Path(self.tmp.name) / 'git'
        repo.mkdir()
        def git(*args):
            subprocess.run(['git', '-C', str(repo), *args], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        git('init');git('config', 'user.email', 'test@example.org');git('config', 'user.name', 'Test')
        (repo/'src').mkdir(); (repo/'src'/'a.py').write_text('x=0\n')
        git('add','.');git('commit','-m','initial');git('checkout','-b','feature/test')
        (repo/'src'/'a.py').write_text('x=1\n')
        (repo/'secret.txt').write_text('x\n')
        self.work['repositories'] = [{'name': 'webapp', 'path': str(repo),
            'base_ref': 'HEAD', 'branch_pattern': 'feature/*',
            'allowed_paths': ['src/*']}]
        r = flow.git_snapshot(self.workpath, self.work)[0]
        self.assertEqual(r['status'], 'blocked')
        self.assertEqual(r['disallowed_changes'], ['secret.txt'])
        (repo/'secret.txt').unlink()
        self.assertEqual(flow.git_snapshot(self.workpath, self.work)[0]['status'], 'passed')

    def test_red_cannot_use_exit_only(self):
        self.work['checks'] = [{'id':'red', 'stage':'red','runner':'exit-zero',
                                'cwd':'@work','argv':['python','-V']}]
        self.assertTrue(any('requires JUnit' in e for e in flow.validate(self.work)))

    def test_no_execution_without_switch(self):
        self.work['checks'] = [{'id':'lint','stage':'review','runner':'exit-zero',
                                'cwd':'@work','argv':[sys.executable,'-c','print(42)']}]
        with self.assertRaisesRegex(flow.Blocked, '--execute'):
            flow.command_work(self.workpath, self.work, 'lint')

    def test_shadow_cannot_claim_red(self):
        self.work['checks'] = [self.junit_check('red', '<failure />', 1)]
        with self.assertRaisesRegex(flow.Blocked, 'shadow Work'):
            flow.command_work(self.workpath, self.work, 'red', True)

    def junit_check(self, stage, outcome_tag, exit_code):
        data = '<testsuites><testsuite tests="1"><testcase classname="suite" name="target">'+outcome_tag+'</testcase></testsuite></testsuites>'
        code = 'from pathlib import Path;import sys;Path(sys.argv[1]).write_text('+repr(data)+');sys.exit('+str(exit_code)+')'
        return {'id':stage, 'stage':stage, 'runner':'junit', 'cwd':'@work',
                'argv':[sys.executable,'-c',code,'{report}'], 'test_ids':['target']}

    def implementation(self):
        self.work['mode'] = 'implementation'
        self.save()

    def confirmed(self):
        self.work['mode'] = 'implementation'
        self.work['specification']['status'] = 'confirmed'
        self.work['specification']['decision_ref'] = 'https://example.org/human-decision'
        self.save()

    def test_red_does_not_self_approve_semantic_cause(self):
        self.confirmed()
        self.work['checks'] = [self.junit_check('red', '<failure message="actual failure" />', 1)]
        self.save()
        r = flow.command_work(self.workpath, self.work, 'red', True)
        self.assertEqual(r['verdict'], 'inconclusive')
        self.assertFalse(r['semantics_approved'])
        self.assertEqual(r['observed_targets'], {'target': 'failed'})

    def test_green_pass_with_junit(self):
        self.confirmed()
        self.work['checks'] = [self.junit_check('green', '', 0)]
        self.save()
        r = flow.command_work(self.workpath, self.work, 'green', True)
        self.assertEqual(r['verdict'], 'passed')
        self.assertEqual(r['observed_targets'], {'target': 'passed'})

    def test_retry_preserves_only_last_named_green_and_never_replays_it(self):
        from unittest.mock import patch
        self.confirmed()
        check = self.junit_check('green', '', 0)
        self.work['checks'] = [check]
        self.save()
        runtime = self.workpath.resolve().parent / '.cat-flow'
        files = [runtime/'evidence/green.json', runtime/'reports/green.xml']
        def run():
            return flow.command_work(self.workpath, self.work, 'green', True)
        self.assertEqual(run()['verdict'], 'passed')
        before = [p.read_bytes() for p in files]
        def assert_inactive():
            self.assertNotEqual(flow.check_evidence_status(self.workpath, self.work, check)['status'], 'passed')
            self.assertEqual([(runtime/'previous'/p.name).read_bytes() for p in files], before)
        check['argv'][0] = str(self.workpath.parent / 'missing-runner')
        self.save()
        self.assertNotEqual(run()['verdict'], 'passed')
        assert_inactive()
        check['argv'] = [sys.executable, '-c', 'import time; time.sleep(5)', '{report}']
        check['timeout_seconds'] = 0.1
        self.save()
        self.assertNotEqual(run()['verdict'], 'passed')
        assert_inactive()
        del check['timeout_seconds']
        check['argv'] = self.junit_check('green', '<failure/>', 1)['argv']
        self.save()
        self.assertEqual(run()['verdict'], 'blocked')
        assert_inactive()
        check['argv'] = self.junit_check('green', '', 0)['argv']
        self.save()
        write = flow.atomic_write
        def fail_commit(path, data):
            if path == files[0] and json.loads(data).get('verdict') == 'passed':
                raise OSError('simulated interrupted save')
            write(path, data)
        with patch.object(flow, 'atomic_write', side_effect=fail_commit), self.assertRaises(OSError):
            run()
        assert_inactive()
        self.assertEqual(run()['verdict'], 'passed')
        self.assertFalse(any((runtime/'previous'/p.name).exists() for p in files))

    def test_skipped_is_not_green(self):
        self.confirmed()
        self.work['checks'] = [self.junit_check('green', '<skipped />', 0)]
        self.save()
        self.assertEqual(flow.command_work(self.workpath, self.work, 'green', True)['verdict'], 'blocked')

    def test_missing_junit_does_not_pass(self):
        self.confirmed()
        c = self.junit_check('green', '', 0)
        c['argv'] = [sys.executable,'-c','pass','{report}']
        self.work['checks'] = [c]
        self.save()
        self.assertEqual(flow.command_work(self.workpath, self.work, 'green', True)['verdict'], 'inconclusive')

    def test_stale_junit_cannot_be_reused(self):
        self.confirmed()
        self.work['checks'] = [self.junit_check('green', '', 0)]
        self.save()
        self.assertEqual(flow.command_work(self.workpath, self.work, 'green', True)['verdict'], 'passed')
        self.work['checks'][0]['argv'] = [sys.executable,'-c','pass','{report}']
        self.save()
        self.assertEqual(flow.command_work(self.workpath, self.work, 'green', True)['verdict'], 'inconclusive')

    def test_foreign_junit_failure_blocks_red(self):
        self.confirmed()
        c = self.junit_check('red', '<failure />', 1)
        c['argv'][2] = c['argv'][2].replace('</testsuite>',
            '<testcase name="other"><failure /></testcase></testsuite>')
        self.work['checks'] = [c];self.save()
        self.assertEqual(flow.command_work(self.workpath, self.work, 'red', True)['verdict'], 'blocked')

    def test_duplicate_foreign_name_cannot_hide_failure_or_skip(self):
        self.confirmed()
        for bad in ('<failure/>', '<skipped/>', '<error/>'):
            with self.subTest(bad=bad):
                c = self.junit_check('green', '', 0)
                c['argv'][2] = c['argv'][2].replace('</testsuite>',
                    '<testcase classname="A" name="same">'+bad+'</testcase>'
                    '<testcase classname="B" name="same"/></testsuite>')
                self.work['checks']=[c];self.save()
                self.assertEqual(flow.command_work(self.workpath,self.work,'green',True)['verdict'],'blocked')

    def test_qualified_target_matches_only_exact_class_and_name(self):
        self.confirmed()
        c = self.junit_check('green', '', 0)
        c['argv'][2] = c['argv'][2].replace('</testsuite>',
            '<testcase classname="other" name="target"/></testsuite>')
        c['test_ids']=['suite#target','other#target']
        self.work['checks']=[c];self.save()
        result=flow.command_work(self.workpath,self.work,'green',True)
        self.assertEqual(result['verdict'],'passed')
        self.assertEqual(result['observed_targets'],{'suite#target':'passed','other#target':'passed'})
        for wrong in (['target'],['unknown#target'],['suite#target','suite#target']):
            c['test_ids']=wrong;self.save()
            self.assertNotEqual(flow.command_work(self.workpath,self.work,'green',True)['verdict'],'passed')
        c=self.junit_check('green','',0)
        c['test_ids']=['target','suite#target']
        self.work['checks']=[c];self.save()
        self.assertNotEqual(flow.command_work(self.workpath,self.work,'green',True)['verdict'],'passed')

    def test_manifest_edit_invalidates_prior_evidence(self):
        self.implementation()
        self.work['checks'] = [{'id':'lint','stage':'review','runner':'exit-zero',
                                'cwd':'@work','argv':[sys.executable,'-c','pass']}]
        self.save()
        flow.command_work(self.workpath, self.work, 'lint', True)
        self.assertEqual(flow.status_work(self.workpath, self.work)['checks']['lint']['status'],'passed')
        self.work['scope']['preserved_ids'].append('new-contract')
        self.save()
        self.assertEqual(flow.status_work(self.workpath, self.work)['checks']['lint']['status'],'stale')

    def test_output_edit_invalidates_prior_evidence(self):
        self.implementation()
        (self.workpath.parent/'generated.txt').write_text('initial')
        self.work['checks'] = [{'id':'gen','stage':'tests','runner':'exit-zero',
            'cwd':'@work','argv':[sys.executable,'-c','pass'], 'output_paths':['generated.txt']}]
        self.save()
        flow.command_work(self.workpath, self.work, 'gen', True)
        (self.workpath.parent/'generated.txt').write_text('tampered')
        self.assertEqual(flow.status_work(self.workpath, self.work)['checks']['gen']['status'],'stale')

    def test_missing_declared_output_blocks(self):
        self.implementation()
        self.work['checks'] = [{'id':'gen','stage':'tests','runner':'exit-zero',
            'cwd':'@work','argv':[sys.executable,'-c','pass'], 'output_paths':['missing.txt']}]
        self.save()
        self.assertEqual(flow.command_work(self.workpath,self.work,'gen',True)['verdict'],'blocked')

    def test_source_edit_invalidates_prior_evidence(self):
        self.implementation()
        (self.workpath.parent/'source.txt').write_text('before')
        self.work['checks'] = [{'id':'lint','stage':'review','runner':'exit-zero',
            'cwd':'@work','argv':[sys.executable,'-c','pass'], 'input_paths':['source.txt']}]
        self.save()
        flow.command_work(self.workpath, self.work, 'lint', True)
        (self.workpath.parent/'source.txt').write_text('after')
        self.assertEqual(flow.status_work(self.workpath, self.work)['checks']['lint']['status'],'stale')

    def test_check_cannot_pass_when_execution_changes_declared_input_or_work(self):
        self.confirmed()
        root=self.workpath.parent
        for runner in ('exit-zero','junit'):
            for mutation in ('none','input','remove','work'):
                with self.subTest(runner=runner,mutation=mutation):
                    (root/'input.txt').write_text('before',encoding='utf-8')
                    code="from pathlib import Path;Path('output.txt').write_text('normal output');"
                    if mutation=='input':
                        code+="Path('input.txt').write_text('after');"
                    elif mutation=='remove':
                        code+="Path('input.txt').unlink();"
                    elif mutation=='work':
                        code+="p=Path('work.json');p.write_bytes(p.read_bytes()+b' ');"
                    if runner=='junit':
                        c=self.junit_check('green','',0)
                        c['argv'][2]=code+c['argv'][2]
                    else:
                        c={'id':'lint','stage':'review','runner':'exit-zero','cwd':'@work',
                           'argv':[sys.executable,'-c',code]}
                    c.update(input_paths=['input.txt'],output_paths=['output.txt'])
                    self.work['checks']=[c];self.save()
                    manifest=flow.sha(self.workpath.read_bytes())
                    outcome=flow.command_work(self.workpath,self.work,c['id'],True)
                    self.assertEqual(outcome['manifest_sha256'],manifest)
                    self.assertEqual(outcome['verdict'],'passed' if mutation=='none' else 'blocked',outcome)
                    if mutation=='none':
                        self.assertEqual(flow.check_evidence_status(self.workpath,self.work,c)['status'],'passed')
                    else:
                        self.assertIn('changed during',outcome['reason'])
                        self.assertNotEqual(flow.check_evidence_status(self.workpath,self.work,c)['status'],'passed')
                    self.assertEqual((root/'output.txt').read_text(),'normal output')

    def test_untrusted_absolute_source_path_rejected(self):
        self.work['checks'] = [{'id':'lint','stage':'review','runner':'exit-zero',
            'cwd':'@work','argv':['python','-V'], 'input_paths':['/etc/passwd']}]
        self.assertTrue(any('input_paths' in e for e in flow.validate(self.work)))

    def test_no_local_command_can_prove_ci_deployment(self):
        self.work['checks'] = [{'id':'ci','stage':'ci','runner':'exit-zero',
                                'cwd':'@work','argv':['python','-V']}]
        self.assertTrue(any('cannot prove ci' in e for e in flow.validate(self.work)))

    def test_compile_wrapper_replays_draft_but_not_normative(self):
        import shutil
        fixture = Path(__file__).resolve().parent/'fixtures/minimal'
        target = Path(self.tmp.name)/'compile'
        shutil.copytree(fixture,target)
        sample = target/'Work.md'
        _, w = flow.work_file(sample)
        r = flow.compile_work(sample, w, 'model', False)
        self.assertEqual(r['status'],'passed')
        self.assertFalse(r['normative'])
        self.assertTrue((target/'Model.md').is_file())

    def test_compile_path_cannot_escape_work_boundary_in_source_mode(self):
        w = copy.deepcopy(self.work)
        w['compilation']={'schema':'cat-compile/v2','process':'../Process.md','pi':'PI.md','tce':'TCE.md','model':'Model.md','allow_draft':True}
        with self.assertRaisesRegex(flow.Blocked, 'escapes allowed compilation boundary'):
            flow.compile_work(self.workpath,w,'model',False)

    def test_git_deletion_outside_scope_is_detected(self):
        repo = Path(self.tmp.name) / 'git-delete'; repo.mkdir()
        def git(*args):
            subprocess.run(['git','-C',str(repo),*args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        git('init'); git('config','user.email','test@example.org'); git('config','user.name','Test')
        (repo/'src').mkdir(); (repo/'src'/'a.py').write_text('x=0\n')
        (repo/'secret.txt').write_text('keep\n')
        git('add','.'); git('commit','-m','initial'); git('checkout','-b','feature/test')
        (repo/'secret.txt').unlink()
        self.work['repositories']=[{'name':'app','path':str(repo),'base_ref':'HEAD','branch_pattern':'feature/*','allowed_paths':['src/*']}]
        r=flow.git_snapshot(self.workpath,self.work)[0]
        self.assertEqual(r['status'],'blocked')
        self.assertIn('secret.txt',r['disallowed_changes'])

    def test_shadow_refuses_even_exit_zero_execution(self):
        self.work['checks']=[{'id':'lint','stage':'review','runner':'exit-zero','cwd':'@work','argv':[sys.executable,'-c','pass']}]
        with self.assertRaisesRegex(flow.Blocked,'shadow Work cannot execute'):
            flow.command_work(self.workpath,self.work,'lint',True)

    def test_unregistered_context_change_invalidates_evidence(self):
        self.implementation()
        (self.workpath.parent/'declared.txt').write_text('stable')
        (self.workpath.parent/'undeclared.txt').write_text('before')
        self.work['checks']=[{'id':'lint','stage':'review','runner':'exit-zero','cwd':'@work',
                             'argv':[sys.executable,'-c','pass'],'input_paths':['declared.txt']}]
        self.save(); flow.command_work(self.workpath,self.work,'lint',True)
        self.assertEqual(flow.status_work(self.workpath,self.work)['checks']['lint']['status'],'passed')
        (self.workpath.parent/'undeclared.txt').write_text('after')
        st=flow.status_work(self.workpath,self.work)['checks']['lint']
        self.assertEqual(st['status'],'stale')
        self.assertIn('context changed',st['reason'])

    def test_work_prefixed_compile_path_cannot_escape_work_directory(self):
        outside=Path(self.tmp.name)/'outside'; outside.mkdir(); (outside/'Process.md').write_text('x')
        workdir=Path(self.tmp.name)/'nested'; workdir.mkdir(); wp=workdir/'work.json'; wp.write_bytes(flow.json_bytes(self.work))
        conf={'schema':'cat-compile/v2','process':'@work/../outside/Process.md','pi':'PI.md','tce':'TCE.md','model':'Model.md','allow_draft':True}
        with self.assertRaisesRegex(flow.Blocked,'escapes allowed compilation boundary'):
            flow.compilation_path(wp,self.work,conf,'process',False)

    def test_external_claims_alone_do_not_close_issue_work(self):
        self.confirmed()
        self.work['checks']=[{'id':'lint','stage':'review','runner':'exit-zero','cwd':'@work','argv':[sys.executable,'-c','pass']}]
        self.work['gates']=[{'id':g,'status':'passed','evidence':'evidence:'+g} for g in flow.EXTERNAL_GATES]
        self.save(); flow.command_work(self.workpath,self.work,'lint',True)
        st=flow.status_work(self.workpath,self.work)
        self.assertEqual(st['overall'],'endpoint-required')
        self.assertEqual(st['endpoint'],'scoped-acceptance')
        self.assertEqual(st['external_evidence_verification'],'required')
        self.assertEqual(st['independent_unverified_gates'],[])

    def test_independent_flow_status_uses_only_applicable_gate_prerequisites(self):
        self.confirmed()
        self.work['checks']=[{'id':'lint','stage':'review','runner':'exit-zero','cwd':'@work',
                             'argv':[sys.executable,'-c','pass']}]
        for flow_name,kind,required,endpoint in (
                ('spec-implementation','implementation',list(flow.CONFORMANCE_GATES)+list(flow.EXTERNAL_GATES),'integration'),
                ('spec-test-sync','test-maintenance',['process-closure','model-conformance'],'suite-result'),
                ('issue-work','specification',['process-closure'],'normative-decision'),
                ('code-to-spec','specification',['process-closure'],'normative-decision'),
                ('issue-work','analysis',[],'scoped-acceptance'),
                ('issue-work','test-maintenance',[],'spec-test-sync'),
                ('refactor','refactor',[],'regression')):
            with self.subTest(flow=flow_name,kind=kind):
                self.work.update(flow=flow_name,work_kind=kind)
                self.save()
                result=flow.status_work(self.workpath,self.work)
                self.assertEqual(result['applicable_gates'],required)
                self.assertEqual(result['endpoint'],endpoint)
                self.assertEqual(set(result['independent_unverified_gates']),set(required))
                self.assertEqual(set(result['gates']),set(flow.ALL_GATES))
                if flow_name!='spec-implementation':
                    self.assertFalse(any('real-use:' in a or 'red-review:' in a
                                         for a in result['next_actions']))
                self.assertEqual(result['overall'],'not-complete')
        # Analysis does not need confirmed product semantics or a test.
        self.work.update(flow='issue-work',work_kind='analysis',checks=[])
        self.work['specification']['status']='candidate'
        self.save()
        result=flow.status_work(self.workpath,self.work)
        self.assertEqual(result['overall'],'endpoint-required')
        self.assertFalse(any('Red/Green' in a or 'oracle' in a for a in result['next_actions']))

    def test_explicit_lint_files_exclude_notes(self):
        script = flow.ROOT/'skills/cat-specification-gate/scripts/cat_artifact_lint.py'
        fixture = Path(__file__).resolve().parent/'fixtures/minimal'
        proc = subprocess.run([sys.executable,str(script),'--files',
            *(str(fixture/n) for n in ('Process.md','PI.md','TCE.md'))],
            text=True,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr)

    def test_status_never_says_all_done_in_shadow(self):
        st = flow.status_work(self.workpath,self.work)
        self.assertEqual(st['overall'],'not-complete')
        self.assertEqual(st['independent_unverified_gates'],[])
        self.assertEqual(st['endpoint'],'scoped-acceptance')


    def test_scaffold_init_round_trips_and_validate_reports_placeholders(self):
        from catlib.work import read_work_markdown
        scaffold = Path(self.tmp.name) / 'new-work.md'
        proc = subprocess.run([sys.executable, str(flow.ROOT/'scripts/cat_flow.py'),
                               'init', '--id', 'demo.scaffold', '--output', str(scaffold)],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        parsed = read_work_markdown(scaffold)
        self.assertEqual(parsed['id'], 'demo.scaffold')
        self.assertEqual(parsed['specification']['status'], 'unknown')
        self.assertEqual(flow.validate(parsed), [])
        checked = subprocess.run([sys.executable, str(flow.ROOT/'scripts/cat_flow.py'),
                                  'validate', '--work', str(scaffold)],
                                 text=True, capture_output=True)
        self.assertEqual(checked.returncode, 2, checked.stderr)  # unresolved sources are deliberately blocked
        result = json.loads(checked.stdout)
        self.assertTrue(result['contract_valid'])
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('issue_ref', result['unresolved_source_placeholders'])


if __name__=='__main__':
    unittest.main()
