"""J6/J9: declared optional JSON member, without changing its record Domain."""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from test_cat_compile_readable import write_v2
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import semantic_types as types


class OptionalJSONMember(unittest.TestCase):
    DOMAIN='record<value[optional]:json>'

    def source(self, root, domain=None, guard=None):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',
                      'input.mode | receive | '+(domain or self.DOMAIN)),encoding='utf-8')
        prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        predicate=guard or 'json_member_equals(input.mode,"value","inherit")'
        tce.write_text(prefix+f'| demo.accept | submit | `{predicate}` | 1 | `output.accepted = true` |\n'
                       f'| demo.reject | submit | `not ({predicate})` | 1 | `output.accepted = false` |\n',encoding='utf-8')
        for f in (p,pi,tce):
            f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                         .replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce

    def test_source_closure_and_independent_models(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);src=self.source(root);model=c.load(*src)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            self.assertEqual(next(f for f in model['fields'] if f['id']=='input.mode')['domain'],types.parse(self.DOMAIN))
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                path=root/name;path.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(*src,path)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':src[0].name,'pi':src[1].name,'tce':src[2].name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            gate=cat_flow.conformance_work(wp,work,'process-closure')
            self.assertEqual(gate['status'],'passed',gate)
            vectors=c.selection_vectors(model)
            self.assertEqual(len(vectors['cases']),2)
            self.assertEqual(next(v for v in vectors['cases'] if v['id']=='case.demo.accept')['input']['input.mode'],{'value':{'$cat_json':['string','inherit']}})

    def test_exact_missing_null_and_scalar_semantics(self):
        fields={'input.mode':{'role':'input','presence':'required','domain':types.parse(self.DOMAIN)}}
        for literal,positive,negatives in [('"inherit"',{'value':'inherit'},[{}, {'value':None},{'value':'Inherit'},{'value':['inherit']}]),
                                          ('null',{'value':None},[{}, {'value':False},{'value':'null'}]),
                                          ('1',{'value':Decimal('1.00')},[{}, {'value':True},{'value':'1'}])]:
            expr=c.parse_expr_text(f'json_member_equals(input.mode,"value",{literal})')
            self.assertEqual(c.inspect_expr(expr,fields,{}),'boolean')
            self.assertTrue(c.eval_expr(expr,{'input.mode':positive},{}))
            for v in negatives:self.assertFalse(c.eval_expr(expr,{'input.mode':v},{}))
        for source in ('record<value[optional]:json,at:instant>','record<value[undefined]:json>',
                       'record<other:json>','record<value[optional]:string>','nullable<record<value[optional]:json>>'):
            with self.subTest(source=source):
                fields['input.mode']['domain']=types.parse(source)
                with self.assertRaises(c.Blocked):c.inspect_expr(expr,fields,{})
        fields['input.mode']['domain']=types.parse(self.DOMAIN)
        fields['input.mode']['presence']='optional'
        with self.assertRaises(c.Blocked):c.inspect_expr(expr,fields,{})
