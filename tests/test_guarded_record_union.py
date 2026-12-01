"""Exact integer Guard bounds constrain constructed Effect values."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from cat_compile_v2 import Blocked,load,render_model_markdown,parse_expr_text,_guarded_source_domain
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies

class GuardedRecordUnion(unittest.TestCase):
    def fixture(self,root,guard):
        def source(kind,id_,body,refs='[]'):
            p=root/(kind+'.md')
            p.write_text(f"---\ncat_version: '0.3'\nkind: {kind}\nid: {id_}\nstatus: draft\nprocess: demo.process\nsource_refs: [\"https://github.com/surumeneco/CAT-TDD/issues/271\"]\ndecision_ref: ''\nrefs: {refs}\nsemantic_contract: markdown-v2\nlanguage: en\n---\n"+body,encoding='utf-8')
            return p
        p=source('process','demo.process.contract', '''# Process
## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| demo.process.pi |
## State
| ID | Domain |
| --- | --- |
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
''')
        pi=source('pi','demo.process.pi','''# PI
## Boundary
| Peer process | Direction |
| --- | --- |
| demo.user | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| input.number | receive | integer | required |
| output.result | send | union<record<kind:enum{ok},value:integer[0..10]>,record<kind:enum{error},reason:string>> | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| submit_op | accept | submit |
## Constraints
| Expression |
| --- |
''','["demo.process.contract"]')
        tce=source('tce','demo.process.tce',f'''# TCE
Coverage requirement: closed
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | ---: | --- |
| demo.accept | submit | `{guard}` | 1 | `output.result = {{"kind":"ok","value":input.number}}` |
| demo.reject | submit | `not ({guard})` | 1 | `output.result = {{"kind":"error","reason":"range"}}` |
''','["demo.process.pi"]')
        return p,pi,tce
    def test_closed_guard_range(self):
        for guard in ('input.number >= 0 and input.number <= 10','-1 < input.number and 11 > input.number','input.number == 5'):
            with self.subTest(guard=guard),tempfile.TemporaryDirectory() as td:
                root=Path(td);src=self.fixture(root,guard);m=load(*src,allow_draft=True,allow_partial=True)
                self.assertEqual(m['unverified_effect_ids'],[])
                self.assertEqual(m['coverage_requirement'],'closed')
                for name,data in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                    dest=root/name;dest.write_text(data,encoding='utf-8')
                    self.assertEqual(validate(*src,dest,allow_draft=True)['status'],'passed')
    def test_unsafe_guards_not_accepted(self):
        for guard in ('input.number >= 0','input.number >= 0 or input.number <= 10','input.number >= 11 and input.number <= 10','input.number >= 0 and input.number <= 11'):
            with self.subTest(guard=guard),tempfile.TemporaryDirectory() as td:
                with self.assertRaisesRegex(Blocked,'Domain inclusion unproved'):
                    load(*self.fixture(Path(td),guard),allow_draft=True,allow_partial=True)
    def test_independent_refuses_forged_positive(self):
        fields={'input.number':{'id':'input.number','role':'input','presence':'required','domain':{'type':'integer'}},
                'output.result':{'id':'output.result','role':'output','domain':{'type':'integer','min':0,'max':10}}}
        write={'target':'output.result','expr':{'ref':'input.number'}}
        for text,expected in [('input.number >= 0 and input.number <= 10',True),
                              ('input.number >= 0 or input.number <= 10',False),
                              ('input.number >= 0 and input.number <= 11',False)]:
            self.assertEqual(_certifies({'when':parse_expr_text(text)},write,fields,{}, {'input.number':'required'}),expected)
    def test_no_refinement_for_other_or_disjunction(self):
        d={'type':'integer'}
        for guard in ('input.other >= 0','input.number >= 0 or input.number <= 10','input.number > 10 and input.number < 0'):
            self.assertEqual(_guarded_source_domain(d,parse_expr_text(guard),'input.number'),d)

if __name__=='__main__':unittest.main()
