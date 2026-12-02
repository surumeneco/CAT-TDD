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
