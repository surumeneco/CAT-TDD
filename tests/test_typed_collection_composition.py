"""Compose the existing pure selection/permutation and index operators."""
import json
import tempfile
import unittest
from pathlib import Path
from test_composed_predicate_facts import c, ip, types, definition, fixture, cat_flow, model_check
from catlib import typed_domain_rule as rules

D_TEXT = 'sequence<record<id:integer,rank:integer,enabled:boolean>>'
D = types.parse(D_TEXT)
S = types.parse('sequence<integer>')
B = types.parse('boolean')
DEFINITIONS = [
    ('Select', [('rows',D_TEXT)], 'filter_by(rows,"enabled",true)', D_TEXT),
    ('Join', [('rows',D_TEXT),('keys','sequence<integer>')],
     'filter_map_indices(rows,"i",any_indices(keys,"j",record_get(sequence_at(rows,local.i),"id")==sequence_at(keys,local.j)),sequence_at(rows,local.i))', D_TEXT),
    ('Distinct', [('rows',D_TEXT)],
     'filter_map_indices(rows,"i",not any_indices(rows,"j",local.j<local.i and record_get(sequence_at(rows,local.j),"id")==record_get(sequence_at(rows,local.i),"id")),sequence_at(rows,local.i))', D_TEXT),
    ('Order', [('rows',D_TEXT)], 'stable_sort_by(rows,"rank","asc")', D_TEXT),
    ('Compose', [('rows',D_TEXT),('keys','sequence<integer>')], 'Order(Distinct(Join(Select(rows),keys)))', D_TEXT),
]


def source(root, definitions=DEFINITIONS, result=D_TEXT):
    p,pi,tce,d=fixture(root)
    pi.write_text(pi.read_text(encoding='utf-8').replace(
        '| input.x | receive | integer | required |',
        f'| input.rows | receive | {D_TEXT} | required |\n| input.keys | receive | sequence<integer> | required |').replace(
        '| output.y | send | integer[0..] | required |',f'| output.y | send | {result} | required |'),encoding='utf-8')
    tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                   '| demo.accept | submit | `true` | 1 | `output.y = Compose(input.rows,input.keys)` |\n',encoding='utf-8')
    d.write_text(d.read_text(encoding='utf-8').split('| Nonnegative |')[0]+''.join(
        f'| {name} | '+', '.join(f'{n}: {t}' for n,t in params)+f' | {body} | {target} | — |\n'
        for name,params,body,target in definitions),encoding='utf-8')
    return p,pi,tce,d


def defs(rows=DEFINITIONS):
    return {name:definition(name,[n for n,t in params],[types.parse(t) for n,t in params],types.parse(target),body)
            for name,params,body,target in rows}


class TypedCollectionComposition(unittest.TestCase):
    def test_source_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=source(root)
            m=c.load(p,pi,tce,d,allow_partial=False)
            self.assertEqual(m['status'],'confirmed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(model_check.validate(p,pi,tce,f,d)['status'],'passed')
            v=c.selection_vectors(m);self.assertEqual(v,c.selection_vectors(m))
            mb=json.dumps(m).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            cases=c.expand_cases(m,v);self.assertTrue(cases)
            self.assertTrue(all('output.y' in a['output'] for case in cases for a in case['allowed']))
            # Concrete evaluation compares to an independent reference over the
            # same source semantics, including empty, unmatched, duplicate and tie cases.
            records=[{'id':1,'rank':5,'enabled':True},{'id':2,'rank':2,'enabled':True},
                     {'id':1,'rank':1,'enabled':True},{'id':3,'rank':2,'enabled':True},
                     {'id':4,'rank':0,'enabled':False},{'id':5,'rank':0,'enabled':True}]
            for rows,keys in [([],[]),(records,[]),(records,[1,2,3,4,4]),(records,[5]),(records,[999])]:
                expected=[];seen=set()
                for row in rows:
                    if row['enabled'] and row['id'] in keys and row['id'] not in seen:
                        seen.add(row['id']);expected.append(row)
                expected.sort(key=lambda row:row['rank'])
                self.assertEqual(c.eval_expr(c.parse_expr_text('Compose(input.rows,input.keys)'),
                    {'input.rows':rows,'input.keys':keys},defs()),expected)
            d.write_text(d.read_text(encoding='utf-8').replace('stable_sort_by(rows,"rank","asc")','stable_sort_by(rows,"rank","desc")'),encoding='utf-8')
            self.assertNotEqual(model_check.validate(p,pi,tce,root/'Model.json',d)['status'],'passed')

    def test_wrong_key_selector_and_result_domain(self):
        for original,replacement in [('stable_sort_by(rows,"rank","asc")','stable_sort_by(rows,"missing","asc")'),
             ('stable_sort_by(rows,"rank","asc")','stable_sort_by(rows,"enabled","asc")'),
             ('filter_by(rows,"enabled",true)','filter_by(rows,"enabled",1)'),
             ('filter_by(rows,"enabled",true)','filter_by(rows,"missing",true)')]:
            changed=[(name,params,body.replace(original,replacement),target) for name,params,body,target in DEFINITIONS]
            for symbolic in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
                with self.subTest(replacement=replacement,symbolic=symbolic.__module__),self.assertRaises((rules.RuleError,c.Blocked,types.DomainError)):
                    rules.verify_definitions(defs(changed),symbolic,c.inspect_expr)
        narrow='sequence<record<id:integer,rank:integer[0..],enabled:boolean>>'
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce,d=source(Path(td),result=narrow)
            self.assertNotEqual(c.load(p,pi,tce,d,allow_partial=True)['status'],'confirmed')


if __name__=='__main__':unittest.main()
