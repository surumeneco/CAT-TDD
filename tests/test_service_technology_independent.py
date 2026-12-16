"""Bounded #259 regression: reuse the actual Check; no cross-tech prerequisite."""
import json,os,subprocess,sys,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system/scripts'))
import cat_node_service_technology as tech
import cat_flow as flow
from test_typescript_capability_subset import PI, PROCESS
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


    def http(self, *, body="return {result:!data.value}", prefix="api", verb="Post",
             extra="", controller="Calls", declarations="", routes=None, pi=PI, bootstrap=None,
             reconfigure=None, mutate=None):
        route=dict(method='POST',path='/api/calls',pi='demo.pure.pi',peer='demo.caller',
                   accept='check',provide='reply',request={'value':'入力.値'},response={'result':'出力.結果'})
        if reconfigure:reconfigure(route)
        nest={'module':'impl.cjs','export':'AppModule','bootstrap':'start.cjs',
              'routes':[route] if routes is None else routes}
        repo,wp,w,b=self.fixture(['NestJS'],{'package':'package.json','nest':nest})
        (wp.parent/'Process.md').write_text(PROCESS,encoding='utf-8')
        (wp.parent/'PI.md').write_text(pi.replace('| check | 受付 | 判定 |',
            '| check | 受付 | 判定 |\n| reply | 提供 | — |'),encoding='utf-8')
        w['checks'][0]['input_paths'].append('start.cjs')
        w['repositories'][1]['production_paths'].append('start.cjs')
        (wp.parent/'TCE.md').write_text("""---
cat_version: '0.3'
kind: tce
id: demo.pure.tce
status: confirmed
process: demo.pure
source_refs:
  - https://example.org/spec
refs:
  - demo.pure.pi
decision_ref: https://example.org/decision
semantic_contract: markdown-v2
language: ja
---
# TCE: pure
網羅要求: closed
## 振る舞い
| ID | 起点 | 条件 | 結果 | 効果 |
| --- | --- | --- | ---: | --- |
| demo.verify | 判定 | `真` | 1 | `出力.結果 = 否定(入力.値)` |
""",encoding='utf-8')
        w.update(specification={'status':'confirmed'},scope={'process_ids':['demo.pure']})
        w['compilation']={'runtime_constraints':'@repo:app/Binding.json','process':'Process.md','pi':'PI.md','tce':'TCE.md'}
        wp.write_bytes(json_bytes(w))
        (repo/'start.cjs').write_text(bootstrap or f"""
const {{NestFactory}}=require('@nestjs/core');
const {{AppModule}}=require('./impl.cjs');
async function start(){{
 const app=await NestFactory.create(AppModule,{{logger:false,abortOnError:false}});
 app.setGlobalPrefix('{prefix}');
 {extra}
 await app.listen(0,'127.0.0.1');
}}
start();
""",encoding='utf-8')
        self.update(repo,{'dependencies':{'@nestjs/core':'10.4.15','@nestjs/common':'10.4.15'}},f"""
require('reflect-metadata');
const {{Controller,Module,Body,Post,Put,Get}}=require('@nestjs/common');
class {controller} {{ handle(data) {{ {body} }} other(){{return {{}}}} }}
const proto={controller}.prototype;
Controller('calls')({controller});
Body()(proto,'handle',0);
{verb}()(proto,'handle',Object.getOwnPropertyDescriptor(proto,'handle'));
{declarations}
class AppModule {{}}
Module({{controllers:[{controller}]}})(AppModule);
exports.AppModule=AppModule;
""","const test=require('node:test');test('selected test',()=>require('node:assert').ok(require('./impl.cjs').AppModule));")
        with patch.dict(os.environ):
            for key in ('DATABASE_URL','HTTP_API_URL','HTTP_BASE_URL'):os.environ.pop(key,None)
            run(repo,wp,w)
            if mutate:mutate(repo)
            gate=flow.technology_conformance(wp,w,w['compilation'])
        result,=gate['results']
        if pi==PI and result['status']!='inconclusive':
            skeleton=impl.generate(wp.parent/'Process.md',wp.parent/'PI.md',[wp.parent/'TCE.md'],
                                   technologies=['NestJS'])
            verdict={o['id']:o['status'] for o in impl.aggregate(skeleton,technology_results=[result])['items']}
            for oid in result.get('covered_obligation_ids',[]):
                self.assertEqual(verdict[oid],'passed')
            for oid in result.get('refuted_obligation_ids',[]):
                self.assertEqual(verdict[oid],'failed')
            self.assertEqual(verdict['capability.closed-set'],'inconclusive')
        return result

    def test_http_bootstrap_actual_route_and_alternate_implementation(self):
        for changes in ({},dict(controller='Alternate',body='const result=data.value===false;return {result}')):
            result=self.http(**changes)
            self.assertEqual(result['status'],'passed',result)
            self.assertEqual(set(result['covered_obligation_ids']),{'implementation-constraint.nestjs',
                'interface.check','interface.reply','interface-set.closed'},result)
            observed=result['http']
            self.assertEqual(observed['actual'],[['POST','/api/calls']])
            self.assertEqual(observed['exchanges'],2)
            self.assertFalse(observed['authenticated_peer'])

    def test_http_absent_unexpected_verb_and_real_prefix(self):
        for changes,missing in [(dict(verb='Put'),True),(dict(prefix='v2'),True),
                (dict(declarations="Get('extra')(proto,'other',Object.getOwnPropertyDescriptor(proto,'other'));"),False)]:
            with self.subTest(changes=changes):
                result=self.http(**changes)
                self.assertEqual(result['status'],'blocked',result)
                self.assertIn('interface-set.closed',result['refuted_obligation_ids'])
                self.assertEqual('interface.check' in result['refuted_obligation_ids'],missing)

    def test_http_exact_presence_domain_and_unprojected_record(self):
        for body in ['return {}','return {result:null}','return {result:1}',
                     'return data.value ? {result:true,debug:false} : {result:false}']:
            with self.subTest(body=body):
                result=self.http(body=body)
                self.assertEqual(result['status'],'blocked',result)
                self.assertIn('interface.reply',result['refuted_obligation_ids'])
                self.assertNotIn('interface.check',result['refuted_obligation_ids'])
        result=self.http(pi=PI.replace('受信 | 真偽 | 必須','受信 | 真偽 | 任意'),
                         body="return Object.hasOwn(data,'value') ? {result:true} : {}")
        self.assertEqual(result['http']['exchanges'],3,result)
        self.assertIn('interface.reply',result['refuted_obligation_ids'])

    def test_http_operation_presence_constraints_and_alternate_paths(self):
        source=PI+'\n## 操作別存在\n| 操作 | 項目 | 存在 |\n| --- | --- | --- |\n| reply | 出力.結果 | 不在 |\n'
        result=self.http(pi=source)
        self.assertIn('interface.reply',result['refuted_obligation_ids'],result)
        self.assertEqual(self.http(pi=source,body='return {}')['status'],'passed')
        source=PI+'| 入力.値 |\n| 出力.結果 |\n'
        result=self.http(pi=source)
        self.assertEqual(result['http']['exchanges'],1,result)
        self.assertIn('pi-result-constraint',result['http']['operations'][0]['mismatches'])
        alias=dict(method='POST',path='/api/calls',pi='demo.pure.pi',peer='demo.caller',
                   accept='check',provide='reply',request={'value':'入力.値'},response={'result':'出力.結果'})
        allowed=[alias,dict(alias,path='/api/alias',required=False)]
        self.assertEqual(self.http(routes=allowed)['status'],'passed')
        self.assertEqual(self.http(routes=allowed,prefix='v2')['status'],'blocked')
        self.assertEqual(self.http(routes=allowed[1:])['status'],'inconclusive')

    def test_http_uninspected_or_ambiguous_is_not_evidence(self):
        for changes in [dict(routes=[]),dict(declarations="Post()(proto,'other',Object.getOwnPropertyDescriptor(proto,'other'));"),
             dict(bootstrap='module.exports={}'),
             dict(declarations="Post(':other')(proto,'other',Object.getOwnPropertyDescriptor(proto,'other'));"),
             dict(reconfigure=lambda r:r.update(peer='other.peer')),
             dict(reconfigure=lambda r:r.update(accept='reply')),
             dict(reconfigure=lambda r:r.update(request={})),
             dict(extra="app.use('/side',(req,res)=>res.end('hidden'));"),
             dict(mutate=lambda repo:(repo.parent/'PI.md').write_text(PI+'\\n',encoding='utf-8')),
             dict(mutate=lambda repo:(repo/'start.cjs').write_text('// stale',encoding='utf-8'))]:
            with self.subTest(changes=changes):
                result=self.http(**changes)
                self.assertEqual(result['status'],'inconclusive',result)
                self.assertNotIn('interface-set.closed',result['covered_obligation_ids'])


if __name__=='__main__': unittest.main()
