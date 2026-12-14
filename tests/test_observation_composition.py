"""Explicit Source-bound observation coordinates compose with result membership."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from test_composed_predicate_facts import fixture, c, cat_flow, model_check


def observation_source(root):
    p,pi,tce,rule=fixture(root)
    binding={'trigger':'submit','pi':'demo.process.pi','operation':'submit_op',
             'peer':'demo.user','cut':'trigger-entry','source':'synthetic.acquired-value'}
    p.write_text(p.read_text(encoding='utf-8').replace(
        '| ID | Source | Domain |\n| --- | --- | --- |',
        '| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n'
        '| observation.x | same-execution-observation '+json.dumps(binding,separators=(',',':'))+
        ' | integer | submit |'),encoding='utf-8')
    pi.write_text(pi.read_text(encoding='utf-8').replace('| input.x | receive | integer | required |\n',''),encoding='utf-8')
    tce.write_text(tce.read_text(encoding='utf-8').replace('input.x','observation.x'),encoding='utf-8')
    return p,pi,tce,rule


class ObservationComposition(unittest.TestCase):
    def test_scope_and_result_are_independent(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=observation_source(root)
            m=c.load(p,pi,tce,d,allow_partial=False)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8')
                self.assertEqual(model_check.validate(p,pi,tce,f,d)['status'],'passed')
            v=c.selection_vectors(m);cases=c.expand_cases(m,v)
            self.assertEqual({case['source_tce'] for case in cases},{'demo.accept','demo.reject'})
            for case in cases:
                self.assertEqual(case['input'],{})
                self.assertEqual(set(case['observations']),{'observation.x'})
                x=case['observations']['observation.x'];rel=case['allowed'][0]['relations']['output.y']
                self.assertTrue(c.result_relation_accept(rel,max(8,x)+10**30))
                self.assertFalse(c.result_relation_accept(rel,-1))
                if x>=0:self.assertEqual(rel['context']['observation.x']['value'],x)
            mb=json.dumps(m).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(m,v,mb,vb),m,v,mb,vb)
            # Preserve the narrower runner contract until technology-specific
            # connection/actual observation acceptance proves that scope.
            with self.assertRaises(c.Blocked):c._vector_observation_context(m,'submit',{f['id']:f for f in m['fields']},source_bindings=False)
            for key,value in [('trigger','other'),('pi','other.pi'),('operation','other_op'),('peer','other.peer'),('cut','future'),('source','')]:
                with self.subTest(key=key):
                    bad=deepcopy(m);field=next(f for f in bad['fields'] if f['id']=='observation.x')
                    data=json.loads(field['source'].split(' ',1)[1]);data[key]=value
                    field['source']='same-execution-observation '+json.dumps(data,separators=(',',':'))
                    with self.assertRaises(c.Blocked):c.expand_cases(bad,v)
                    f=root/'Forged.json';f.write_text(json.dumps(bad),encoding='utf-8')
                    self.assertNotEqual(model_check.validate(p,pi,tce,f,d)['status'],'passed')
            for mutation in ('missing','wrong-type','caller-input','unproved','undeclared'):
                with self.subTest(mutation=mutation):
                    bad=deepcopy(m);vectors=deepcopy(v);sample=vectors['cases'][0]
                    if mutation=='missing':del sample['observations']
                    elif mutation=='wrong-type':sample['observations']['observation.x']=True
                    elif mutation=='caller-input':sample['input']['observation.x']=0
                    elif mutation=='unproved':bad['effect_checks']={}
                    else:next(f for f in bad['fields'] if f['id']=='observation.x')['source']='unspecified'
                    with self.assertRaises(c.Blocked):c.expand_cases(bad,vectors)


if __name__=='__main__':unittest.main()
