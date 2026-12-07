"""Bounded #259 regression: reuse the actual Check; no cross-tech prerequisite."""
import json,os,subprocess,sys,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_node_service_technology as tech
import cat_flow as flow
import cat_implementation_obligations as impl
from catlib.common import Blocked,json_bytes


def git(root,*args):
    subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True,text=True)


def setup(root,adopted,binding,engine='>=1'):
    repo=root/'repo';repo.mkdir()
    wp=root/'Work.json'
    b={'schema':tech.SCHEMA,'repository':'app','check':'selected-service-check',**binding}
    (repo/'Binding.json').write_bytes(json_bytes(b))
    (repo/'package.json').write_bytes(json_bytes({'engines':{'node':engine}}))
    (repo/'impl.cjs').write_text('exports.value=()=>7;\n',encoding='utf-8')
    (repo/'check.cjs').write_text("const test=require('node:test');const assert=require('node:assert/strict');test('selected test',()=>assert.equal(require('./impl.cjs').value(),7));\n",encoding='utf-8')
    check={'id':'selected-service-check','stage':'implementation-conformance','runner':'junit','cwd':'@repo:app','argv':['node','--test','--test-reporter=junit','--test-reporter-destination={report}','--test-reporter=spec','--test-reporter-destination=stdout','check.cjs'],'input_paths':['Binding.json','package.json','impl.cjs','check.cjs'],'test_ids':['selected test'],'output_paths':[]}
    w={'id':'demo.work','mode':'implementation','technologies':adopted,'repositories':[{'name':'empty','path':str(root),'production_paths':[]},{'name':'app','path':str(repo),'production_paths':['impl.cjs'],'test_paths':['check.cjs']}],'checks':[check]}
    wp.write_bytes(json_bytes(w));git(repo,'init');git(repo,'add','.');git(repo,'-c','user.email=synthetic@example.invalid','-c','user.name=synthetic','commit','-m','fixture')
    return repo,wp,w,b


def run(repo,wp,w):
    result=flow.command_work(wp,w,'selected-service-check',True)
    assert result['verdict']=='passed',result
    return result


def inspect(repo,wp,w):
    return {x['technology']:x for x in tech.inspect(wp,w,repo,repo/'Binding.json')}


@unittest.skipUnless(shutil.which('node') and shutil.which('git'),'requires real Node and Git')
class IndependentRuntimeEvidence(unittest.TestCase):
    def test_node_only_real_named_execution_without_pg_nest_npm_or_disposable_env(self):
        with tempfile.TemporaryDirectory() as td:
            repo,wp,w,b=setup(Path(td),['Node'],{'engine_package':'package.json'})
            run(repo,wp,w)
            with patch.object(tech,'_probe',side_effect=AssertionError('no external probe')),patch.object(tech,'disposable_env',side_effect=AssertionError('no service env')):
                by=inspect(repo,wp,w);self.assertEqual(by['Node']['status'],'passed',by)
                self.assertEqual(by['Node']['covered_obligation_ids'],['implementation-constraint.node'])
                gate=flow.technology_conformance(wp,w,{'runtime_constraints':'@repo:app/Binding.json'});self.assertEqual(gate['status'],'passed',gate)
            (repo/'package.json').write_text('{"engines":{"node":">=999"}}')
            self.assertEqual(inspect(repo,wp,w)['Node']['status'],'inconclusive') # stale input
            run(repo,wp,w)
            self.assertEqual(inspect(repo,wp,w)['Node']['status'],'inconclusive') # actual wrong version

    def test_same_work_alias_preserves_real_node_receipt_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            repo,wp,w,b=setup(root,['Node'],{'engine_package':'package.json'})
            (root/'alias').mkdir()
            alias=root/'alias'/'..'/wp.name
            receipt=run(repo,wp,w)
            self.assertEqual(inspect(repo,alias,w)['Node']['status'],'passed')
            path=Path(receipt['evidence'])
            payload=json.loads(path.read_bytes())
            payload['argv'][3]='--test-reporter-destination=wrong.xml'
            path.write_bytes(json_bytes(payload))
            self.assertEqual(inspect(repo,alias,w)['Node']['status'],'inconclusive')

    def test_adopted_node_pass_does_not_cover_unobserved_pg_nest(self):
        with tempfile.TemporaryDirectory() as td:
            repo,wp,w,b=setup(Path(td),['Node','NestJS','PostgreSQL'],{'engine_package':'package.json'})
            run(repo,wp,w)
            with patch.object(tech,'_probe',side_effect=AssertionError('missing binding must not probe')):
                by=inspect(repo,wp,w)
            self.assertEqual({k:v['status'] for k,v in by.items()},{'Node':'passed','NestJS':'inconclusive','PostgreSQL':'inconclusive'})
            self.assertFalse(by['NestJS']['covered_obligation_ids']);self.assertFalse(by['PostgreSQL']['covered_obligation_ids'])
            doc={'items':[{'id':'implementation-constraint.'+t.lower(),'method':'technology-skill:'+t,'source_ref':'technology:'+t} for t in by]}
            aggregate=impl.aggregate(doc,technology_results=list(by.values()))
            self.assertEqual([x['status'] for x in aggregate['items']],['passed','inconclusive','inconclusive'])

    def test_pg_only_probe_has_no_node_engine_nest_pg_manifest_lock_or_migration_requirement(self):
        # Real Check and exact source/run identity; the DB response here is a
        # controlled probe double, never reported as actual database evidence.
        with tempfile.TemporaryDirectory() as td:
            repo,wp,w,b=setup(Path(td),['PostgreSQL'],{'package':'package.json','postgres':{'database':'isolated'}})
            run(repo,wp,w)
            env={'NODE_ENV':'test','HTTP_ACCEPTANCE_DISPOSABLE_DB':'1','DATABASE_URL':'postgres://localhost/isolated'}
            with patch.dict(os.environ,env,clear=False),patch.object(tech,'_probe',return_value={'postgres':{'name':'isolated','version':160001}}) as observer:
                by=inspect(repo,wp,w);self.assertEqual(by['PostgreSQL']['status'],'passed',by)
                args=observer.call_args.args[1];self.assertEqual(args['postgres'],{'database':'isolated'});self.assertNotIn('nest',args)
            for bad in ({'name':'other','version':160001},{'name':'isolated','version':False}):
                with patch.dict(os.environ,env,clear=False),patch.object(tech,'_probe',return_value={'postgres':bad}):
                    self.assertEqual(inspect(repo,wp,w)['PostgreSQL']['status'],'inconclusive')
            with patch.dict(os.environ,{**env,'DATABASE_URL':'postgres://external.invalid/isolated'},clear=False),patch.object(tech,'_probe',side_effect=AssertionError('unsafe DB must not execute')):
                self.assertEqual(inspect(repo,wp,w)['PostgreSQL']['status'],'inconclusive')

    def test_nest_only_non_http_has_no_pg_or_http_probe(self):
        with tempfile.TemporaryDirectory() as td:
            repo,wp,w,b=setup(Path(td),['NestJS'],{})
            run(repo,wp,w)
            with patch.object(tech,'_probe',side_effect=AssertionError('no HTTP profile')):
                result=inspect(repo,wp,w)['NestJS'];self.assertEqual(result['status'],'inconclusive');self.assertIn('no compatible opt-in',result['reason'])

    def test_other_repo_production_or_changed_receipt_cannot_pass(self):
        with tempfile.TemporaryDirectory() as td:
            repo,wp,w,b=setup(Path(td),['Node'],{'engine_package':'package.json'})
            receipt=run(repo,wp,w);path=Path(receipt['evidence'])
            original=path.read_bytes();payload=json.loads(original);payload['test_technology']['head']='0'*40;path.write_bytes(json_bytes(payload))
            self.assertEqual(inspect(repo,wp,w)['Node']['status'],'inconclusive')
            path.write_bytes(original);w['repositories'][0]['production_paths']=['uncovered.js'];wp.write_bytes(json_bytes(w))
            self.assertEqual(inspect(repo,wp,w)['Node']['status'],'inconclusive')

    def test_nest_explicit_version_evidence_not_fixed_package_manager(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);manifest=root/'package.json';manifest.write_text('{"dependencies":{"@nestjs/core":"10.1.2","@nestjs/common":"10.1.2"}}')
            observed={}
            for name in ('@nestjs/core','@nestjs/common'):
                p=root/'alternate-store'/name/'package.json';p.parent.mkdir(parents=True);p.write_text(json.dumps({'name':name,'version':'10.1.2'}));observed[name]={'path':str(p),'name':name,'version':'10.1.2'}
            self.assertEqual(len(tech._nest_package_versions(root,{manifest},manifest,observed)),2)
            manifest.write_text('{"dependencies":{"@nestjs/core":"99.0.0"}}')
            with self.assertRaisesRegex(Blocked,'version mismatch'):tech._nest_package_versions(root,{manifest},manifest,observed)

    def test_unadopted_service_binding_not_read(self):
        with patch.object(tech,'read_json',side_effect=AssertionError('unadopted profile')):
            self.assertEqual(tech.inspect(Path('work'),{'technologies':['Java']},Path('.'),Path('absent')),[])


# Opt-in integration tests for the isolated CI service fixture. No production
# DB, network provider, or additional product implementation is required.
@unittest.skipUnless(os.environ.get('CAT_LIVE_SERVICE_SMOKE_DIR') and shutil.which('node') and shutil.which('git'),
                     'requires isolated live-service fixture toolchain')
class LiveRuntimeEvidence(unittest.TestCase):
    def fixture(self,adopted,binding):
        temp=tempfile.TemporaryDirectory(dir=Path(os.environ['CAT_LIVE_SERVICE_SMOKE_DIR']).resolve())
        self.addCleanup(temp.cleanup)
        return setup(Path(temp.name),adopted,binding)

    def update(self,repo,package,implementation,check):
        (repo/'package.json').write_text(json.dumps(package),encoding='utf-8')
        (repo/'impl.cjs').write_text(implementation,encoding='utf-8')
        (repo/'check.cjs').write_text(check,encoding='utf-8')
        git(repo,'add','.');git(repo,'-c','user.email=synthetic@example.invalid','-c','user.name=synthetic','commit','-m','live fixture')

    def test_real_postgres_alternate_product_client_no_migration_or_npm_lock(self):
        repo,wp,w,b=self.fixture(['PostgreSQL'],{'package':'package.json','postgres':{'database':'cat_runtime_test'}})
        self.update(repo,{'dependencies':{'postgres':'3.4.7'}},
                    "const postgres=require('postgres');exports.read=async()=>{const sql=postgres(process.env.DATABASE_URL);try {const [row]=await sql`SELECT current_database() AS name, 7 AS value`;return row;} finally {await sql.end();}};",
                    "const test=require('node:test');const assert=require('node:assert/strict');test('selected test',async()=>{const row=await require('./impl.cjs').read();assert.equal(row.name,'cat_runtime_test');assert.equal(row.value,7);});")
        run(repo,wp,w)
        self.assertFalse((repo/'package-lock.json').exists())
        result=inspect(repo,wp,w)
        self.assertEqual(list(result),['PostgreSQL']);self.assertEqual(result['PostgreSQL']['status'],'passed',result)
        self.assertEqual(result['PostgreSQL']['runtime']['postgres']['name'],'cat_runtime_test')
        with patch.dict(os.environ,{'DATABASE_URL':'postgresql://localhost/another_database'}):
            self.assertEqual(inspect(repo,wp,w)['PostgreSQL']['status'],'inconclusive')

    def test_real_nest_http_module_without_health_route_and_non_http_alternative(self):
        for http in (True,False):
            with self.subTest(http=http):
                repo,wp,w,b=self.fixture(['NestJS'],{'package':'package.json',**({'nest':{'module':'impl.cjs','export':'AppModule'}} if http else {})})
                self.update(repo,{'dependencies':{'@nestjs/core':'10.4.15','@nestjs/common':'10.4.15'}},
                    "require('reflect-metadata');const {Module}=require('@nestjs/common');class AppModule{};Module({providers:[{provide:'VALUE',useValue:7}]})(AppModule);exports.AppModule=AppModule;",
                    "const test=require('node:test');const assert=require('node:assert/strict');test('selected test',async()=>{const {NestFactory}=require('@nestjs/core');const ctx=await NestFactory.createApplicationContext(require('./impl.cjs').AppModule,{logger:false,abortOnError:false});try{assert.equal(ctx.get('VALUE'),7)}finally{await ctx.close()}});")
                with patch.dict(os.environ):
                    for key in ('DATABASE_URL','HTTP_API_URL','HTTP_BASE_URL'):os.environ.pop(key,None)
                    run(repo,wp,w)
                    result=inspect(repo,wp,w)
                self.assertEqual(list(result),['NestJS'])
                self.assertEqual(result['NestJS']['status'],'passed' if http else 'inconclusive',result)

if __name__=='__main__': unittest.main()
