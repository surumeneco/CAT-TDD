"""All source Outcomes must satisfy their own provided PI predicate."""
import json
import tempfile
import unittest
from pathlib import Path
import test_result_pi_projection as fixture_module
import cat_compile_v2 as c
from cat_model_conformance import validate


class ResultPIOutcomes(unittest.TestCase):
    def build(self, root, h='120', code='"#abcdef"', alternatives=False):
        p,pis,tce=fixture_module.ResultPIProjection().build(root)
        text=tce.read_text(encoding='utf-8')
        text=text.replace('"h":120','"h":'+h).replace('"hex":"#abcdef"','"hex":'+code)
        if alternatives:
            line=next(l for l in text.splitlines() if '"kind":"ok"' in l)
            text=text.replace(line,line+'\n'+line.replace('| 1 |','| 2 |').replace('"h":'+h,'"h":360'))
        tce.write_text(text,encoding='utf-8')
        return p,pis,tce

    def check(self,root,p,pis,tce,passed):
        model=c.load(p,pis,tce,allow_partial=True)
        self.assertEqual(model['unbound_pi_constraints']==[],passed,model['unbound_pi_constraints'])
        self.assertEqual(model['status'],'confirmed' if passed else 'draft')
        self.assertEqual(model['pi_constraint_scopes'][0]['triggers'],[])
        for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
            path=root/name;path.write_text(body,encoding='utf-8')
            self.assertEqual(validate(p,pis,tce,path)['status'],'passed')
        if not passed:
            model['unbound_pi_constraints']=[];model['status']='confirmed';model['coverage_requirement']='closed';model['coverage_claim']='closed'
            path=root/'forged.json';path.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(validate(p,pis,tce,path)['status'],'blocked')
        return model

    def test_literal_result_and_radix_encode(self):
        for code in ['"#abcdef"','radix_encode(11259375,"0123456789abcdef",6,"#")']:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as td:
                root=Path(td);self.check(root,*self.build(root,code=code),True)

    def test_invalid_bounds_grammar_and_any_alternative(self):
        for kw in [{'h':'360'},{'code':'"#ABCDEF"'},{'code':'radix_encode(11259375,"0123456789ABCDEF",6,"#")'},{'alternatives':True}]:
            with self.subTest(kw=kw), tempfile.TemporaryDirectory() as td:
                root=Path(td);self.check(root,*self.build(root,**kw),False)

    def test_numeric_range_includes_every_produced_value(self):
        for upper,passed in [(358,True),(359,False)]:
            with self.subTest(upper=upper), tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pis,tce=self.build(root,h='input.extra+1')
                pi=pis[0]
                pi.write_text(pi.read_text(encoding='utf-8').replace(
                    '| input.extra | receive | boolean | optional |',
                    f'| input.extra | receive | integer[0..{upper}] | required |'),encoding='utf-8')
                self.check(root,p,pis,tce,passed)

    def test_missing_result_does_not_prove(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pis,tce=self.build(root)
            tce.write_text(tce.read_text(encoding='utf-8').replace('; output.result = {"kind":"invalid","reason":"bad"}',''),encoding='utf-8')
            self.check(root,p,pis,tce,False)

if __name__=='__main__':unittest.main()
