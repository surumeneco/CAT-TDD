"""Preserve admitted single UTF-16 surrogate units through CAT artifacts."""
import json
import tempfile
import unittest
from pathlib import Path
from test_cat_compile_readable import write_v2
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import decimal_integer, semantic_json_instant as codec

class UTF16JSONTransport(unittest.TestCase):
    def test_json_strings_and_exact_integers(self):
        for value in ('', '日本語😀', '\ud800', '\udfff', 'a\ud800b',
                      {'\ud800': ['x\udfff', '\u0000', '日本語😀']},
                      codec.encode_json_transport({'s': '\ud800'}),
                      {'n': 10**5000, 's': '\ud800'}):
            encoded=decimal_integer.dumps(value, ensure_ascii=False, sort_keys=True)
            self.assertEqual(decimal_integer.loads(encoded.encode('utf-8').decode('utf-8')), value)
        normal={'text': '日本語😀', 'n': 123}
        self.assertEqual(decimal_integer.dumps(normal, ensure_ascii=False),
                         json.dumps(normal, ensure_ascii=False))

    def test_source_model_and_vector_preserve_single_unit(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); p, pi, tce=write_v2(root, False)
            p.write_text(p.read_text(encoding='utf-8').replace('| state.ready | boolean |\n',''),encoding='utf-8')
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                'input.enabled | receive | boolean', 'input.value | receive | string'),encoding='utf-8')
            guard=r'input.value == "\ud800"'
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                f'| demo.accept | submit | `{guard}` | 1 | `output.accepted = true` |\n'+
                f'| demo.reject | submit | `not ({guard})` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            for f in (p,pi,tce):
                f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                    .replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
            model=c.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                dest=root/name
                c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest)['status'],'passed')
            vec=root/'Vectors.json'
            vectors=c.selection_vectors(model)
            c.write(vec,decimal_integer.dumps(vectors,ensure_ascii=False),False)
            self.assertEqual(decimal_integer.loads(vec.read_text(encoding='utf-8')),vectors)
            cases=c.expand_cases(model,vectors)
            self.assertTrue(any(case['input']['input.value']=='\ud800' for case in cases))

if __name__=='__main__':unittest.main()
