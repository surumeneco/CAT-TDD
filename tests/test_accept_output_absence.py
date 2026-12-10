"""Operation-scoped absence on request does not invalidate a result frame."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture


class AcceptOutputAbsence(unittest.TestCase):
    def build(self,root,request='absent',response='required',missing=False):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text().replace('| output.accepted | send | boolean | required |',
            '| output.accepted | send | boolean | optional |').replace('## Constraints',
            '| response | provide | submit |\n\n## Operation presence\n| Operation | Field | Presence |\n| --- | --- | --- |\n'
            '| submit_op | output.accepted | '+request+' |\n| response | output.accepted | '+response+' |\n\n## Constraints'),encoding='utf-8')
        if missing:tce.write_text(tce.read_text().replace('output.accepted = false','state.ready = false'),encoding='utf-8')
        return p,pi,tce

    def test_request_absent_response_required(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.build(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['presence_unproven'],[])
            self.assertEqual(m['status'],'confirmed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')

    def test_missing_or_disallowed_response_and_unproved_request(self):
        for kw in ({'missing':True},{'response':'absent'},{'request':'required'},{'request':'optional'},{'request':'undefined'}):
            with self.subTest(kw=kw), tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce=self.build(root,**kw)
                m=c.load(p,pi,tce,allow_partial=True)
                self.assertEqual(m['presence_unproven'],['output.accepted'])
                self.assertEqual(m['status'],'draft')
                out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
                m['presence_unproven']=[];m['status']='confirmed';m['coverage_requirement']='closed';m['coverage_claim']='closed'
                out.write_text(json.dumps(m),encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'blocked')


if __name__=='__main__':unittest.main()
