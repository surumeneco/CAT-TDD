from __future__ import annotations
import sys
import json
import io
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / '.cat-system' / 'scripts'))
import cat_install as installer
import cat_flow as flow
from catlib import test_renderers


class CheckedInNativeCopiesTest(unittest.TestCase):
    def test_checked_in_native_copies_match_bootstrap_plan(self):
        repo = installer.ROOT.parent
        checkout = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=repo,
                                  capture_output=True, text=True)
        if checkout.returncode or Path(checkout.stdout.strip()).resolve() != repo.resolve():
            self.skipTest('requires the upstream Git checkout')
        tracked = subprocess.check_output([
            'git', 'ls-files', '-z', '--', '.github/agents', '.github/skills',
            '.github/copilot-instructions.md'], cwd=repo).decode('utf-8').split('\0')
        agents, skills, extension = installer.sources({}, None)
        with tempfile.TemporaryDirectory() as td:
            target = Path(td)
            expected = {dst.relative_to(target).as_posix(): src for src, dst, _ in
                        installer.plan(target, agents, skills, False, extension, 'copilot')}
            for relative in filter(None, tracked):
                with self.subTest(path=relative):
                    self.assertIn(relative, expected)
                    self.assertEqual((repo / relative).read_bytes(), expected[relative].read_bytes(),
                                     f'{relative} differs from canonical bootstrap source')


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name)
        fixture = Path(__file__).resolve().parent/'fixtures/minimal/Work.md'
        _, self.work = flow.work_file(fixture)
        self.work['flow'] = 'spec-implementation'
        self.work['work_kind'] = 'implementation'
        self.workpath = self.project/'Work.md'
        text = fixture.read_text(encoding='utf-8').replace('mode: shadow', "mode: shadow\nflow: spec-implementation\nwork_kind: implementation\nparent: ''\ndepends_on: []")
        self.workpath.write_text(text, encoding='utf-8')

    def selected(self, adapter=None):
        return installer.sources(self.work, adapter)

    def test_plan_does_not_write(self):
        a,s,e=self.selected()
        rows=installer.plan(self.project,a,s,False,e)
        self.assertTrue(rows)
        self.assertFalse((self.project/'.cat-system').exists())
        self.assertEqual(len([p for p in s if p.parent.name.startswith('tech-')]),3)

    def test_plan_excludes_unadopted_tech_everywhere(self):
        a,s,e=self.selected()
        rows=installer.plan(self.project,a,s,False,e)
        rel=[dst.relative_to(self.project).as_posix() for _,dst,_ in rows]
        self.assertFalse(any('tech-playwright' in x for x in rel))
        self.assertFalse(any('tech-vue' in x for x in rel))
        self.assertTrue(any('tech-vitest' in x for x in rel))
        self.assertIn('.cat-system/skills/cat-artifacts/scripts/cat_artifact_scaffold.py', rel)
        self.assertIn('.github/skills/tech-vitest/scripts/cat_vitest_renderer.py', rel)

    def test_project_extension_is_explicit_only(self):
        # Public CAT-TDD must be testable without any private project adapter.
        agents, skills, extension = self.selected()
        self.assertIsNone(extension)
        baseline = [dst.relative_to(self.project).as_posix()
                    for _, dst, _ in installer.plan(self.project, agents, skills, False, extension)]
        self.assertFalse(any('/extensions/' in path or '-adapter/' in path for path in baseline))
        with self.assertRaises(flow.Blocked):
            self.selected('missing-fixture-adapter')

        root = installer.ROOT / 'extensions'
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='unit-', suffix='-adapter', dir=root) as tmp:
            local = Path(tmp)
            name = local.name
            (local / 'SKILL.md').write_text(
                f'---\nname: {name}\ndescription: Temporary public test adapter.\n---\n'
                '# Fixture adapter\n\nSee [local reference](AdapterReference.md).\n',
                encoding='utf-8')
            (local / 'AdapterReference.md').write_text(
                '# Isolated adapter reference\n', encoding='utf-8')
            agents, skills, extension = self.selected(name)
            self.assertEqual(extension.name, name)
            rows = installer.plan(self.project, agents, skills, False, extension)
            installed = {dst.relative_to(self.project).as_posix() for _, dst, _ in rows}
            self.assertIn(f'.github/skills/{name}/SKILL.md', installed)
            self.assertIn(f'.cat-system/extensions/{name}/AdapterReference.md', installed)
            self.assertEqual(installer.planned_reference_errors(self.project, rows), [])

    def test_multi_skill_technology_is_selected_only_when_adopted(self):
        self.work['technologies']=['Docker']
        _, skills, _ = self.selected()
        names={p.parent.name for p in skills}
        expected={'docker-project-foundations','docker-build-strategies',
                  'docker-compose-patterns','docker-destructive-guardrails'}
        self.assertTrue(expected.issubset(names))
        self.work['technologies']=['TypeScript']
        _, skills, _ = self.selected()
        names={p.parent.name for p in skills}
        self.assertTrue(expected.isdisjoint(names))

    def test_accessibility_skill_is_opt_in_and_installs_references(self):
        self.work['technologies'] = ['TypeScript']
        _, skills, _ = self.selected()
        self.assertNotIn('tech-web-accessibility', {p.parent.name for p in skills})
        self.work['technologies'] = ['TypeScript', 'Web Accessibility']
        agents, skills, extension = self.selected()
        self.assertIn('tech-web-accessibility', {p.parent.name for p in skills})
        rows = installer.plan(self.project, agents, skills, False, extension)
        targets = {dst.relative_to(self.project).as_posix() for _, dst, _ in rows}
        self.assertIn('.github/skills/tech-web-accessibility/SKILL.md', targets)
        self.assertIn('.github/skills/tech-web-accessibility/references/evaluation-checklist.md', targets)
        self.assertIn('.cat-system/skills/tech-web-accessibility/references/evaluation-checklist.md', targets)
        self.assertEqual(installer.planned_reference_errors(self.project, rows), [])
        self.work['technologies'] = ['Playwright']
        _, skills, _ = self.selected()
        self.assertNotIn('tech-web-accessibility', {p.parent.name for p in skills})

    def test_all_harnesses_share_selected_skill_set(self):
        agents, skills, extension = self.selected()
        rows = installer.plan(self.project, agents, skills, False, extension)
        rel = {dest.relative_to(self.project).as_posix() for _, dest, _ in rows}
        for root in ('.github/skills', '.agents/skills', '.claude/skills'):
            self.assertIn(f'{root}/cat-tdd-entry/SKILL.md', rel)
            self.assertIn(f'{root}/tech-vitest/scripts/cat_vitest_renderer.py', rel)
            self.assertNotIn(f'{root}/tech-playwright/SKILL.md', rel)
        self.assertIn('.github/agents/orchestrator.agent.md', rel)
        self.assertIn('.claude/agents/orchestrator.md', rel)
        self.assertIn('AGENTS.md', rel)
        self.assertIn('CLAUDE.md', rel)
        self.assertIn('.github/copilot-instructions.md', rel)
        self.assertIn('.cat-system/entrypoints/AGENTS.md', rel)
        self.assertEqual(installer.planned_reference_errors(self.project, rows), [])

    def test_bootstrap_before_first_work(self):
        command = [sys.executable, str(installer.ROOT/'scripts/cat_install.py'),
                   '--project-root', str(self.project), '--bootstrap', '--apply']
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['harness'], 'all')
        self.assertIsNone(payload['work_id'])
        self.assertEqual(payload['installed_techs'], [])
        for path in ('AGENTS.md', 'CLAUDE.md',
                     '.github/copilot-instructions.md',
                     '.github/skills/cat-tdd-entry/SKILL.md',
                     '.github/skills/cycle-management/SKILL.md',
                     '.agents/skills/cycle-management/SKILL.md',
                     '.claude/skills/cycle-management/SKILL.md',
                     '.claude/agents/orchestrator.md'):
            self.assertTrue((self.project/path).is_file(), path)
        self.assertFalse((self.project/'.github/skills/tech-vitest').exists())
        selected = subprocess.run([sys.executable, str(installer.ROOT/'scripts/cat_install.py'),
                    '--project-root', str(self.project),
                    '--work', str(self.workpath), '--apply'], text=True, capture_output=True)
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertTrue((self.project/'.agents/skills/tech-vitest/SKILL.md').is_file())

    def test_installed_skill_scripts_use_canonical_runtime_in_all_harnesses(self):
        self.work['technologies']=['TypeScript']
        with mock.patch.object(installer,'work_file',return_value=(self.workpath,self.work)),mock.patch('sys.stdout',new_callable=io.StringIO):
            self.assertEqual(installer.main(['--project-root',str(self.project),'--work',str(self.workpath),'--apply']),0)
        scripts=('cat-specification-gate/scripts/cat_artifact_lint.py',
                 'tech-typescript/scripts/cat_typescript_conformance.py')
        for root in ('.cat-system','.github','.agents','.claude'):
            for script in scripts:
                with self.subTest(root=root,script=script):
                    path=self.project/root/'skills'/script
                    self.assertTrue(path.is_file())
                    result=subprocess.run([sys.executable,str(path),'--help'],
                                          cwd=self.project,text=True,capture_output=True)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertIn('usage:',result.stdout)

    def test_copilot_only_installs_shared_contract(self):
        agents, skills, extension = self.selected()
        rows = installer.plan(self.project, agents, skills, False, extension, 'copilot')
        rel = {dest.relative_to(self.project).as_posix() for _, dest, _ in rows}
        self.assertIn('AGENTS.md', rel)
        self.assertNotIn('CLAUDE.md', rel)
        self.assertIn('.github/copilot-instructions.md', rel)
        self.assertEqual(installer.planned_reference_errors(self.project, rows), [])

    def test_harness_specific_selection(self):
        agents, skills, extension = self.selected()
        for harness, expected, excluded in (
            ('copilot', '.github/skills/tech-vitest/SKILL.md', '.claude/skills/tech-vitest/SKILL.md'),
            ('codex', '.agents/skills/tech-vitest/SKILL.md', '.github/skills/tech-vitest/SKILL.md'),
            ('claude', '.claude/skills/tech-vitest/SKILL.md', '.agents/skills/tech-vitest/SKILL.md'),
        ):
            with self.subTest(harness=harness):
                rows = installer.plan(self.project, agents, skills, False, extension, harness)
                rel = {dest.relative_to(self.project).as_posix() for _, dest, _ in rows}
                self.assertIn(expected, rel)
                self.assertNotIn(excluded, rel)
                self.assertEqual(installer.planned_reference_errors(self.project, rows), [])
        with self.assertRaises(flow.Blocked):
            installer.plan(self.project, agents, skills, False, extension, 'unknown')

    def test_cross_harness_conflicts_block(self):
        agents, skills, extension = self.selected()
        target = self.project / '.claude/skills/tech-vitest/SKILL.md'
        target.parent.mkdir(parents=True)
        target.write_text('CUSTOM', encoding='utf-8')
        rows = installer.plan(self.project, agents, skills, False, extension)
        self.assertIn(str(target), [str(dest) for _, dest, state in rows if state == 'conflict'])
        self.assertEqual(target.read_text(encoding='utf-8'), 'CUSTOM')

    def test_unknown_technology_keeps_common_install_and_known_selection(self):
        self.work['technologies']=['MadeUpFramework']
        a,s,e=self.selected()
        names={p.parent.name for p in s}
        self.assertIn('cat-tdd-entry',names)
        self.assertNotIn('tech-typescript',names)
        self.assertNotIn('tech-vitest',names)
        self.work['technologies'].append('Vitest')
        a,s,e=self.selected()
        names={p.parent.name for p in s}
        self.assertIn('tech-vitest',names)
        self.assertNotIn('tech-typescript',names)
        self.assertEqual(installer.planned_reference_errors(self.project,installer.plan(self.project,a,s,False,e)),[])
        with mock.patch.object(installer,'work_file',return_value=(self.workpath,self.work)), mock.patch('sys.stdout',new_callable=io.StringIO) as stdout:
            self.assertEqual(installer.main(['--project-root',str(self.project),'--work',str(self.workpath),'--apply']),0)
            result=json.loads(stdout.getvalue())
        self.assertEqual(result['unknown_technologies'],['MadeUpFramework'])
        self.assertEqual(result['installed_techs'],['Vitest'])
        for dest in ('.cat-system/skills','.github/skills','.agents/skills','.claude/skills'):
            self.assertTrue((self.project/dest/'tech-vitest/SKILL.md').is_file())
            self.assertFalse((self.project/dest/'tech-typescript').exists())

    def test_catalogue_only_registration_selects_existing_renderer(self):
        # Test-only registration of an existing implementation: no new
        # production technology, Skill, renderer or shared dispatch code.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            shutil.copytree(installer.ROOT,root/'runtime',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            root=root/'runtime';catalogue=root/'config/routing.json'
            config=json.loads(catalogue.read_bytes())
            row=config['test_renderers'].pop('junit')
            row['technology']='FixtureFramework'
            config['test_renderers']['fixture']=row
            config['technology_skills']['FixtureFramework']=row['skill']
            catalogue.write_text(json.dumps(config),encoding='utf-8')
            self.work['technologies']=['FixtureFramework','UnknownTool']
            with mock.patch.object(installer,'ROOT',root),mock.patch.object(flow,'ROOT',root),mock.patch.object(flow,'CATALOG',catalogue):
                _,skills,_=self.selected()
                self.assertIn(row['skill'],{p.parent.name for p in skills})
                self.assertNotIn('tech-vitest',{p.parent.name for p in skills})
                routed=flow.route(self.work,'tests')
                self.assertEqual(routed['status'],'ready',routed)
                self.assertIn(row['skill'],routed['skills'])
                self.assertEqual(routed['unknown_technologies'],['UnknownTool'])
            binding={'schema':row['binding_schema'],'process':'demo','test_package':'probe','test_class':'ProbeTest','driver_class':'probe.Driver'}
            name,selected=test_renderers.select(root,binding,technologies=self.work['technologies'])
            self.assertEqual(name,'fixture')
            renderer,path=test_renderers.load(root,name,selected)
            self.assertTrue(path.is_file())
            self.assertTrue(renderer.suite_report_id({'process':'demo'},binding,'case.demo').startswith('probe.'))
            with self.assertRaisesRegex(flow.Blocked,'contradicts'):
                test_renderers.select(root,binding,technologies=['UnknownTool'])
            path.unlink()
            with self.assertRaisesRegex(flow.Blocked,'installed'):
                test_renderers.load(root,name,selected)

    def test_installed_route_refreshes_the_requested_body_without_cross_work_reuse(self):
        self.work['technologies'] = ['Vue', 'Docker']
        work = self.project / 'work.json'
        work.write_text(json.dumps(self.work), encoding='utf-8')
        with mock.patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(installer.main(['--work', str(work), '--project-root', str(self.project),
                                             '--apply']), 0)
        root = self.project / '.cat-system'
        args = [sys.executable, str(root / 'scripts/cat_flow.py'), 'route',
                '--work', str(work), '--stage', 'implementation', '--focus-skill', 'tech-vue']
        def reading():
            output = subprocess.check_output(args)
            selected, = json.loads(output)['technology_reading']['required']
            return selected
        original = reading()
        skill = root / original['path']
        self.assertEqual(skill, root / 'skills/tech-vue/SKILL.md')
        self.assertEqual(original['sha256'], installer.digest(skill))
        skill.write_bytes(skill.read_bytes() + b'\\n')
        revised = reading()
        self.assertNotEqual(revised['sha256'], original['sha256'])
        self.assertEqual(revised['sha256'], installer.digest(skill))
        (self.project / 'app').mkdir()
        self.work.update(id='other.work', technologies=['Docker'], repositories=[
            {'name': 'app', 'path': 'app', 'allowed_paths': ['src/**'], 'production_paths': ['src/**']}])
        work.write_text(json.dumps(self.work), encoding='utf-8')
        denied = subprocess.run(args, capture_output=True)
        self.assertEqual(denied.returncode, 2)
        self.assertEqual(json.loads(denied.stderr)['status'], 'blocked')
        target = subprocess.run(args[:-2] + ['--target', '@repo:app/src/Form.vue'], capture_output=True)
        self.assertEqual(target.returncode, 2, target.stderr)
        result = json.loads(target.stdout)
        self.assertEqual(result['status'], 'blocked')
        self.assertNotIn('tech-vue', result['skills'])
        self.assertEqual(result['technology_reading']['required'], [])

    def test_selected_renderer_loads_from_its_installed_skill(self):
        for name, row in test_renderers.catalogue(installer.ROOT).items():
            with self.subTest(renderer=name), tempfile.TemporaryDirectory() as td:
                target = Path(td).resolve()
                work = target / 'work.json'
                adopted = [row['technology']]
                work.write_text(json.dumps(dict(self.work, technologies=adopted)), encoding='utf-8')
                with mock.patch('sys.stdout', new_callable=io.StringIO):
                    self.assertEqual(installer.main(['--project-root', str(target),
                                                     '--work', str(work), '--apply']), 0)
                runtime = target / '.cat-system'
                selected, descriptor = test_renderers.select(
                    runtime, {'schema': row['binding_schema']}, technologies=adopted)
                self.assertEqual(selected, name)
                _, module = test_renderers.load(runtime, selected, descriptor)
                skill = Path('skills') / row['skill']
                self.assertEqual(module, runtime / skill / 'scripts' / row['module'])
                for root in ('.cat-system', '.github', '.agents', '.claude'):
                    for file in (skill / 'SKILL.md', module.relative_to(runtime)):
                        self.assertEqual((target / root / file).read_bytes(),
                                         (installer.ROOT / file).read_bytes())

    def test_retained_skill_is_not_selected_for_a_different_work(self):
        for adopted in (['Vitest'],['JUnit']):
            self.work['technologies']=adopted
            with mock.patch.object(installer,'work_file',return_value=(self.workpath,self.work)),mock.patch('sys.stdout',new_callable=io.StringIO):
                self.assertEqual(installer.main(['--project-root',str(self.project),'--work',str(self.workpath),'--apply']),0)
        root=self.project/'.cat-system'
        self.assertTrue((root/'skills/tech-vitest/SKILL.md').is_file())
        self.assertTrue((root/'skills/tech-junit/SKILL.md').is_file())
        with mock.patch.object(flow,'ROOT',root),mock.patch.object(flow,'CATALOG',root/'config/routing.json'):
            routed=flow.route(self.work,'tests')
        self.assertEqual(routed['status'],'ready',routed)
        self.assertIn('tech-junit',routed['skills'])
        self.assertNotIn('tech-vitest',routed['skills'])
        with self.assertRaisesRegex(flow.Blocked,'contradicts'):
            test_renderers.select(root,{'schema':'cat-test-driver/v2'},technologies=self.work['technologies'])

    def test_conflicts_are_not_silently_overwritten(self):
        agents,skills,ext=self.selected()
        target=self.project/'.github/agents/orchestrator.agent.md'
        target.parent.mkdir(parents=True); target.write_text('USER_CUSTOM_AGENT',encoding='utf-8')
        result=installer.plan(self.project,agents,skills,False,ext)
        self.assertIn(str(target),[str(dst) for _,dst,kind in result if kind=='conflict'])
        self.assertEqual(target.read_text(),'USER_CUSTOM_AGENT')

    def test_runtime_plan_separates_docs_config_tests(self):
        agents,skills,ext=self.selected()
        rows=installer.plan(self.project,agents,skills,False,ext)
        rel=[dst.relative_to(self.project).as_posix() for _,dst,_ in rows]
        self.assertIn('.cat-system/docs/Artifact記法.md', rel)
        self.assertIn('.cat-system/config/routing.json', rel)
        self.assertIn('.cat-system/optional-skills/cat-conformance-review/SKILL.md', rel)
        self.assertFalse(any(x.startswith('.cat-system/tests/') for x in rel))
        self.assertEqual(installer.planned_reference_errors(self.project,rows),[])

    def test_install_plan_excludes_upstream_management_and_private_sources(self):
        agents,skills,extension=self.selected()
        rows=installer.plan(self.project,agents,skills,False,extension)
        self.assertTrue(rows)
        for source,target,_ in rows:
            # Installation consumes the reusable package, not the developer's
            # own Git-tracked Decisions/Candidates or personal Drive workspace.
            self.assertTrue(source.resolve().is_relative_to(installer.ROOT.resolve()),
                            source)
            relative=target.relative_to(self.project).as_posix()
            self.assertFalse(relative.startswith('Docs/Decisions/'),relative)
            self.assertFalse(relative.startswith('Lifecycle/CAT/Candidates/'),relative)
            self.assertFalse(relative.startswith('docs/cat/'),relative)
            if relative.startswith('.cat-system/docs/') and source.suffix=='.md':
                contents=source.read_text(encoding='utf-8-sig')
                self.assertNotIn('forGPT/',contents)
                self.assertNotIn('XPlayServer',contents)

    def test_installed_section_links_preserve_required_dependencies(self):
        agents, skills, ext = installer.sources({'technologies': []}, None)
        for host in ('copilot', 'codex', 'claude', 'all'):
            rows = installer.plan(self.project, agents, skills, False, ext, host)
            self.assertEqual(installer.planned_reference_errors(self.project, rows), [], host)
        source = installer.ROOT / 'docs/Artifact記法.md'
        text = source.read_text(encoding='utf-8')
        local = self.project / source.name
        rows = [(local if src == source else src, dst, state) for src, dst, state in rows]
        for title in ('項目Presence', 'Outcomeごとの提供出力フレームと評価断面'):
            with self.subTest(title=title):
                local.write_text(text.replace('### ' + title, '### removed')
                                 + '\n~~~md\n### ' + title + '\n~~~\n', encoding='utf-8')
                errors = installer.planned_reference_errors(self.project, rows)
                self.assertTrue(errors)
                self.assertTrue(all('cat-artifacts' in error and title.lower() in error
                                    for error in errors), errors)
        local.write_text(text.replace('### 数値Domainの意味', '### removed'), encoding='utf-8')
        self.assertEqual(installer.planned_reference_errors(self.project, rows), [])

    def test_missing_operating_sections_block_before_install(self):
        agents, skills, ext = installer.sources({}, None)
        rows = installer.plan(self.project, agents, skills, False, ext)
        for filename, title in (('AI実行契約.md', '今の操作に必要な技術資料'),
                                ('開発フロー.md', 'Gateの鮮度')):
            with self.subTest(title=title):
                original = installer.ROOT / 'docs' / filename
                text = original.read_text(encoding='utf-8')
                heading = '### ' + title
                self.assertIn(heading, text)
                edited = self.project / filename
                edited.write_text(text.replace(heading, '### Removed') +
                                  '\n```md\n' + heading + '\n```\n', encoding='utf-8')
                plan = [(edited if src == original else src, dst, state) for src, dst, state in rows]
                with mock.patch.object(installer, 'plan', return_value=plan), \
                        mock.patch('sys.stderr', new_callable=io.StringIO) as errors:
                    self.assertEqual(installer.main(['--project-root', str(self.project),
                                                     '--bootstrap', '--apply']), 2)
                message = json.loads(errors.getvalue())['error']
                source = 'AGENTS.md' if filename == 'AI実行契約.md' else 'AI実行契約.md'
                self.assertIn(f'{source} -> missing {filename}#{title.lower()}', message)
                self.assertFalse((self.project / '.cat-system').exists())

    def test_only_populated_sections_outside_examples_can_satisfy_links(self):
        entry = self.project / 'entry.md'
        doc = self.project / 'guide.md'
        entry.write_text('[required](guide.md#required)', encoding='utf-8')
        rows = [(entry, entry, 'same'), (doc, doc, 'same')]
        for body in ('### Required\n\n### Other\ntext',
                     '  ~~~md\n### Required\ntext\n  ~~~',
                     '````md\n```\n### Required\ntext\n````'):
            with self.subTest(body=body):
                doc.write_text(body, encoding='utf-8')
                self.assertEqual(installer.planned_reference_errors(self.project, rows),
                                 ['entry.md -> missing guide.md#required'])
        doc.write_text('  ~~~md\nexample\n~~~~\n## Required\n### Detail\ntext', encoding='utf-8')
        self.assertEqual(installer.planned_reference_errors(self.project, rows), [])

    def test_broken_post_install_reference_blocks_before_write(self):
        agents,skills,ext=self.selected()
        skill=next(x for x in skills if x.parent.name=='cycle-management')
        original=skill.read_text(encoding='utf-8')
        try:
            skill.write_text(original+'\nBroken: `.cat-system/docs/DOES_NOT_EXIST.md`\n',encoding='utf-8')
            rows=installer.plan(self.project,agents,skills,False,ext)
            errs=installer.planned_reference_errors(self.project,rows)
            self.assertTrue(any('DOES_NOT_EXIST' in x for x in errs))
        finally:
            skill.write_text(original,encoding='utf-8')

    def test_apply_then_route_and_references_from_installed_runtime(self):
        result = subprocess.run([sys.executable, str(installer.ROOT/'scripts/cat_install.py'),
            '--work',str(self.workpath),'--project-root',str(self.project),'--apply'],
            text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        payload=json.loads(result.stdout); self.assertEqual(payload['reference_errors'],[])
        runner=self.project/'.cat-system/scripts/cat_flow.py'; self.assertTrue(runner.is_file())
        result=subprocess.run([sys.executable,str(runner),'route','--work',str(self.workpath),'--stage','tests'],text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        selected=json.loads(result.stdout); self.assertEqual(selected['status'],'ready')
        self.assertTrue((self.project/'.github/skills/tech-vitest/SKILL.md').is_file())
        self.assertFalse((self.project/'.github/skills/tech-playwright').exists())
        self.assertFalse((self.project/'.cat-system/skills/tech-playwright').exists())
        self.assertFalse((self.project/'.cat-system/extensions/xplayserver-adapter').exists())
        again=subprocess.run([sys.executable,str(installer.ROOT/'scripts/cat_install.py'),
            '--work',str(self.workpath),'--project-root',str(self.project)],text=True,capture_output=True)
        self.assertEqual(again.returncode,0,again.stderr)
        self.assertEqual(json.loads(again.stdout)['conflicts'],[])

    def test_installed_runtime_rejects_work_escape(self):
        result=subprocess.run([sys.executable,str(installer.ROOT/'scripts/cat_install.py'),
            '--work',str(self.workpath),'--project-root',str(self.project),'--apply'],text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        workdir=self.project/'Lifecycle'/'Works'/'w'; workdir.mkdir(parents=True)
        outside=self.project/'Lifecycle'/'Works'/'outside'; outside.mkdir()
        fixture=Path(__file__).resolve().parent/'fixtures/minimal'
        for name in ('PI.md','TCE.md'):
            shutil.copyfile(fixture/name, workdir/name)
        shutil.copyfile(fixture/'Process.md',outside/'Process.md')
        text=(fixture/'Work.md').read_text(encoding='utf-8').replace('Process.md | PI.md', '@work/../outside/Process.md | PI.md')
        wp=workdir/'Work.md'; wp.write_text(text,encoding='utf-8')
        runner=self.project/'.cat-system/scripts/cat_flow.py'
        out=subprocess.run([sys.executable,str(runner),'compile','--work',str(wp),'--kind','model'],text=True,capture_output=True)
        self.assertEqual(out.returncode,2)
        self.assertIn('escapes allowed compilation boundary',out.stderr)

    def test_symlink_is_refused(self):
        agents,skills,ext=self.selected()
        target=self.project/'.github/agents/orchestrator.agent.md'; target.parent.mkdir(parents=True)
        target.symlink_to(self.workpath)
        with self.assertRaises(flow.Blocked): installer.plan(self.project,agents,skills,False,ext)


if __name__=='__main__': unittest.main()
