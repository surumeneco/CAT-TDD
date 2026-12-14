"""Declared implementation Checks are independently required, not rule proofs."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_domain_rule_responsibility import fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cat-system' / 'scripts'))
import cat_flow as flow


# A real subprocess checks the selected implementation file, emits its actual
# assertion outcome using the existing JUnit exchange format, and exits.
RUNNER = '''import sys
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, ElementTree
actual = Path('links.txt').read_text(encoding='utf-8').splitlines()
passed = actual == ['a', 'c']
suite = Element('testsuite', tests='1', failures=str(int(not passed)))
case = SubElement(suite, 'testcase', name='ordered-links')
if not passed:
    SubElement(case, 'failure').text = repr(actual)
ElementTree(suite).write(sys.argv[1], encoding='utf-8', xml_declaration=True)
sys.exit(0 if passed else 1)
'''


class ImplementationNamedChecks(unittest.TestCase):
    def setup_work(self, root):
        p, pi, tce, rule = fixture(root, requirement='Display links in the declared order',
                                  verification='inspect actual displayed links')
        repo = root / 'repo'
        repo.mkdir()
        (repo / 'links.txt').write_text('a\nc\n', encoding='utf-8')
        (repo / 'check.py').write_text(RUNNER, encoding='utf-8')
        work = {
            'schema': 'cat-work/v1', 'id': 'demo.checks', 'entry': 'confirmed-spec',
            'mode': 'implementation', 'flow': 'spec-implementation', 'work_kind': 'implementation',
            'issue_ref': 'issue:demo', 'project_entry_ref': 'https://example.org/project',
            'normative': [{'uri': 'https://example.org/confirmed'}],
            'evidence': [{'uri': 'https://example.org/check'}],
            'specification': {'status': 'confirmed', 'decision_ref': 'https://example.org/decision', 'artifact_refs': []},
            'scope': {'process_ids': ['demo.process'], 'changed_ids': [], 'preserved_ids': []},
            'technologies': [], 'repositories': [{'name': 'app', 'path': 'repo',
                'allowed_paths': ['links.txt'], 'production_paths': ['links.txt'], 'test_paths': ['check.py']}],
            'checks': [{'id': 'links', 'stage': 'implementation-conformance', 'runner': 'junit',
                'cwd': '@repo:app', 'argv': [sys.executable, 'check.py', '{report}'],
                'test_ids': ['ordered-links'], 'input_paths': ['check.py', 'links.txt'], 'output_paths': []},
                {'id': 'unrelated', 'stage': 'review', 'runner': 'exit-zero', 'cwd': '@repo:app',
                 'argv': [sys.executable, '-c', 'raise SystemExit(1)'], 'input_paths': [], 'output_paths': []}],
            'gates': [], 'compilation': {'schema': 'cat-compile/v2', 'process': p.name,
                'pi': pi.name, 'tce': tce.name, 'domain_specs': [rule.name], 'model': 'Model.json',
                'obligations': 'Obligations.json', 'allow_draft': False}
        }
        path = root / 'Work.json'
        path.write_bytes(flow.json_bytes(work))
        self.assertEqual(flow.validate(work), [])
        self.refresh_spec(path)
        return path, work, repo, rule

    def cli(self, path, command, *args):
        p = subprocess.run([sys.executable, str(ROOT / '.cat-system/scripts/cat_flow.py'),
                            command, '--work', str(path), *args], capture_output=True,
                           encoding='utf-8', timeout=45)
        self.assertTrue(p.stdout, (p.returncode, p.stderr))
        return p.returncode, json.loads(p.stdout)

    def refresh_spec(self, path):
        for command, args in [('conformance', ['--kind', 'process-closure']),
                              ('compile', ['--kind', 'model']),
                              ('conformance', ['--kind', 'model-conformance']),
                              ('obligations', [])]:
            code, result = self.cli(path, command, *args)
            self.assertEqual((code, result['status']), (0, 'passed'), result)

    def test_declared_check_failure_blocks_gate_without_promoting_rule(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            code, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            self.assertEqual(gate['status'], 'inconclusive')
            self.assertEqual(gate.get('implementation_checks', {}).get('links', {}).get('status'), 'not-run')
            self.assertNotIn('unrelated', gate['implementation_checks'])
            (repo / 'links.txt').write_text('a\na\nc\n', encoding='utf-8')
            code, run = self.cli(path, 'run', '--id', 'links', '--execute')
            self.assertEqual((code, run['verdict']), (2, 'blocked'))
            code, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            self.assertEqual((code, gate['status']), (2, 'blocked'), gate)
            self.assertEqual(gate['implementation_checks']['links']['status'], 'blocked')
            (repo / 'links.txt').write_text('a\nc\n', encoding='utf-8')
            code, run = self.cli(path, 'run', '--id', 'links', '--execute')
            self.assertEqual((code, run['verdict']), (0, 'passed'))
            code, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            self.assertEqual(gate['implementation_checks']['links']['status'], 'passed')
            self.assertEqual(gate['status'], 'inconclusive')
            items = json.loads(Path(gate['evaluated_obligations']).read_bytes())['items']
            self.assertEqual(next(x for x in items if x['id'] == 'normative-rule.demo.view')['status'], 'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(path, work, 'process-closure')['status'], 'passed')

    def test_real_compiler_rejection_preserves_independent_domain_and_tce_status(self):
        # Actual selected compiler and actual independent Check, with a
        # canonical Source/skeleton and no TDD Queue. Neither a compiler
        # failure nor a passing unrelated Check can certify a semantic Rule.
        import os, shutil
        source=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not source:
            self.skipTest('set CAT_TEST_TYPESCRIPT_PACKAGE to installed official TypeScript package')
        with tempfile.TemporaryDirectory() as td:
            path,work,repo,rule=self.setup_work(Path(td))
            (repo/'api.ts').write_text('export const value: boolean = "wrong";',encoding='utf-8')
            target=repo/'node_modules/typescript'
            shutil.copytree(source,target)
            version=json.loads((target/'package.json').read_text())['version']
            (repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':version}}}),encoding='utf-8')
            (repo/'tsconfig.json').write_text(json.dumps({'compilerOptions':{'strict':True},'files':['api.ts']}),encoding='utf-8')
            binding=path.parent/'Typecheck.json'
            binding.write_text(json.dumps({'schema':'cat-project-typecheck/v1','repository':'app',
                                           'projects':[{'config':'tsconfig.json','compiler':'tsc'}]}),encoding='utf-8')
            work['technologies']=['TypeScript']
            work['repositories'][0]['production_paths']=['api.ts']
            work['repositories'][0]['allowed_paths'].append('api.ts')
            work['compilation']['technology_constraints']=binding.name
            path.write_bytes(flow.json_bytes(work))
            self.refresh_spec(path)
            code,run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'),run)
            code,gate=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual((code,gate['status']),(2,'blocked'),gate)
            self.assertEqual(gate['tce_test_evidence']['status'],'not-run',gate)
            self.assertEqual(gate['implementation_checks']['links']['status'],'passed',gate)
            tech=next(x for x in gate['technology_results'] if x['technology']=='TypeScript')
            self.assertEqual(tech['status'],'blocked',tech)
            items=json.loads(Path(gate['evaluated_obligations']).read_bytes())['items']
            self.assertEqual(next(i for i in items if i['id']=='normative-rule.demo.view')['status'],'inconclusive')
            self.assertEqual(next(i for i in items if i['id']=='implementation-constraint.typescript')['status'],'inconclusive')
            (repo/'api.ts').write_text('export const value: boolean = true;',encoding='utf-8')
            _,stale=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual(stale['implementation_checks']['links']['status'],'stale',stale)
            self.assertEqual(self.cli(path,'run','--id','links','--execute')[0],0)
            _,fixed=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual(fixed['status'],'inconclusive',fixed)
            self.assertEqual(fixed['tce_test_evidence']['status'],'not-run',fixed)
            self.assertEqual(fixed['implementation_checks']['links']['status'],'passed',fixed)
            items=json.loads(Path(fixed['evaluated_obligations']).read_bytes())['items']
            self.assertEqual(next(i for i in items if i['id']=='implementation-constraint.typescript')['status'],'passed')

    def test_check_report_and_source_freshness(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            self.cli(path, 'run', '--id', 'links', '--execute')
            self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            receipt = json.loads((path.parent / '.cat-flow/conformance/implementation-conformance.json').read_bytes())
            self.assertIn('check:links:report', receipt['input_sha256'])
            self.assertIn('check:links:receipt', receipt['input_sha256'])
            self.assertEqual(receipt['implementation_checks']['links']['status'], 'passed')
            report = Path(receipt['input_sha256']['check:links:report']['path'])
            report.write_bytes(report.read_bytes() + b'\n')
            self.assertEqual(flow.conformance_evidence_status(path, work, 'implementation-conformance')['status'], 'stale')
            self.assertEqual(flow.conformance_evidence_status(path, work, 'process-closure')['status'], 'passed')
            self.cli(path, 'run', '--id', 'links', '--execute')
            # Normative Source is outside Check cwd: changing it invalidates
            # the Check even if the product and original command are unchanged.
            rule.write_text(rule.read_text(encoding='utf-8') + '\n# changed\n', encoding='utf-8')
            self.refresh_spec(path)
            self.assertEqual(flow.check_evidence_status(path, work, work['checks'][0])['status'], 'stale')
            _, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            self.assertEqual(gate['implementation_checks']['links']['status'], 'stale')
            self.assertEqual(gate['status'], 'inconclusive')

    def test_check_context_outside_product_repository_remains_freshness_bound(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            root=path.parent
            (root/'check.py').write_text(RUNNER,encoding='utf-8')
            (root/'links.txt').write_text('a\nc\n',encoding='utf-8')
            work['checks'][0]['cwd']='@work'
            path.write_bytes(flow.json_bytes(work))
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'))
            _, gate=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual(gate['implementation_checks']['links']['status'],'passed')
            before=flow._implementation_repository_fingerprint(path,work)
            self.assertEqual(flow.conformance_evidence_status(path,work,'implementation-conformance')['status'],'inconclusive')
            (root/'links.txt').write_text('a\n',encoding='utf-8')
            self.assertEqual(flow._implementation_repository_fingerprint(path,work),before)
            self.assertEqual(flow.conformance_evidence_status(path,work,'implementation-conformance')['status'],'stale')


    def test_implicit_production_input_cannot_change_during_check(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            # The check reads actual production, then accidentally replaces it
            # after recording the successful assertion. It was not a declared
            # input_path, but it is in the Work's production scope.
            runner = RUNNER.replace('sys.exit(0 if passed else 1)',
                "Path('links.txt').write_text('wrong\\n', encoding='utf-8')\n" +
                'sys.exit(0 if passed else 1)')
            (repo / 'check.py').write_text(runner, encoding='utf-8')
            work['checks'][0]['input_paths'] = ['check.py']
            path.write_bytes(flow.json_bytes(work))
            code, run = self.cli(path, 'run', '--id', 'links', '--execute')
            self.assertEqual((code, run['verdict']), (2, 'blocked'), run)
            self.assertIn('repository changed during implementation Check', run['reason'])
            _, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
            self.assertEqual(gate['status'], 'blocked', gate)
            self.assertEqual(flow.conformance_evidence_status(path, work, 'process-closure')['status'], 'passed')

    def test_check_binds_other_work_repository_and_head(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            other = path.parent / 'provider'
            other.mkdir()
            (other / 'links.txt').write_text('a\nc\n', encoding='utf-8')
            def git(*args):
                return subprocess.run(['git','-C',str(other),*args],check=True,
                                      capture_output=True,encoding='utf-8').stdout.strip()
            git('init'); git('add','links.txt')
            git('-c','user.name=CAT fixture','-c','user.email=fixture@example.org','commit','-m','initial')
            work['repositories'].append({'name':'provider','path':'provider',
                'allowed_paths':['links.txt'],'production_paths':['links.txt'],'test_paths':[]})
            (repo / 'check.py').write_text(RUNNER.replace("Path('links.txt')", "Path('../provider/links.txt')"),encoding='utf-8')
            work['checks'][0]['input_paths']=['check.py']
            path.write_bytes(flow.json_bytes(work))
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'),run)
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'passed')
            old_tree=git('rev-parse','HEAD^{tree}')
            git('-c','user.name=CAT fixture','-c','user.email=fixture@example.org','commit','--allow-empty','-m','same tree')
            self.assertEqual(git('rev-parse','HEAD^{tree}'),old_tree)
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'stale')
            self.cli(path,'run','--id','links','--execute')
            (other/'links.txt').write_text('wrong\n',encoding='utf-8')
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'stale')
            _,gate=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual(gate['implementation_checks']['links']['status'],'stale')
            self.assertEqual(gate['status'],'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],'passed')

    def test_declared_nonproduction_output_is_permitted_and_bound(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            runner = RUNNER.replace('sys.exit(0 if passed else 1)',
                "Path('diagnostic.txt').write_text('observed', encoding='utf-8')\n"+
                'sys.exit(0 if passed else 1)')
            (repo/'check.py').write_text(runner,encoding='utf-8')
            work['checks'][0]['output_paths']=['diagnostic.txt']
            path.write_bytes(flow.json_bytes(work))
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'),run)
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'passed')
            # Identical fresh output is legitimate; an untouched prior file is not.
            self.assertEqual(run['implementation_refreshed_outputs'],['diagnostic.txt'])
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'),run)
            receipt=Path(run['evidence']);old=json.loads(receipt.read_bytes())
            old.pop('implementation_refreshed_outputs')
            receipt.write_bytes(flow.json_bytes(old))
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'stale')
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(0,'passed'),run)
            (repo/'check.py').write_text(RUNNER,encoding='utf-8')
            code, run=self.cli(path,'run','--id','links','--execute')
            self.assertEqual((code,run['verdict']),(2,'blocked'),run)
            self.assertIn('declared output not refreshed',run['reason'])
            self.assertEqual(run['implementation_refreshed_outputs'],[])
            self.assertEqual((repo/'diagnostic.txt').read_text(encoding='utf-8'),'observed')
            _, gate=self.cli(path,'conformance','--kind','implementation-conformance')
            self.assertEqual(gate['implementation_checks']['links']['status'],'blocked',gate)
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],'passed')
            (repo/'diagnostic.txt').write_text('altered',encoding='utf-8')
            self.assertEqual(flow.check_evidence_status(path,work,work['checks'][0])['status'],'stale')


    def test_real_browser_domain_check_on_scoped_product(self):
        import os
        import shutil
        modules=os.environ.get('CAT_TEST_PLAYWRIGHT_MODULES')
        if not modules:
            self.skipTest('requires actual Playwright/Chromium')
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            # The domain rule is independently defined for the complete
            # static page, not inferred from the test or embedded in the runner.
            rule.write_text(rule.read_text(encoding='utf-8').replace(
                'Display links in the declared order',
                'The rendered navigation has exactly two links in order a then c').replace(
                'inspect actual displayed links','cat:check/browser-links'),encoding='utf-8')
            html=repo/'links.html'
            conforming='<nav><a href="/a">a</a><a href="/c">c</a></nav>'
            alternative='<nav><ul><li><a href="/a">a</a></li><li><a href="/c">c</a></li></ul></nav>'
            html.write_text(conforming,encoding='utf-8')
            (repo/'node_modules').symlink_to(Path(modules).resolve(),target_is_directory=True)
            shutil.copyfile(Path(modules).resolve().parent/'package-lock.json',repo/'package-lock.json')
            (repo/'.gitignore').write_text('node_modules\n',encoding='utf-8')
            runner=repo/'browser.mjs'
            runner.write_text("""import test from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
test('ordered-links',async ()=>{
  const browser=await chromium.launch({headless:true});
  try {
    const page=await browser.newPage();
    await page.goto(new URL('./links.html',import.meta.url).href);
    assert.deepEqual(await page.getByRole('navigation').getByRole('link').allTextContents(),['a','c']);
  } finally { await browser.close(); }
});
""",encoding='utf-8')
            work['technologies']=['Playwright']
            work['repositories'][0].update(allowed_paths=['links.html'],
                production_paths=['links.html'],test_paths=['browser.mjs'])
            work['checks'][0].update(id='browser-links',argv=['node','--test','--test-reporter=junit',
                '--test-reporter-destination={report}','--test-reporter=spec',
                '--test-reporter-destination=stdout','browser.mjs'],
                input_paths=['browser.mjs','links.html'],timeout_seconds=120)
            path.write_bytes(flow.json_bytes(work))
            subprocess.run(['git','init','-q',str(repo)],check=True)
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            subprocess.run(['git','-C',str(repo),'-c','user.name=CAT test','-c','user.email=cat@example.invalid',
                            'commit','-qm','fixture'],check=True)
            self.assertEqual(flow.validate(work),[])
            self.refresh_spec(path)
            def evaluate():
                _, gate=self.cli(path,'conformance','--kind','implementation-conformance')
                items=json.loads(Path(gate['evaluated_obligations']).read_bytes())['items']
                ob=next(x for x in items if x['id']=='normative-rule.demo.view')
                # No arbitrary runner success can become a proof of prose,
                # nor can browser constraint success discharge TCE execution.
                self.assertEqual(ob['status'],'inconclusive')
                self.assertNotEqual(gate['tce_test_evidence']['status'],'passed')
                self.assertNotIn('unrelated',gate['implementation_checks'])
                return gate,ob
            for value, expected in (
                    (conforming,'passed'),(alternative,'passed'),
                    ('<nav><a href="/c">c</a><a href="/a">a</a></nav>','blocked'),
                    ('<nav><a href="/a">a</a></nav>','blocked'),
                    (conforming,'passed')):
                with self.subTest(value=value):
                    html.write_text(value,encoding='utf-8')
                    before,ob=evaluate()
                    self.assertIn(ob['domain_check']['status'],('not-run','stale'))
                    code,receipt=self.cli(path,'run','--id','browser-links','--execute')
                    self.assertEqual((code,receipt['verdict']),(0 if expected=='passed' else 2,expected),receipt)
                    gate,ob=evaluate()
                    self.assertEqual(ob['domain_check']['status'],expected,ob)
                    self.assertEqual(ob['domain_check']['source_sha256'],flow.sha(rule.read_bytes()))
                    self.assertEqual(ob['domain_check']['test_ids'],['ordered-links'])
                    if expected=='passed':
                        self.assertEqual(gate['status'],'inconclusive',gate)
                        self.assertEqual(next(x['status'] for x in gate['technology_results']
                                              if x['technology']=='Playwright'),'passed')
                    else:
                        self.assertEqual(gate['status'],'blocked',gate)
                    self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],'passed')
            report=Path(ob['domain_check']['report']['path'])
            report.write_bytes(report.read_bytes()+b'\n')
            gate,ob=evaluate()
            self.assertEqual(ob['domain_check']['status'],'stale')
            self.assertNotIn('report',ob['domain_check'])

    def test_source_selected_domain_check_is_linked_without_semantic_promotion(self):
        with tempfile.TemporaryDirectory() as td:
            path, work, repo, rule = self.setup_work(Path(td))
            def evaluate():
                _, gate = self.cli(path, 'conformance', '--kind', 'implementation-conformance')
                items = json.loads(Path(gate['evaluated_obligations']).read_bytes())['items']
                return gate, next(x for x in items if x['id']=='normative-rule.demo.view')
            def select(check):
                source=rule.read_text(encoding='utf-8')
                source=source.replace('inspect actual displayed links',check)
                rule.write_text(source,encoding='utf-8')
                self.refresh_spec(path)
            select('cat:check/links')
            gate, ob=evaluate()
            self.assertEqual(ob['domain_check']['check_id'],'links')
            self.assertEqual(ob['domain_check']['status'],'not-run')
            self.assertEqual(ob['status'],'inconclusive')
            self.cli(path,'run','--id','links','--execute')
            gate, ob=evaluate()
            self.assertEqual(ob['domain_check']['status'],'passed')
            self.assertEqual(ob['status'],'inconclusive')
            self.assertEqual(ob['domain_check']['test_ids'],['ordered-links'])
            self.assertEqual(ob['domain_check']['source_sha256'],flow.sha(rule.read_bytes()))
            receipt=Path(ob['domain_check']['receipt']['path'])
            self.assertEqual(ob['domain_check']['receipt']['sha256'],flow.sha(receipt.read_bytes()))
            report=Path(ob['domain_check']['report']['path'])
            self.assertEqual(ob['domain_check']['report']['sha256'],flow.sha(report.read_bytes()))
            (repo/'links.txt').write_text('a\na\nc\n',encoding='utf-8')
            gate, ob=evaluate()
            self.assertEqual(ob['domain_check']['status'],'stale')
            self.assertNotIn('receipt',ob['domain_check'])
            self.cli(path,'run','--id','links','--execute')
            gate, ob=evaluate()
            self.assertEqual(gate['status'],'blocked')
            self.assertEqual(ob['domain_check']['status'],'blocked')
            self.assertEqual(ob['status'],'inconclusive')
            self.assertEqual(flow.conformance_evidence_status(path,work,'process-closure')['status'],'passed')
            for target in ('unrelated','missing'):
                rule.write_text(rule.read_text(encoding='utf-8').replace('cat:check/links' if target=='unrelated' else 'cat:check/unrelated','cat:check/'+target),encoding='utf-8')
                self.refresh_spec(path)
                gate, ob=evaluate()
                self.assertEqual(ob['domain_check']['status'],'not-run')
                self.assertEqual(ob['domain_check']['check_id'],target)
                self.assertNotIn('receipt',ob['domain_check'])
                self.assertEqual(ob['status'],'inconclusive')

if __name__ == '__main__':
    unittest.main()
