"""Source-declared domain implementation obligations remain separate from model closure."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.cat-system'/'scripts'))
import cat_compile_v2 as compiler
import cat_model_conformance as conformance
import cat_flow
import cat_implementation_obligations as obligations
import cat_verifier_contracts as verifier
import cat_spec_test_sync as sync
from catlib import semantic_rules


def front(kind, ident, refs=(), status='confirmed', process='demo.process', language='en'):
    refs_str='\n'.join('  - '+r for r in refs) if refs else ' []'
    if refs: refs_str='\n'+refs_str
    return f"""---
cat_version: '0.3'
kind: {kind}
id: {ident}
status: {status}
process: {process}
source_refs:
  - https://example.org/spec
refs:{refs_str}
decision_ref: https://example.org/decision
semantic_contract: markdown-v2
language: {language}
---
"""


def fixture(root, *, role='domain-conformance', kind='domain-spec', condition='assembled-process', requirement='The view uses a legible layout', verification='view inspection', status='confirmed', process='demo.process', domain='boolean'):
    p=root/'Process.md';pi=root/'PI.md';tce=root/'TCE.md';rule=root/'Domain.md'
    p.write_text(front('process','demo.process.contract')+"""
# Process: demo
## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| demo.process.pi |
## State
| ID | Domain |
| --- | --- |
| state.ready | boolean |
## Observations
| ID | Source | Domain |
| --- | --- | --- |
## Actions
| ID | Target | Domain |
| --- | --- | --- |
## Triggers
| ID | Source |
| --- | --- |
| submit | demo.process.pi |
""",encoding='utf-8')
    pi.write_text(front('pi','demo.process.pi',['demo.process.contract'])+f"""
# PI: demo
## Boundary
| Peer process | Direction |
| --- | --- |
| demo.user | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| input.enabled | receive | boolean | required |
| output.accepted | send | boolean | required |
| input.extra | receive | {domain} | optional |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| submit_op | accept | submit |
## Constraints
| Expression |
| --- |
""",encoding='utf-8')
    tce.write_text(front('tce','demo.process.tce',['demo.process.pi'])+"""
# TCE: demo
Coverage requirement: closed
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | ---: | --- |
| demo.accept | submit | `input.enabled` | 1 | `state.ready = true; output.accepted = true` |
| demo.reject | submit | `not input.enabled` | 1 | `output.accepted = false` |
""",encoding='utf-8')
    columns='| ID | Condition | Requirement | Verification |';sep='| --- | --- | --- | --- |'
    values=f'| demo.view | {condition} | {requirement} | {verification} |'
    if role is not None:
        columns+=' Responsibility |';sep+=' --- |';values+=' '+role+' |'
    rule.write_text(front(kind,'demo.domain',status=status,process=process)+f'\n# Specification\n## Rules\n{columns}\n{sep}\n{values}\n',encoding='utf-8')
    return p,pi,tce,rule


def load(paths,**kwargs):
    p,pi,tce,rule=paths
    return compiler.load(p,pi,tce,domain_specs=[rule],allow_partial=True,**kwargs)


def closure(paths,registry=None):
    p,pi,tce,rule=paths;root=p.parent
    work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_specs':[rule.name],'allow_partial':True,'allow_draft':False}}
    if registry is not None:work['compilation']['verifier_registry']=registry.name
    wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
    return cat_flow.conformance_work(wp,work,'process-closure')


def sha(data):return hashlib.sha256(data).hexdigest()


class DomainRuleResponsibility(unittest.TestCase):
    def test_complete_domain_contract_requires_unambiguous_scope_and_role(self):
        parse=semantic_rules.domain_check_contract
        valid={'id':'check-all','repository':'app','subjects':['src/handler.ts'],
               'targets':['a','b'],'verifier':{'test/spec.ts':'1'*64}}
        prefix='cat:check-all/v1 '
        self.assertIsNone(parse('cat:check/check-all'))
        self.assertEqual(parse(prefix+json.dumps(valid)),valid)
        for change in ({'subjects':[]},{'targets':['a','a']},{'targets':['']},
                       {'targets':[]},{'verifier':{}},{'verifier':{'test/spec.ts':'bad'}},
                       {'subjects':['test/spec.ts']},{'id':'../other'},{'extra':True}):
            with self.subTest(change=change),self.assertRaises(semantic_rules.RuleError):
                parse(prefix+json.dumps({**valid,**change}))
        for raw in (prefix+'{"id":"different",'+json.dumps(valid)[1:],
                    prefix.replace('v1','v2')+json.dumps(valid)):
            with self.assertRaises(semantic_rules.RuleError):
                parse(raw)
        with tempfile.TemporaryDirectory() as td:
            rule=fixture(Path(td),role='model',verification=prefix+json.dumps(valid))[-1]
            with self.assertRaisesRegex(semantic_rules.RuleError,'domain-conformance responsibility'):
                semantic_rules.load(rule,'demo.process')

    def test_domain_rule_is_pending_only_in_implementation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=fixture(root);model=load(paths)
            self.assertEqual(model['status'],'confirmed')
            self.assertEqual(model['unverified_rule_ids'],[])
            self.assertEqual(model['unverified_domain_rule_ids'],['demo.view'])
            self.assertEqual(model['rule_obligations'][0]['verification_status'],'unverified')
            self.assertEqual(model['rule_obligations'][0]['responsibility'],'domain-conformance')
            self.assertEqual(model['intrinsic_rule_proofs'],[])
            p,pi,tce,rule=paths
            for name,content in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                path=root/name;path.write_text(content,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,path,domain_specs=[rule])['status'],'passed')
            gate=closure(paths)
            self.assertEqual(gate['status'],'passed',gate)
            self.assertEqual(gate['unverified_domain_rule_ids'],['demo.view'])
            generated=obligations.generate(p,pi,tce,domain_specs=[rule])
            self.assertIn('demo.view',generated['unresolved_rule_ids'])
            evaluated=obligations.aggregate(generated,model_conformance={'status':'passed'})
            item=next(x for x in evaluated['items'] if x['id']=='normative-rule.demo.view')
            self.assertEqual(item['status'],'inconclusive')

    def test_legacy_and_explicit_model_rule_still_block(self):
        for role in (None,'model'):
            with self.subTest(role=role),tempfile.TemporaryDirectory() as td:
                paths=fixture(Path(td),role=role);model=load(paths)
                self.assertEqual(model['status'],'draft')
                self.assertEqual(model['unverified_rule_ids'],['demo.view'])
                self.assertEqual(closure(paths)['status'],'inconclusive')

    def test_invalid_responsibility_rejected(self):
        for kwargs in ({'role':'typo'},{'role':''},{'kind':'common-rule'},
                       {'requirement':'@cat:unknown/v1'},
                       {'verification':'cat:intrinsic-model/v1'}):
            with self.subTest(kwargs=kwargs),tempfile.TemporaryDirectory() as td:
                paths=fixture(Path(td),**kwargs)
                with self.assertRaisesRegex(compiler.Blocked,'responsibility|domain-conformance'):
                    load(paths)

    def test_missing_domain_and_guard_gap_are_not_discharged(self):
        with tempfile.TemporaryDirectory() as td:
            paths=fixture(Path(td),domain='ref<Missing>');model=load(paths)
            self.assertEqual(model['status'],'draft')
            self.assertTrue(model['unresolved_domains'])
            self.assertNotEqual(closure(paths)['status'],'passed')
        with tempfile.TemporaryDirectory() as td:
            paths=fixture(Path(td));tce=paths[2]
            tce.write_text('\n'.join(l for l in tce.read_text(encoding='utf-8').splitlines() if 'demo.reject' not in l)+'\n',encoding='utf-8')
            self.assertNotEqual(closure(paths)['status'],'passed')

    def test_tampering_cannot_change_responsibility(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=paths=fixture(root);model=load(paths)
            for name,data in [('Model.json',json.dumps({**model,'unverified_domain_rule_ids':[]})),
                              ('Model.md',compiler.render_model_markdown(model).replace('domain-conformance','model'))]:
                dest=root/name;dest.write_text(data,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,dest,domain_specs=[rule])['status'],'blocked')
            model['rule_obligations'][0].pop('responsibility');dest=root/'Model.json';dest.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,dest,domain_specs=[rule])['status'],'blocked')

    def test_domain_registry_is_not_run_at_closure(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=fixture(root);gate=closure(paths)
            self.assertEqual(gate['status'],'passed')
            mp=Path(gate['evidence']);model=json.loads(mp.read_bytes());rule=model['rule_obligations'][0]
            data=b'{"value":false}';(root/'fixture.json').write_bytes(data)
            sentinel=root/'ran'
            observation={'schema':'cat-verifier-observation/v1','rule_id':rule['id'],'subject':'visual','fixture_sha256':sha(data),'observed':{'value':False}}
            code=(f'from pathlib import Path\nPath({str(sentinel)!r}).write_text("ran")\nprint({json.dumps(observation)!r})\n').encode()
            (root/'runner.py').write_bytes(code)
            entry={'rule_id':rule['id'],'source_artifact':rule['source_artifact'],'source_sha256':rule['source_sha256'],'subject':'visual','verifier_id':'check','fixture':{'path':'fixture.json','sha256':sha(data)},'runner':{'type':'python-json-v1','path':'runner.py','sha256':sha(code)},'assertions':[{'id':'value','path':'value','op':'eq','expected':True}]}
            rp=root/'registry.json';rp.write_text(json.dumps({'schema':verifier.SCHEMA,'model_sha256':sha(mp.read_bytes()),'entries':[entry]}),encoding='utf-8')
            retired=closure(paths,rp);self.assertEqual(retired['status'],'blocked',retired)
            self.assertIn('retired verifier_registry',retired['reason'])
            gate=closure(paths);self.assertEqual(gate['status'],'passed',gate)
            self.assertFalse(sentinel.exists())
            self.assertNotIn('verifier_evidence',gate)
            result=verifier.evaluate(mp,rp,phase='model')
            self.assertEqual(result['results'][0]['status'],'not-run')
            self.assertEqual(result['results'][0]['reason'],'domain conformance belongs to implementation verification')
            implementation=verifier.evaluate(mp,rp)
            self.assertTrue(sentinel.exists())
            self.assertEqual(implementation['status'],'failed')
            self.assertEqual(implementation['normative_status'],'inconclusive')

    def test_canonical_cli_and_sync_preserve_pending_domain_obligations(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=paths=fixture(root)
            # The optional unused field is not part of this sync fixture.
            pi.write_text('\n'.join(l for l in pi.read_text(encoding='utf-8').splitlines() if 'input.extra' not in l)+'\n',encoding='utf-8')
            work={'schema':'cat-work/v1','id':'demo.sync','entry':'confirmed-spec',
                  'mode':'implementation','flow':'spec-test-sync','work_kind':'test-maintenance',
                  'issue_ref':'issue:demo','project_entry_ref':'https://example.org/project',
                  'normative':[{'uri':'https://example.org/confirmed'}],
                  'evidence':[{'uri':'https://example.org/current-source'}],
                  'specification':{'status':'confirmed','decision_ref':'https://example.org/approved','artifact_refs':[]},
                  'scope':{'process_ids':['demo.process'],'changed_ids':[],'preserved_ids':[]},
                  'technologies':['Vitest'],'repositories':[],'checks':[],'gates':[],
                  'compilation':{'schema':'cat-compile/v2','process':p.name,'pi':pi.name,
                                 'tce':tce.name,'domain_specs':[rule.name],'model':'Model.json',
                                 'vectors':'Vectors.json','binding':'binding.json','allow_draft':False}}
            (root/'binding.json').write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'./driver'}),encoding='utf-8')
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.validate(work),[])
            for command,kind in [('conformance','process-closure'),('compile','model'),
                                 ('conformance','model-conformance'),('compile','vectors')]:
                result=subprocess.run([sys.executable,str(ROOT/'.cat-system/scripts/cat_flow.py'),command,'--work',str(wp),'--kind',kind],capture_output=True,text=True,encoding='utf-8',timeout=30)
                self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
                self.assertEqual(json.loads(result.stdout)['status'],'passed',result.stdout)
            receipt=json.loads((root/'.cat-flow/conformance/process-closure.json').read_bytes())
            self.assertEqual(receipt['unverified_domain_rule_ids'],['demo.view'])
            desired,rendered,_,report_ids=sync.render_suite(wp,work,'tests/generated/')
            self.assertEqual(len(desired),2)
            self.assertEqual(len(rendered),2)
            self.assertTrue(all(b'isDeepStrictEqual' in value for value in rendered.values()))
            rule.write_text(rule.read_text(encoding='utf-8')+'\n# changed\n',encoding='utf-8')
            self.assertEqual(cat_flow.conformance_evidence_status(wp,work,'process-closure')['status'],'stale')
            with self.assertRaises(sync.Blocked):sync.render_suite(wp,work,'tests/generated/')

    def test_unapproved_source_does_not_confirm(self):
        with tempfile.TemporaryDirectory() as td:
            paths=fixture(Path(td),status='draft')
            self.assertEqual(load(paths,allow_draft=True)['status'],'draft')
            with self.assertRaises(compiler.Blocked):load(paths)

if __name__=='__main__':unittest.main()
