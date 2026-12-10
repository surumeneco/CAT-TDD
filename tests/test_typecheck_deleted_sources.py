"""Historical authorization is distinct from the live compiler inventory."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cat-system/scripts'))
import cat_project_typecheck as typecheck
from catlib.common import Blocked, json_bytes

ROUTE='pages/[id]/old.vue'
SIBLING='pages/i/old.vue'
SURVIVOR='api.ts'

class DeletedTypecheckSources(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo=Path(self.tmp.name).resolve()
        for name in (ROUTE,SIBLING,SURVIVOR,'other.ts'):
            p=self.repo/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text('export const value: number = 1;\n',encoding='utf-8')
        self.git('init','-q');self.git('add','.');self.commit('base')
        self.base=self.git('rev-parse','HEAD').strip()
        self.repository={'name':'app','path':str(self.repo),'base_ref':self.base,
                         'allowed_paths':[ROUTE,SURVIVOR], 'production_paths':[ROUTE,SURVIVOR]}

    def git(self,*args):
        return subprocess.run(['git','-C',str(self.repo),*args],check=True,capture_output=True,text=True,encoding='utf-8').stdout

    def commit(self,message):
        self.git('-c','user.name=CAT Test','-c','user.email=cat@example.test','commit','-qm',message)

    def remove(self):
        self.git('--literal-pathspecs','rm','--',ROUTE);self.commit('remove obsolete route')

    def inventory(self):
        return typecheck.production_source_inventory(self.repo,self.repository['production_paths'],
                                                      repository=self.repository)

    def test_committed_literal_removal_does_not_expand_bracket_scope(self):
        self.remove()
        live,removed=self.inventory()
        self.assertEqual(live,{self.repo/SURVIVOR})
        self.assertEqual(removed['base_commit'],self.base)
        self.assertEqual(removed['head_commit'],self.git('rev-parse','HEAD').strip())
        self.assertEqual(set(removed['paths']),{ROUTE})
        self.assertEqual(self.repository['production_paths'],[ROUTE,SURVIVOR])
        # A restored file is a live input, not an exemption.
        (self.repo/ROUTE).parent.mkdir(parents=True,exist_ok=True)
        (self.repo/ROUTE).write_text('new',encoding='utf-8')
        live,removed=self.inventory()
        self.assertIn(self.repo/ROUTE,live);self.assertFalse(removed)

    def test_uncommitted_deletion_typo_and_unauthorized_removal_refused(self):
        (self.repo/ROUTE).unlink()
        with self.assertRaises(Blocked):self.inventory()
        self.git('add','-u');self.commit('remove obsolete route')
        self.repository['allowed_paths']=[SURVIVOR]
        with self.assertRaises(Blocked):self.inventory()
        self.repository['allowed_paths']=[ROUTE,SURVIVOR,'typo.ts']
        self.repository['production_paths'].append('typo.ts')
        with self.assertRaises(Blocked):self.inventory()
        self.repository['production_paths'].pop()
        self.repository['base_ref']='HEAD~1'
        with self.assertRaises(Blocked):self.inventory()
        self.repository['base_ref']=self.base
        self.repository['allowed_paths'].append('other.ts')
        self.repository['production_paths'].append('other.ts')
        (self.repo/'other.ts').unlink()
        with self.assertRaises(Blocked):self.inventory()
        self.git('add','-u');self.commit('remove ordinary source')
        self.assertEqual(set(self.inventory()[1]['paths']),{ROUTE,'other.ts'})

    def test_real_compiler_only_accepts_checked_survivors(self):
        package=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not package or not (Path(package)/'lib/typescript.js').is_file() or not shutil.which('node'):
            self.skipTest('actual locked TypeScript compiler required')
        self.remove()
        installed=self.repo/'node_modules/typescript';shutil.copytree(package,installed)
        version=json.loads((installed/'package.json').read_bytes())['version']
        (self.repo/'package-lock.json').write_bytes(json_bytes({'packages':{'node_modules/typescript':{'version':version}}}))
        binding=self.repo/'binding.json';binding.write_bytes(json_bytes({'schema':typecheck.SCHEMA,'repository':'app','projects':[{'config':'tsconfig.json','compiler':'tsc'}]}))
        config=self.repo/'tsconfig.json'
        def run(files):
            config.write_bytes(json_bytes({'compilerOptions':{'strict':True,'target':'ES2022'},'files':files}))
            result,=typecheck.inspect_work(self.repo/'Work.json',{'repositories':[self.repository]},self.repo,binding,
                repository=self.repository,technologies=['TypeScript'],sources={})
            return result
        result=run([SURVIVOR]);self.assertEqual(result['status'],'passed',result)
        self.assertEqual(result['covered_obligation_ids'],['implementation-constraint.typescript'])
        self.assertEqual(set(result['removed_sources']['paths']),{ROUTE})
        self.assertEqual(result['project_checks'][0]['observed_sources'],[SURVIVOR])
        result=run(['other.ts']);self.assertEqual(result['status'],'inconclusive',result)
        self.assertEqual(result['missing_sources'],[SURVIVOR])
        self.assertEqual(result['covered_obligation_ids'],[])
        result=run([SURVIVOR,'other.ts']);self.assertEqual(result['status'],'passed',result)
        self.repository['production_paths'].append('typo.ts')
        result=run([SURVIVOR]);self.assertEqual(result['status'],'inconclusive',result)
        self.assertIn('scoped production source missing: typo.ts',result['reason'])

if __name__=='__main__':
    unittest.main()
