"""Pure typed DomainRule calls compose with existing deterministic Effect operators."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
import test_typed_domain_rule

class TypedEffectComposition(unittest.TestCase):
    def fixture(self,root,expr,domain,target):
        p,pi,tce,rule=test_typed_domain_rule.TypedDomainRule().source(root,expr,domain,target)
        text=rule.read_text(encoding='utf-8')
        text+='| Wrap | x: integer | {"v":Twice(x)} | record<v:integer> |\n'
        text+='| Echo | x: string | x | string |\n'
        text+='| AddValue | xs: set<string>, x: string | set_add(xs,x) | set<string> |\n'
        rule.write_text(text,encoding='utf-8')
        return p,pi,tce,rule

    def test_composed_effect_source_and_models(self):
        cases=[('Twice(input.value)+1','integer','integer'),
               ('{"v":Twice(input.value)}','integer','record<v:integer>'),
               ('record_get(Wrap(input.value),"v")','integer','integer'),
               ('set_add(input.value,Echo("x"))','set<string>','set<string>'),
               ('AddValue(input.value, Echo("x"))','set<string>','set<string>'),
               ('sequence_append(input.value,Twice(1))','sequence<integer>','sequence<integer>')]
        for expr,domain,target in cases:
            with self.subTest(expr=expr),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.fixture(root,expr,domain,target)
                m=c.load(p,pi,tce,rule,allow_partial=True)
                self.assertEqual(m['status'],'confirmed',m.get('effect_checks'))
                for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')

    def test_nested_call_wrong_arguments_and_result_rejected(self):
        cases=[('Twice(true)+1','integer','integer'),
               ('{"v":Echo("x")}','integer','record<v:integer>'),
               ('record_get(Wrap(input.value),"missing")','integer','integer'),
               ('set_add(input.value,Twice(1))','set<string>','set<string>'),
               ('AddValue(input.value, Twice(1))','set<string>','set<string>'),
               ('sequence_append(input.value,Echo("x"))','sequence<integer>','sequence<integer>')]
        for expr,domain,target in cases:
            with self.subTest(expr=expr),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.fixture(root,expr,domain,target)
                try: m=c.load(p,pi,tce,rule,allow_partial=True)
                except c.Blocked:continue
                self.assertEqual(m['status'],'draft')
                self.assertTrue(m['unverified_effect_ids'])
                forged={k:{'result':'proved'} for k in m['effect_checks']}
                m.update(status='confirmed',unverified_effect_ids=[],effect_checks=forged)
                out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
                with patch('cat_model_conformance._effect_totality_checks',return_value=forged):
                    self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'blocked')

if __name__=='__main__':unittest.main()
