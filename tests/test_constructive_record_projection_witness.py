"""A record witness proves existence without constraining other result members."""
import json
import tempfile
import unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
from catlib import semantic_types as t, independent_effect_proof as audit
from test_cat_compile_readable import write_v2

CARRIER='record<kind:enum{ok},value:record<bytes:bytes>,note:string>'
EXPR='result_where("'+CARRIER+'","r",bytes_equal(record_get(record_get(local.r,"value"),"bytes"),input.raw),{"kind":"ok","value":{"bytes":input.raw},"note":"witness"})'

class ConstructiveRecordProjectionWitness(unittest.TestCase):
    def test_projection_of_constructed_witness_and_no_narrowing(self):
        fields={'input.raw':{'id':'input.raw','role':'input','presence':'required','domain':t.parse('bytes')},
                'input.other':{'id':'input.other','role':'input','presence':'required','domain':t.parse('bytes')},
                'output.result':{'id':'output.result','role':'output','presence':'required','domain':t.parse(CARRIER)}}
        rule={'when':{'literal':True}}
        def check(expr,expected):
            write={'target':'output.result','expr':c.parse_expr_text(expr)}
            self.assertEqual(c._finite_result_relation_check(rule,write,fields,{},4096)['result']=='proved',expected)
            self.assertEqual(audit._certifies(rule,write,fields,{}, {},4096),expected)
            return write
        write=check(EXPR,True)
        check(EXPR.replace('{"bytes":input.raw}','{"bytes":input.other}'),False)
        check(EXPR.replace('record_get(local.r,"value")','record_get(local.r,"missing")'),False)
        check(EXPR.replace('"note":"witness"','"note":false'),False)
        descriptor=c._constructive_result_descriptor(write,fields,{'input.raw':[0]},{},{'literal':True})
        self.assertNotIn('witness',descriptor)
        self.assertTrue(c.result_relation_accept(descriptor,{'kind':'ok','value':{'bytes':[0]},'note':'anything'}))
        self.assertFalse(c.result_relation_accept(descriptor,{'kind':'ok','value':{'bytes':[1]},'note':'witness'}))


    def test_formal_source_model_and_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=write_v2(root,False)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.raw | receive | bytes').replace('output.accepted | send | boolean','output.result | send | '+CARRIER),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+'| demo.accept | submit | `true` | 1 | `output.result = '+EXPR+'` |\n',encoding='utf-8')
            for f in (p,pi,tce):
                f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
            model=c.load(p,pi,tce)
            self.assertEqual(model['status'],'confirmed')
            for name in ('Model.json','Model.md'):
                out=root/name
                c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out)['status'],'passed')
            vectors=c.selection_vectors(model)
            cases=c.expand_cases(model,vectors)
            self.assertTrue(cases)
            for case in cases:
                for allowed in case['allowed']:
                    descriptor=allowed['relations']['output.result']
                    self.assertNotIn('witness',descriptor)
                    self.assertTrue(c.result_relation_accept(descriptor,{'kind':'ok','value':{'bytes':case['input']['input.raw']},'note':'arbitrary'}))
            mb=json.dumps(model).encode();vb=json.dumps(vectors).encode()
            c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
