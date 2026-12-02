from __future__ import annotations
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_node_service_technology as checker
import cat_flow as flow
from catlib.common import Blocked,json_bytes

class NodeServiceTechnologyTest(unittest.TestCase):
    def test_supported_engine_and_actual_node(self):
        import shutil
        self.assertTrue(checker.node_engine('v22.1.0','>=22'))
        self.assertFalse(checker.node_engine('v21.99.99','>=22'))
        self.assertFalse(checker.node_engine('v22.0.0','>=22.1'))
        with self.assertRaises(Blocked):checker.node_engine('v22.1.0','^22')
        if shutil.which('node'):
            actual=subprocess.check_output(['node','--version'],text=True).strip()
            self.assertTrue(checker.node_engine(actual,'>=1'))
    def test_disposable_environment_is_mandatory(self):
        env={'NODE_ENV':'test','HTTP_ACCEPTANCE_DISPOSABLE_DB':'1','DATABASE_URL':'postgres://test:password@127.0.0.1:5432/isolated_test','HTTP_API_URL':'http://127.0.0.1:3001','HTTP_BASE_URL':'http://127.0.0.1:3000'}
        with patch.dict(os.environ,env,clear=True):checker.disposable_env('isolated_test')
        for k,v in [('NODE_ENV','production'),('HTTP_ACCEPTANCE_DISPOSABLE_DB','0'),('DATABASE_URL','postgres://other.invalid/isolated_test'),('DATABASE_URL','postgres://127.0.0.1/other'),('HTTP_BASE_URL','https://external.invalid')]:
            with patch.dict(os.environ,{**env,k:v},clear=True), self.assertRaises(Blocked):checker.disposable_env('isolated_test')
    def test_postgres_only_probe_does_not_require_http_environment(self):
        env={'HTTP_ACCEPTANCE_DISPOSABLE_DB':'1','NODE_ENV':'test',
             'DATABASE_URL':'postgres://localhost/test_db'}
        with patch.dict(os.environ,env,clear=True):
            checker.disposable_env('test_db',require_http=False)
            with self.assertRaises(Blocked):
                checker.disposable_env('test_db',require_http=True)
        for change in ({'HTTP_API_URL':'http://example.com:80'},
                       {'DATABASE_URL':'postgres://external.test/test_db'}):
            with patch.dict(os.environ,{**env,**change},clear=True):
                with self.assertRaises(Blocked):
                    checker.disposable_env('test_db',require_http=False)

    def test_service_check_name_is_not_a_semantic_constraint(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);binding_path=root/'binding.json';binding_path.write_text('{}')
            binding={'schema':checker.SCHEMA,'repository':'r','check':'actual-service-check',
                     'package':'p','engine_package':'e','postgres':{}}
            work={'technologies':['Node','PostgreSQL'],'repositories':[{'name':'r','test_paths':[]}],
                  'checks':[{'id':'actual-service-check','stage':'implementation-conformance','argv':['unknown']}]}
            with patch.object(checker,'read_json',return_value=binding), patch.object(checker.test_technology,'command_kind',return_value=('unknown','')):
                result=checker.inspect(root/'Work.json',work,root,binding_path)
                self.assertTrue(all('must execute scoped' in x['reason'] for x in result))
                work['checks'][0]['stage']='green'
                result=checker.inspect(root/'Work.json',work,root,binding_path)
                self.assertTrue(all('runtime check missing' in x['reason'] for x in result))

    def test_missing_or_unscoped_runtime_binding_never_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);p=r/'binding.json';p.write_bytes(json_bytes({'schema':checker.SCHEMA,'repository':'wrong','check':'runtime-check','package':'package.json','engine_package':'package.json','postgres':{}}))
            w={'technologies':['Node','NestJS','PostgreSQL'],'repositories':[{'name':'app','production_paths':[]}],'checks':[]}
            result=checker.inspect(r/'work.json',w,r,p)
            self.assertEqual(len(result),3)
            self.assertTrue(all(x['status']=='inconclusive' and not x['covered_obligation_ids'] for x in result))
    def test_combined_profile_never_runs_unadopted_technology(self):
        for adopted in (['Node'],['PostgreSQL'],['NestJS'],['NestJS','Node'],['NestJS','PostgreSQL'],['Java']):
            with self.subTest(adopted=adopted), patch.object(checker,'read_json',side_effect=AssertionError('unadopted probe must not read binding')), patch.object(checker.subprocess,'run',side_effect=AssertionError('unadopted probe must not execute')):
                result=checker.inspect(Path('work.json'),{'technologies':adopted},Path('.'),Path('absent.json'))
                self.assertEqual({x['technology'] for x in result},set(adopted)&set(checker.TECHNOLOGIES))
                self.assertTrue(all(x['status']=='inconclusive' and not x['covered_obligation_ids'] for x in result))

    def test_lock_and_manifest_match_required(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);p=r/'node_modules/pg';p.mkdir(parents=True);(p/'package.json').write_bytes(json_bytes({'name':'pg','version':'1.0.0'}))
            lock={'packages':{'node_modules/pg':{'version':'1.0.0'}}};manifest={'dependencies':{'pg':'^1.0.0'}}
            self.assertEqual(checker.locked_package(r,lock,manifest,'pg')['version'],'1.0.0')
            with self.assertRaises(Blocked):checker.locked_package(r,{'packages':{}},manifest,'pg')
            with self.assertRaises(Blocked):checker.locked_package(r,lock,{},'pg')
if __name__=='__main__':unittest.main()
