"""Typed definitions use the existing declared Domain algebra, not a second type system."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as ip, semantic_types as types
from test_typed_domain_rule import definition
import test_typed_domain_rule
from test_domain_rule_responsibility import front
from test_named_type_resolution import spec

class TypedStructuralSignature(unittest.TestCase):
    def test_structural_signature_and_subtyping(self):
        good=[('enum{a,b}','string','x'),('integer[0..2]','nullable<integer>','x'),
              ('record<kind:enum{a},n:integer>','union<record<kind:enum{a},n:integer>,record<kind:enum{b},s:string>>','x'),
              ('record<kind:enum{a,b},n[optional]:integer>','record<kind:string,n[optional]:integer>','x'),
              ('sequence<nullable<enum{a,b}>>','sequence<nullable<string>>','x'),
              ('integer','nullable<integer>','x+1'),('integer','nullable<integer>','null')]
        bad=[('enum{a,b}','enum{a}','x'),('nullable<integer>','integer','x'),
             ('record<n[optional]:integer>','integer','record_get(x,"n")'),
             ('union<record<kind:enum{a},n:integer>,record<kind:enum{b},s:string>>','integer','record_get(x,"n")'),
             ('sequence<nullable<integer>>','sequence<integer>','x'),('ref<Unknown>','integer','x')]
        for engine in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for source,target,body in good:
                with self.subTest(source=source,target=target,engine=engine.__module__):
                    ds={'F':definition('F',['x'],[types.parse(source)],types.parse(target),body)}
                    self.assertEqual(dr.verify_definitions(ds,engine,c.inspect_expr),{'F'})
            for source,target,body in bad:
                with self.subTest(source=source,target=target,engine=engine.__module__):
                    ds={'F':definition('F',['x'],[types.parse(source)],types.parse(target),body)}
                    with self.assertRaises((dr.RuleError,c.Blocked,types.DomainError)):
                        dr.verify_definitions(ds,engine,c.inspect_expr)

    def test_named_structural_source_model_and_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,rule=test_typed_domain_rule.TypedDomainRule().source(root,'Copy(input.value)','ref<Row>','ref<Row>')
            ds=spec(root,'| Row | union<record<kind:enum{a},n:nullable<integer>>,record<kind:enum{b},s:string>> |\n')
            ds.write_text(ds.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''",'decision_ref: test-only-decision'),encoding='utf-8')
            rule.write_text(front('domain-rule','demo.domain')+'''\n# Domain Rule\n## Definitions\n| ID | Parameters | Expression | Result Domain |\n| --- | --- | --- | --- |\n| Copy | x: ref<Row> | x | ref<Row> |\n''',encoding='utf-8')
            m=c.load(p,pi,tce,rule,domain_specs=[ds],allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            d=m['definitions'][0]
            self.assertEqual(d['param_domains'][0]['definition_source'],'demo.types')
            self.assertEqual(d['param_domains'][0],d['result_domain'])
            defs={'Copy':d};v={'kind':'a','n':None}
            self.assertEqual(c.eval_expr(c.parse_expr_text('Copy(input.value)'),{'input.value':v},defs),v)
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,out,rule,domain_specs=[ds])['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'domain_specs':[ds.name],'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            d['result_domain']['definition_sha256']='0'*64
            out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(independent.validate(p,pi,tce,out,rule,domain_specs=[ds])['status'],'blocked')
            with self.assertRaises(c.Blocked):c.load(p,pi,tce,rule,allow_partial=True)

if __name__=='__main__':unittest.main()
