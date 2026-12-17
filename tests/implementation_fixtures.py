"""Optional production and verification fixtures for the real CLI acceptance runs."""
import json

import cat_flow
from catlib.common import sha


def add_service(root, work, driver, inputs):
    (root/'tsconfig.json').write_text(json.dumps({'compilerOptions':{'strict':True,'types':[]},
                                                  'files':['src/subject.ts']}),encoding='utf-8')
    (root/'package.json').write_text('{"private":true,"type":"module"}',encoding='utf-8')
    (root/'src/start.cjs').write_text("""
const {NestFactory}=require('@nestjs/core');
const {Application}=require('./api.cjs');
async function serve(){
  const app=await NestFactory.create(Application,{logger:false,abortOnError:false});
  await app.listen(0,'127.0.0.1');
  return app;
}
module.exports=serve();
""",encoding='utf-8')
    (root/'src/api.cjs').write_text("""
require('reflect-metadata');
const {Controller,Module,Body,Post}=require('@nestjs/common');
const {submit}=require('./subject.ts');
class Requests { handle(body){return submit(body.enabled);} }
Controller('submit')(Requests);
Body()(Requests.prototype,'handle',0);
Post()(Requests.prototype,'handle',Object.getOwnPropertyDescriptor(Requests.prototype,'handle'));
class Application {}
Module({controllers:[Requests]})(Application);
exports.Application=Application;
""",encoding='utf-8')
    driver.write_text("""import {createRequire} from 'node:module';
const load=createRequire(import.meta.url);
export function createDriver(){
  return {async prepare(){},async observeState(){return {};},
    async trigger(_id:string,input:Record<string,boolean>){
      const path=load.resolve('../../src/start.cjs');
      delete load.cache[path];
      const app=await load(path);
      try {
        const response=await fetch((await app.getUrl())+'/submit',{method:'POST',
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({enabled:input['input.enabled']})});
        return {'output.accepted':(await response.json()).accepted};
      } finally {await app.close();}
    }};
}
""",encoding='utf-8')
    work['technologies'].append('NestJS')
    work['repositories'][0]['production_paths'].extend(['src/api.cjs','src/start.cjs'])
    work['repositories'][0]['test_paths'].append('tests/service.cjs')
    work['compilation']['runtime_constraints']='Runtime.json'
    route=dict(method='POST',path='/submit',pi='demo.process.pi',peer='demo.user',
               accept='submit_op',provide='reply',request={'enabled':'input.enabled'},
               response={'accepted':'output.accepted'})
    (root/'Runtime.json').write_bytes(cat_flow.json_bytes({
        'schema':'cat-node-service-technology/v1','repository':'app','package':'package.json',
        'check':'service','nest':{'bootstrap':'src/start.cjs','module':'src/api.cjs','export':'Application',
                                  'handler':'src/subject.ts','routes':[route]}}))
    (root/'tests/service.cjs').write_text("require('node:test')('module',()=>require('node:assert').ok(require('../src/api.cjs').Application));",encoding='utf-8')
    inputs.extend(['src/api.cjs','src/start.cjs','package.json'])
    work['checks'].append({'id':'service','stage':'implementation-conformance','runner':'junit',
        'cwd':'@repo:app','argv':['node','--test','--test-reporter=junit','--test-reporter-destination={report}',
                                 '--test-reporter=spec','--test-reporter-destination=stdout','tests/service.cjs'],
        'input_paths':['Runtime.json','tests/service.cjs','src/subject.ts',*inputs],'test_ids':['module']})
def add_domain_contract(root, work):
    from test_domain_rule_responsibility import front
    test = 'tests/isolation.test.ts'
    source = root/test
    source.write_text("""import {test, expect} from 'vitest';
import {submit} from '../src/subject';
for (const input of [true,false]) test('isolation '+input, () => {
  expect(submit(input)).not.toBe(submit(input));
});
""", encoding='utf-8')
    contract = {'id':'isolation', 'repository':'app', 'subjects':['src/subject.ts'],
                'targets':['isolation true','isolation false'], 'verifier':{test:sha(source.read_bytes())}}
    rule = root/'Isolation.md'
    rule.write_text(front('domain-spec','demo.domain')+"""
## Rules
| ID | Condition | Requirement | Verification | Responsibility |
| --- | --- | --- | --- | --- |
| isolation | assembled-process | Two successive calls with the same boolean return distinct records | cat:check-all/v1 """+json.dumps(contract)+""" | domain-conformance |
""", encoding='utf-8')
    work['compilation']['domain_specs']=[rule.name]
    work['checks'].append({'id':'isolation','stage':'implementation-conformance','runner':'junit',
        'cwd':'@repo:app','argv':['node','node_modules/vitest/vitest.mjs','run',test,
                                  '--reporter=junit','--outputFile={report}'],
        'input_paths':[test,'src/subject.ts'],'test_ids':contract['targets'],'timeout_seconds':120})
