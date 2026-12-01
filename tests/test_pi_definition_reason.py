"""A PI field's optional definition reason is Source-bound, not a waiver."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts')]
import cat_compile_v2 as compiler
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture

class PIDefinitionReason(unittest.TestCase):
    def fixture(self,root,reason='Compatibility | external peer',column='Definition reason'):
        p,pi,tce,_=fixture(root)
        text=pi.read_text(encoding='utf-8')
        text=text.replace('| ID | Direction | Domain | Presence |',f'| ID | Direction | Domain | Presence | {column} |')
        text=text.replace('| --- | --- | --- | --- |','| --- | --- | --- | --- | --- |',1)
        for key in ('input.enabled','output.accepted','input.extra'):
            rows=text.splitlines()
            i=next(i for i,l in enumerate(rows) if l.startswith('| '+key+' |'))
            rows[i]=rows[i]+' '+(reason.replace('|','\\|') if key=='output.accepted' else '')+' |'
            text='\n'.join(rows)+'\n'
        pi.write_text(text,encoding='utf-8')
        return p,pi,tce

    def test_reason_preserved_by_json_and_markdown_source_validation(self):
        for column in ('Definition reason','定義理由'):
            with self.subTest(column=column), tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce=self.fixture(root,column=column)
                m=compiler.load(p,pi,tce,allow_partial=True)
                field=next(f for f in m['fields'] if f['id']=='output.accepted')
                self.assertEqual(field['definition_reason'],'Compatibility | external peer')
                for name,body in [('Model.json',json.dumps(m)),('Model.md',compiler.render_model_markdown(m))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
                    out.write_text(body.replace('Compatibility','Forged'),encoding='utf-8')
                    self.assertNotEqual(validate(p,pi,tce,out)['status'],'passed')

    def test_duplicate_reason_columns_rejected(self):
        for extra in ('Definition reason','定義理由'):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as td:
                p,pi,tce=self.fixture(Path(td))
                text=pi.read_text(encoding='utf-8').replace('| Definition reason |','| Definition reason | '+extra+' |').replace('| --- | --- | --- | --- | --- |','| --- | --- | --- | --- | --- | --- |',1)
                pi.write_text(text,encoding='utf-8')
                with self.assertRaisesRegex(compiler.Blocked,'duplicate PI definition reason column'):
                    compiler.load(p,pi,tce,allow_partial=True)

    def test_blank_reason_does_not_create_meaning(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.fixture(root,'    ')
            m=compiler.load(p,pi,tce,allow_partial=True)
            self.assertTrue(all('definition_reason' not in f for f in m['fields']))
            self.assertNotIn('Definition reason',compiler.render_model_markdown(m))

    def test_model_cannot_forge_new_reason_or_attach_to_process_state(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.fixture(root,'')
            m=compiler.load(p,pi,tce,allow_partial=True);out=root/'Model.json'
            for ident in ('output.accepted','state.ready'):
                with self.subTest(ident=ident):
                    altered=json.loads(json.dumps(m));next(f for f in altered['fields'] if f['id']==ident)['definition_reason']='invented'
                    out.write_text(json.dumps(altered),encoding='utf-8')
                    try:result=validate(p,pi,tce,out)
                    except compiler.Blocked:continue
                    self.assertNotEqual(result['status'],'passed')

if __name__=='__main__':unittest.main()
