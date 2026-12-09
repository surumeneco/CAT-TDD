"""Existing provide-time Union predicates must not become acceptance Guards."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture, front

DOMAIN='union<record<kind:enum{ok},value:record<h:real[0..360],hex:string>>,record<kind:enum{invalid},reason:string>>'
PRED='record_get(output.result,"kind") != "ok" or (record_get(record_get(output.result,"value"),"h") >= 0 and record_get(record_get(output.result,"value"),"h") < 360 and radix_match(record_get(record_get(output.result,"value"),"hex"),"0123456789abcdef","0123456789abcdef",6,"#"))'

class ResultPIProjection(unittest.TestCase):
    def build(self,root,expr=PRED,domain=DOMAIN,presence='required',provide='provide',trigger='submit'):
        p,pi,tce,_=fixture(root)
        p.write_text(p.read_text().replace('## Interfaces\n| PI |\n| --- |\n| demo.process.pi |','## Interfaces\n| PI |\n| --- |\n| demo.process.pi |\n| demo.result.pi |'),encoding='utf-8')
        result=root/'ResultPI.md'
        result.write_text(front('pi','demo.result.pi',['demo.process.contract'])+f'''
# PI: result
## Boundary
| Peer process | Direction |
| --- | --- |
| demo.user | bidirectional |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| output.result | send | {domain} | {presence} |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| response | {provide} | {trigger} |
## Constraints
| Expression |
| --- |
| `{expr}` |
''',encoding='utf-8')
        tce.write_text(tce.read_text().replace('output.accepted = true','output.accepted = true; output.result = {"kind":"ok","value":{"h":120,"hex":"#abcdef"}}').replace('output.accepted = false','output.accepted = false; output.result = {"kind":"invalid","reason":"bad"}'),encoding='utf-8')
        return p,[pi,result],tce

    def test_valid_result_constraint_is_preserved_not_input_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.build(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(m['status'],'draft')
            self.assertEqual(len(m['unbound_pi_constraints']),1)
            self.assertEqual(m['pi_constraint_scopes'][0]['triggers'],[])
            predicate=m['pi_constraints'][0]
            for value,expected in [({'kind':'ok','value':{'h':359.5,'hex':'#abcdef'}},True),({'kind':'ok','value':{'h':360,'hex':'#abcdef'}},False),({'kind':'ok','value':{'h':120,'hex':'#ABCDEF'}},False),({'kind':'invalid','reason':'bad'},True)]:
                self.assertIs(c.eval_expr(predicate,{'output.result':value},{}),expected)
            # The selected record type is never substituted into the stored Domain.
            result=next(f for f in m['fields'] if f['id']=='output.result')
            self.assertEqual(result['domain']['type'],'union')
            self.assertNotIn('_pi_result_type_scope',result)
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            m['unbound_pi_constraints']=[];m['status']='confirmed';m['coverage_requirement']='closed';m['coverage_claim']='closed'
            out=root/'Forged.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'blocked')

    def test_invalid_projection_is_not_admitted(self):
        contrasts=[{'expr':PRED.replace('!= "ok"','!= "invalid"')}, {'expr':PRED.replace('!= "ok"','!= "unknown"')}, {'expr':PRED.replace('"h") >=','"missing") >=')},{'domain':DOMAIN.replace('kind:enum{invalid}','kind:enum{ok}')},{'presence':'optional'},{'provide':'accept'},{'expr':PRED.replace('"h") >= 0','"h") >= input.enabled')}]
        for kwargs in contrasts:
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.build(Path(td),**kwargs)
                with self.assertRaises(c.Blocked):c.load(p,pi,tce,allow_partial=True)

if __name__=='__main__':unittest.main()
