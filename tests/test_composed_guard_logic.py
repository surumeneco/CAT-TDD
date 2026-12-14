"""Compose existing totality, exact Presence and structural witness semantics."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
from catlib import logical_guard
from test_domain_rule_responsibility import fixture


class ComposedGuardLogic(unittest.TestCase):
    def source(self,root,rows):
        p,pi,tce,_=fixture(root,domain='record<content:bytes>')
        pi.write_text(pi.read_text(encoding='utf-8').replace(
            '| input.enabled | receive | boolean | required |',
            '| input.rows | receive | sequence<record<key:string,items:sequence<record<content:bytes>>>> | required |\n'
            '| input.key | receive | string | required |\n'
            '| input.row | receive | nullable<record<n:integer>> | required |'),encoding='utf-8')
        prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(prefix+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n'
                                     for i,(g,v) in enumerate(rows)),encoding='utf-8')
        return p,pi,tce

    def verify(self,p,pi,tce):
        m=c.load(p,pi,tce,allow_partial=True)
        self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
        self.assertEqual(m['coverage_checks']['submit']['proof_method'],logical_guard.METHOD)
        for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
            path=p.parent/name;path.write_text(body,encoding='utf-8')
            self.assertEqual(independent.validate(p,pi,tce,path)['status'],'passed')
        v=c.selection_vectors(m)
        self.assertEqual(v,c.selection_vectors(m))
        cases=c.expand_cases(m,json.loads(json.dumps(v)))
        self.assertEqual({x['source_tce'] for x in cases},{r['id'] for r in m['rules']})
        return m,cases

    def test_composes_derived_collection_nullable_and_presence(self):
        selected='filter_map_indices(input.rows,"i",record_get(sequence_at(input.rows,local.i),"key")==input.key,sequence_at(input.rows,local.i))'
        guard=f'length({selected}) == 0 and input.row == null'
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.source(Path(td),[(guard+' and is_present(input.extra)','true'),
                (guard+' and is_missing(input.extra)','false'),('not ('+guard+')','false')])
            m,cases=self.verify(p,pi,tce)
            by_rule={x['source_tce']:x for x in cases}
            self.assertIn('input.extra',by_rule['demo.r0']['input'])
            self.assertNotIn('input.extra',by_rule['demo.r1']['input'])
            self.assertTrue(by_rule['demo.r0']['allowed'][0]['output']['output.accepted'])
            # Removing a Presence branch must not prove a closed partition.
            tce.write_text('\n'.join(l for l in tce.read_text(encoding='utf-8').splitlines() if not l.startswith('| demo.r1 |'))+'\n',encoding='utf-8')
            self.assertNotEqual(c.load(p,pi,tce,allow_partial=True)['status'],'confirmed')

    def test_nested_nonempty_witness_and_unproved_read(self):
        selected='filter_map_indices(input.rows,"i",record_get(sequence_at(input.rows,local.i),"key")==input.key,sequence_at(input.rows,local.i))'
        items=f'record_get(sequence_at({selected},0),"items")'
        content=f'bytes_octets(record_get(sequence_at({items},0),"content"))'
        guard=f'length({selected})==1 and length({items})==1 and length({content})>0'
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.source(Path(td),[(guard,'true'),('not ('+guard+')','false')])
            m,cases=self.verify(p,pi,tce)
            positive=next(x for x in cases if x['source_tce']=='demo.r0')
            self.assertTrue(positive['input']['input.rows'][0]['items'][0]['content'])
            # The same unsafe expression without its index precondition cannot
            # be accepted merely because it has a satisfying concrete sample.
            unsafe=f'length({content})>0'
            tce.write_text(tce.read_text(encoding='utf-8').replace(guard,unsafe),encoding='utf-8')
            self.assertNotEqual(c.load(p,pi,tce,allow_partial=True)['status'],'confirmed')

if __name__=='__main__':unittest.main()
