"""Typed lexicographic order is a relation, not a chosen tie breaker."""
import json
import tempfile
import unittest
from pathlib import Path
from test_composed_predicate_facts import fixture, c, ip, types, cat_flow, model_check
from catlib.semantic_json_instant import decode_offset_datetime

D='sequence<record<id:integer,rank:integer,at:nullable<instant>,payload:json>>'
KEYS='["rank","asc","required","at","desc","last"]'

def source(root, keys=KEYS, witness_keys=KEYS):
    p,pi,t,d=fixture(root)
    pi.write_text(pi.read_text(encoding='utf8').replace('input.x | receive | integer |','input.x | receive | '+D+' |').replace('output.y | send | integer[0..] |','output.y | send | '+D+' |'),encoding='utf8')
    t.write_text(t.read_text(encoding='utf8').split('| demo.accept |')[0]+f'| demo.accept | submit | `true` | 1 | `output.y = result_where("{D}", "r", Allowed(local.r,input.x), stable_sort_by(input.x,{witness_keys}))` |\n',encoding='utf8')
    d.write_text(d.read_text(encoding='utf8').split('| Nonnegative |')[0]+f'| Allowed | candidate: {D}, rows: {D} | ordered_permutation(candidate,rows,"{D}",{keys}) | boolean | — |\n',encoding='utf8')
    return p,pi,t,d

class OrderedPermutation(unittest.TestCase):
    def test_source_model_vectors_and_ties(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,t,d=source(root);m=c.load(p,pi,t,d,allow_partial=False)
            self.assertEqual(m['status'],'confirmed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':t.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(model_check.validate(p,pi,t,f,d)['status'],'passed')
            v=c.selection_vectors(m);cases=c.expand_cases(m,v);self.assertTrue(cases)
            self.assertTrue(any(case['input']['input.x'] for case in cases))
            self.assertTrue(all('output.y' in outcome['relations'] for case in cases for outcome in case['allowed']))
            mb=json.dumps(m).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            a=decode_offset_datetime('2025-01-01T00:00:00.000000001Z');b=decode_offset_datetime('2025-01-01T00:00:00.000000002Z')
            rows=[{'id':1,'rank':2,'at':b,'payload':{'n':1}},{'id':2,'rank':1,'at':None,'payload':{}},{'id':3,'rank':1,'at':a,'payload':{}},{'id':4,'rank':1,'at':b,'payload':{}},{'id':5,'rank':1,'at':b,'payload':{'n':1}}]
            fields={f['id']:f for f in m['fields']};defs={f['id']:f for f in m['definitions']};w=m['rules'][0]['allowed'][0]['write'][0]
            relation=c._constructive_result_descriptor(w,fields,{'input.x':rows},defs,m['rules'][0]['when'])
            good=[rows[i] for i in [3,4,2,1,0]];tie=[rows[i] for i in [4,3,2,1,0]]
            self.assertTrue(c.result_relation_accept(relation,good));self.assertTrue(c.result_relation_accept(relation,tie))
            from decimal import Decimal
            self.assertTrue(c.result_relation_accept(relation,[{**good[0]},*good[1:]]))
            self.assertTrue(c.result_relation_accept(relation,[good[0],{**good[1],'payload':{'n':Decimal('1.0')}},*good[2:]]))
            # Multiplicity remains meaningful, even if the order keys tie.
            duplicate_rows=rows+[rows[4]]
            duplicate_rel=c._constructive_result_descriptor(w,fields,{'input.x':duplicate_rows},defs,m['rules'][0]['when'])
            self.assertTrue(c.result_relation_accept(duplicate_rel,good[:2]+[good[1]]+good[2:]))
            self.assertFalse(c.result_relation_accept(duplicate_rel,good))
            for bad in (rows,good[:-1],good[:-1]+[good[0]], [good[2],*good[:2],*good[3:]], [{**good[0],'payload':{'forged':True}},*good[1:]]):
                self.assertFalse(c.result_relation_accept(relation,bad))
            d.write_text(d.read_text(encoding='utf8').replace('"desc","last"','"asc","last"'),encoding='utf8')
            self.assertNotEqual(model_check.validate(p,pi,t,root/'Model.json',d)['status'],'passed')
    def test_invalid_keys_and_false_witness(self):
        for keys,witness in [(KEYS,KEYS.replace('"desc"','"asc"')),(KEYS.replace('"last"','"required"'),KEYS),(KEYS.replace('"at"','"payload"'),KEYS),(KEYS.replace('"at"','"absent"'),KEYS),(KEYS.replace('"at"','"rank"'),KEYS),(KEYS.replace('"last"','"first"'),KEYS)]:
            with self.subTest(keys=keys,witness=witness),tempfile.TemporaryDirectory() as td:
                p,pi,t,d=source(Path(td),keys,witness)
                try:m=c.load(p,pi,t,d,allow_partial=True)
                except (c.Blocked,ValueError):continue
                self.assertNotEqual(m['status'],'confirmed')

    def test_composed_selection_and_observation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,t,d=source(root)
            binding={'trigger':'submit','pi':'demo.process.pi','operation':'submit_op',
                     'peer':'demo.user','cut':'trigger-entry','source':'synthetic.acquired-rows'}
            p.write_text(p.read_text(encoding='utf8').replace('| ID | Source | Domain |\n| --- | --- | --- |',
                '| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n| observation.rows | same-execution-observation '+json.dumps(binding,separators=(',',':'))+' | '+D+' | submit |'),encoding='utf8')
            pi.write_text(pi.read_text(encoding='utf8').replace(f'| input.x | receive | {D} | required |\n',''),encoding='utf8')
            d.write_text(d.read_text(encoding='utf8')+f'| Select | rows: {D} | filter_map_indices(rows,"i",record_get(sequence_at(rows,local.i),"rank") >= 0,sequence_at(rows,local.i)) | {D} | — |\n'
                +f'| Order | rows: {D} | stable_sort_by(rows,{KEYS}) | {D} | — |\n',encoding='utf8')
            text=t.read_text(encoding='utf8').replace('Allowed(local.r,input.x)','Allowed(local.r,Select(observation.rows))').replace(f'stable_sort_by(input.x,{KEYS})','Order(Select(observation.rows))')
            t.write_text(text,encoding='utf8')
            m=c.load(p,pi,t,d,allow_partial=False);self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(model_check.validate(p,pi,t,f,d)['status'],'passed')
            v=c.selection_vectors(m);cases=c.expand_cases(m,v);self.assertTrue(cases)
            for case in cases:
                self.assertEqual(set(case['observations']),{'observation.rows'});self.assertEqual(case['input'],{})
                self.assertIn('output.y',case['allowed'][0]['relations'])
            mb=json.dumps(m).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            t.write_text(text.replace('Order(Select(observation.rows))','Order(observation.rows)'),encoding='utf8')
            try:bad=c.load(p,pi,t,d,allow_partial=True)
            except (c.Blocked,ValueError):return
            self.assertNotEqual(bad['status'],'confirmed')

if __name__=='__main__':unittest.main()
