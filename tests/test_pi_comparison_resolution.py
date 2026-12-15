"""PI/Operation correspondence is resolved from declarations, not value domains."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from cat_process_composition import compose, _resolve_pi_comparisons, _check_static_pi_group, CompositionError


def model(pid, peer, direction, names, fields=()):
    return {'process':pid,'pi_boundaries':[{'artifact':pi,'peer':peer,'direction':direction} for pi,op in names],
            'pi_operations':[{'id':op,'source_pi':pi,'direction':'provide' if direction=='send' else 'accept'} for pi,op in names],
            'fields':list(fields)}


def pair(a=(('a.pi','a.op'),),b=(('b.pi','b.op'),)):
    return {'a':model('a','b','send',a),'b':model('b','a','receive',b)}


def binding(a='a.pi',b='b.pi',ao='a.op',bo='b.op'):
    return {'source_process':'a','source_pi':a,'source_operation':ao,'target_process':'b','target_pi':b,'target_operation':bo,'field_links':[]}


class PIComparisonResolution(unittest.TestCase):
    def test_unique_endpoint_requires_no_group_declaration(self):
        m=pair();r=_resolve_pi_comparisons(m,[])
        self.assertEqual(r['unresolved'],[])
        self.assertEqual(len(r['groups']),1)
        self.assertEqual(r['groups'][0]['connections'][0]['origin'],'unique-reciprocal-operation')
        self.assertEqual(r['groups'][0]['connections'][0]['field_mapping_status'],'not-needed')
        self.assertEqual(r['derived_bindings'],[binding()])

    def test_existing_explicit_links_resolve_ambiguous_candidates(self):
        m=pair((('a.pi1','a.op1'),('a.pi2','a.op2')),(('b.pi1','b.op1'),('b.pi2','b.op2')))
        r=_resolve_pi_comparisons(m,[binding('a.pi1','b.pi2','a.op1','b.op2'),binding('a.pi2','b.pi1','a.op2','b.op1')])
        self.assertEqual(r['unresolved'],[])
        self.assertEqual(len(r['groups']),2)
        self.assertTrue(all(g['connections'][0]['origin']=='explicit-binding' for g in r['groups']))
        self.assertEqual(r['derived_bindings'],[])

    def test_ambiguous_same_peer_does_not_choose_by_type_or_name(self):
        m=pair((('a.pi1','a.op1'),('a.pi2','a.op2')),(('b.pi1','b.op1'),('b.pi2','b.op2')))
        for p in m.values():
            for b in p['pi_boundaries']:
                p['fields'].append({'id':'same','role':'output' if p['process']=='a' else 'input','source_pi':b['artifact'],'domain':{'type':'boolean'}})
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(r['groups'],[])
        self.assertEqual(len(r['unresolved']),4)
        self.assertTrue(all(x['reason']=='ambiguous-counterpart' for x in r['unresolved']))

    def test_unique_pair_does_not_guess_field_identity(self):
        m=pair()
        for p,role,pi in [('a','output','a.pi'),('b','input','b.pi')]:
            m[p]['fields']=[{'id':role+'.same','role':role,'source_pi':pi,'domain':{'type':'boolean'}}]
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(len(r['groups']),1)
        self.assertEqual(r['groups'][0]['connections'][0]['field_mapping_status'],'required')
        self.assertEqual(r['derived_bindings'],[])

    def test_shared_endpoint_group_does_not_merge_unrelated_operations(self):
        m=pair((('a.pi1','a.op1'),('a.pi2','a.op2'),('a.pi3','a.op3')),(('b.pi1','b.op1'),('b.pi2','b.op2')))
        r=_resolve_pi_comparisons(m,[binding('a.pi1','b.pi1','a.op1','b.op1'),binding('a.pi2','b.pi1','a.op2','b.op1'),binding('a.pi3','b.pi2','a.op3','b.op2')])
        self.assertEqual(r['unresolved'],[])
        self.assertEqual(sorted(len(g['connections']) for g in r['groups']),[1,2])

    def test_partial_explicit_mapping_does_not_assume_exclusivity(self):
        m=pair((('a.pi1','a.op1'),('a.pi2','a.op2')),(('b.pi1','b.op1'),('b.pi2','b.op2')))
        r=_resolve_pi_comparisons(m,[binding('a.pi1','b.pi1','a.op1','b.op1')])
        self.assertEqual(len(r['groups']),1)
        self.assertEqual(len(r['unresolved']),2)
        self.assertEqual(r['derived_bindings'],[])

    def test_dynamic_and_external_peer_do_not_become_static_connections(self):
        m=pair();m['b']['pi_boundaries'][0]['peer']='@execution-origin'
        m['a']['pi_boundaries'].append({'artifact':'ext.pi','peer':'external','direction':'send'})
        m['a']['pi_operations'].append({'id':'ext.op','source_pi':'ext.pi','direction':'provide'})
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(r['groups'],[])
        self.assertIn('dynamic-peer',{x['reason'] for x in r['unresolved']})
        self.assertIn('external-peer',{x['reason'] for x in r['unresolved']})

    def test_shared_pi_with_single_operation_per_peer_is_one_group(self):
        m=pair()
        m['c']=model('c','b','send',[('c.pi','c.op')])
        m['b']['pi_boundaries'][0]['peers']=['a','c']
        m['b']['pi_operations'][0]['peer']='a'
        m['b']['pi_operations'].append({'id':'b.from.c','source_pi':'b.pi','direction':'accept','peer':'c'})
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(len(r['groups']),1)
        self.assertEqual(len(r['groups'][0]['providers']),2)
        self.assertEqual(len(r['groups'][0]['shared_pi_operation_cuts']),1)
        self.assertEqual(len(r['derived_bindings']),2)

    def test_shared_pi_peer_specific_presence_is_not_assumed_equal(self):
        m=pair()
        m['c']=model('c','b','send',[('c.pi','c.op')])
        m['b']['pi_boundaries'][0]['peers']=['a','c']
        m['b']['pi_operations'][0]['peer']='a'
        m['b']['pi_operations'].append({'id':'b.from.c','source_pi':'b.pi','direction':'accept','peer':'c'})
        m['b']['fields']=[{'id':'input.value','source_pi':'b.pi','role':'input','domain':{'type':'boolean'},'presence':'required'}]
        m['b']['operation_presence']=[{'source_pi':'b.pi','operation':'b.from.c','field':'input.value','presence':'optional'}]
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(len(r['groups']),2)
        self.assertIn('shared-pi-peer-presence-equivalence-unproved',{x['reason'] for x in r['unresolved']})

    def test_dynamic_counterpart_prevents_implicit_static_binding(self):
        m=pair()
        m['b']['pi_boundaries'].append({'artifact':'b.dynamic','peer':'@execution-origin','direction':'receive'})
        m['b']['pi_operations'].append({'id':'b.dynamic.op','source_pi':'b.dynamic','direction':'accept'})
        r=_resolve_pi_comparisons(m,[])
        self.assertEqual(r['derived_bindings'],[])
        self.assertIn('dynamic-counterpart',{x['reason'] for x in r['unresolved']})

    def test_composition_cli_receipt_keeps_runtime_unverified(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=[]
            for name,m in pair().items():
                p=root/(name+'.json');p.write_text(json.dumps(m));paths.append(p)
            result=compose(paths)
            self.assertEqual(result['bindings'][0]['status'],'structurally-matched')
            self.assertFalse(result['bindings'][0]['external_effects_verified'])
            self.assertEqual(result['status'],'inconclusive')
            self.assertEqual(len(result['pi_comparison_groups']),1)
            g=result['pi_comparison_groups'][0]
            self.assertEqual(g['static_pi_proof']['model_inclusion_status'],'proved')
            self.assertEqual(g['static_inclusion_status'],'inconclusive')
            self.assertEqual(g['static_evidence_scope'],'model-only')

class StaticPIStateSpace(unittest.TestCase):
    @staticmethod
    def fields(m, pid, pi, role, domain=None):
        for k in ('x','y'):
            m[pid]['fields'].append({'id':role+'.'+k,'source_pi':pi,'role':role,
                'presence':'required','domain':domain or {'type':'integer','min':0,'max':1}})

    @staticmethod
    def constraint(m,pid,pi,expr):
        from cat_compile_v2 import parse_expr_text
        m[pid].setdefault('pi_constraint_scopes',[]).append({'source_pi':pi,'expr':parse_expr_text(expr),'triggers':[]})

    def setup_pair(self):
        m=pair();self.fields(m,'a','a.pi','output');self.fields(m,'b','b.pi','input')
        l=binding();l['field_links']=[{'source_field':'output.'+k,'target_field':'input.'+k} for k in ('x','y')]
        return m,[l]

    def proof(self,m,links):
        groups=_resolve_pi_comparisons(m,links)['groups']
        self.assertEqual(len(groups),1)
        return _check_static_pi_group(groups[0],m,links)

    def test_declared_producer_constraint_preserves_correlations(self):
        m,links=self.setup_pair()
        self.constraint(m,'a','a.pi','output.x == output.y')
        self.constraint(m,'b','b.pi','input.x == input.y')
        p=self.proof(m,links)
        self.assertEqual(p['model_inclusion_status'],'proved',p)
        self.assertEqual(p['provider_states_checked'],2)
        # No TCE needed; arbitrary generated results cannot narrow a PI.
        m['a']['pi_constraint_scopes']=[]
        m['a']['rules']=[{'allowed':[{'write':[{'target':'output.x','expr':{'literal':0}}, {'target':'output.y','expr':{'literal':0}}]}]}]
        p=self.proof(m,links)
        self.assertEqual(p['model_inclusion_status'],'refuted',p)
        self.assertNotEqual(p['provider_state']['output.x'],p['provider_state']['output.y'])

    def test_union_intersection_every_provider_to_every_receiver(self):
        # A1->B1, A1->B2, A2->B2: correspondence via B2 does not
        # waive A2's obligation to the other receiver in the same group.
        m=pair((('a.pi1','a.op1'),('a.pi2','a.op2')),(('b.pi1','b.op1'),('b.pi2','b.op2')))
        links=[]
        for a,b in [(1,1),(1,2),(2,2)]:
            l=binding('a.pi'+str(a),'b.pi'+str(b),'a.op'+str(a),'b.op'+str(b))
            l['field_links']=[{'source_field':'output.'+str(a),'target_field':'input.'+str(b)}];links.append(l)
        for n in (1,2):
            m['a']['fields'].append({'id':'output.'+str(n),'source_pi':'a.pi'+str(n),'role':'output','presence':'required','domain':{'type':'integer','min':n-1,'max':n-1}})
            m['b']['fields'].append({'id':'input.'+str(n),'source_pi':'b.pi'+str(n),'role':'input','presence':'required','domain':{'type':'integer','min':0,'max':1}})
        self.constraint(m,'b','b.pi1','input.one == 0')
        # Use legal field IDs rather than numeric-only member suffixes.
        for item in m['b']['fields']:
            if item['id']=='input.1':item['id']='input.one'
        for l in links:
            for mapping in l['field_links']:
                if mapping['target_field']=='input.1':mapping['target_field']='input.one'
        p=self.proof(m,links)
        self.assertEqual(p['model_inclusion_status'],'refuted',p)
        self.assertEqual(p['source']['pi'],'a.pi2')
        self.assertEqual(p['target']['pi'],'b.pi1')
        m['b']['pi_constraint_scopes']=[]
        p=self.proof(m,links)
        self.assertEqual(p['model_inclusion_status'],'proved',p)
        self.assertEqual(p['receiver_comparisons'],4)

    def test_provider_extra_not_ignored_without_definition_reason(self):
        m,links=self.setup_pair();links[0]['field_links'].pop()
        m['b']['fields'].pop()
        p=self.proof(m,links)
        self.assertEqual(p['model_inclusion_status'],'inconclusive',p)
        self.assertIn('definition reason',p['reason'])
        m['a']['fields'][1]['definition_reason']='   '
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['a']['fields'][1]['definition_reason']='Used by an external peer'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        m['b']['fields'].append({'id':'input.required','source_pi':'b.pi','role':'input','presence':'required','domain':{'type':'boolean'}})
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'refuted')

    def test_mapping_to_another_receiver_needs_no_duplicate_reason(self):
        m,links=self.setup_pair()
        # Shared sending PI, one operation per peer, same declared fields.
        m['a']['pi_boundaries'][0]['peers']=['b','c']
        m['a']['pi_operations'][0]['peer']='b'
        m['a']['pi_operations'].append({'id':'a.to.c','source_pi':'a.pi','direction':'provide','peer':'c'})
        m['c']=model('c','a','receive',[('c.pi','c.op')])
        m['c']['fields']=[{'id':'input.y','source_pi':'c.pi','role':'input','presence':'required','domain':{'type':'integer','min':0,'max':1}}]
        m['b']['fields'].pop();links[0]['field_links'].pop()
        links.append({'source_process':'a','source_pi':'a.pi','source_operation':'a.to.c','target_process':'c','target_pi':'c.pi','target_operation':'c.op','field_links':[{'source_field':'output.y','target_field':'input.y'}]})
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')

    def test_optional_missing_and_undefined_distinct(self):
        m,links=self.setup_pair()
        m['a']['fields'][0]['presence']='absent';m['b']['fields'][0]['presence']='optional'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        m['a']['fields'][0]['presence']='undefined'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'refuted')
        m['b']['fields'][0]['presence']='undefined'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')

    def test_nonfinite_and_unknown_correspondence_stay_unproved(self):
        m,links=self.setup_pair();m['a']['fields'][0]['domain']={'type':'integer'}
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m,links=self.setup_pair();self.assertEqual(self.proof(m,[])['model_inclusion_status'],'inconclusive')


    def test_nonfinite_constraint_implication_preserves_declared_domains(self):
        from catlib.semantic_types import parse
        domain='union<record<kind:enum{ok},value:record<hex:string>>,record<kind:enum{invalid},reason:string>>'
        predicate='record_get({r},"kind") != "ok" or radix_match(record_get(record_get({r},"value"),"hex"),"0123456789abcdef","0123456789abcdef",6,"#")'
        for mode in ('provider-only','identical','stronger','no-provider','empty','presence','narrow'):
            with self.subTest(mode=mode):
                m,links=self.setup_pair()
                for pid in ('a','b'):m[pid]['fields'][0]['domain']=parse(domain)
                if mode!='no-provider':self.constraint(m,'a','a.pi',predicate.format(r='output.x'))
                if mode in ('identical','stronger','no-provider','presence','narrow'):
                    self.constraint(m,'b','b.pi',(predicate.replace('6,','7,') if mode=='stronger' else predicate).format(r='input.x'))
                if mode=='empty':self.constraint(m,'a','a.pi','false')
                if mode=='presence':m['a']['fields'][0]['presence']='optional'
                if mode=='narrow':m['b']['fields'][0]['domain']=parse('record<kind:enum{invalid},reason:string>')
                result=self.proof(m,links)
                self.assertEqual(result['model_inclusion_status']=='proved',mode in ('provider-only','identical'),result)
                if mode in ('provider-only','identical'):
                    self.assertEqual(result['scope'],'declared-structural-constraint-implication-union-to-intersection')
                    self.assertEqual(result['provider_nonempty_witnesses'],1)

    def test_source_bound_nonfinite_constraint_does_not_require_tce_narrowing(self):
        domain='union<record<kind:enum{ok},value:record<hex:string>>,record<kind:enum{invalid},reason:string>>'
        predicate='record_get(output.x,"kind") != "ok" or radix_match(record_get(record_get(output.x,"value"),"hex"),"0123456789abcdef","0123456789abcdef",6,"#")'
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            for pid,role,direction in [('demo.a','output','send'),('demo.b','input','receive')]:
                pi=root/pid/'PI.md';tce=root/pid/'TCE.md'
                pi.write_text(pi.read_text(encoding='utf-8').replace(f'{role}.x | {direction} | boolean',f'{role}.x | {direction} | {domain}')+(f'| `{predicate}` |\n' if pid=='demo.a' else ''),encoding='utf-8')
                tce.write_text(tce.read_text(encoding='utf-8').replace('output.x = true','output.x = {"kind":"ok","value":{"hex":"#abcdef"}}').replace('state.ready = input.x','state.ready = true'),encoding='utf-8')
                self.refresh_assembly(root,paths,bp,binding,pid)
            result=compose(paths,bp);g=result['pi_comparison_groups'][0]
            self.assertEqual(g['static_inclusion_status'],'proved',g)
            self.assertEqual(g['static_evidence_scope'],'source-bound')
            self.assertFalse(result['bindings'][0]['external_effects_verified'])

    def test_unbounded_structural_inclusion_without_enumeration(self):
        from catlib.semantic_types import parse
        for source,target in [('integer[0..]' ,'integer'),('string','string'),
                              ('sequence<integer[0..]>','sequence<integer>'),
                              ('integer[0..1000000]','integer[0..1000000]')]:
            with self.subTest(source=source,target=target):
                m,links=self.setup_pair()
                m['a']['fields'][0]['domain']=parse(source)
                m['b']['fields'][0]['domain']=parse(target)
                proof=self.proof(m,links)
                self.assertEqual(proof['model_inclusion_status'],'proved',proof)
                self.assertEqual(proof['scope'],'declared-structural-state-space-union-to-intersection')
                self.assertNotIn('provider_states_checked',proof)

    def test_factorized_finite_correlation_and_unbounded_independent_field(self):
        m,links=self.setup_pair()
        for pid,role in [('a','output'),('b','input')]:
            m[pid]['fields'].append({'id':role+'.text','source_pi':pid+'.pi','role':role,
                                     'presence':'required','domain':{'type':'string'}})
        links[0]['field_links'].append({'source_field':'output.text','target_field':'input.text'})
        self.constraint(m,'a','a.pi','output.x == output.y')
        self.constraint(m,'b','b.pi','input.x == input.y')
        proof=self.proof(m,links)
        self.assertEqual(proof['model_inclusion_status'],'proved',proof)
        self.assertEqual(proof['scope'],'declared-factorized-state-space-union-to-intersection')
        self.assertEqual(proof['provider_projected_states_checked'],2)
        self.assertNotIn('provider_states_checked',proof)
        m['a']['pi_constraint_scopes']=[]
        proof=self.proof(m,links)
        self.assertEqual(proof['model_inclusion_status'],'refuted',proof)
        self.assertNotEqual(proof['provider_state']['output.x'],proof['provider_state']['output.y'])
        self.assertIsInstance(proof['provider_state']['output.text'],str)
        self.assertEqual(proof['receiver_state']['input.text'],proof['provider_state']['output.text'])

    def test_factorized_does_not_discard_nonfinite_constraints_or_independent_presence(self):
        m,links=self.setup_pair()
        for pid,role in [('a','output'),('b','input')]:
            m[pid]['fields'].append({'id':role+'.text','source_pi':pid+'.pi','role':role,
                                     'presence':'required','domain':{'type':'string'}})
        links[0]['field_links'].append({'source_field':'output.text','target_field':'input.text'})
        self.constraint(m,'a','a.pi','output.x == output.y')
        self.constraint(m,'b','b.pi','input.x == input.y')
        m['a']['fields'][-1]['presence']='optional'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['b']['fields'][-1]['presence']='optional'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        self.constraint(m,'b','b.pi','input.text == "x"')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['b']['pi_constraint_scopes']=[]
        self.constraint(m,'a','a.pi','false')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')

    def test_nullable_nonfinite_constraint_classes(self):
        from catlib.semantic_types import parse
        m,links=self.setup_pair()
        for pid in ('a','b'):
            m[pid]['fields'][0]['domain']=parse('nullable<string>')
            m[pid]['fields'][1]['domain']=parse('enum{notice,spot,territory,company}')
        for pid,role in [('a','output'),('b','input')]:
            self.constraint(m,pid,pid+'.pi',f'{role}.y == "company" or {role}.y == "territory" or {role}.x != null')
        proof=self.proof(m,links)
        self.assertEqual(proof['model_inclusion_status'],'proved',proof)
        self.assertEqual(proof['scope'],'declared-nullness-factorized-state-space-union-to-intersection')
        self.assertEqual(proof['provider_projected_states_checked'],6)
        m['a']['pi_constraint_scopes']=[]
        proof=self.proof(m,links)
        self.assertEqual(proof['model_inclusion_status'],'refuted',proof)
        self.assertIsNone(proof['provider_state']['output.x'])
        self.assertIn(proof['provider_state']['output.y'],('notice','spot'))

    def test_nullness_classes_keep_full_domain_inclusion(self):
        from catlib.semantic_types import parse
        m,links=self.setup_pair()
        m['a']['fields'][0]['domain']=parse('nullable<string>')
        m['b']['fields'][0]['domain']=parse('string')
        self.constraint(m,'a','a.pi','output.x != null')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        m['b']['fields'][0]['domain']=parse('string<safe-signed-integer>')
        self.assertNotEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        m['b']['fields'][0]['domain']=parse('string')
        self.constraint(m,'b','b.pi','input.x == "x"')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['b']['pi_constraint_scopes']=[]
        self.constraint(m,'a','a.pi','output.x == null')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')

    def test_unbounded_structural_proof_does_not_ignore_constraints_or_presence(self):
        m,links=self.setup_pair()
        m['a']['fields'][0]['domain']=m['b']['fields'][0]['domain']={'type':'integer'}
        self.constraint(m,'b','b.pi','input.x == 0')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['b']['pi_constraint_scopes']=[]
        m['a']['fields'][0]['presence']='optional'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')
        m['b']['fields'][0]['presence']='optional'
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'proved')
        self.constraint(m,'a','a.pi','false')
        self.assertEqual(self.proof(m,links)['model_inclusion_status'],'inconclusive')

    def source_pair(self,root):
        import hashlib
        from test_domain_rule_responsibility import front
        from cat_compile_v2 import load
        paths=[];assemblies={};hashes={}
        for pid,peer,send in [('demo.a','demo.b',True),('demo.b','demo.a',False)]:
            folder=root/pid;folder.mkdir()
            p=folder/'Process.md';pi=folder/'PI.md';tce=folder/'TCE.md'
            p.write_text(front('process',pid+'.contract',process=pid)+f'''\n# Process\n## Contract\nClosed world: true\n## Interfaces\n| PI |\n| --- |\n| {pid}.pi |\n## State\n| ID | Domain |\n| --- | --- |\n| state.ready | boolean |\n## Observations\n| ID | Source | Domain |\n| --- | --- | --- |\n## Actions\n| ID | Target | Domain |\n| --- | --- | --- |\n## Triggers\n| ID | Source |\n| --- | --- |\n| execute | {pid}.pi |\n''')
            pi.write_text(front('pi',pid+'.pi',[pid+'.contract'],process=pid)+f'''\n# PI\n## Boundary\n| Peer process | Direction |\n| --- | --- |\n| {peer} | {'send' if send else 'receive'} |\n## Fields\n| ID | Direction | Domain | Presence |\n| --- | --- | --- | --- |\n| {'output.x' if send else 'input.x'} | {'send' if send else 'receive'} | boolean | required |\n## Operations\n| ID | Direction | Trigger |\n| --- | --- | --- |\n| execute | {'provide' if send else 'accept'} | execute |\n## Constraints\n| Expression |\n| --- |\n''')
            tce.write_text(front('tce',pid+'.tce',[pid+'.pi'],process=pid)+f'''\n# TCE\nCoverage requirement: closed\n## Behaviors\n| ID | Trigger | Condition | Outcome | Effects |\n| --- | --- | --- | ---: | --- |\n| {pid}.execute | execute | `true` | 1 | `{'output.x = true' if send else 'state.ready = input.x'}` |\n''')
            if send:
                source=pi.read_text().replace('| ID | Direction | Domain | Presence |','| ID | Direction | Domain | Presence | Definition reason |').replace('| --- | --- | --- | --- |','| --- | --- | --- | --- | --- |',1).replace('| output.x | send | boolean | required |','| output.x | send | boolean | required | |\n| output.extra | send | boolean | required | External recipient |')
                pi.write_text(source)
                tce.write_text(tce.read_text().replace('output.x = true','output.x = true; output.extra = false'))
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed');mp=folder/'Model.json';mp.write_text(json.dumps(m));paths.append(mp);hashes[pid]=hashlib.sha256(mp.read_bytes()).hexdigest();ref=lambda f:{'path':f.relative_to(root).as_posix(),'sha256':hashlib.sha256(f.read_bytes()).hexdigest()};assemblies[pid]={'process':ref(p),'pis':[ref(pi)],'tces':[ref(tce)]}
        binding={'schema':'cat-process-bindings/v1','model_sha256':hashes,'source_assemblies':assemblies,'links':[{'source_process':'demo.a','source_pi':'demo.a.pi','source_operation':'execute','target_process':'demo.b','target_pi':'demo.b.pi','target_operation':'execute','field_links':[{'source_field':'output.x','target_field':'input.x'}]}]};bp=root/'Binding.json';bp.write_text(json.dumps(binding))
        return paths,bp,binding

    def test_independent_source_binding_preserves_static_and_runtime_verdicts(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,_=self.source_pair(root)
            result=compose(paths,bp)
            self.assertEqual(result['status'],'inconclusive')
            self.assertEqual(result['pi_comparison_groups'][0]['static_inclusion_status'],'proved')
            self.assertEqual(result['pi_comparison_groups'][0]['static_evidence_scope'],'source-bound')
            self.assertFalse(result['bindings'][0]['external_effects_verified'])
            self.assertEqual(result['bindings'][0]['unmapped_source_fields'],['output.extra'])
            pi=root/'demo.b'/'PI.md';pi.write_text(pi.read_text(encoding='utf-8')+"\n# altered\n",encoding='utf-8')
            with self.assertRaisesRegex(CompositionError,"Source hash mismatch"):
                compose(paths,bp)

    def refresh_assembly(self,root,paths,bp,binding,process):
        import hashlib
        from cat_compile_v2 import load
        folder=root/process;p,pi,tce=(folder/f for f in ('Process.md','PI.md','TCE.md'))
        model=load(p,pi,tce,allow_partial=True)
        mp=folder/'Model.json';mp.write_text(json.dumps(model),encoding='utf-8')
        ref=lambda f:{'path':f.relative_to(root).as_posix(),'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
        binding['source_assemblies'][process]={'process':ref(p),'pis':[ref(pi)],'tces':[ref(tce)]}
        binding['model_sha256'][process]=hashlib.sha256(mp.read_bytes()).hexdigest()
        bp.write_text(json.dumps(binding),encoding='utf-8')
        return model

    def test_honest_unclosed_tce_does_not_block_source_bound_pi_proof(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            tce=root/'demo.a'/'TCE.md'
            tce.write_text(tce.read_text(encoding='utf-8').replace('| `true` |','| `state.ready == true` |'),encoding='utf-8')
            model=self.refresh_assembly(root,paths,bp,binding,'demo.a')
            self.assertEqual(model['status'],'draft')
            result=compose(paths,bp)
            self.assertEqual(result['pi_comparison_groups'][0]['static_inclusion_status'],'proved')
            self.assertEqual(result['status'],'inconclusive')
            self.assertIn('demo.a',result['unproved_local_processes'])
            self.assertNotEqual(result['bindings'][0].get('relation_status'),'proved')

    def test_runtime_source_preflight_still_requires_closed_model_and_static_rejects_forgery(self):
        import hashlib
        from cat_process_composition import _conform_sources,composition_source_inputs
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            tce=root/'demo.a'/'TCE.md'
            tce.write_text(tce.read_text(encoding='utf-8').replace('| `true` |','| `state.ready == true` |'),encoding='utf-8')
            self.refresh_assembly(root,paths,bp,binding,'demo.a')
            models={m['process']:m for m in (json.loads(x.read_bytes()) for x in paths)}
            model_files={m['process']:x for x,m in zip(paths,models.values())}
            assemblies,_=composition_source_inputs(bp)
            with self.assertRaisesRegex(CompositionError,'Source-to-Model'):
                _conform_sources(models,model_files,assemblies,binding['model_sha256'])
            model=models['demo.a']
            next(f for f in model['fields'] if f['id']=='output.x')['domain']={'type':'integer'}
            mp=model_files['demo.a'];mp.write_text(json.dumps(model),encoding='utf-8')
            binding['model_sha256']['demo.a']=hashlib.sha256(mp.read_bytes()).hexdigest()
            bp.write_text(json.dumps(binding),encoding='utf-8')
            with self.assertRaisesRegex(CompositionError,'Source-to-Model'):
                compose(paths,bp)

    def test_source_bound_static_refutation_blocks_even_with_compatible_tce_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            pi=root/'demo.b'/'PI.md'
            pi.write_text(pi.read_text(encoding='utf-8')+'| `input.x == true` |\n',encoding='utf-8')
            self.refresh_assembly(root,paths,bp,binding,'demo.b')
            result=compose(paths,bp)
            self.assertEqual(result['pi_comparison_groups'][0]['static_inclusion_status'],'refuted')
            self.assertNotEqual(result['bindings'][0].get('relation_status'),'refuted')
            self.assertEqual(result['status'],'blocked',result['reason'])
            self.assertIn('declared PI state space',result['reason'])
            # No provenance => an observed Model-only counterexample must not
            # be promoted into an independently confirmed Source verdict.
            binding.pop('source_assemblies');bp.write_text(json.dumps(binding),encoding='utf-8')
            model_only=compose(paths,bp)
            self.assertEqual(model_only['pi_comparison_groups'][0]['static_pi_proof']['model_inclusion_status'],'refuted')
            self.assertEqual(model_only['pi_comparison_groups'][0]['static_inclusion_status'],'inconclusive')
            self.assertEqual(model_only['status'],'inconclusive')

    def test_factorized_proof_retains_source_authority(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            for pid,role,direction in [('demo.a','output','send'),('demo.b','input','receive')]:
                pi=root/pid/'PI.md';text=pi.read_text(encoding='utf-8')
                suffix=' |' if direction=='send' else ''
                text=text.replace(f'| {role}.x | {direction} | boolean | required |{suffix}',
                                  f'| {role}.x | {direction} | boolean | required |{suffix}\n| {role}.text | {direction} | string | required |{suffix}')
                pi.write_text(text+f'| `{role}.x == true` |\n',encoding='utf-8')
            tce=root/'demo.a'/'TCE.md';tce.write_text(tce.read_text(encoding='utf-8').replace('output.x = true','output.x = true; output.text = "ok"'),encoding='utf-8')
            binding['links'][0]['field_links'].append({'source_field':'output.text','target_field':'input.text'})
            self.refresh_assembly(root,paths,bp,binding,'demo.a')
            self.refresh_assembly(root,paths,bp,binding,'demo.b')
            result=compose(paths,bp);g=result['pi_comparison_groups'][0]
            self.assertEqual(g['static_inclusion_status'],'proved',g)
            self.assertEqual(g['static_evidence_scope'],'source-bound')
            self.assertEqual(g['static_pi_proof']['scope'],'declared-factorized-state-space-union-to-intersection')
            pi=root/'demo.a'/'PI.md';pi.write_text(pi.read_text(encoding='utf-8').replace('| `output.x == true` |\n',''),encoding='utf-8')
            self.refresh_assembly(root,paths,bp,binding,'demo.a')
            result=compose(paths,bp);g=result['pi_comparison_groups'][0]
            self.assertEqual(g['static_inclusion_status'],'refuted',g)
            self.assertEqual(result['status'],'blocked')
            self.assertEqual(g['static_pi_proof']['provider_state']['output.x'],False)
            self.assertIsInstance(g['static_pi_proof']['provider_state']['output.text'],str)

    def test_correlated_provider_constraint_can_narrow_marginal_domain(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths,bp,binding=self.source_pair(root)
            pi=root/'demo.a'/'PI.md'
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.x | send | boolean','output.x | send | integer[0..1]')+'| `output.x == 0` |\n',encoding='utf-8')
            tce=root/'demo.a'/'TCE.md';tce.write_text(tce.read_text(encoding='utf-8').replace('output.x = true','output.x = 0'),encoding='utf-8')
            self.assertEqual(self.refresh_assembly(root,paths,bp,binding,'demo.a')['status'],'draft')
            pi=root/'demo.b'/'PI.md';pi.write_text(pi.read_text(encoding='utf-8').replace('input.x | receive | boolean','input.x | receive | integer[0..0]'),encoding='utf-8')
            tce=root/'demo.b'/'TCE.md';tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = input.x','state.ready = true'),encoding='utf-8')
            self.refresh_assembly(root,paths,bp,binding,'demo.b')
            result=compose(paths,bp)
            self.assertEqual(result['pi_comparison_groups'][0]['static_inclusion_status'],'proved')
            self.assertEqual(result['status'],'inconclusive')
            self.assertNotEqual(result['bindings'][0]['status'],'structurally-matched')
            # Removing the restriction really does admit the rejected state.
            pi=root/'demo.a'/'PI.md';pi.write_text(pi.read_text(encoding='utf-8').replace('| `output.x == 0` |\n',''),encoding='utf-8')
            self.refresh_assembly(root,paths,bp,binding,'demo.a')
            with self.assertRaisesRegex(CompositionError,'typed/presence mismatch'):
                compose(paths,bp)

if __name__=='__main__':unittest.main()
