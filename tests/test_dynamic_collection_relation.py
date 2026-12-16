import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
from cat_compile_v2 import load,selection_vectors,expand_cases,render_model_markdown,Blocked
from cat_model_conformance import validate
from catlib.semantic_collection_relation import evaluate

def source(kind,ident,refs,body):
    return (f"---\ncat_version: '0.3'\nkind: {kind}\nid: {ident}\nstatus: confirmed\nprocess: probe\n"
            'source_refs: ["synthetic-test-only"]\ndecision_ref: synthetic-test-only\n'
            f'refs: {json.dumps(refs)}\nsemantic_contract: markdown-v2\nlanguage: en\n---\n\n'+body+'\n')

def fixture(root,selector='input.selected',selector_domain='integer[1..]',selector_presence='required',rhs=None,peer='caller',kind='sequence'):
    domain=f'{kind}<record<id:integer[1..],enabled:boolean>>'
    state=f'| state.items | {domain} |\n'+(f'| state.selected | {selector_domain} |\n' if selector.startswith('state.') else '')
    field=f'| input.selected | receive | {selector_domain} | {selector_presence} |\n' if selector.startswith('input.') else ''
    p,pi,tce,spec=(root/name for name in ('Process.md','PI.md','TCE.md','Contract.md'))
    p.write_text(source('process','probe',['probe.pi'],f'''# Process
## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| probe.pi |
## State
| ID | Domain |
| --- | --- |
{state}## Observations
| ID | Source | Domain |
| --- | --- | --- |
## Actions
| ID | Target | Domain |
| --- | --- | --- |
## Triggers
| ID | Source |
| --- | --- |
| receive | probe.pi/request |
'''),encoding='utf-8')
    pi.write_text(source('pi','probe.pi',['probe'],f'''# PI
## Boundary
| Peer process | Direction |
| --- | --- |
| caller | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
{field}| output.items | send | {domain} | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| request | accept | receive |
| reply | provide | receive |
## Constraints
| Expression |
| --- |
'''),encoding='utf-8')
    operation=f'filter_by(state.items, "id", {selector})'
    tce.write_text(source('tce','probe.tce',['probe.pi'],f'''# TCE
Coverage requirement: closed
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | --- | --- |
| copy | receive | `true` | 1 | `output.items = {rhs or operation}` |
'''),encoding='utf-8')
    scope={'trigger':'receive','pi':'probe.pi','operation':'request','provide':'reply','peer':peer,'when':'true','fields':['output.items'],'relation':'after.output.items == '+operation}
    spec.write_text(source('domain-spec','probe.contract',[],f'''# Domain Specification
## Targets
| Ref | Aspect |
| --- | --- |
| probe | Exact collection relation |
## Rules
| ID | Condition | Requirement | Verification |
| --- | --- | --- | --- |
| exact-filter | collection-relation {json.dumps(scope,separators=(',',':'))} | @cat:collection-relation/v1 | cat:intrinsic-model/v1 |
'''),encoding='utf-8')
    return p,pi,tce,spec


class DynamicFilterTests(unittest.TestCase):
    def test_direct_tce_without_domain_spec(self):
        for opts in ({},{'selector':'state.selected'},{'kind':'set'},{'selector_domain':'integer[5..6]'}):
            with self.subTest(opts=opts),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,_=fixture(root,**opts)
                m=load(p,pi,tce);self.assertEqual(m['status'],'confirmed')
                for name,body in [('M.json',json.dumps(m)),('M.md',render_model_markdown(m))]:
                    f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(validate(p,pi,tce,f)['status'],'passed')
                v=selection_vectors(m);cases=expand_cases(m,v)
                self.assertEqual(v,selection_vectors(m))
                sel=opts.get('selector','input.selected');role=sel.split('.')[0]
                pairs=[(x['state']['state.items'],x[role][sel],c['allowed'][0]['output']['output.items']) for x,c in zip(v['cases'],cases)]
                self.assertTrue(any(a==b and k!=l and x!=y for a,k,x in pairs for b,l,y in pairs))
                self.assertTrue(any(not rows for rows,_,out in pairs))
                self.assertTrue(any(rows and rows==out for rows,_,out in pairs))
                self.assertTrue(any(rows and not out for rows,_,out in pairs))
                self.assertTrue(any(0<len(out)<len(rows) for rows,_,out in pairs))
                for rows,k,out in pairs:self.assertEqual(out,[r for r in rows if r['id']==k])
                from cat_compile_v2 import make_queue,emit_vitest
                queue=make_queue(m,v,json.dumps(m).encode(),json.dumps(v).encode());self.assertEqual(len(queue['items']),len(cases))
                binding=root/'Binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':'probe','driver':'./driver'}),encoding='utf8')
                text=emit_vitest(m,v,binding);self.assertTrue(all(c['id'] in text for c in cases))

    def test_selection_preserves_exact_union_payload(self):
        from cat_compile_v2 import make_queue, validate_queue, emit_vitest, emit_junit, eval_expr, parse_expr_text
        from catlib import semantic_types as typed
        for kind in ('sequence','set'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,_=fixture(root,kind=kind)
                original=f'{kind}<record<id:integer[1..],enabled:boolean>>'
                carrier=f'{kind}<record<id:integer[1..],enabled:boolean,payload:union<integer,string>>>'
                for f in (p,pi):f.write_text(f.read_text(encoding='utf8').replace(original,carrier),encoding='utf8')
                model=load(p,pi,tce);self.assertEqual(model['status'],'confirmed')
                for name,body in [('M.json',json.dumps(model)),('M.md',render_model_markdown(model))]:
                    f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(validate(p,pi,tce,f)['status'],'passed')
                v=selection_vectors(model);cases=expand_cases(model,v)
                self.assertEqual(v,selection_vectors(model))
                mb=json.dumps(model).encode();vb=json.dumps(v).encode()
                validate_queue(make_queue(model,v,mb,vb),model,v,mb,vb)
                self.assertTrue(any(case['state']['state.items'] for case in v['cases']))
                for case,expanded in zip(v['cases'],cases):
                    rows=case['state']['state.items'];selector=case['input']['input.selected']
                    self.assertEqual(expanded['allowed'][0]['output']['output.items'],[r for r in rows if r['id']==selector])
                rows=[{'id':1,'enabled':True,'payload':7},{'id':2,'enabled':False,'payload':'other'},{'id':1,'enabled':True,'payload':'7'}]
                if kind=='sequence':rows.append(rows[0].copy())
                actual=eval_expr(parse_expr_text('filter_by(state.items,"id",input.selected)'),{'state.items':rows,'input.selected':1},{})
                self.assertEqual(actual,[r for r in rows if r['id']==1])
                self.assertTrue(typed.contains(typed.parse(carrier),actual))
                for framework,emit,binding in [('vitest',emit_vitest,{'schema':'cat-test-driver/v2','process':'probe','driver':'./driver'}),('junit',emit_junit,{'schema':'cat-junit-driver-binding/v1','process':'probe','test_package':'probe','test_class':'SelectTest','driver_class':'probe.Driver'})]:
                    binding['semantic_value_transport']='cat-exact-values/v2'
                    bp=root/'binding.json';bp.write_text(json.dumps(binding),encoding='utf8')
                    self.assertTrue(emit(model,v,bp))

    def test_composed_selection_preserves_union_carriers(self):
        import cat_flow
        from cat_compile_v2 import make_queue, validate_queue
        for kind in ('sequence','set'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,_=fixture(root,kind=kind)
                original=f'{kind}<record<id:integer[1..],enabled:boolean>>'
                carrier=f'{kind}<record<id:integer[1..],enabled:boolean,payload:union<integer,string>>>'
                for f in (p,pi):f.write_text(f.read_text(encoding='utf8').replace(original,carrier),encoding='utf8')
                d=root/'Rule.md';d.write_text(source('domain-rule','probe.domain',[],f"""# Domain Rule
## Definitions
| ID | Parameters | Expression | Result Domain | Precondition |
| --- | --- | --- | --- | --- |
| Select | rows: {carrier}, selected: integer[1..] | `filter_by(rows,"id",selected)` | {carrier} | — |
"""),encoding='utf8')
                tce.write_text(tce.read_text(encoding='utf8').replace('filter_by(state.items, "id", input.selected)','Select(state.items,input.selected)').replace('refs: ["probe.pi"]','refs: ["probe.pi", "probe.domain"]'),encoding='utf8')
                model=load(p,pi,tce,d);self.assertEqual(model['status'],'confirmed')
                work={'id':'probe.select','scope':{'process_ids':['probe']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('M.json',json.dumps(model)),('M.md',render_model_markdown(model))]:
                    f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(validate(p,pi,tce,f,d)['status'],'passed')
                v=selection_vectors(model);cases=expand_cases(model,v);mb=json.dumps(model).encode();vb=json.dumps(v).encode()
                validate_queue(make_queue(model,v,mb,vb),model,v,mb,vb)
                self.assertTrue(any(case['state']['state.items'] for case in v['cases']))
                for case,expanded in zip(v['cases'],cases):
                    self.assertEqual(expanded['allowed'][0]['output']['output.items'],[r for r in case['state']['state.items'] if r['id']==case['input']['input.selected']])

    def test_selection_preserves_tagged_record_and_real_payloads(self):
        from cat_compile_v2 import make_queue, validate_queue, emit_vitest, emit_junit
        payloads=('union<record<tag:enum{"a"},value:integer>,record<tag:enum{"b"},value:string>>','real')
        for kind in ('sequence','set'):
            for payload in payloads:
                with self.subTest(kind=kind,payload=payload),tempfile.TemporaryDirectory() as td:
                    root=Path(td);p,pi,tce,_=fixture(root,kind=kind)
                    original=f'{kind}<record<id:integer[1..],enabled:boolean>>'
                    carrier=f'{kind}<record<id:integer[1..],enabled:boolean,payload:{payload}>>'
                    for f in (p,pi):f.write_text(f.read_text(encoding='utf8').replace(original,carrier),encoding='utf8')
                    model=load(p,pi,tce);self.assertEqual(model['status'],'confirmed')
                    for name,body in [('M.json',json.dumps(model)),('M.md',render_model_markdown(model))]:
                        f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(validate(p,pi,tce,f)['status'],'passed')
                    v=selection_vectors(model);cases=expand_cases(model,v);mb=json.dumps(model).encode();vb=json.dumps(v).encode()
                    validate_queue(make_queue(model,v,mb,vb),model,v,mb,vb)
                    self.assertTrue(any(case['state']['state.items'] for case in v['cases']))
                    for case,expanded in zip(v['cases'],cases):
                        self.assertEqual(expanded['allowed'][0]['output']['output.items'],[r for r in case['state']['state.items'] if r['id']==case['input']['input.selected']])
                    for emit,binding in [(emit_vitest,{'schema':'cat-test-driver/v2','process':'probe','driver':'./driver'}),(emit_junit,{'schema':'cat-junit-driver-binding/v1','process':'probe','test_package':'probe','test_class':'SelectTest','driver_class':'probe.Driver'})]:
                        binding['semantic_value_transport']='cat-exact-values/v2'
                        bp=root/'binding.json';bp.write_text(json.dumps(binding),encoding='utf8')
                        self.assertTrue(emit(model,v,bp))

    def test_selection_preserves_semantic_union_payload(self):
        from cat_compile_v2 import make_queue, validate_queue, emit_vitest, emit_junit, _encode_vector_value, _decode_vector_value, result_membership_request, result_membership_runtime_sha256
        from catlib import semantic_types as typed, runner_value
        from catlib.semantic_json_instant import InstantValue
        from fractions import Fraction
        from decimal import Decimal
        payload='union<record<tag:enum{"json"},value:json-object>,record<tag:enum{"instant"},value:instant>,record<tag:enum{"bytes"},value:bytes>>'
        for kind in ('sequence','set'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,_=fixture(root,kind=kind)
                original=f'{kind}<record<id:integer[1..],enabled:boolean>>'
                carrier=f'{kind}<record<id:integer[1..],enabled:boolean,payload:{payload}>>'
                for f in (p,pi):f.write_text(f.read_text(encoding='utf8').replace(original,carrier),encoding='utf8')
                model=load(p,pi,tce);self.assertEqual(model['status'],'confirmed')
                for name,body in [('M.json',json.dumps(model)),('M.md',render_model_markdown(model))]:
                    f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(validate(p,pi,tce,f)['status'],'passed')
                v=selection_vectors(model);cases=expand_cases(model,v);mb=json.dumps(model).encode();vb=json.dumps(v).encode()
                validate_queue(make_queue(model,v,mb,vb),model,v,mb,vb)
                self.assertEqual(v['semantic_value_transport'],'cat-exact-values/v1')
                self.assertTrue(any(case['state']['state.items'] for case in v['cases']))
                domain=typed.parse(carrier)
                for case,expanded in zip(v['cases'],cases):
                    expected=[r for r in case['state']['state.items'] if r['id']==case['input']['input.selected']]
                    self.assertTrue(typed.same_in_domain(domain,_decode_vector_value(domain,expected),_decode_vector_value(domain,expanded['allowed'][0]['output']['output.items'])))
                for emit,binding in [(emit_vitest,{'schema':'cat-test-driver/v2','process':'probe','driver':'./driver'}),(emit_junit,{'schema':'cat-junit-driver-binding/v1','process':'probe','test_package':'probe','test_class':'SelectTest','driver_class':'probe.Driver'})]:
                    bp=root/'binding.json';bp.write_text(json.dumps({**binding,'semantic_value_transport':'cat-exact-values/v1'}),encoding='utf8')
                    with self.assertRaises(Blocked):emit(model,v,bp)
                    bp.write_text(json.dumps({**binding,'semantic_value_transport':'cat-exact-values/v2'}),encoding='utf8')
                    self.assertTrue(emit(model,v,bp))
                rows=[{'id':1,'enabled':True,'payload':{'tag':'json','value':{'n':Decimal('1.000000000000000000001')}}},{'id':1,'enabled':True,'payload':{'tag':'instant','value':InstantValue(Fraction(1,3))}},{'id':1,'enabled':True,'payload':{'tag':'bytes','value':[0,255]}}]
                encoded=_encode_vector_value(domain,rows)
                self.assertTrue(typed.same_in_domain(domain,rows,_decode_vector_value(domain,json.loads(json.dumps(encoded)))))
                def compare(actual):
                    request={'transport':runner_value.VERSION,'comparison':{'domain':runner_value.encode(domain),'expected':runner_value.encode(encoded)},'value':runner_value.encode(_encode_vector_value(domain,actual))}
                    return result_membership_request(json.dumps(request),result_membership_runtime_sha256())['accepted']
                self.assertTrue(compare(rows))
                self.assertFalse(compare(rows[:-1]))
                self.assertEqual(compare(list(reversed(rows))),kind=='set')

    def test_ambiguous_semantic_union_transport_is_not_guessed(self):
        from cat_compile_v2 import _encode_vector_value, _decode_vector_value
        from catlib import semantic_types as typed
        # The raw record arm could itself be a tagged Instant wire value.
        record={'type':'record','resolved':True,'fields':[{'id':'$cat_instant','presence':'required','domain':typed.parse('record<n:string,d:string>')}]}
        domain={'type':'union','variants':[typed.parse('instant'),record]}
        wire={'$cat_instant':{'n':'1','d':'3'}}
        with self.assertRaises(Blocked):_decode_vector_value(domain,wire)
        with self.assertRaises(Blocked):_encode_vector_value(domain,wire)
        from catlib.semantic_json_instant import InstantValue
        from fractions import Fraction
        with self.assertRaises(Blocked):_encode_vector_value(domain,InstantValue(Fraction(1,3)))

    def test_selection_witness_for_deep_resolved_payload(self):
        from cat_compile_v2 import parse_expr_text, _encode_vector_value, _decode_vector_value
        from catlib import semantic_types as typed, semantic_collection_relation as relation
        payload='union<record<tag:enum{"a"},value:json-object>,record<tag:enum{"b"},value:instant>>'
        for _ in range(12):payload=f'record<nested:{payload},optional[optional]:sequence<integer>>'
        for kind in ('sequence','set'):
            with self.subTest(kind=kind):
                domain=typed.parse(f'{kind}<record<id:integer,payload:{payload}>>')
                expr=parse_expr_text('filter_by(state.items,"id",0)')
                self.assertEqual(relation.operator_domain(expr,{'state.items':{'role':'state','domain':domain}}),domain)
                rows=relation.example(domain,expr)
                self.assertTrue(typed.contains(domain,rows))
                selected=relation.evaluate('filter-by',[rows,'id',0])
                self.assertTrue(0<len(selected)<len(rows))
                self.assertTrue(typed.same_in_domain(domain,selected,_decode_vector_value(domain,_encode_vector_value(domain,selected))))

    def test_scope_and_invalid_types(self):
        for opts in ({'selector_domain':'boolean'},{'selector_domain':'integer[0..]'},{'selector_domain':'nullable<integer[1..]>'},{'selector_presence':'optional'},{'rhs':'state.items'},{'rhs':'filter_by(state.items, "id", 1)'},{'peer':'wrong'}):
            with self.subTest(opts=opts),tempfile.TemporaryDirectory() as td:
                p,pi,tce,spec=fixture(Path(td),**opts)
                try:m=load(p,pi,tce,domain_specs=[spec],allow_partial=True)
                except Blocked:continue
                self.assertNotEqual(m['status'],'confirmed');self.assertFalse(m.get('intrinsic_rule_proofs'))
                with self.assertRaises(Blocked):selection_vectors(m)

    def test_existing_scoped_relation(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce,spec=fixture(Path(td));m=load(p,pi,tce,domain_specs=[spec])
            self.assertEqual(m['status'],'confirmed');self.assertEqual(len(m['intrinsic_rule_proofs']),1)
            self.assertGreaterEqual(len(selection_vectors(m)['cases']),5)

if __name__=='__main__':unittest.main()
