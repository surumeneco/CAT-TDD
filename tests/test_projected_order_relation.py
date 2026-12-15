"""An explicit, total key projection orders original values, never a new carrier."""
import json
import tempfile
import unittest
from pathlib import Path
from test_ordered_permutation_relation import source as base_source, D as OLD_D, KEYS as OLD_KEYS
from test_composed_predicate_facts import c, ip, types, cat_flow, model_check
from catlib.semantic_json_instant import decode_offset_datetime

ROW='record<id:integer,name:string,at:nullable<instant>,payload:json>'
D='sequence<'+ROW+'>'
KEY='record<rank:integer[0..],at:nullable<instant>>'
KEYS='["rank","asc","required","at","desc","last"]'


def source(root, wrong_witness=False, bad_key=False, implicit_string=False):
    p,pi,t,d=base_source(root)
    for f in (pi,t,d):
        f.write_text(f.read_text(encoding='utf-8').replace(OLD_D,D),encoding='utf-8')
    projection='Key(local.row)'
    candidate='Key(local.other)' if not wrong_witness else 'Other(local.other)'
    witness=f'stable_sort_by(input.x,{KEYS},"other","{KEY}",{candidate})'
    allowed=f'ordered_permutation(candidate,rows,"{D}",{KEYS},"row","{KEY}",{projection})'
    if implicit_string:
        witness='stable_sort_by(input.x,["name","asc","required"])'
        allowed=f'ordered_permutation(candidate,rows,"{D}",["name","asc","required"])'
    t.write_text(t.read_text(encoding='utf-8').replace(f'stable_sort_by(input.x,{OLD_KEYS})',witness),encoding='utf-8')
    prefix=d.read_text(encoding='utf-8').split('| Allowed |')[0]
    expr='{"rank": Rank(record_get(row,"name")), "at": record_get(row,"at")}'
    if bad_key:expr='{"rank": -1, "at": record_get(row,"at")}'
    d.write_text(prefix+
        '| Rank | name: string | utf16_length(name) | integer[0..] | — |\n'+
        f'| Key | row: {ROW} | {expr} | {KEY} | — |\n'+
        f'| Other | row: {ROW} | {{"rank": 0, "at": record_get(row,"at")}} | {KEY} | — |\n'+
        f'| Allowed | candidate: {D}, rows: {D} | {allowed} | boolean | — |\n',
        encoding='utf-8')
    return p,pi,t,d


class ProjectedOrder(unittest.TestCase):
    def test_total_projection_source_model_queue_and_membership(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,t,d=source(root)
            m=c.load(p,pi,t,d,allow_partial=False)
            self.assertEqual(m['status'],'confirmed')
            work={'id':'demo.projected-order','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':t.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(model_check.validate(p,pi,t,f,d)['status'],'passed')
            v=c.selection_vectors(m);cases=c.expand_cases(m,v)
            self.assertTrue(cases)
            mb=json.dumps(m).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            a=decode_offset_datetime('2025-01-01T00:00:00.000000001Z')
            b=decode_offset_datetime('2025-01-01T00:00:00.000000002Z')
            rows=[
                {'id':1,'name':'😀','at':b,'payload':{'n':1}},
                {'id':2,'name':'a','at':None,'payload':{}},
                {'id':3,'name':'b','at':a,'payload':{}},
                {'id':4,'name':'x','at':b,'payload':{}},
                {'id':5,'name':'y','at':b,'payload':{'n':1}},
            ]
            fields={f['id']:f for f in m['fields']};defs={f['id']:f for f in m['definitions']}
            write=m['rules'][0]['allowed'][0]['write'][0]
            guard=m['rules'][0]['when']
            good=[rows[i] for i in (3,4,2,1,0)]
            tie=[rows[i] for i in (4,3,2,1,0)]
            for input_rows,yes,no in [
                (rows,[good,tie],[rows,good[:-1],good[:-1]+[good[0]],[{**good[0],'name':'z'},*good[1:]]]),
                (rows+[rows[4]],[good[:2]+[good[1]]+good[2:]],[good]),
                ([],[[]],[[rows[0]]]),
            ]:
                relation=c._constructive_result_descriptor(write,fields,{'input.x':input_rows},defs,guard)
                for actual in yes:self.assertTrue(c.result_relation_accept(relation,actual))
                for actual in no:self.assertFalse(c.result_relation_accept(relation,actual))
            # The projection is part of the independently source-bound meaning.
            d.write_text(d.read_text(encoding='utf-8').replace('utf16_length(name)','0'),encoding='utf-8')
            self.assertNotEqual(model_check.validate(p,pi,t,root/'Model.json',d)['status'],'passed')

    def test_mismatched_projection_and_unproved_keys_do_not_pass(self):
        for options in ({'wrong_witness':True},{'bad_key':True},{'implicit_string':True}):
            with self.subTest(options=options),tempfile.TemporaryDirectory() as td:
                p,pi,t,d=source(Path(td),**options)
                try:m=c.load(p,pi,t,d,allow_partial=True)
                except (c.Blocked,ValueError):continue
                self.assertNotEqual(m['status'],'confirmed')


if __name__=='__main__':unittest.main()
