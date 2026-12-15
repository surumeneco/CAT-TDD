"""Explicit integer-vector ordering and typed multiset equivalence."""
import json
import tempfile
import unittest
from pathlib import Path
from test_projected_order_relation import source, D, KEY, KEYS
from test_composed_predicate_facts import c, ip, types, cat_flow, model_check
from test_typed_semantic_rule import definition
from catlib import typed_domain_rule as dr, semantic_standard as std

class LexicalOrderMultiset(unittest.TestCase):
    def test_typed_multiset_and_explicit_code_unit_keys(self):
        for sym in (c._typed_rule_symbolic, ip._typed_rule_symbolic):
            for body,ds,result in [
                ('utf16_units(x)', ['string'], 'sequence<integer[0..65535]>'),
                ('same_multiset("sequence<record<k:string>>",x,y)',
                 ['sequence<record<k:string>>']*2, 'boolean'),
            ]:
                params=['x','y'][:len(ds)]
                self.assertEqual(dr.verify_definitions({'F':definition('F',params,ds,body,result)},sym,c.inspect_expr),{'F'})
            for body,ds,result in [
                ('utf16_units(x)', ['integer'], 'sequence<integer[0..65535]>'),
                ('same_multiset("set<integer>",x,y)', ['set<integer>']*2, 'boolean'),
                ('same_multiset("sequence<integer>",x,y)', ['sequence<string>']*2, 'boolean'),
                ('same_multiset("sequence<union<integer,enum{1}>>",x,y)',
                 ['sequence<union<integer,enum{1}>>']*2, 'boolean'),
            ]:
                with self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({'F':definition('F',['x','y'][:len(ds)],ds,body,result)},sym,c.inspect_expr)
        self.assertEqual(std.evaluate('utf16-units',['A😀\ud800']),[65,55357,56832,55296])
        eq=lambda a,b:std.evaluate('same-multiset',['sequence<record<k:string>>',a,b])
        a,b={'k':'a'},{'k':'b'}
        self.assertTrue(eq([a,b,a],[b,a,a]))
        self.assertFalse(eq([a,b,a],[a,b,b]))
        self.assertFalse(eq([a,b],[b,a,a]))
        self.assertTrue(eq([],[]))

    def test_projected_lexical_key_source_model_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,t,d=source(root)
            vector_key=KEY.replace('integer[0..]','sequence<integer[0..65535]>')
            for f in (t,d):
                f.write_text(f.read_text(encoding='utf-8').replace(KEY,vector_key)
                 .replace('utf16_length(name) | integer[0..]','utf16_units(name) | sequence<integer[0..65535]>')
                 .replace('{"rank": 0,','{"rank": [],'),encoding='utf-8')
            m=c.load(p,pi,t,d,allow_partial=False)
            self.assertEqual(m['status'],'confirmed')
            work={'id':'demo.lexical','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':t.name,'domain_rule':d.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(model_check.validate(p,pi,t,f,d)['status'],'passed')
            v=c.selection_vectors(m);mb=json.dumps(m).encode();vb=json.dumps(v).encode()
            self.assertTrue(c.expand_cases(m,v));c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            rows=[{'id':i,'name':n,'at':None,'payload':{}} for i,n in enumerate(['ab','a','', 'a','😀','\ue000'])]
            fields={f['id']:f for f in m['fields']};defs={f['id']:f for f in m['definitions']}
            write=m['rules'][0]['allowed'][0]['write'][0]
            relation=c._constructive_result_descriptor(write,fields,{'input.x':rows},defs,m['rules'][0]['when'])
            good=[rows[i] for i in (2,1,3,0,4,5)]
            tie=[rows[i] for i in (2,3,1,0,4,5)]
            for actual in (good,tie):self.assertTrue(c.result_relation_accept(relation,actual))
            for actual in (rows,good[:-1],good[:-1]+[good[0]]):self.assertFalse(c.result_relation_accept(relation,actual))

    def test_direct_vector_order_and_implicit_order_rejection(self):
        from catlib import semantic_collection_relation as rel
        keys=['k','desc','first']
        d='sequence<record<k:nullable<sequence<integer>>,id:integer>>'
        rows=[{'k':k,'id':i} for i,k in enumerate([[1],[1,2],None,[],[2],[-1]])]
        want=[rows[i] for i in (2,4,1,0,5,3)]
        self.assertEqual(rel.evaluate('stable-sort-by',[rows,keys]),want)
        self.assertTrue(rel.evaluate('ordered-permutation',[want,rows,d,keys]))
        for v in ('text',[True],[1.5],[[]]):
            with self.assertRaises(ValueError):rel.evaluate('stable-sort-by',[[{'k':v}],['k','asc','required']])
