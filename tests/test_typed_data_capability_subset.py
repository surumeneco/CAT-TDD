from __future__ import annotations
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from test_typescript_capability_subset import PROCESS, PI, inspector

class TypedDataCapabilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler=os.environ.get('CAT_TEST_TYPESCRIPT_PACKAGE')
        if not compiler or not shutil.which('node'):
            raise unittest.SkipTest('official TypeScript package not staged')
        cls.temp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.temp.cleanup)
        cls.root=Path(cls.temp.name); cls.repo=cls.root/'app'; cls.repo.mkdir()
        shutil.copytree(compiler, cls.repo/'node_modules/typescript')
        cls.version=json.loads((cls.repo/'node_modules/typescript/package.json').read_text())['version']
        (cls.repo/'package.json').write_text('{"type":"module"}')
        (cls.root/'Process.md').write_text(PROCESS,encoding='utf-8')
        (cls.root/'PI.md').write_text(PI,encoding='utf-8')
        (cls.repo/'record.ts').write_text('export interface RecordData { id: string; name: string }')

    def observe(self, code, version=None, mapping=None):
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':version or self.version}}}))
        (self.repo/'api.ts').write_text(code,encoding='utf-8')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app','source_globs':['api.ts'],'public_entrypoints':['api.ts'],'interface_symbols':{'check':'check'} if mapping is None else mapping,'capabilities':{},'capability_analysis':'typed-data-functions/v1'}
        (self.root/'binding.json').write_text(json.dumps(binding))
        return inspector.inspect(self.repo,self.root/'binding.json',self.root/'Process.md',self.root/'PI.md')

    def test_work_glob_scope_matches_actual_inspected_inventory(self):
        pi=self.root/'PI.md';bp=self.root/'binding.json'
        src=self.repo/'src';src.mkdir()
        api=src/'api.ts';extra=src/'extra.ts'
        try:
            self.observe('export function check(){return {result:true};}')
            api.write_text((self.repo/'api.ts').read_text(encoding='utf-8'),encoding='utf-8')
            pi.write_text(PI.replace('| check | 受付 | 判定 |',
                '| check | 受付 | 判定 |\n| reply | 提供 | — |'),encoding='utf-8')
            binding=json.loads(bp.read_bytes())
            binding.update(source_globs=['src/api.ts'],public_entrypoints=['src/api.ts'],
                           interface_symbols={'check':'reply'},
                           return_record_fields={'check':{'result':'出力.結果'}})
            bp.write_text(json.dumps(binding),encoding='utf-8')
            repo={'name':'app','path':str(self.repo),'production_paths':['src/**']}
            work={'repositories':[repo]}
            def gate():
                return inspector.inspect_work(self.root/'Work.json',work,self.repo,bp,
                    repository=repo,technologies={'TypeScript'},
                    sources={'process':str(self.root/'Process.md'),'pis':[str(pi)]})[0]
            expected={'interface.reply','capability.closed-set'}
            self.assertEqual(set(gate()['covered_obligation_ids']),expected)
            repo['production_paths']=['src/api.ts']
            self.assertEqual(set(gate()['covered_obligation_ids']),expected)
            repo['production_paths']=['src/**']
            extra.write_text('export function extra(){return Date.now();}',encoding='utf-8')
            self.assertEqual(gate()['covered_obligation_ids'],[])
            extra.unlink()
            repo['production_paths']=['src/**','missing.ts']
            self.assertEqual(gate()['covered_obligation_ids'],[])
            repo['production_paths']=['src/**']
            work['repositories'].append({'name':'other','production_paths':['other.ts']})
            self.assertEqual(gate()['covered_obligation_ids'],[])
            work['repositories'].pop()
            self.assertEqual(set(gate()['covered_obligation_ids']),expected)
            # An actual out-of-scope root is not a Work-local proof.
            repo['production_paths']=['api.ts']
            with self.assertRaisesRegex(Exception,'inside Work production scope'):
                gate()
        finally:
            shutil.rmtree(src)
            pi.write_text(PI,encoding='utf-8')

    def test_real_standard_json_response_boundary_reuses_pi_record_proof(self):
        # The selected production callable actually returns a standard
        # Response. A real loopback host transports its bytes unchanged.
        # The existing inspector verifies the whole raw JSON body, not a
        # test driver's projection or a TypeScript return annotation.
        pi=self.root/'PI.md';bp=self.root/'binding.json';api=self.repo/'api.ts'
        source=(PI.replace('| 出力.結果 |','| 出力.補助 | 送信 | 真偽 | 必須 |\n| 出力.結果 |')
                .replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |'))
        source+=' | 出力.結果 == 出力.補助 |\n'
        host="""
import {createServer} from 'node:http';
import {check} from './api.ts';
const server=createServer(async (req,res)=>{
  const actual=check(req.url==='/true');
  res.writeHead(actual.status,Object.fromEntries(actual.headers));
  res.end(Buffer.from(await actual.arrayBuffer()));
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
try {
  const records=[];
  for(const enabled of [false,true]){
    const actual=await fetch('http://127.0.0.1:'+server.address().port+'/'+enabled);
    records.push({status:actual.status,body:JSON.parse(await actual.text())});
  }
  console.log(JSON.stringify(records));
} finally {await new Promise(resolve=>server.close(resolve));}
"""
        try:
            pi.write_text(source,encoding='utf-8')
            self.observe('export function check(a:boolean){return Response.json({result:a,other:a});}')
            binding=json.loads(bp.read_bytes())
            binding.update(interface_symbols={'check':'reply'},
                return_record_fields={'check':{'result':'出力.結果','other':'出力.補助'}},
                input_parameter_fields={'check':{'operation':'check','fields':['入力.値']}},
                return_record_carriers={'check':'standard-response-json'})
            bp.write_text(json.dumps(binding),encoding='utf-8')
            repo={'name':'app','path':str(self.repo),'production_paths':['api.ts']}
            work={'repositories':[repo]}
            def gate():
                return inspector.inspect_work(self.root/'Work.json',work,self.repo,bp,
                    repository=repo,technologies={'TypeScript'},
                    sources={'process':str(self.root/'Process.md'),'pis':[str(pi)]})[0]
            cases=[
                ('export function check(a:boolean){return Response.json({result:a,other:a});}',None,
                    [{'result':False,'other':False},{'result':True,'other':True}]),
                ('function body(x:boolean){return {result:x,other:x};} export function check(a:boolean){return Response.json(body(a));}',None,
                    [{'result':False,'other':False},{'result':True,'other':True}]),
                ('export function check(a:boolean){return Response.json({result:a,other:a,debug:true});}','extra-field',
                    [{'result':False,'other':False,'debug':True},{'result':True,'other':True,'debug':True}]),
                ('export function check(a:boolean){return Response.json({result:a});}','missing-field',
                    [{'result':False},{'result':True}]),
                ('export function check(a:boolean){return Response.json({result:"wrong",other:a});}','out-of-domain',
                    [{'result':'wrong','other':False},{'result':'wrong','other':True}]),
                ('export function check(a:boolean){return Response.json({result:a,other:!a});}','pi-result-constraint',
                    [{'result':False,'other':True},{'result':True,'other':False}]),
            ]
            for code,mismatch,bodies in cases:
                with self.subTest(code=code):
                    api.write_text(code,encoding='utf-8')
                    result=gate()
                    actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',host],
                        cwd=self.repo,text=True,capture_output=True,timeout=20,check=True)
                    self.assertEqual(json.loads(actual.stdout),[{'status':200,'body':body} for body in bodies])
                    if mismatch:
                        self.assertEqual(result['refuted_obligation_ids'],['interface.reply'],result)
                        self.assertTrue(any(v.get('proof',{}).get('mismatch')==mismatch and
                            v['proof'].get('carrier')=='standard-response-json' for v in result['violations']),result)
                    else:
                        self.assertIn('interface.reply',result['covered_obligation_ids'],result)
                        self.assertTrue(all(p.get('carrier')=='standard-response-json'
                            for p in result['interface_record_proofs']),result)
                    self.assertNotIn('interface-set.closed',result['covered_obligation_ids'],result)
                    self.assertEqual([c.get('return_carrier') for c in result.get('raw_callable_connections',[])],
                                     ['standard-response-json'],result)
            # Actual Response construction with an unsupported carrier or
            # unbound/incorrect correspondence cannot certify the raw PI.
            for code in ('export function check(a:boolean){return {result:a,other:a};}',
                         'export function check(a:boolean){return Response.json({result:a,other:a},{status:201});}',
                         'export function check(a:boolean){return new Response(JSON.stringify({result:a,other:a}));}'):
                api.write_text(code,encoding='utf-8')
                result=gate()
                self.assertNotIn('interface.reply',result['covered_obligation_ids'],result)
                self.assertNotIn('interface.reply',result['refuted_obligation_ids'],result)
            api.write_text(cases[0][0],encoding='utf-8')
            binding.pop('return_record_carriers')
            bp.write_text(json.dumps(binding),encoding='utf-8')
            self.assertNotIn('interface.reply',gate()['covered_obligation_ids'])
        finally:
            pi.write_text(PI,encoding='utf-8')

    def test_explicit_complete_return_record_refutes_pi_shape_and_scalar_domain(self):
        # The actual unprojected return record is explicitly mapped to a provide
        # Operation, not inferred from TypeScript property or export names.
        pi=self.root/'PI.md'
        source=PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |')
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}}}
        bp=self.root/'binding.json'
        try:
            for code, kind in [
                ('export function check(a:boolean){return {result:a};}', None),
                ('export function check(a:boolean){return {result:a,debug:true};}', 'extra-field'),
                ('export const check=()=>({});', 'missing-field'),
                ('export const check=()=>({result:"yes"});', 'out-of-domain'),
                ('export function check(){return {result:null};}', 'null'),
                ('export function check(a:boolean){return a?{result:true}:{result:false,debug:true};}', None),
                ('export function check(a:boolean){return { ...{result:a,debug:true} };}', None),
                ('export function check(){return {result:true};} export function helper(){return {debug:true};}', None),
            ]:
                with self.subTest(code=code):
                    pi.write_text(source,encoding='utf-8')
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    bp.write_text(json.dumps(binding),encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertNotIn('interface.reply',r['covered_obligation_ids'],r)
                    if kind:
                        self.assertEqual(r['status'],'blocked',r)
                        self.assertEqual(r['refuted_obligation_ids'],['interface.reply'],r)
                        v,=[v for v in r['violations'] if v['kind']=='interface']
                        self.assertEqual(v['proof']['mismatch'],kind,v)
                        self.assertEqual(v['proof']['site']['path'],'api.ts',v)
                    else:
                        self.assertNotIn('interface.reply',r['refuted_obligation_ids'],r)
            # Explicit operation Presence overrides base Presence, even with
            # an otherwise identical returned record and mapping.
            pi.write_text(source+'\n## 操作別存在\n| 操作 | 項目 | 存在 |\n| --- | --- | --- |\n| reply | 出力.結果 | 不在 |\n',encoding='utf-8')
            (self.repo/'api.ts').write_text('export function check(){return {result:true};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertEqual(r['refuted_obligation_ids'],['interface.reply'],r)
            self.assertEqual(r['violations'][0]['proof']['mismatch'],'forbidden-field',r)
            # A candidate operation mapping alone cannot establish that the
            # raw return record is an external boundary rather than a DTO.
            pi.write_text(source,encoding='utf-8')
            del binding['return_record_fields'];bp.write_text(json.dumps(binding),encoding='utf-8')
            (self.repo/'api.ts').write_text('export function check(){return {result:true,debug:true};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertFalse(r['refuted_obligation_ids'],r)
        finally:
            pi.write_text(PI,encoding='utf-8')

    def test_independent_interface_and_capability_refutations(self):
        process, pi = self.root/'Process.md', self.root/'PI.md'
        binding_path = self.root/'binding.json'
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        observation = '| 観測.時刻 | システム時刻 | 整数 |'
        action = '| 作用.通知 | 外部通知先 | 真偽 |'
        # The presence of a different responsibility must not suppress a
        # concrete contradiction of an independent closed-world obligation.
        try:
            for has_observation, has_action in ((False,False),(True,False),(False,True),(True,True)):
                spec = PROCESS
                if has_observation:
                    spec = spec.replace('## 作用能力', observation+'\n\n## 作用能力')
                if has_action:
                    spec = spec.replace('## 起点', action+'\n\n## 起点')
                process.write_text(spec,encoding='utf-8')
                pi.write_text(PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |'),encoding='utf-8')
                capabilities = {}
                if has_observation: capabilities['clock'] = '観測.時刻'
                if has_action: capabilities['network'] = '作用.通知'
                binding = {'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                           'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                           'interface_symbols':{'check':'check'},'capabilities':capabilities,
                           'capability_analysis':'typed-data-functions/v1'}
                for code, expected in (
                    ('export function check(){return {result:true,debug:true};}', {'interface.reply'}),
                    ('export function check(){return {result:null};}', {'interface.reply'}),
                    ('export function check(){return Date.now();}', set() if has_observation else {'capability.closed-set'}),
                    ("export function check(){fetch('https://example.org/api');return true;}", set() if has_action else {'capability.closed-set'}),
                    ('export function check(){const ignored=Date.now();return true;}', set()),
                    ('export function check(){return {result:true};}', set()),
                ):
                    with self.subTest(observation=has_observation,action=has_action,code=code):
                        case_binding = dict(binding)
                        if 'return {result:' in code:
                            case_binding.update(interface_symbols={'check':'reply'},
                                return_record_fields={'check':{'result':'出力.結果'}})
                        binding_path.write_text(json.dumps(case_binding),encoding='utf-8')
                        (self.repo/'api.ts').write_text(code,encoding='utf-8')
                        r=inspector.inspect(self.repo,binding_path,process,pi)
                        self.assertEqual(set(r['refuted_obligation_ids']),expected,r)
                        self.assertEqual('interface.reply' in r['covered_obligation_ids'],
                                         code=='export function check(){return {result:true};}',r)
                        if expected: self.assertEqual(r['status'],'blocked',r)
                        if has_observation or has_action:
                            self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
        finally:
            process.write_text(PROCESS,encoding='utf-8')
            pi.write_text(PI,encoding='utf-8')

    def test_positive_exact_boundary_and_unused_capability_composition(self):
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            pi.write_text(source,encoding='utf-8');bp.write_text(json.dumps(binding),encoding='utf-8')
            for code,expected in [
                ('export function check(){return {result:true};}', {'interface.reply','capability.closed-set'}),
                ('function wrap(){const ignored=Date.now();return {result:false};} export const check=()=>wrap();', {'interface.reply','capability.closed-set'}),
                ('export function check(a:boolean){return {result:a};}', {'capability.closed-set'}),
                ('export function check(a:boolean){return a?{result:true}:{result:false};}', {'capability.closed-set'}),
                ('export function check(){return {result:true};} export function extra(){return Date.now();}', set()),
                ('export function check(){const data={result:true};return data;} export function extra(){return false;}', {'capability.closed-set'}),
            ]:
                with self.subTest(code=code):
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertEqual(set(r['covered_obligation_ids']),expected,r)
                    self.assertNotIn('interface-set.closed',r['covered_obligation_ids'],r)
                    self.assertEqual(bool(r['interface_record_proofs']),'interface.reply' in expected,r)
                    if r['interface_record_proofs']:
                        self.assertEqual(r['interface_record_proofs'][0]['operation'],'reply')
        finally: pi.write_text(PI,encoding='utf-8')

    def test_constrained_source_input_partition_uses_canonical_pi_predicates(self):
        pi=self.root/'PI.md';bp=self.root/'binding.json'
        source=(PI.replace('| 出力.結果 |','| 入力.条件 | 受信 | 真偽 | 必須 |\n| 出力.結果 |')
                .replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |'))
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':['入力.値','入力.条件']}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            bp.write_text(json.dumps(binding),encoding='utf-8')
            for constraint,code,covered,refuted in [
                ('入力.値 == 入力.条件','export function check(a:boolean,b:boolean){return a===b?{result:a}:{result:false,extra:1};}',True,False),
                ('入力.値 == 入力.条件','export function check(a:boolean,b:boolean){return a===b?{result:a,extra:1}:{result:false};}',False,True),
                ('入力.値 != 入力.値','export function check(a:boolean,b:boolean){return {result:a};}',False,False),
                ('入力.値 == 出力.結果','export function check(a:boolean,b:boolean){return {result:a};}',False,False),
                ('','export function check(a:boolean,b:boolean){return a===b?{result:a}:{result:false,extra:1};}',False,True),
            ]:
                with self.subTest(constraint=constraint,code=code):
                    pi.write_text(source+(' | '+constraint+' |\n' if constraint else ''),encoding='utf-8')
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertEqual('interface.reply' in result['covered_obligation_ids'],covered,result)
                    self.assertEqual('interface.reply' in result['refuted_obligation_ids'],refuted,result)
                    if covered:
                        rows=result['source_discovery']['finite_callable_flows']
                        self.assertEqual(sorted(row['input_values'] for row in rows),[[False,False],[True,True]],result)
                    self.assertNotIn('interface-set.closed',result['covered_obligation_ids'],result)
        finally:
            pi.write_text(PI,encoding='utf-8')

    def test_raw_pi_result_constraints_use_whole_exact_state(self):
        pi=self.root/'PI.md';bp=self.root/'binding.json'
        source=(PI.replace('| 出力.結果 |','| 出力.補助 | 送信 | 真偽 | 必須 |\n| 出力.結果 |')
                .replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |'))
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果','other':'出力.補助'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':['入力.値']}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            bp.write_text(json.dumps(binding),encoding='utf-8')
            relation='出力.結果 == 出力.補助'
            for constraints,code,expected in [
                ([relation],'export function check(a:boolean){return {result:a,other:a};}',True),
                ([relation],'export function check(a:boolean){return {result:a,other:!a};}',False),
                (['入力.値 == true',relation],'export function check(a:boolean){return {result:a,other:true};}',True),
                (['入力.値 == false',relation],'export function check(a:boolean){return {result:a,other:true};}',False),
                (['入力.値 != 入力.値',relation],'export function check(a:boolean){return {result:true,other:true};}',None),
                (['入力.値 == 出力.結果'],'export function check(a:boolean){return {result:true,other:true};}',None),
                ([relation],'export function check(a:boolean){return {result:a,other:Math.abs(-1)===1};}',None),
                ([],'export function check(a:boolean){return {result:a,other:!a};}',True),
            ]:
                with self.subTest(constraints=constraints,code=code):
                    pi.write_text(source+''.join(' | '+c+' |\n' for c in constraints),encoding='utf-8')
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    actual=(True if 'interface.reply' in result['covered_obligation_ids']
                            else False if 'interface.reply' in result['refuted_obligation_ids'] else None)
                    self.assertIs(actual,expected,result)
                    if expected is False:
                        proofs=[v['proof'] for v in result['violations'] if v.get('proof',{}).get('mismatch')=='pi-result-constraint']
                        self.assertTrue(proofs,result)
                        self.assertTrue(all(p.get('predicate') and 'input_values' in p for p in proofs),result)
                    self.assertNotIn('interface-set.closed',result['covered_obligation_ids'],result)
        finally:
            pi.write_text(PI,encoding='utf-8')

    def test_record_argument_correspondence_and_presence(self):
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |')
        source=source.replace('| 入力.値 | 受信 | 真偽 | 必須 |', '| 入力.値 | 受信 | 真偽 | 必須 |\n| 入力.追加 | 受信 | 真偽 | 任意 |')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':[{'payload':{'enabled':'入力.値','extra':'入力.追加'}}]}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            pi.write_text(source,encoding='utf-8');bp.write_text(json.dumps(binding),encoding='utf-8')
            code='export function check(r:{payload:{enabled:boolean,extra?:boolean}}){if(Object.hasOwn(r.payload,"extra"))return {result:r.payload.extra};return {result:r.payload.enabled};}'
            (self.repo/'api.ts').write_text(code,encoding='utf-8')
            report=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertIn('interface.reply',report['covered_obligation_ids'],report)
            inputs=[row['input_values'][0]['payload'] for row in report['interface_record_proofs']]
            self.assertEqual(len(inputs),6,report)
            self.assertEqual(sum('extra' not in r for r in inputs),2,report)
            self.assertNotIn('interface-set.closed',report['covered_obligation_ids'])
            (self.repo/'api.ts').write_text(code.replace('result:r.payload.extra','result:"wrong"'),encoding='utf-8')
            report=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertIn('interface.reply',report['refuted_obligation_ids'],report)
            binding['input_parameter_fields']['check']['fields']=[{'one':'入力.値','two':'入力.値'}]
            bp.write_text(json.dumps(binding),encoding='utf-8')
            with self.assertRaisesRegex(Exception,'duplicate argument field'):
                inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
        finally: pi.write_text(PI,encoding='utf-8')

    def test_source_presence_composes_value_and_capability_evidence(self):
        # Source owns Presence at the accept operation. Preserve the same
        # explicit/absent/optional distinctions in every nested argument,
        # actual execution, and independently checked PI/capability result.
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=(PI.replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |')
                  .replace('| 入力.値 | 受信 | 真偽 | 必須 |',
                           '| 入力.値 | 受信 | 真偽 | 必須 |\n| 入力.任意 | 受信 | 真偽 | 任意 |\n| 入力.不在 | 受信 | 真偽 | 不在 |\n| 入力.明示 | 受信 | 真偽 | 未定義 |\n| 入力.位置 | 受信 | 真偽 | 必須 |'))
        source+='| is_undefined(入力.明示) and is_undefined(入力.位置) |\n\n## 操作別存在\n| 操作 | 項目 | 存在 |\n| --- | --- | --- |\n| check | 入力.位置 | 未定義 |\n'
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':[
                     {'payload':{'enabled':'入力.値','optional':'入力.任意','omitted':'入力.不在','explicit':'入力.明示'}},
                     '入力.位置']}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        correct=('function received(p:undefined){return p===undefined;} '
                 'export function check(r:{payload:{enabled:boolean,optional?:boolean,omitted?:boolean,explicit:undefined}},p:undefined){'
                 'if(!Object.hasOwn(r.payload,"explicit")||Object.hasOwn(r.payload,"omitted")||'
                 'r.payload.explicit!==undefined||!received(p))return {result:"wrong"};'
                 'if(Object.hasOwn(r.payload,"optional"))return {result:r.payload.optional};'
                 'return {result:r.payload.enabled};}')
        try:
            pi.write_text(source,encoding='utf-8');bp.write_text(json.dumps(binding),encoding='utf-8')
            (self.repo/'api.ts').write_text(correct,encoding='utf-8')
            report=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertIn('interface.reply',report['covered_obligation_ids'],report)
            proofs=report['interface_record_proofs']
            self.assertEqual(len(proofs),6,report)
            marker={'$cat_presence':'undefined'}
            inputs=[row['input_values'] for row in proofs]
            self.assertTrue(all(len(row)==2 and row[1]==marker and row[0]['payload']['explicit']==marker
                                and 'omitted' not in row[0]['payload'] for row in inputs),report)
            self.assertEqual(sum('optional' not in row[0]['payload'] for row in inputs),2,report)
            actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                'import {check} from "./api.ts"; const cases='+json.dumps(inputs)+
                '; console.log(JSON.stringify(cases.map(([r,p])=>check({payload:{...r.payload,explicit:undefined}},undefined))));'],
                cwd=self.repo,capture_output=True,text=True,timeout=20,check=True)
            self.assertEqual([r['result'] for r in json.loads(actual.stdout)],
                             [p['fields'][0]['value'] for p in proofs])
            self.assertNotIn('interface-set.closed',report['covered_obligation_ids'],report)
            for wrong,obligation in (
                    (correct.replace('r.payload.explicit!==undefined','r.payload.explicit===undefined'),'interface.reply'),
                    (correct.replace('return {result:r.payload.enabled};','return {result:Date.now()};'),'capability.closed-set')):
                (self.repo/'api.ts').write_text(wrong,encoding='utf-8')
                report=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                self.assertIn(obligation,report['refuted_obligation_ids'],report)
                self.assertTrue(any(v.get('proof',{}).get('input_values') for v in report['violations']),report)
                self.assertNotIn('interface-set.closed',report['covered_obligation_ids'],report)
        finally:
            pi.write_text(PI,encoding='utf-8')

    def test_source_presence_marker_is_not_an_ordinary_record_coercion(self):
        marker={'$cat_presence':'undefined'}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        code=('function identity(undefined:boolean){return undefined;} '
              'export function check(r:{literal:{$cat_presence:string},explicit:undefined}){'
              'return {result:identity(r.literal.$cat_presence==="undefined"&&r.explicit===undefined)};}')
        (self.repo/'api.ts').write_text(code,encoding='utf-8')
        values=[[{'literal':marker,'explicit':marker}]]
        inputs={'check':{'cases':values,'undefined_paths':[[0,'explicit']]}}
        _,payload=inspector.compiler_source_analysis(self.repo,[self.repo/'api.ts'],discovery_only=True,flow_inputs=inputs)
        rows=payload['source_discovery']['finite_callable_flows']
        self.assertEqual(len(rows),1,payload)
        self.assertEqual(rows[0]['return_records'][0]['fields'],[{'key':'result','value':True}])
        self.assertEqual(rows[0]['input_values'],values[0])
        self.assertEqual(rows[0]['input_undefined_paths'],[[0,'explicit']])
        inputs['check']['undefined_paths']=[[0,'missing']]
        _,payload=inspector.compiler_source_analysis(self.repo,[self.repo/'api.ts'],discovery_only=True,flow_inputs=inputs)
        self.assertEqual(payload['source_discovery']['finite_callable_flows'],[],payload)

    def test_exact_ordered_scalar_flow_composes_legal_input_partition(self):
        # Use the same Source-derived legal tuples, return-record check and
        # independent capability evidence, not a separate numeric profile.
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=(PI.replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |')
                  .replace('| 入力.値 | 受信 | 真偽 | 必須 |','| 入力.値 | 受信 | 整数[-2..2] | 必須 |'))
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':['入力.値']}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            bp.write_text(json.dumps(binding),encoding='utf-8')
            cases=[
                ('','export function check(a:number){return {result:a < 1};}',True,[],[-2,-1,0,1,2]),
                ('','export function check(a:number){return {result:(a<0?"b":"a") < "b"};}',True,[],[-2,-1,0,1,2]),
                ('','function twice(x:number){return x*2;} export function check(a:number){return {result:twice(a+1) <= -2};}',True,[],[-2,-1,0,1,2]),
                ('','export function check(a:number){return {result:(a-2)%2 >= -1 && (a*2)/2 > -3};}',True,[],[-2,-1,0,1,2]),
                ('','export function check(a:number){return {result:a > 1 ? "wrong" : false};}',False,['interface.reply'],[]),
                ('','export function check(a:number){return {result:a >= 2 ? Date.now() : false};}',False,['capability.closed-set'],[]),
                ('| 入力.値 < 2 |\n','export function check(a:number){return {result:a >= 2 ? "wrong" : false};}',True,[],[-2,-1,0,1]),
                ('','export function check(a:number){return {result:a < "1"};}',False,[],[]),
                ('','export function check(a:number){return {result:(a+9007199254740991) > 0};}',False,[],[]),
                ('','export function check(a:number){return {result:a/2 > 0};}',False,[],[]),
                ('','export function check(a:number){return {result:a/0 > 0};}',False,[],[]),
            ]
            for constraint,code,covered,refuted,inputs in cases:
                with self.subTest(code=code,constraint=constraint):
                    pi.write_text(source+constraint,encoding='utf-8')
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertEqual('interface.reply' in result['covered_obligation_ids'],covered,result)
                    self.assertEqual(result['refuted_obligation_ids'],refuted,result)
                    self.assertNotIn('interface-set.closed',result['covered_obligation_ids'],result)
                    if covered:
                        self.assertIn('capability.closed-set',result['covered_obligation_ids'],result)
                        proofs=result['interface_record_proofs']
                        self.assertEqual(sorted(p['input_values'][0] for p in proofs),inputs,result)
                        # Compare each exact static result against an actual
                        # invocation of the identical production callable.
                        actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                            'import {check} from "./api.ts"; console.log(JSON.stringify('+json.dumps(inputs)+'.map(check)));'],
                            cwd=self.repo,capture_output=True,text=True,timeout=20,check=True)
                        expected=[p['fields'][0]['value'] for p in sorted(proofs,key=lambda p:p['input_values'])]
                        self.assertEqual([r['result'] for r in json.loads(actual.stdout)],expected)
                    if refuted:
                        self.assertTrue(all(v['proof'].get('input_values')==[2] for v in result['violations']),result)
        finally: pi.write_text(PI,encoding='utf-8')

    def test_finite_source_input_partition_composes_existing_value_flow(self):
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}},
                 'input_parameter_fields':{'check':{'operation':'check','fields':['入力.値']}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            pi.write_text(source,encoding='utf-8');bp.write_text(json.dumps(binding),encoding='utf-8')
            for code,covered,refuted in [
                ('export function check(a:boolean){return {result:a};}',True,set()),
                ('function wrap(x:boolean){return {result:x};} export function check(a:boolean){if(!a)return wrap(false);return wrap(true);}',True,set()),
                ('export function check(a:boolean){return a?{result:true,extra:1}:{result:false};}',False,{'interface.reply'}),
                ('export function check(a:boolean){return a?{result:"wrong"}:{result:false};}',False,{'interface.reply'}),
                ('export function check(a:boolean){return a?{result:Date.now()}:{result:false};}',False,{'capability.closed-set'}),
                ('export function check(a:boolean){const unused=Date.now();return {result:a};}',True,set()),
                ('export function check(a:boolean){return a?{result:true}:{result:Math.abs(-1)};}',False,set()),
            ]:
                with self.subTest(code=code):
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertEqual('interface.reply' in r['covered_obligation_ids'],covered,r)
                    self.assertEqual(set(r['refuted_obligation_ids']),refuted,r)
                    self.assertNotIn('interface-set.closed',r['covered_obligation_ids'])
                    if covered:
                        self.assertEqual({tuple(p['input_values']) for p in r['interface_record_proofs']},{(False,),(True,)})
                        self.assertIn('capability.closed-set',r['covered_obligation_ids'])
                    if refuted:
                        self.assertTrue(any(v['proof'].get('input_values')==[True] for v in r['violations']),r)
            # Proving the declared legal rows does not prove that an invalid
            # runtime caller cannot exercise a different capability.
            (self.repo/'api.ts').write_text('export function check(a:boolean){if(a===true||a===false)return {result:a};void fetch("https://example.org/api");return {result:false};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertIn('interface.reply',r['covered_obligation_ids'],r)
            self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
            # Same source/implementation without the explicit raw argument
            # correspondence cannot establish reachability or output coverage.
            binding.pop('input_parameter_fields');bp.write_text(json.dumps(binding),encoding='utf-8')
            (self.repo/'api.ts').write_text('export function check(a:boolean){return a?{result:Date.now()}:{result:false};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertFalse(r['refuted_obligation_ids'],r)
            self.assertNotIn('interface.reply',r['covered_obligation_ids'],r)
            # Unbounded inputs must not be replaced with sampled concrete values.
            binding['input_parameter_fields']={'check':{'operation':'check','fields':['入力.値']}}
            bp.write_text(json.dumps(binding),encoding='utf-8')
            pi.write_text(source.replace('| 入力.値 | 受信 | 真偽 | 必須 |','| 入力.値 | 受信 | 整数 | 必須 |'),encoding='utf-8')
            (self.repo/'api.ts').write_text('export function check(a:number){return {result:a};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
            self.assertNotIn('interface.reply',r['covered_obligation_ids'],r)
        finally: pi.write_text(PI,encoding='utf-8')

    def test_nonempty_capability_identity_composition(self):
        process=self.root/'Process.md'
        bp=self.root/'binding.json'
        # Semantic source names stay independent of the concrete technology.
        source=PROCESS.replace('## 作用能力','| 観測.時刻 | システム時刻 | 整数 |\n\n## 作用能力')
        source=source.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n| 作用.通知 | 利用者通知先 | 真偽 |\n\n## 起点')
        exact={'clock:Date.now':'観測.時刻','network:https://example.org/audit':'作用.監査',
               'network:https://example.org/notify':'作用.通知'}
        allowed={'capability.観測.時刻','capability.作用.監査','capability.作用.通知'}
        complete=allowed|{'capability.closed-set'}
        try:
            process.write_text(source,encoding='utf-8')
            cases=[
                ("export function check(){fetch('https://example.org/audit');fetch('https://example.org/notify');return Date.now();}",exact,complete),
                ("function send(url:string){void fetch(url);} export function check(){const a='https://example.org/audit';send(a);send('https://example.org/notify');return Date.now();}",exact,complete),
                ("export function check(){fetch('https://example.org/other');fetch('https://example.org/notify');return Date.now();}",exact,allowed-{'capability.作用.監査'}),
                ("export function check(){return Date.now();}",exact,{'capability.観測.時刻','capability.closed-set'}),
                ("export function check(){return {stamp:Date.now(),response:fetch('https://example.org/audit')};}",exact,{'capability.観測.時刻','capability.作用.監査'}),
                ("export function check(a:boolean){if(a)fetch('https://example.org/audit');return Date.now();}",exact,{'capability.closed-set'}),
                ("export function check(){fetch('https://example.org/audit');return Date.now();}",
                 {'clock':'観測.時刻','network':'作用.監査'},set()),
            ]
            for code,mapping,expected in cases:
                with self.subTest(code=code,mapping=mapping):
                    self.observe(code)
                    binding=json.loads(bp.read_text(encoding='utf-8'))
                    binding['capabilities']=mapping;bp.write_text(json.dumps(binding),encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    self.assertEqual(set(result['covered_obligation_ids']),expected,result)
                    self.assertEqual({'capability.'+p['semantic_ref'] for p in result['capability_identity_proofs']},
                                     expected-{'capability.closed-set'},result)
                    self.assertFalse(result['refuted_obligation_ids'],result)
                    if expected==complete:
                        repo={'name':'app','path':str(self.repo),'production_paths':['api.ts','record.ts']}
                        out=inspector.inspect_work(self.root/'Work.json',{'repositories':[repo]},self.repo,bp,
                            repository=repo,technologies={'TypeScript'},
                            sources={'process':str(process),'pis':[str(self.root/'PI.md')]})[0]
                        self.assertFalse(out['covered_obligation_ids'],out)
            self.observe('export function check(){return Date.now();}')
            binding=json.loads(bp.read_text(encoding='utf-8'))
            binding['capabilities']={'clock:Date.now':'作用.監査'};bp.write_text(json.dumps(binding),encoding='utf-8')
            rejected=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
            self.assertEqual(rejected['status'],'blocked',rejected)
            self.assertFalse(rejected['covered_obligation_ids'],rejected)
        finally:
            process.write_text(PROCESS,encoding='utf-8')

    def test_resolved_control_dependency_composes_value_flow(self):
        process=self.root/'Process.md'
        bp=self.root/'binding.json'
        source=PROCESS.replace('## 作用能力','| 観測.乱数 | システム乱数 | 実数 |\n\n## 作用能力')
        source=source.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n| 作用.通知 | 利用者通知先 | 真偽 |\n\n## 起点')
        mapping={'random:Math.random':'観測.乱数','network:https://example.org/audit':'作用.監査',
                 'network:https://example.org/notify':'作用.通知'}
        obs={'capability.観測.乱数'};audit={'capability.作用.監査'};notify={'capability.作用.通知'}
        closed={'capability.closed-set'}
        cases=[
            ('export function check(){return Math.random()<0.5;}',obs|closed),
            ('export function check(){return Math.random()<0.5?{result:true}:{result:false};}',obs|closed),
            ('function compare(n:number,limit:number){return n>=limit;} export function check(){const n=Math.random(); const limit=0.4; const chosen=compare(n,limit); if(chosen){return true;}return false;}',obs|closed),
            ('export function check(){return Math.random()<0.5?{a:true,b:false}:{b:false,a:true};}',closed),
            ("export function check(){if(Math.random()<0.5) fetch('https://example.org/audit');else fetch('https://example.org/notify');return true;}",obs|audit|notify|closed),
            ("export function check(){if(Math.random()<0.5) fetch('https://example.org/audit');else fetch('https://example.org/audit');return true;}",audit|closed),
            ("export function check(){if(Math.random()<0.5) fetch('https://example.org/audit');}",obs|audit|closed),
            ('export function check(){const unused=Math.random()<0.5;return true;}',closed),
            ('export function check(){return Math.random()<0.5 ? Math.random()<0.25 : false;}',closed),
            ('export function check(a:boolean){return Math.random()<0.5?a:false;}',closed),
            ('export function check(){return Math.random()<1;}',set()),
            ('export function check(){return Math.random()>0.9999999999999999;}',set()),
            ('export function check(){return Date.now()>0;}',set()),
            ("export function check(){return Math.random()<0.5 ? fetch('https://example.org/audit') : null;}",set()),
        ]
        try:
            process.write_text(source,encoding='utf-8')
            for code,expected in cases:
                with self.subTest(code=code):
                    self.observe(code)
                    binding=json.loads(bp.read_text(encoding='utf-8'))
                    binding['capabilities']=mapping;bp.write_text(json.dumps(binding),encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    self.assertEqual(set(r['covered_obligation_ids']),expected,r)
                    self.assertFalse(r['refuted_obligation_ids'],r)
                    if obs<=expected:
                        self.assertTrue(any(p.get('dependency')=='control' for p in r['capability_identity_proofs']),r)
                    self.assertFalse(r['interface_record_proofs'],r)
        finally:
            process.write_text(PROCESS,encoding='utf-8')
        same=self.observe('export function check(){return Math.random()<0.5?{a:true,b:false}:{b:false,a:true};}')
        self.assertEqual(set(same['covered_obligation_ids']),closed,same)
        self.assertFalse(same['refuted_obligation_ids'],same)
        differing=self.observe('export function check(){return Math.random()<0.5?true:false;}')
        self.assertEqual(differing['status'],'blocked',differing)
        self.assertEqual(differing['refuted_obligation_ids'],['capability.closed-set'],differing)
        self.assertTrue(any(v.get('proof',{}).get('dependency')=='control' for v in differing['violations']),differing)

    def test_resolved_observation_predicates_use_actual_provider_and_clock(self):
        # Reuse the same ordered/Boolean decision replay. Exercise a real
        # HTTP provider, not a mock fetch result or a guessed declaration.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        class Provider(BaseHTTPRequestHandler):
            status=200
            def do_GET(self):
                self.send_response(self.status)
                self.end_headers()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        process=self.root/'Process.md';bp=self.root/'binding.json'
        url='http://127.0.0.1:'+str(server.server_port)+'/audit'
        source=PROCESS.replace('## 作用能力','| 観測.時刻 | システム時計 | 整数 |\n| 観測.応答 | 外部応答 | 真偽 |\n\n## 作用能力')
        source=source.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n\n## 起点')
        mapping={'clock:Date.now':'観測.時刻','network-response:'+url:'観測.応答','network:'+url:'作用.監査'}
        clock={'capability.観測.時刻'};response={'capability.観測.応答'}
        action={'capability.作用.監査'};closed={'capability.closed-set'}
        prefix="export async function check(){const reply=await fetch("+json.dumps(url)+");"
        try:
            process.write_text(source,encoding='utf-8')
            for code,expected,actual in [
                ('export function check(){return Date.now()>0;}',clock|closed,None),
                ('function compare(x:number){return x>0;} export function check(){return compare(Date.now());}',clock|closed,None),
                (prefix+'if(reply.ok)return true;return false;}',response|action,[True,False]),
                (prefix+'const ok=reply.ok;return !ok;}',response|action,[False,True]),
                (prefix+'return reply.ok===true;}',response|action,[True,False]),
                (prefix+'if(reply.ok)return true;return true;}',action,[True,True]),
                (prefix+'return reply.ok && false;}',action,[False,False]),
            ]:
                with self.subTest(code=code):
                    self.observe(code)
                    binding=json.loads(bp.read_text(encoding='utf-8'))
                    binding['capabilities']=mapping;bp.write_text(json.dumps(binding),encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    self.assertEqual(set(result['covered_obligation_ids']),expected,result)
                    self.assertFalse(result['refuted_obligation_ids'],result)
                    if actual is not None:
                        for status,expected_value in zip((200,503),actual):
                            Provider.status=status
                            run=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                                "import {check} from './api.ts'; console.log(JSON.stringify(await check()));"],
                                cwd=self.repo,text=True,capture_output=True,timeout=15,check=True)
                            self.assertEqual(json.loads(run.stdout),expected_value,run.stdout+run.stderr)
                    if clock<=expected or response<=expected:
                        self.assertTrue(any(p.get('dependency')=='control' for p in result['capability_identity_proofs']),result)
            process.write_text(PROCESS.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n\n## 起点'),encoding='utf-8')
            for code in ('export function check(){return Date.now()>0;}',prefix+'if(reply.ok)return true;return false;}'):
                (self.repo/'api.ts').write_text(code,encoding='utf-8')
                binding=json.loads(bp.read_text(encoding='utf-8'));binding['capabilities']={'network:'+url:'作用.監査'}
                bp.write_text(json.dumps(binding),encoding='utf-8')
                result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                self.assertIn('capability.closed-set',result['refuted_obligation_ids'],result)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=5)
            process.write_text(PROCESS,encoding='utf-8')

    def test_conservative_scope_closure_preserves_independent_exact_input_witnesses(self):
        for record, modular in ((False, False), (True, False), (True, True)):
            with self.subTest(record=record, modular=modular):
                self.assert_conservative_scope_closure(record,modular)

    def assert_conservative_scope_closure(self,record,modular):
        # A single real subject takes two independent input paths, using
        # actual clock data or RNG control to make a real peer request.
        # Exact legal input rows prove use; the ordinary-input overapprox
        # closes the possible capability set without fabricating witnesses.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        from queue import Queue
        received=Queue()
        class Peer(BaseHTTPRequestHandler):
            def do_POST(self):
                body=self.rfile.read(int(self.headers['Content-Length']))
                received.put((self.path,body))
                self.send_response(200);self.end_headers()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Peer)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        process=self.root/'Process.md';pi=self.root/'PI.md';bp=self.root/'binding.json';api=self.repo/'api.ts'
        url='http://127.0.0.1:'+str(server.server_port)
        source=PROCESS.replace('## 作用能力','| 観測.時刻 | システム時計 | 整数 |\n| 観測.乱数 | システム乱数 | 実数 |\n\n## 作用能力')
        source=source.replace('## 起点','| 作用.監査 | 監査通知先 | 文字列 |\n| 作用.通知 | 利用者通知先 | 文字列 |\n\n## 起点')
        mapping={'clock:Date.now':'観測.時刻','random:Math.random':'観測.乱数',
                 'network:'+url+'/audit':'作用.監査','network:'+url+'/notify':'作用.通知'}
        clock='capability.観測.時刻';random='capability.観測.乱数';audit='capability.作用.監査';notify='capability.作用.通知'
        correct=("export function check(a:boolean){if(a){fetch("+json.dumps(url+'/audit')+
                 ",{method:'POST',body:String(Date.now())});return {result:true};}"+
                 "const body=Math.random()<0.5?'yes':'no';fetch("+json.dumps(url+'/notify')+
                 ",{method:'POST',body});return {result:false};}")
        parameters=['入力.値']
        if record:
            # The same PI, actual peer, and capability inventory. Compose
            # unknown ordinary-data projections and own-key presence without
            # pretending that the finite legal PI tuples close all runtime paths.
            correct=correct.replace('check(a:boolean){',
                'check(r:{payload:{enabled:boolean}}){if(!Object.hasOwn(r.payload,"enabled"))return {result:false};const a=r.payload.enabled;')
            parameters=[{'payload':{'enabled':'入力.値'}}]
        helper=self.repo/'module-helper.ts';config=self.repo/'tsconfig.json'
        def write_subject(code):
            if modular:
                helper.write_text(code.replace('export function check(', 'export function decide(',1),encoding='utf-8')
                api.write_text("import {decide} from './module-helper.ts';\n"
                    'export function check(r:{payload:{enabled:boolean}}){return decide(r);}',encoding='utf-8')
            else:
                api.write_text(code,encoding='utf-8')
        try:
            process.write_text(source,encoding='utf-8')
            pi.write_text(PI.replace('| check | 受付 | 判定 |',
                '| check | 受付 | 判定 |\n| reply | 提供 | — |'),encoding='utf-8')
            self.observe(correct)
            binding=json.loads(bp.read_bytes())
            binding.update(capabilities=mapping,interface_symbols={'check':'reply'},
                           return_record_fields={'check':{'result':'出力.結果'}},
                           input_parameter_fields={'check':{'operation':'check','fields':parameters}})
            if modular:
                binding['source_globs'].append('module-helper.ts')
                config.write_text(json.dumps({'compilerOptions':{'target':'ES2022','module':'NodeNext',
                    'moduleResolution':'NodeNext','strict':True,'allowImportingTsExtensions':True,
                    'noEmit':True,'types':[]},'files':['api.ts','module-helper.ts']}),encoding='utf-8')
                write_subject(correct)
            bp.write_text(json.dumps(binding),encoding='utf-8')
            repository={'name':'app','path':str(self.repo),'production_paths':list(binding['source_globs'])}
            work={'repositories':[repository]}
            def gate():
                return inspector.inspect_work(self.root/'Work.json',work,self.repo,bp,
                    repository=repository,technologies={'TypeScript'},
                    sources={'process':str(process),'pis':[str(pi)]})[0]
            # Generate the actual canonical obligation inventory, not a
            # test-authored list of coverage IDs. The TCE is a synthetic
            # acceptance specification; its behavior verdict remains separate.
            import cat_implementation_obligations as obligations
            tce=self.root/'capability-acceptance.tce.md'
            tce.write_text("""---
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
| demo.audit | 判定 | `入力.値` | 1 | `出力.結果 = 真; 作用.監査 = result_where("string", "r", local.r != "", "0")` |
| demo.notify | 判定 | `否定(入力.値)` | 1 | `出力.結果 = 偽; 作用.通知 = result_where("string", "r", local.r != "", "yes")` |
""",encoding='utf-8')
            skeleton=obligations.generate(process,pi,[tce],technologies=['TypeScript'])
            def verdicts(report):
                return {i['id']:i['status'] for i in obligations.aggregate(
                    skeleton,technology_results=[report])['items'] if i['category']=='capability'}
            result=gate()
            self.assertEqual(set(verdicts(result).values()),{'passed'},result)
            self.assertEqual(set(result['covered_obligation_ids'])-{ 'interface.reply'},
                {clock,random,audit,notify,'capability.closed-set'},result)
            self.assertEqual(result['capability_analysis']['proof_method'],'conservative-ordinary-paths/v1',result)
            self.assertTrue(all('input_values' in p for p in result['capability_identity_proofs']),result)
            root=next(row for row in result['source_discovery']['possible_callable_flows']
                      if row['module']=='api.ts' and row['symbol']=='check')
            self.assertEqual(root['path_count'],4 if record else 3,result)
            if modular:
                self.assertTrue(all(p['symbol']=='check' and p['site']['path']=='module-helper.ts'
                                    for p in result['capability_identity_proofs']),result)
                self.assertEqual(set(result['capability_analysis']['analyzed_source_files']),
                                 {'api.ts','module-helper.ts'})
            call=("[check({payload:{enabled:true}}),check({payload:{enabled:false}})]" if record
                  else "[check(true),check(false)]")
            actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                "import {check} from './api.ts'; console.log(JSON.stringify("+call+"));"],
                cwd=self.repo,text=True,capture_output=True,timeout=20,check=True)
            self.assertEqual(json.loads(actual.stdout),[{'result':True},{'result':False}])
            deliveries=dict(received.get(timeout=5) for _ in range(2))
            self.assertEqual(set(deliveries),{'/audit','/notify'})
            self.assertTrue(deliveries['/audit'].isdigit(),deliveries)
            self.assertIn(deliveries['/notify'],(b'yes',b'no'))
            # A third technically possible input path is not excluded by
            # two legal PI values. The overapprox may prevent closure but
            # must not falsely refute a concrete obligation.
            extra=correct.replace('if(a){','if(a===true){').replace(
                "const body=Math.random()", "if(a!==false){fetch("+json.dumps(url+'/undeclared')+");return {result:false};}const body=Math.random()")
            write_subject(extra)
            r=gate()
            self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
            self.assertFalse(r['refuted_obligation_ids'],r)
            self.assertTrue({clock,random,audit,notify}<=set(r['covered_obligation_ids']),r)
            self.assertEqual(verdicts(r),{clock:'passed',random:'passed',audit:'passed',
                                         notify:'passed','capability.closed-set':'inconclusive'})
            # Incomplete analysis is not a complete upper bound.
            write_subject(correct.replace('if(a){','if(a){Math.abs(-1);'))
            self.assertNotIn('capability.closed-set',gate()['covered_obligation_ids'])
            # Removing the exact legal-input binding removes the individual
            # witnesses, not the conservative closure proof.
            write_subject(correct)
            binding.pop('input_parameter_fields');bp.write_text(json.dumps(binding),encoding='utf-8')
            r=gate()
            self.assertEqual(r['covered_obligation_ids'],['capability.closed-set'],r)
            self.assertFalse(r['capability_identity_proofs'],r)
            self.assertEqual(verdicts(r),{clock:'inconclusive',random:'inconclusive',
                audit:'inconclusive',notify:'inconclusive','capability.closed-set':'passed'})
        finally:
            (self.root/'capability-acceptance.tce.md').unlink(missing_ok=True)
            if modular:
                for path in (helper,config):path.unlink(missing_ok=True)
            server.shutdown();server.server_close();thread.join(timeout=5)
            process.write_text(PROCESS,encoding='utf-8')
            pi.write_text(PI,encoding='utf-8')

    def test_conservative_control_ignores_only_proven_inert_observations(self):
        # Unknown ordinary input makes the exact single-path analysis
        # incomplete. The all-path proof must distinguish control that
        # actually changes the returned value or request from a redundant
        # observation. Neither guessed input values nor possible paths are
        # evidence of an individual use.
        closed = 'capability.closed-set'
        cases = [
            ('export function check(a:boolean){if(a){return Math.random()<0.5?true:true;}return false;}', True),
            ('export function check(a:boolean){if(a){return Math.random()<0.5?true:false;}return false;}', False),
            ('export function check(a:boolean){if(a){return Math.random()<0.5?a:false;}return false;}', False),
            ('export function check(a:boolean){if(a){return Date.now()<0?{x:true,y:false}:{y:false,x:true};}return {x:false,y:false};}', True),
            ('export function check(a:boolean){if(a){if(Date.now()<0)return true;return true;}return Math.random()<0.5?true:false;}', False),
            ('export function check(a:boolean){if(a){if(Math.random()<0.5)throw Error();return true;}return false;}', False),
            # An unknown ordinary record projection is not a concrete
            # witness. A possibly exceptional projection after an external
            # decision must not be erased merely because normal returns agree.
            ('export function check(r:{payload:{enabled:boolean}}){if(r.payload.enabled){return true;}return false;}', True),
            ('export function check(r:{payload:{enabled:boolean}}){if(Date.now()<0){const x=r.payload.enabled;return true;}return true;}', False),
            ('export function check(r:{payload:{enabled:boolean}}){if(Object.hasOwn(r.payload,"enabled"))return Math.random()<0.5?true:false;return false;}', False),
            # The same arithmetic/comparison expressions used by the exact
            # legal-input interpreter must compose in the conservative
            # capability upper bound. Unknown values are never witnesses.
            ('function twice(x:number){return x*2;} export function check(r:{x:number}){if(twice(r.x+1)<=-2)return true;return false;}', True),
            ('export function check(a:number){if((-a+1)%2>=-1 && (a*2)/2>-3)return true;return false;}', True),
            ('export function check(a:string){return a<"b"?true:false;}', True),
            ('export function check(a:number){if(a+1>0)return Date.now()>0;return false;}', False),
            ('export function check(a:number){if(Date.now()<0){const x=a+1;return true;}return true;}', False),
            ('export function check(a:any){return a+1>0;}', False),
            ('export function check(a:number){return a+Date.now()>0;}', False),
            ('export function check(a:number){if(a>0){fetch("https://example.org/extra");}return false;}', False),
        ]
        for code, expected in cases:
            with self.subTest(code=code):
                result = self.observe(code)
                self.assertEqual(closed in result['covered_obligation_ids'], expected, result)
                self.assertFalse(result['refuted_obligation_ids'], result)
                self.assertFalse(result['capability_identity_proofs'], result)

    def test_conservative_inert_control_preserves_actual_request_differences(self):
        # Request identity includes order, method and encoded body, not
        # merely the declared destination. Incomplete or observed bodies
        # cannot establish inertness.
        process=self.root/'Process.md';bp=self.root/'binding.json'
        url='http://127.0.0.1:12345/audit'
        source=PROCESS.replace('## 起点','| 作用.監査 | 監査通知先 | 文字列 |\n\n## 起点')
        send=lambda body: "fetch("+json.dumps(url)+",{method:'POST',body:"+body+"});"
        first=send("'one'");second=send("'two'")
        cases=[
            (first,first,True),
            (first,second,False),
            (first+second,second+first,False),
            (send("String(Date.now())"),send("String(Date.now())"),False),
            (first,first.replace("'POST'","'PUT'"),False),
            (first,first+"fetch('http://127.0.0.1:12345/other');",False),
        ]
        try:
            process.write_text(source,encoding='utf-8')
            for yes,no,expected in cases:
                with self.subTest(yes=yes,no=no):
                    code=("export function check(a:boolean){if(a){if(Math.random()<0.5){"+
                          yes+"}else{"+no+"}return true;}return false;}")
                    self.observe(code)
                    binding=json.loads(bp.read_bytes())
                    binding['capabilities']={'network:'+url:'作用.監査'}
                    bp.write_text(json.dumps(binding),encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    self.assertEqual('capability.closed-set' in result['covered_obligation_ids'],expected,result)
                    self.assertFalse(result['refuted_obligation_ids'],result)
                    self.assertFalse(result['capability_identity_proofs'],result)
        finally:
            process.write_text(PROCESS,encoding='utf-8')

    def test_actual_network_argument_and_response_value_flow(self):
        process=self.root/'Process.md';bp=self.root/'binding.json'
        source=PROCESS.replace('## 作用能力','| 観測.時刻 | システム時計 | 整数 |\n| 観測.乱数 | システム乱数 | 実数 |\n| 観測.応答 | 外部応答 | 真偽 |\n\n## 作用能力')
        source=source.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n\n## 起点')
        url='https://example.org/audit'
        clock={'clock:Date.now':'観測.時刻'}
        random={'random:Math.random':'観測.乱数'}
        response={'network-response:'+url:'観測.応答'}
        audit={'network:'+url:'作用.監査'}
        c={'capability.観測.時刻'};r={'capability.観測.乱数'};o={'capability.観測.応答'}
        a={'capability.作用.監査'};closed={'capability.closed-set'}
        # Every comparison uses actual standard-library symbols. The same
        # invocation and abstract member values feed both responsibilities.
        cases=[
            ("export function check(){fetch('https://example.org/audit',{method:'POST',body:'ok'});return true;}",a),
            ("function send(v:string){fetch('https://example.org/audit',{method:'POST',body:v});} export function check(){send(String(Date.now()));return true;}",a|c),
            ("export function check(){const body=Math.random()<0.5?'a':'b';fetch('https://example.org/audit',{method:'POST',body});return true;}",a|r),
            ("export function check(){const body=Math.random()<0.5?'a':'a';fetch('https://example.org/audit',{method:'POST',body});return true;}",a),
            ("export function check(){fetch('https://example.org/audit',{method:'GET',body:'x'});return true;}",set()),
            ("export function check(){const options={method:'POST',body:'ok',redirect:'follow' as const};fetch('https://example.org/audit',options);return true;}",set()),
            ("export async function check(){const reply=await fetch('https://example.org/audit');return await reply.json();}",a|o),
            ("export const check=async()=>{const reply=await fetch('https://example.org/audit');return reply.ok;};",a|o),
            ("export async function check(){const reply=await fetch('https://example.org/audit');const unused=await reply.text();return true;}",a),
            ("export function check(){return fetch('https://example.org/audit');}",a),
        ]
        try:
            process.write_text(source,encoding='utf-8')
            for code,expected in cases:
                with self.subTest(code=code):
                    self.observe(code)
                    binding=json.loads(bp.read_text(encoding='utf-8'))
                    binding['capabilities']={**clock,**random,**response,**audit};bp.write_text(json.dumps(binding),encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    actual=set(result['covered_obligation_ids'])
                    self.assertEqual(actual-closed,expected,result)
                    self.assertFalse(result['refuted_obligation_ids'],result)
                    if 'async' in code or 'return fetch' in code:
                        self.assertNotIn('capability.closed-set',actual,result)
                    if c<=expected:
                        self.assertTrue(any(p.get('dependency')=='action-data' for p in result['capability_identity_proofs']),result)
                    if o<=expected:
                        self.assertTrue(any(p.get('identity')=='network-response:'+url for p in result['capability_identity_proofs']),result)
            # With no observation declared, actual data and control usage
            # both contradict closure despite having the same valid target.
            process.write_text(PROCESS.replace('## 起点','| 作用.監査 | 監査通知先 | 真偽 |\n\n## 起点'),encoding='utf-8')
            for code in (cases[1][0],cases[2][0],cases[6][0]):
                with self.subTest(code=code):
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    binding=json.loads(bp.read_text(encoding='utf-8'));binding['capabilities']=audit
                    bp.write_text(json.dumps(binding),encoding='utf-8')
                    result=inspector.inspect(self.repo,bp,process,self.root/'PI.md')
                    self.assertEqual(result['refuted_obligation_ids'],['capability.closed-set'],result)
        finally:process.write_text(PROCESS,encoding='utf-8')

    def test_partitioned_return_records_share_capability_value_flow(self):
        process=self.root/'Process.md';pi=self.root/'PI.md';bp=self.root/'binding.json'
        source=PROCESS.replace('## 作用能力','| 観測.乱数 | システム乱数 | 実数 |\n\n## 作用能力')
        pi_source=PI.replace('| check | 受付 | 判定 |','| check | 受付 | 判定 |\n| reply | 提供 | — |')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{'random:Math.random':'観測.乱数'},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            process.write_text(source,encoding='utf-8');pi.write_text(pi_source,encoding='utf-8')
            for code,expected,mismatch,branch in [
                ('export function check(){return Math.random()<0.5?{result:true}:{result:false};}',True,None,None),
                ('function packet(x:boolean){return {result:x};} export function check(){if(Math.random()<0.5)return packet(true);return packet(false);}',True,None,None),
                ('export function check(){return Math.random()<0.5?{result:true,extra:1}:{result:false};}',False,'extra-field',True),
                ('export function check(){return Math.random()<0.5?{result:true}:{};}',False,'missing-field',False),
                ('export function check(){return Math.random()<0.5?{result:true}:{result:"wrong"};}',False,'out-of-domain',False),
                ('export function check(){return Math.random()<0.5?{result:true}:false;}',False,None,None),
            ]:
                with self.subTest(code=code):
                    (self.repo/'api.ts').write_text(code,encoding='utf-8');bp.write_text(json.dumps(binding),encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,process,pi)
                    self.assertEqual('interface.reply' in r['covered_obligation_ids'],expected,r)
                    self.assertEqual(r['refuted_obligation_ids'],['interface.reply'] if mismatch else [],r)
                    if expected:
                        self.assertEqual({p['control_branch'] for p in r['interface_record_proofs']},{True,False},r)
                        self.assertIn('capability.観測.乱数',r['covered_obligation_ids'],r)
                    if mismatch:
                        proof,=[v['proof'] for v in r['violations'] if v['kind']=='interface']
                        self.assertEqual((proof['mismatch'],proof['control_branch']),(mismatch,branch),r)
            binding['input_parameter_fields']={'check':{'operation':'check','fields':['入力.値']}}
            bp.write_text(json.dumps(binding),encoding='utf-8')
            (self.repo/'api.ts').write_text('export function check(a:boolean){return Math.random()<0.5?{result:a}:{result:!a};}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,process,pi)
            self.assertIn('interface.reply',r['covered_obligation_ids'],r)
            self.assertEqual({(tuple(p['input_values']),p['control_branch']) for p in r['interface_record_proofs']},
                             {((a,),b) for a in (True,False) for b in (True,False)},r)
            (self.repo/'api.ts').write_text('export function check(a:boolean){return Math.random()<0.5?{result:a}:false;}',encoding='utf-8')
            r=inspector.inspect(self.repo,bp,process,pi)
            self.assertNotIn('interface.reply',r['covered_obligation_ids'],r)
            self.assertNotIn('interface-set.closed',r['covered_obligation_ids'],r)
        finally:
            process.write_text(PROCESS,encoding='utf-8');pi.write_text(PI,encoding='utf-8')

    def test_data_functions(self):
        for code in [
            'export function check<T>(items:readonly T[],i:number):T[]{const copy=[...items];if(!Number.isInteger(i)||i<0||i+1>=copy.length)return copy;[copy[i],copy[i+1]]=[copy[i+1]!,copy[i]!];return copy;}',
            "export function check(a:{title:string},b:{title:string}):number{return a.title.localeCompare(b.title,'ja');}",
            "import type {RecordData} from './record.js';\nexport function check(id:string, rows:readonly RecordData[]):string {const r=rows.find(x=>x.id===id);return Boolean(r)?r!.name:'';}",
        ]:
            with self.subTest(code=code):
                r=self.observe(code); self.assertIn('capability.closed-set',r['covered_obligation_ids'],r)
                self.assertEqual(r['capability_analysis']['compiler']['version'],self.version)
                if 'RecordData' in code:self.assertIn('record.ts',r['capability_analysis']['source_sha256'])

    def test_compiler_locations_are_candidates_not_pi_proof(self):
        r=self.observe('export function check(a:boolean){return a;}\nexport function helper(a:boolean){return !a;}',mapping={})
        self.assertEqual(r['covered_obligation_ids'],['capability.closed-set'],r)
        self.assertEqual(r['capability_analysis']['export_candidates'],[
            {'symbol':'check','path':'api.ts','line':1,'column':17},
            {'symbol':'helper','path':'api.ts','line':2,'column':17}])
        self.assertEqual(r['capability_analysis']['analyzed_source_files'],['api.ts'])

    def test_hashed_type_dependency_is_not_necessarily_analyzed_runtime(self):
        dependency=self.repo/'record.ts'
        old=dependency.read_bytes()
        try:
            dependency.write_text('export interface RecordData { id:string; name:string }\nexport function extra(){return Date.now();}',encoding='utf-8')
            code="import type {RecordData} from './record.js';\nexport function check(a:RecordData){return a.id;}"
            r=self.observe(code)
            proof=r['capability_analysis']
            self.assertEqual(r['covered_obligation_ids'],['capability.closed-set'],r)
            self.assertIn('record.ts',proof['source_sha256'])
            self.assertEqual(proof['analyzed_source_files'],['api.ts'])
            repo={'name':'app','path':str(self.repo),'production_paths':['api.ts','record.ts']}
            work={'repositories':[repo]}
            def gate():
                return inspector.inspect_work(self.root/'Work.json',work,self.repo,self.root/'binding.json',
                    repository=repo,technologies={'TypeScript'},
                    sources={'process':str(self.root/'Process.md'),'pis':[str(self.root/'PI.md')]})[0]
            result=gate()
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['covered_obligation_ids'],[])
            self.assertEqual(result['capability_analysis']['status'],'passed')
            dependency.write_text('export interface RecordData { id:string; name:string }',encoding='utf-8')
            result=gate()
            self.assertEqual(result['covered_obligation_ids'],['capability.closed-set'],result)
            self.assertEqual(result['capability_analysis']['analyzed_source_files'],['api.ts','record.ts'])
        finally:
            dependency.write_bytes(old)

    def test_unsupported_or_external(self):
        for code in [
            'export function check(a:number[]){a[0]=1;return a;}',
            'export function check(a:number[]){const b=a;[b[0]]=[1];return b;}',
            'export function check(a:{get():number}){return a.get();}',
            'export function check(a:any){return a.value;}',
            'export function check(a:{value:any}){return a.value;}',
            'export function check(a:any){return Object.hasOwn(a,"value");}',
            'export function check(a:{get value():number}){return a.value;}',
            'export function check(a:string){return a.localeCompare(a);}',
            'export function check(a:boolean){return globalThis.Boolean(a);}',
            'export function check(a:boolean):boolean{return check(a);}',
            "import './record.js';\nexport function check(a:boolean){return a;}",
        ]:
            with self.subTest(code=code):
                r=self.observe(code);self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
    def test_complete_module_scope_reuses_same_value_flow(self):
        # Splitting an implementation into local modules must not change
        # its PI correspondence or require calling a helper a public PI.
        # The closure bound still inspects EVERY selected runtime export.
        process=self.root/'Process.md';pi=self.root/'PI.md';bp=self.root/'binding.json'
        api=self.repo/'api.ts';helper=self.repo/'module-helper.ts'
        config=self.repo/'tsconfig.json'
        repository={'name':'app','path':str(self.repo),'production_paths':['api.ts','module-helper.ts']}
        work={'repositories':[repository]}
        try:
            self.observe('export function check(a:boolean){return {result:a};}')
            config.write_text(json.dumps({'compilerOptions':{'target':'ES2022','module':'NodeNext',
                'moduleResolution':'NodeNext','strict':True,'allowImportingTsExtensions':True,'noEmit':True,
                'types':[]},'files':['api.ts','module-helper.ts']}),encoding='utf-8')
            pi.write_text(PI.replace('| check | 受付 | 判定 |',
                '| check | 受付 | 判定 |\n| reply | 提供 | — |'),encoding='utf-8')
            binding=json.loads(bp.read_bytes())
            binding.update(source_globs=['api.ts','module-helper.ts'],public_entrypoints=['api.ts'],
                interface_symbols={'check':'reply'},return_record_fields={'check':{'result':'出力.結果'}},
                input_parameter_fields={'check':{'operation':'check','fields':['入力.値']}})
            bp.write_text(json.dumps(binding),encoding='utf-8')
            def gate():
                return inspector.inspect_work(self.root/'Work.json',work,self.repo,bp,
                    repository=repository,technologies={'TypeScript'},
                    sources={'process':str(process),'pis':[str(pi)]})[0]
            for imported,expression in (
                    ("import {decide as evaluate} from './module-helper.ts';","evaluate(a)"),
                    ("import * as helper from './module-helper.ts';","helper.decide(a)")):
                with self.subTest(imported=imported):
                    api.write_text(imported+'\nexport function check(a:boolean){return {result:'+expression+'};}',encoding='utf-8')
                    for code in ('export function decide(a:boolean){return a;}',
                                 'export const decide=(a:boolean)=>a===true;'):
                        helper.write_text(code,encoding='utf-8')
                        result=gate()
                        self.assertEqual(set(result['covered_obligation_ids']),
                                         {'interface.reply','capability.closed-set'},result)
                        self.assertFalse(result['refuted_obligation_ids'],result)
                        self.assertEqual({p['input_values'][0] for p in result['interface_record_proofs']},{False,True})
                        actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                            "import {check} from './api.ts'; console.log(JSON.stringify([check(false),check(true)]));"],
                            cwd=self.repo,capture_output=True,text=True,timeout=20,check=True)
                        self.assertEqual(json.loads(actual.stdout),[{'result':False},{'result':True}])
                    # Same mapped operation, actual observation via an imported
                    # helper. A helper export is not itself another PI.
                    helper.write_text('export function decide(a:boolean){return a?Date.now()>0:false;}',encoding='utf-8')
                    result=gate()
                    self.assertEqual(result['refuted_obligation_ids'],['capability.closed-set'],result)
                    proof=next(v['proof'] for v in result['violations'] if v['kind']=='observation')
                    self.assertEqual(proof['symbol'],'check')
                    self.assertEqual(proof['site']['path'],'module-helper.ts')
                    # Unmapped exports are not positive witnesses or violations;
                    # nevertheless they cannot disappear from the upper bound.
                    helper.write_text('export function decide(a:boolean){return a;} export function extra(){return Date.now();}',encoding='utf-8')
                    result=gate()
                    self.assertIn('interface.reply',result['covered_obligation_ids'],result)
                    self.assertNotIn('capability.closed-set',result['covered_obligation_ids'],result)
                    self.assertFalse(result['refuted_obligation_ids'],result)
                    # Module initialization must not be ignored.
                    helper.write_text('Date.now(); export function decide(a:boolean){return a;}',encoding='utf-8')
                    self.assertFalse(gate()['covered_obligation_ids'])
            # A barrel re-export resolves the actual callable in the helper.
            # Its duplicate language export is not a second declared PI.
            helper.write_text('export function check(a:boolean){return {result:a};}',encoding='utf-8')
            api.write_text("export {check} from './module-helper.ts';",encoding='utf-8')
            result=gate()
            self.assertEqual(set(result['covered_obligation_ids']),
                             {'interface.reply','capability.closed-set'},result)
            connection,=result['raw_callable_connections']
            self.assertEqual(connection['module'],'api.ts')
            self.assertTrue(connection['function_id'].startswith('module-helper.ts:'))
            self.assertEqual({p['input_values'][0] for p in result['interface_record_proofs']},{False,True})
            actual=subprocess.run(['node','--experimental-strip-types','--input-type=module','-e',
                "import {check} from './api.ts'; console.log(JSON.stringify([check(false),check(true)]));"],
                cwd=self.repo,capture_output=True,text=True,timeout=20,check=True)
            self.assertEqual(json.loads(actual.stdout),[{'result':False},{'result':True}])
            binding['public_entrypoints'].append('module-helper.ts')
            bp.write_text(json.dumps(binding),encoding='utf-8')
            ambiguous=gate()
            self.assertNotIn('interface.reply',ambiguous['covered_obligation_ids'],ambiguous)
            self.assertFalse(ambiguous.get('raw_callable_connections',[]),ambiguous)
            self.assertFalse(ambiguous['refuted_obligation_ids'],ambiguous)
            binding['public_entrypoints']=['api.ts']
            # A hashed but uninspected dependency is not closed Work scope.
            binding['source_globs']=['api.ts'];bp.write_text(json.dumps(binding),encoding='utf-8')
            self.assertFalse(gate()['covered_obligation_ids'])
        finally:
            for path in (helper,config):path.unlink(missing_ok=True)
            pi.write_text(PI,encoding='utf-8')

    def test_actual_resolution_distinguishes_local_helper_and_standard_clock(self):
        pure='function fetch(a:boolean):boolean{return a;}\nexport function check(a:boolean){return fetch(a);}'
        r=self.observe(pure)
        self.assertEqual(r['covered_obligation_ids'],['capability.closed-set'],r)
        data=r['source_discovery']
        self.assertEqual([e['symbol'] for e in data['exports']],['check'])
        self.assertEqual(data['exports'][0]['signatures'][0]['parameters'][0]['type'],'boolean')
        self.assertEqual(data['exports'][0]['signatures'][0]['returns'],'boolean')
        call=next(c for c in data['calls'] if c['callee']=='fetch')
        self.assertEqual(call['resolution'],'direct-local-function')
        self.assertNotIn('capability_candidate',call)
        self.assertEqual(call['direct_path_roots'],['api.ts#check'])
        effect='function helper(a:boolean):boolean{return a?true:Date.now()>0;}\nexport function check(a:boolean){return helper(a);}'
        r=self.observe(effect)
        self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
        data=r['source_discovery']
        clock=next(c for c in data['calls'] if c.get('capability_candidate')=='clock')
        self.assertEqual(clock['origin'],'standard-library')
        self.assertEqual(clock['direct_path_roots'],['api.ts#check'])
        self.assertTrue(clock['declaration']['path'].startswith('typescript/lib/'))
        self.assertEqual(data['status'],'candidate')

    def test_returned_observation_identity_and_helper_alias(self):
        for code, expected in [
            ('export function check(){return Date.now();}', [('clock', [])]),
            ('function stamp(){return Math.random();} export function check(){const v=stamp();return {value:v};}', [('random', ['value'])]),
            ('function identity(n:number){return n;} export function check(){return identity(Date.now());}', [('clock', [])]),
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['status'],'blocked',r)
                self.assertEqual(r['covered_obligation_ids'],[])
                proof=next(f for f in r['source_discovery']['direct_return_flows'] if f['symbol']=='check')
                self.assertEqual([(o['capability'],o['return_path']) for o in proof['observations']],expected)
                self.assertTrue(all(o['site']['path']=='api.ts' for o in proof['observations']))
                self.assertEqual(r['violations'][0]['kind'],'observation')
                self.assertEqual(r['violations'][0]['semantic_ref'],'check')

    def test_returned_observation_does_not_promote_candidates_or_dead_data(self):
        cases=[
            ('export function check(){const unused=Date.now();return true;}', 'passed'),
            ('function unused(){return Date.now();} export function check(){return true;}', 'passed'),
            ('export function check(){return false?Date.now():0;}', 'passed'),
            ('export function check(){return Date.now()-Date.now();}', 'inconclusive'),
            ('function random(){return 1;} export function check(){return random();}', 'passed'),
            ('export function check(){return true;}', 'passed'),
        ]
        for code, status in cases:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['status'],status,r)
                self.assertFalse(any(x['kind']=='observation' for x in r['violations']),r)
        r=self.observe('export function check(){return Date.now();}',mapping={})
        self.assertEqual(r['status'],'inconclusive',r)
        self.assertEqual(r['violations'],[])
        # A name alone cannot identify the callable when two modules export it.
        other=self.repo/'other.ts';other.write_text('export function check(){return 1;}',encoding='utf-8')
        binding=self.root/'binding.json';raw=json.loads(binding.read_bytes())
        raw['interface_symbols']={'check':'check'}
        raw['source_globs']=['api.ts','other.ts'];raw['public_entrypoints']=raw['source_globs']
        binding.write_text(json.dumps(raw),encoding='utf-8')
        try:
            r=inspector.inspect(self.repo,binding,self.root/'Process.md',self.root/'PI.md')
            self.assertEqual(r['status'],'inconclusive',r)
            self.assertEqual(r['violations'],[])
        finally:
            other.unlink()
            raw['source_globs']=['api.ts'];raw['public_entrypoints']=['api.ts']
            binding.write_text(json.dumps(raw),encoding='utf-8')
        # An opt-in pure-data binding is required: general discovery remains a candidate.
        binding=self.root/'binding.json';raw=json.loads(binding.read_bytes())
        raw['interface_symbols']={'check':'check'};raw.pop('capability_analysis');binding.write_text(json.dumps(raw),encoding='utf-8')
        r=inspector.inspect(self.repo,binding,self.root/'Process.md',self.root/'PI.md')
        self.assertEqual(r['status'],'inconclusive',r)
        self.assertEqual(r['violations'],[])

    def test_observation_flow_through_direct_const_callables(self):
        for code, expected in [
            ('export const check=()=>Date.now();', 'clock'),
            ('export const check=function(){return Math.random();};', 'random'),
            ('const stamp=()=>Date.now(); export function check(){return stamp();}', 'clock'),
            ('const id=(n:number)=>n; export const check=()=>({value:id(Math.random())});', 'random'),
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['status'],'blocked',r)
                self.assertEqual(r['covered_obligation_ids'],[])
                self.assertEqual([(v['kind'],v['item']) for v in r['violations']],[('observation',expected)])

    def test_direct_external_network_invocation_is_capability_use(self):
        for code in [
            "export function check(){fetch('https://example.org/api');return true;}",
            "function send(){void fetch('https://example.org/api');} export function check(){send();return true;}",
            "const send=()=>fetch('https://example.org/api');export const check=()=>{const unused=send();return true;};",
            "export const check=()=>{const unused=fetch('https://example.org/api');return true;};",
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['status'],'blocked',r)
                self.assertEqual(r['covered_obligation_ids'],[])
                self.assertEqual([(v['kind'],v['item']) for v in r['violations']],[('action','network')])
                self.assertEqual(r['violations'][0]['semantic_ref'],'check')
                self.assertEqual(r['violations'][0]['proof']['target'],'https://example.org/api')
                self.assertEqual(r['violations'][0]['proof']['site']['path'],'api.ts')

    def test_direct_flow_does_not_infer_unknown_or_unreachable_usage(self):
        for code in [
            "const unused=()=>Date.now(); export const check=()=>true;",
            "const unused=()=>fetch('https://example.org/api'); export const check=()=>true;",
            "export function check(){if(false)fetch('https://example.org/api');return true;}",
            "export function check(url:string){fetch(url);return true;}",
            "export function check(){fetch('not-an-absolute-url');return true;}",
            "function fetch(url:string){return url;} export function check(){return fetch('https://example.org/api');}",
            "let stamp=()=>Date.now();export const check=()=>stamp();",
            "const stamp=()=>Date.now();export const check=()=>{stamp();return true;};",
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertFalse(any(v['kind'] in ('action','observation') for v in r['violations']),r)
        # A resolved async root's actual returned value depends on the clock.
        # The unresolved rejection path prevents a positive closure proof,
        # but does not erase this concrete counterexample.
        r=self.observe("export const check=async()=>Date.now();")
        self.assertEqual(r['status'],'blocked',r)
        self.assertIn('capability.closed-set',r['refuted_obligation_ids'],r)
        self.assertTrue(any(v['kind']=='observation' for v in r['violations']),r)
        # No implicit mapping: an unbound exported helper does not establish an actual Process operation.
        r=self.observe("export function check(){fetch('https://example.org/api');return true;}",mapping={})
        self.assertFalse(r['violations'],r)
        self.assertEqual(r['status'],'inconclusive',r)

    def test_composed_value_flow_preserves_record_and_observation_identity(self):
        # A fresh constructed value, helper or alias does not change the
        # identity of a returned observation. Unused data is not a violation.
        for code, expected in [
            ('function wrap(n:number){return {value:n};} export function check(){const packet=wrap(Date.now());return packet.value;}', [('clock', [])]),
            ('export function check(){const packet={ignored:Date.now(),value:Math.random()};return {value:packet.value};}', [('random', ['value'])]),
            ('const wrap=(n:number)=>{const value=n;return {value};};export const check=()=>wrap(Date.now());', [('clock', ['value'])]),
            ('export function check(){const xs=[Date.now(),Math.random()];return xs[1];}', [('random', [])]),
            ('export function check(){const chosen=true;return chosen?Date.now():Math.random();}', [('clock', [])]),
            ('export function check(){const chosen=true;if(chosen){return Date.now();}return Math.random();}', [('clock', [])]),
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['refuted_obligation_ids'],['capability.closed-set'],r)
                proof,=r['source_discovery']['direct_return_flows']
                self.assertEqual([(o['capability'],o['return_path']) for o in proof['observations']],expected)
        for code in (
            'export function check(){const packet={unused:Date.now(),value:true};return packet.value;}',
            'export function check(a:boolean){return a?Date.now():0;}',
            'export function check(a:{value:number}){return a.value;}',
            'export function check(){const packet={value:Date.now()};return packet.toString();}',
            'export function check(){const flag=false;if(flag){return Date.now();}return 0;}',
        ):
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertFalse(r['refuted_obligation_ids'],r)

    def test_composed_literal_destination_is_not_an_unresolved_network_target(self):
        for code, expected in [
            ('function send(url:string){void fetch(url);} export function check(){const target="https://example.org/api";send(target);return true;}', True),
            ('export function check(){const target={url:"https://example.org/api"};fetch(target.url);return true;}', True),
            ('function send(url:string){void fetch(url);} export function check(url:string){send(url);return true;}', False),
            ('export function check(){const enabled=false;if(enabled){fetch("https://example.org/api");}return true;}', False),
        ]:
            with self.subTest(code=code):
                r=self.observe(code)
                self.assertEqual(r['refuted_obligation_ids'],['capability.closed-set'] if expected else [],r)
                if expected:
                    proof,=r['violations']
                    self.assertEqual(proof['proof']['target'],'https://example.org/api')

    def test_composed_return_record_refutes_same_pi_fields(self):
        pi=self.root/'PI.md'; bp=self.root/'binding.json'
        source=PI.replace('| check | 受付 | 判定 |', '| check | 受付 | 判定 |\n| reply | 提供 | — |')
        binding={'schema':'cat-typescript-conformance-binding/v1','repository':'app',
                 'source_globs':['api.ts'],'public_entrypoints':['api.ts'],
                 'interface_symbols':{'check':'reply'},'capabilities':{},
                 'capability_analysis':'typed-data-functions/v1',
                 'return_record_fields':{'check':{'result':'出力.結果'}}}
        (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
        try:
            pi.write_text(source,encoding='utf-8'); bp.write_text(json.dumps(binding),encoding='utf-8')
            for code, expected in [
                ('function wrap(a:boolean){const result=a;return {result,debug:true};} export function check(a:boolean){return wrap(a);}', 'extra-field'),
                ('export function check(){const output={};return output;}', 'missing-field'),
                ('function wrap(value:string){return {result:value};} export function check(){return wrap("yes");}', 'out-of-domain'),
                ('export function check(a:boolean){const output={result:a};return output;}', None),
                ('export function check(a:boolean){const output={result:a};return a?output:{result:false,debug:true};}', None),
                ('export function check(){const value={output:{result:null}};return value.output;}', 'null'),
            ]:
                with self.subTest(code=code):
                    (self.repo/'api.ts').write_text(code,encoding='utf-8')
                    r=inspector.inspect(self.repo,bp,self.root/'Process.md',pi)
                    self.assertNotIn('interface.reply',r['covered_obligation_ids'],r)
                    self.assertEqual(r['refuted_obligation_ids'],['interface.reply'] if expected else [],r)
                    if expected:
                        v,=[v for v in r['violations'] if v['kind']=='interface']
                        self.assertEqual(v['proof']['mismatch'],expected,v)
        finally:pi.write_text(PI,encoding='utf-8')

    def test_discovery_resolves_direct_const_functions_without_claiming_semantic_coverage(self):
        code = '\n'.join([
            'const readClock=()=>Date.now();',
            'const readRandom=function(){return Math.random();};',
            'const unused=()=>Date.now();',
            'let mutable=()=>Date.now();',
            'export const check=(enabled:boolean)=>enabled?readClock():readRandom();',
            'export function other(){return mutable();}',
            'export const direct=()=>Date.now();',
        ])
        r=self.observe(code)
        self.assertEqual(r['covered_obligation_ids'],[],r)
        discovery=r['source_discovery']
        self.assertEqual(discovery['status'],'candidate')
        exports={e['symbol']:e for e in discovery['exports']}
        self.assertIn('function_id',exports['check'])
        self.assertIn('function_id',exports['direct'])
        capabilities={c['site']['line']:c for c in discovery['calls'] if c.get('capability_candidate')}
        for line,roots in [(1,['api.ts#check']),(2,['api.ts#check']),(3,[]),(4,[]),(7,['api.ts#direct'])]:
            with self.subTest(line=line):
                self.assertEqual(capabilities[line]['direct_path_roots'],roots)
        for name,resolution in [('readClock','direct-local-function'),('readRandom','direct-local-function'),('mutable','signature-only')]:
            call=next(c for c in discovery['calls'] if c['callee']==name)
            self.assertEqual(call['resolution'],resolution)
        code,payload=inspector.compiler_source_analysis(self.repo,[self.repo/'api.ts'],discovery_only=True)
        self.assertEqual(code,0)
        self.assertEqual(payload['source_discovery'],discovery)

    def test_discovery_distinguishes_type_exports_and_deterministic_conversion(self):
        code='export type Shape={value:number};\nclass C {}\nexport type {C};\nfunction hidden(a:boolean){return a;}\nexport {hidden as check};\nexport function stamp(value:number){return new Date(value);}'
        r=self.observe(code)
        self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
        data=r['source_discovery']
        self.assertEqual({e['symbol'] for e in data['exports']},{'check','stamp'})
        self.assertFalse(any(c.get('capability_candidate')=='clock' for c in data['calls']))
        self.assertEqual(data['source_files'],['api.ts'])
        self.assertEqual(data['compiler']['version'],self.version)
        # The same extraction is usable with no Confirmed semantics or binding.
        code,payload=inspector.compiler_source_analysis(self.repo,[self.repo/'api.ts'],discovery_only=True)
        self.assertEqual(code,0)
        self.assertEqual(payload['source_discovery'],data)

    def test_selected_inspector_reuses_discovery_without_pure_proof(self):
        r=self.observe('export function check(a:boolean){return a?true:Math.random()>0.5;}')
        binding=self.root/'binding.json'
        raw=json.loads(binding.read_bytes());raw.pop('capability_analysis');binding.write_text(json.dumps(raw))
        r=inspector.inspect(self.repo,binding,self.root/'Process.md',self.root/'PI.md')
        self.assertEqual(r['status'],'inconclusive')
        self.assertEqual(r['covered_obligation_ids'],[])
        self.assertTrue(any(c.get('capability_candidate')=='random' for c in r['source_discovery']['calls']))

    def test_discovery_uses_actual_project_aliases_and_config_identity(self):
        # A project resolution alias is not a new implementation requirement.
        # It must be resolved from the selected actual compiler configuration.
        config=self.repo/'tsconfig.json';base=self.repo/'tsconfig.base.json';clock=self.repo/'clock.ts'
        try:
            base.write_text(json.dumps({'compilerOptions':{'target':'ES2022','module':'ESNext',
                'moduleResolution':'Bundler','strict':True,'baseUrl':'.','paths':{'@clock':['clock.ts']}}}))
            config.write_text(json.dumps({'extends':'./tsconfig.base.json','files':['api.ts','clock.ts']}))
            clock.write_text('export function readClock(){return Date.now();}',encoding='utf-8')
            self.observe('import {readClock} from "@clock"; export function check(a:boolean){return a?true:readClock()>0;}')
            binding=self.root/'binding.json';raw=json.loads(binding.read_bytes())
            raw.update(source_globs=['api.ts','clock.ts'],public_entrypoints=['api.ts','clock.ts'])
            binding.write_text(json.dumps(raw))
            r=inspector.inspect(self.repo,binding,self.root/'Process.md',self.root/'PI.md')
            self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
            discovery=r['source_discovery']
            self.assertEqual(discovery['configuration'],{'kind':'project','path':'tsconfig.json'},r)
            self.assertIn('tsconfig.base.json',discovery['source_sha256'])
            self.assertIn('tsconfig.json',discovery['source_sha256'])
            call=next(c for c in discovery['calls'] if c['callee']=='readClock')
            self.assertEqual(call['origin'],'project-source')
            self.assertEqual(call['declaration']['path'],'clock.ts')
            effect=next(c for c in discovery['calls'] if c.get('capability_candidate')=='clock')
            self.assertIn('api.ts#check',effect['direct_path_roots'])
            code,raw=inspector.compiler_source_analysis(self.repo,[self.repo/'api.ts',clock],discovery_only=True)
            self.assertEqual(code,0)
            self.assertEqual(raw['source_discovery'],discovery)
            # Config changes are actual discovery inputs, not merely comments
            # in an unrelated file. An unresolvable alias cannot yield facts.
            base.write_text(json.dumps({'compilerOptions':{'target':'ES2022','module':'ESNext',
                'moduleResolution':'Bundler','strict':True,'baseUrl':'.'}}))
            r=inspector.inspect(self.repo,binding,self.root/'Process.md',self.root/'PI.md')
            self.assertEqual(r['source_discovery']['status'],'inconclusive',r)
            self.assertEqual(r['covered_obligation_ids'],[])
        finally:
            for file in (config,base,clock): file.unlink(missing_ok=True)

    def test_discovery_resolves_import_namespace_calls_not_object_dispatch(self):
        api=self.repo/'api.ts';helper=self.repo/'namespace-helper.ts'
        try:
            helper.write_text('export function readClock(){return Date.now();}',encoding='utf-8')
            api.write_text("import * as helper from './namespace-helper.js';\n"
                           'export function check(enabled:boolean){return enabled&&helper.readClock()>0;}\n'
                           'const other={readClock(){return Date.now();}};\n'
                           'export function alternate(enabled:boolean){return enabled&&other.readClock()>0;}\n',encoding='utf-8')
            (self.repo/'package-lock.json').write_text(json.dumps({'packages':{'node_modules/typescript':{'version':self.version}}}))
            code,raw=inspector.compiler_source_analysis(self.repo,[api,helper],discovery_only=True)
            self.assertEqual(code,0,raw)
            data=raw['source_discovery'];self.assertEqual(data['status'],'candidate')
            calls={c['site']['line']:c for c in data['calls'] if c['site']['path']=='api.ts' and c['callee']=='readClock'}
            self.assertEqual(calls[2]['resolution'],'direct-local-function')
            self.assertEqual(calls[4]['resolution'],'signature-only')
            clock=next(c for c in data['calls'] if c.get('capability_candidate')=='clock' and c['site']['path']==helper.name)
            self.assertIn('api.ts#check',clock['direct_path_roots'])
            self.assertNotIn('api.ts#alternate',clock['direct_path_roots'])
            unknown=next(c for c in data['calls'] if c.get('capability_candidate')=='clock' and c['site']['path']=='api.ts')
            self.assertEqual(unknown['direct_path_roots'],[])
            self.assertNotIn('covered_obligation_ids',data)
        finally:
            helper.unlink(missing_ok=True)

    def test_lock_mismatch(self):
        r=self.observe('export function check(a:boolean){return a;}','0.0.0')
        self.assertNotIn('capability.closed-set',r['covered_obligation_ids'],r)
        self.assertIn('lockfile',r['capability_analysis']['reason'])
