import sys,unittest,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_implementation_obligations as impl
import cat_flow
from cat_compile_v2 import load

HEADER='''---
cat_version: '0.3'
kind: {kind}
id: {id}
status: confirmed
process: demo.process
source_refs:
  - https://example.org/contract
refs: {refs}
decision_ref: https://example.org/authorized-decision
semantic_contract: markdown-v2
language: en
---
'''

def write(root,name,kind,id,refs,body):
    path=root/name
    path.write_text(HEADER.format(kind=kind,id=id,refs=json.dumps(refs))+'\n'+body,encoding='utf8')
    return path


def write_obligation_sources(root):
    p=write(root,'Process.md','process','demo.process.spec',[],'''## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| demo.process.first |
| demo.process.second |
## State
| ID | Domain |
| --- | --- |
| state.ready | boolean |
## Triggers
| ID | Origin |
| --- | --- |
| submit | demo.process.first |
''')
    a=write(root,'PIa.md','pi','demo.process.first',['demo.process.spec'],'''## Boundary
| Peer process | Direction |
| --- | --- |
| peer.first | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| input.ready | receive | boolean | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| op.first | accept | submit |
''')
    b=write(root,'PIb.md','pi','demo.process.second',['demo.process.spec'],'''## Boundary
| Peer process | Direction |
| --- | --- |
| peer.second | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| output.result | send | boolean | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| op.second | provide | submit |
''')
    t=write(root,'TCE.md','tce','demo.process.tce',['demo.process.first','demo.process.second'],'''Coverage requirement: partial
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | ---: | --- |
| demo.yes | submit | `input.ready` | 1 | `output.result = true` |
| demo.no | submit | `not input.ready` | 1 | `output.result = false` |
''')
    cr=write(root,'Common.md','common-rule','demo.process.common',[],'''## Rules
| ID | Condition | Requirement | Verification |
| --- | --- | --- | --- |
| demo.common.one | every call | maintain agreement | static protocol check |
''')
    ds=write(root,'Domain.md','domain-spec','demo.process.domains',[],'''## Rules
| ID | Condition | Requirement | Verification |
| --- | --- | --- | --- |
| demo.domain.two | response | preserve value | structural contract check |
''')
    return p,a,b,t,cr,ds


class TestComposition(unittest.TestCase):
    def test_module_cut_requires_typed_complete_same_callable(self):
        cut=dict(repository='app',process='process',pi='pi',accept_operation='start',provide_operation='done',
                 module='api.ts',source_sha256='a'*64,symbol='call',parameters=['in'],return_fields={'f':'out'},
                 cases=[[False],[True]])
        def combine(**changes):
            return impl.compose_module_evidence([
                dict(technology='TypeScript',status='passed',module_surface=cut),
                dict(technology='Vitest',status='passed',direct_execution={**cut,**changes})])
        self.assertEqual(combine(cases=[[True],[False]]),{'interface.start','interface-set.closed'})
        for delta in (dict(cases=[[True]]),dict(cases=[[True],[0]]),dict(cases=[[True],[False],[1]]),
                      dict(source_sha256='b'*64),dict(module='other.ts'),dict(repository='other'),dict(pi='other'),
                      dict(symbol='other'),dict(parameters=['other']),dict(return_fields={'g':'out'})):
            with self.subTest(delta=delta):
                self.assertFalse(combine(**delta))

    def test_delegation_requires_current_production_and_both_inspectors(self):
        link=dict(module='api.ts',source_sha256='a'*64,symbols=['handle'],compiler_sha256='b'*64)
        inputs={'api.ts':'a'*64,'start.cjs':'c'*64,'controller.cjs':'d'*64}
        outer=dict(technology='NestJS',status='passed',observed_input_repository='app',
                   observed_input_sha256=inputs,delegated_capabilities=link,covered_obligation_ids=['interface-set.closed'])
        inner=dict(technology='TypeScript',status='inconclusive',observed_input_repository='app',
                   production_sha256=inputs,local_capabilities=link)
        self.assertTrue(impl.complete_delegation([outer,inner]))
        self.assertFalse(impl.complete_delegation([inner]))
        self.assertFalse(impl.complete_delegation([{**outer,'status':'blocked'},inner]))
        for delta in (dict(local_capabilities={**link,'symbols':['other']}),
                      dict(local_capabilities={**link,'compiler_sha256':'e'*64}),
                      dict(observed_input_repository='other'),dict(status='blocked'),
                      dict(production_sha256={**inputs,'start.cjs':'f'*64}),
                      dict(production_sha256={**inputs,'extra.ts':'a'*64})):
            with self.subTest(delta=delta):
                self.assertFalse(impl.complete_delegation([outer,{**inner,**delta}]))



class TestObligations(unittest.TestCase):
 def test_generate(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(r)
   result=impl.generate(p,[a,b],[t],common_rules=[cr],domain_specs=[ds])
   ids={x['id'] for x in result['items']}
   self.assertIn('interface.op.first',ids)
   self.assertIn('interface.op.second',ids)
   self.assertIn('interface-set.closed',ids)
   closure=next(x for x in result['items'] if x['id']=='interface-set.closed')
   self.assertEqual((closure['source_ref'],closure['category'],closure['status']),('demo.process.spec','interface','not-run'))
   self.assertIn('normative-rule.demo.common.one',ids)
   self.assertIn('normative-rule.demo.domain.two',ids)
   self.assertFalse(any(x.startswith('cross-process.boundary') for x in ids))
   self.assertEqual(result['model_status'],'draft')
   self.assertEqual(len(result['unresolved_rule_ids']),2)
   pending=impl.aggregate(result,technology_results=[{'status':'passed'}],model_conformance={'status':'passed'})
   by={x['id']:x for x in pending['items']}
   self.assertEqual(by['normative-rule.demo.common.one']['status'],'inconclusive')
   self.assertNotIn('cross-process.boundary.demo.process.first.peer.first',by)
   self.assertEqual(by['normative-rule.demo.domain.two']['status'],'inconclusive')
 def test_non_deterministic_allowed_set_is_test_responsibility_not_runtime_obligation(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(root)
   old='| demo.yes | submit | `input.ready` | 1 | `output.result = true` |'
   new=old+'\n| demo.yes | submit | `input.ready` | 2 | `output.result = false` |'
   data=t.read_text(encoding='utf-8')
   self.assertIn(old,data)
   t.write_text(data.replace(old,new),encoding='utf-8')
   doc=impl.generate(p,[a,b],[t])
   ids={x['id'] for x in doc['items']}
   self.assertNotIn('behavior.demo.yes',ids)
   self.assertNotIn('invariant.demo.yes.allowed-set',ids)
   self.assertNotIn('invariant.demo.yes.1',ids)
   self.assertNotIn('invariant.demo.yes.2',ids)
   frames=[x for x in doc['model_outcome_frames']
           if x['rule_id']=='demo.yes']
   self.assertEqual(len(frames),2)
   self.assertEqual([x['source_ref'].split(':outcome:')[1] for x in frames],['1','2'])
   # Per-rule Green is test evidence and does not evaluate the separate
   # implementation obligations, nor establish occurrence of each alternative.
   observed=impl.aggregate(doc,
      verified_green={'demo.yes':['queue:observed-a']},
      model_conformance={'status':'passed','evidence':'model-source-proof'})
   unobserved=impl.aggregate(doc,
      model_conformance={'status':'passed','evidence':'model-source-proof'})
   self.assertEqual(observed,unobserved)
   self.assertTrue(all('status' not in frame and 'evidence' not in frame for frame in frames))
   legacy={'schema':doc['schema'],'source_sha256':doc['source_sha256'],
           'items':[impl.item('invariant.demo.yes.2','invariant',
                   'demo.process.tce#demo.yes:outcome:2','generated-test-frame')]}
   stale=impl.aggregate(legacy,verified_green={'demo.yes':['queue:observed-a']})
   self.assertEqual(stale['items'][0]['status'],'inconclusive')

 def test_shared_domain_rule_requires_ancestor_scope_and_explicit_references(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(root)
   dr=write(root,'shared.md','domain-rule','demo.shared',['demo.process'],
             """## Definitions
| ID | Parameters | Expression |
| --- | --- | --- |
| add_one | value | `value + 1` |
""")
   dr.write_text(dr.read_text().replace('process: demo.process','process: demo'))
   t.write_text(t.read_text().replace('"demo.process.second"]','"demo.process.second", "demo.shared"]'))
   doc=impl.generate(p,[a,b],[t],domain_path=dr,common_rules=[cr],domain_specs=[ds])
   ids={x['id'] for x in doc['items']}
   self.assertNotIn('domain.add_one',ids)
   self.assertIn('domain.semantic-map',ids)
   self.assertIn('normative-rule.demo.common.one',ids)
   self.assertIn('normative-rule.demo.domain.two',ids)
   self.assertIn('demo.shared',doc['source_sha256'])
   model=load(p,[a,b],[t],dr,common_rules=[cr],domain_specs=[ds],allow_partial=True)
   self.assertEqual([d['id'] for d in model['definitions']],['add_one'])
   self.assertFalse(any(x['method']=='deterministic-domain-verifier' for x in doc['items']))
   for evidence,expected in [(None,'inconclusive'),({'status':'passed','evidence':'source-model'},'passed')]:
    result=impl.aggregate(doc,model_conformance=evidence)
    by={x['id']:x for x in result['items']}
    self.assertEqual(by['domain.semantic-map']['status'],expected)
    self.assertEqual(by['normative-rule.demo.domain.two']['status'],'inconclusive')
   legacy={'schema':doc['schema'],'source_sha256':doc['source_sha256'],
           'items':[impl.item('domain.add_one','domain','demo.shared#add_one','deterministic-domain-verifier')]}
   stale=impl.aggregate(legacy,model_conformance={'status':'passed','evidence':'source-model'})
   self.assertEqual(stale['items'][0]['status'],'inconclusive')
   self.assertIn('regeneration',stale['items'][0]['reason'])
   dr.write_text(dr.read_text().replace('["demo.process"]','[]'))
   with self.assertRaisesRegex(ValueError,'shared DomainRule must explicitly reference'):
    impl.generate(p,[a,b],[t],domain_path=dr,common_rules=[cr],domain_specs=[ds])

 def test_aggregator_needs_per_obligation_technology_coverage(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(r)
   doc=impl.generate(p,[a,b],[t],common_rules=[cr],domain_specs=[ds])
   generic=impl.aggregate(doc,technology_results=[{'technology':'TypeScript','status':'passed'}],
                          model_conformance={'status':'passed'})
   by={x['id']:x for x in generic['items']}
   self.assertEqual(by['interface.op.first']['status'],'inconclusive')
   self.assertEqual(by['capability.closed-set']['status'],'inconclusive')
   self.assertNotIn('cross-process.boundary.demo.process.first.peer.first',by)
   focused=impl.aggregate(doc,technology_results=[{'technology':'TypeScript','status':'passed',
                               'covered_obligation_ids':['interface.op.first']}])
   lookup={x['id']:x for x in focused['items']}
   self.assertEqual(lookup['interface.op.first']['status'],'passed')
   self.assertEqual(lookup['interface.op.second']['status'],'inconclusive')

 def test_interface_closure_is_independent_of_presence_and_behavior(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p,a,b,t,_,_=write_obligation_sources(root)
   # The canonical source parser owns the obligation inventory. These
   # deliberately synthetic inputs test aggregation only, not a product Gate.
   doc=impl.generate(p,[a,b],[t])
   required=['interface.op.first','interface.op.second','capability.closed-set']
   presence={'technology':'fixture','status':'passed','covered_obligation_ids':required}
   def result(evidence,green=None):
    out=impl.aggregate(doc,technology_results=evidence,
                       model_conformance={'status':'passed'},verified_green=green)
    return {x['id']:x['status'] for x in out['items']}
   complete_behavior={'demo.yes':['observed-green-1'],'demo.no':['observed-green-2']}
   missing=result([presence],complete_behavior)
   self.assertEqual({k for k,v in missing.items() if v!='passed'},{'interface-set.closed'})
   self.assertEqual(missing,result([presence]))
   for candidate in ({'technology':'fixture','status':'passed','source_discovery':{'status':'candidate','exports':[]}},
                     {'technology':'fixture','status':'inconclusive','covered_obligation_ids':['interface-set.closed']}):
    self.assertEqual(result([presence,candidate])['interface-set.closed'],'inconclusive')
   proven={'technology':'fixture','status':'passed','covered_obligation_ids':['interface-set.closed']}
   self.assertTrue(all(v=='passed' for v in result([presence,proven]).values()))
   closed_only=result([proven])
   self.assertEqual(closed_only['interface-set.closed'],'passed')
   self.assertEqual(closed_only['interface.op.first'],'inconclusive')
   self.assertEqual(closed_only['interface.op.second'],'inconclusive')
   self.assertEqual(closed_only['capability.closed-set'],'inconclusive')

 def test_technology_constraint_needs_its_own_inspection_coverage(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);process,first,second,tce,cr,ds=write_obligation_sources(root)
   skeleton=impl.generate(process,[first,second],[tce],technologies=['TypeScript','JUnit'])
   constraints={x['id'] for x in skeleton['items'] if x['category']=='implementation-constraint'}
   self.assertEqual(constraints, {'implementation-constraint.typescript',
                                  'implementation-constraint.junit'})
   def statuses(evidence):
    evaluated=impl.aggregate(skeleton, technology_results=evidence)
    return {x['id']:x for x in evaluated['items']}
   # Passing public-interface inspection says nothing about language/runtime constraints.
   only_interface=statuses([{'technology':'TypeScript','status':'passed',
                             'covered_obligation_ids':['interface.op.first']}])
   for cid in constraints:
    self.assertEqual(only_interface[cid]['status'],'inconclusive',cid)
   # Even a matching technology with a globally passed inspector needs exact coverage.
   no_coverage=statuses([{'technology':'TypeScript','status':'passed','checks':[]}])
   self.assertEqual(no_coverage['implementation-constraint.typescript']['status'],
                    'inconclusive')
   # Only an inspector explicitly naming the matching obligation may discharge it.
   focused=statuses([{'technology':'TypeScript','status':'passed',
                      'covered_obligation_ids':['implementation-constraint.typescript']},
                     {'technology':'JUnit','status':'inconclusive',
                      'covered_obligation_ids':['implementation-constraint.junit']}])
   self.assertEqual(focused['implementation-constraint.typescript']['status'],'passed')
   self.assertEqual(focused['implementation-constraint.junit']['status'],'inconclusive')
   # An unrelated inspector cannot claim a different technology's constraint.
   cross=statuses([{'technology':'TypeScript','status':'passed',
                    'covered_obligation_ids':['implementation-constraint.junit']}])
   self.assertEqual(cross['implementation-constraint.junit']['status'],'inconclusive')

 def test_rule_aggregator_requires_source_and_matching_result(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(r)
   doc=impl.generate(p,[a,b],[t],common_rules=[cr],domain_specs=[ds])
   evidence={'status':'passed','results':[{'rule_id':'demo.common.one',
         'source_artifact':'demo.process.common','status':'passed'}]}
   result=impl.aggregate(doc,rule_verification=evidence)
   by={x['id']:x for x in result['items']}
   self.assertEqual(by['normative-rule.demo.common.one']['status'],'inconclusive')
   self.assertEqual(by['normative-rule.demo.domain.two']['status'],'inconclusive')
   evidence['results'][0]['source_artifact']='unrelated.contract'
   result=impl.aggregate(doc,rule_verification=evidence)
   by={x['id']:x for x in result['items']}
   self.assertEqual(by['normative-rule.demo.common.one']['status'],'inconclusive')

 def test_intrinsic_proof_requires_fresh_model_conformance_and_source_sha(self):
  from test_intrinsic_rule_proofs import build
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p,pi,t,rule=build(root)
   doc=impl.generate(p,pi,[t],common_rules=[rule])
   self.assertEqual(doc['unresolved_rule_ids'],[])
   self.assertEqual(len(doc['intrinsic_rule_proofs']),1)
   proof=doc['intrinsic_rule_proofs'][0]
   self.assertEqual(proof['rule_id'],'demo.rule.check')
   self.assertEqual(proof['source_sha256'],doc['source_sha256']['demo.rule.document'])
   evidence={'status':'passed','evidence':'source-model/sha'}
   evaluated=impl.aggregate(doc,model_conformance=evidence)
   by={x['id']:x for x in evaluated['items']}
   self.assertEqual(by['normative-rule.demo.rule.check']['status'],'passed')
   self.assertIn('intrinsic-model/v1',by['normative-rule.demo.rule.check']['evidence'])
   evaluated=impl.aggregate(doc,model_conformance={'status':'inconclusive'})
   by={x['id']:x for x in evaluated['items']}
   self.assertEqual(by['normative-rule.demo.rule.check']['status'],'inconclusive')
   doc['intrinsic_rule_proofs'][0]['source_sha256']='0'*64
   evaluated=impl.aggregate(doc,model_conformance=evidence)
   by={x['id']:x for x in evaluated['items']}
   self.assertEqual(by['normative-rule.demo.rule.check']['status'],'inconclusive')

 def test_executed_external_observation_never_self_confirms_free_text_rule(self):
  import cat_verifier_contracts as verifier
  from test_rule_verifier import RuleVerifierTests
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   model,registry=RuleVerifierTests().prepare(root,'discord',True)
   observed=verifier.evaluate(model,registry)
   self.assertEqual(observed['status'],'passed')
   doc={'schema':'cat-implementation-obligations/v1',
        'source_sha256':{'demo.spec':'a'*64},
        'intrinsic_rule_proofs':[],
        'items':[{'id':'normative-rule.demo.rule','category':'domain',
                  'source_ref':'demo.spec#demo.rule','method':'source-bound-rule',
                  'status':'not-run','reason':'pending','limitation':'pending'}]}
   evaluated=impl.aggregate(doc,model_conformance={'status':'passed'},
                            rule_verification=observed)
   self.assertEqual(evaluated['items'][0]['status'],'inconclusive')
   self.assertIn('source-bound model proof',evaluated['items'][0]['reason'])

 def test_fixture_assertion_outcome_does_not_determine_implementation_gate(self):
  # Diagnostic success/failure is independent of normative Rule proof.
  from unittest.mock import patch
  from test_rule_verifier import RuleVerifierTests
  import cat_verifier_contracts as verifier
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   model,registry=RuleVerifierTests().prepare(root,'discord',True)
   doc={'schema':'cat-implementation-obligations/v1',
        'source_sha256':{'demo.spec':'a'*64},
        'intrinsic_rule_proofs':[],
        'items':[{'id':'normative-rule.demo.rule','category':'domain',
                  'source_ref':'demo.spec#demo.rule','method':'source-bound-rule',
                  'status':'not-run','reason':'pending','limitation':'pending'}]}
   for category in ('interface','capability',
                    'implementation-constraint'):
    doc['items'].append({'id':'other.'+category,'category':category,
                         'source_ref':'demo.spec','method':'model-conformance',
                         'status':'not-run','reason':'pending','limitation':'pending'})
   obpath=root/'obligations.json';obpath.write_text(json.dumps(doc),encoding='utf-8')
   for name in ('process.md','pi.md','tce.md'):
    (root/name).write_text('fixture',encoding='utf-8')
   conf={'process':'process.md','pi':'pi.md','tce':'tce.md',
         'model':'model.json','obligations':'obligations.json',
         'allow_draft':False}
   work={'id':'demo.work','scope':{'process_ids':['demo.process']},
         'compilation':conf,'technologies':[], 'repositories':[]}
   workpath=root/'work.json';workpath.write_text(json.dumps(work),encoding='utf-8')

   def inspect(expected, result_status, obligation_status):
    content=json.loads(registry.read_text(encoding='utf-8'))
    content['entries'][0]['assertions'][0]['expected']=expected
    registry.write_text(json.dumps(content),encoding='utf-8')
    observed=verifier.evaluate(model,registry)
    self.assertEqual(observed['status'],'passed' if expected else 'failed')
    evaluated=impl.aggregate(doc,model_conformance={'status':'passed','evidence':'fixture'},
                             rule_verification=observed)
    rule=next(item for item in evaluated['items']
              if item['id']=='normative-rule.demo.rule')
    self.assertEqual(rule['status'],obligation_status)
    with patch.object(cat_flow,'obligations_work',return_value={'status':'passed'}),\
         patch.object(cat_flow,'conformance_evidence_status',
                      return_value={'status':'passed','evidence':'synthetic'}):
     verdict=cat_flow.conformance_work(workpath,work,'implementation-conformance')
    self.assertEqual(verdict['status'],result_status,verdict)
    return rule,verdict

   failed,unproved=inspect(False,'inconclusive','inconclusive')
   successful,unproved=inspect(True,'inconclusive','inconclusive')
   self.assertIn('source-bound model proof',failed['reason'])
   self.assertEqual(failed['status'],successful['status'])

 def test_flow_does_not_drop_declared_sources(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p,a,b,t,cr,ds=write_obligation_sources(root)
   work={'compilation': {'schema':'cat-compile/v2','process':p.name,'pi':a.name,'pis':[a.name,b.name],
             'tce':t.name,'tces':[t.name],'common_rules':[cr.name],'domain_specs':[ds.name],
             'obligations':'obligations.json','allow_draft':False},'technologies':[]}
   wpath=root/'Work.json';wpath.write_text('{}')
   res=cat_flow.obligations_work(wpath,work)
   self.assertEqual(res['status'],'passed',res)
   out=json.loads((root/'obligations.json').read_text())
   self.assertIn('normative-rule.demo.common.one',{x['id'] for x in out['items']})
   self.assertEqual(cat_flow.obligations_work(wpath,work,check=True)['status'],'passed')

if __name__=='__main__':unittest.main(verbosity=2)
