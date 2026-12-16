from __future__ import annotations
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_conformance_runtime import base_work, flow
import cat_node_service_technology as service
import cat_project_typecheck as typecheck

ROUTE = 'apps/web/app/pages/series/[id]/index.vue'
ESCAPED = 'apps/web/app/pages/series/[[]id]/index.vue'
SIBLING = 'apps/web/app/pages/series/i/index.vue'
NESTED = 'apps/web/app/pages/series/nested/other/index.vue'
GLOB = 'apps/web/app/pages/series/*/index.vue'


class WorkPathScopeTest(unittest.TestCase):
    def fixture(self, root, pattern, inputs):
        repo = root / 'app'; repo.mkdir()
        for name in (ROUTE, SIBLING, NESTED):
            path = repo / name; path.parent.mkdir(parents=True)
            path.write_text('<template>original</template>', encoding='utf-8')
        (repo/'package.json').write_text('{"engines":{"node":">=1"}}', encoding='utf-8')
        (repo/'binding.json').write_bytes(flow.json_bytes({
            'schema':service.SCHEMA,'repository':'app','check':'service-check',
            'engine_package':'package.json'}))
        (repo/'service.test.cjs').write_text(
            "const {test}=require('node:test');const assert=require('node:assert/strict');"
            "const fs=require('node:fs');test('scoped production',()=>{"
            "assert.match(fs.readFileSync("+json.dumps(ROUTE)+",'utf8'),/template/);});\n",
            encoding='utf-8')
        def git(*args):
            subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
        git('init','-q');git('add','.');git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm','fixture')
        work=base_work();work['technologies']=['Node']
        work['repositories']=[{'name':'app','path':'app','allowed_paths':[pattern],
                              'production_paths':[pattern],'test_paths':['service.test.cjs']}]
        work['checks']=[{'id':'service-check','stage':'implementation-conformance','cwd':'@repo:app',
                        'argv':['node','--test','--test-reporter=junit','--test-reporter-destination={report}',
                                '--test-reporter=spec','--test-reporter-destination=stdout','service.test.cjs'],
                        'runner':'junit','test_ids':['scoped production'],
                        'input_paths':['service.test.cjs','binding.json','package.json',*inputs],
                        'output_paths':[]}]
        wp=root/'work.json';wp.write_bytes(flow.json_bytes(work))
        return repo,wp,work

    def guard(self, wp, work, phase):
        return flow.guard_work(wp,work,'implementation',phase)

    def test_literal_escaped_and_glob_use_same_scope(self):
        if not shutil.which('node'):
            self.skipTest('actual Node runner required')
        for pattern,scope in ((ROUTE,[ROUTE]),(ESCAPED,[ROUTE]),(GLOB,[ROUTE,SIBLING,NESTED])):
            with self.subTest(pattern=pattern), tempfile.TemporaryDirectory() as td:
                repo,wp,work=self.fixture(Path(td).resolve(),pattern,scope)
                self.assertEqual(self.guard(wp,work,'start')['status'],'passed')
                (repo/ROUTE).write_text('<template>changed</template>',encoding='utf-8')
                self.assertEqual(self.guard(wp,work,'finish')['status'],'passed')
                self.assertEqual(flow.git_snapshot(wp,work)[0]['status'],'passed')
                self.assertEqual(typecheck.production_sources(repo,[pattern]),{repo/x for x in scope})
                self.assertEqual(flow.command_work(wp,work,'service-check',True)['verdict'],'passed')
                result,=service.inspect(wp,work,repo,repo/'binding.json')
                self.assertEqual(result['status'],'passed',result)
                self.assertEqual(result['covered_obligation_ids'],['implementation-constraint.node'])
                saved=(repo/ROUTE).read_bytes()
                (repo/ROUTE).write_bytes(saved+b'\n')
                stale,=service.inspect(wp,work,repo,repo/'binding.json')
                self.assertEqual(stale['status'],'inconclusive',stale)
                self.assertIn('input changed',stale['reason'])
                (repo/ROUTE).write_bytes(saved)
                self.assertEqual(self.guard(wp,work,'start')['status'],'passed')
                (repo/SIBLING).write_text('<template>other</template>',encoding='utf-8')
                expected='passed' if SIBLING in scope else 'blocked'
                self.assertEqual(self.guard(wp,work,'finish')['status'],expected)

    def test_missing_scope_escaped_scope_and_unbound_inputs_remain_unproved(self):
        if not shutil.which('node'):
            self.skipTest('actual Node runner required')
        cases=((GLOB,[ROUTE],'does not bind all scoped production inputs'),
               ('missing/*.vue',[ROUTE],'scoped production'),
               ('../outside.vue',[ROUTE],'outside repository'))
        for pattern,inputs,reason in cases:
            with self.subTest(pattern=pattern),tempfile.TemporaryDirectory() as td:
                repo,wp,work=self.fixture(Path(td).resolve(),pattern,inputs)
                if pattern.startswith('../'):
                    with self.assertRaises(flow.Blocked):
                        self.guard(wp,work,'start')
                else:
                    self.assertEqual(flow.command_work(wp,work,'service-check',True)['verdict'],'passed')
                result,=service.inspect(wp,work,repo,repo/'binding.json')
                self.assertEqual(result['status'],'inconclusive',result)
                self.assertEqual(result['covered_obligation_ids'],[])
                self.assertIn(reason,result['reason'])

    def test_literal_deletion_does_not_turn_into_character_class(self):
        with tempfile.TemporaryDirectory() as td:
            repo,wp,work=self.fixture(Path(td).resolve(),ROUTE,[ROUTE])
            self.assertEqual(self.guard(wp,work,'start')['status'],'passed')
            (repo/ROUTE).unlink()
            (repo/SIBLING).write_text('<template>unallowed</template>',encoding='utf-8')
            result=self.guard(wp,work,'finish')
            self.assertEqual(result['status'],'blocked',result)
            self.assertEqual(result['violations'],[{'repository':'app','paths':[SIBLING]}])

    def test_ignored_literal_is_included_and_external_link_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo,wp,work=self.fixture(root,ROUTE,[ROUTE])
            (repo/'.gitignore').write_text('apps/web/app/pages/series/**\n',encoding='utf-8')
            def git(*args):
                return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True).stdout
            git('rm','--cached','--',ROUTE);git('add','.gitignore')
            git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm','ignore route')
            self.assertIn(ROUTE,git('ls-files','--others','--ignored','--exclude-standard').decode().splitlines())
            self.assertIn(ROUTE,flow._repo_state(wp,work)['app'])
            self.assertEqual(typecheck.production_sources(repo,[ROUTE]),{repo/ROUTE})
            self.assertEqual(self.guard(wp,work,'start')['status'],'passed')
            (repo/ROUTE).write_text('<template>ignored change</template>',encoding='utf-8')
            self.assertEqual(self.guard(wp,work,'finish')['status'],'passed')
            if shutil.which('node'):
                self.assertEqual(flow.command_work(wp,work,'service-check',True)['verdict'],'passed')
                result,=service.inspect(wp,work,repo,repo/'binding.json')
                self.assertEqual(result['status'],'passed',result)
            outside=root/'external.vue';outside.write_text('<template>outside</template>',encoding='utf-8')
            (repo/ROUTE).unlink()
            try:
                (repo/ROUTE).symlink_to(outside)
            except OSError:
                self.skipTest('symlinks unavailable on this host')
            result,=service.inspect(wp,work,repo,repo/'binding.json')
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertIn('outside repository',result['reason'])
            self.assertEqual(result['covered_obligation_ids'],[])
            with self.assertRaises(flow.Blocked):
                self.guard(wp,work,'start')


if __name__=='__main__':
    unittest.main()
