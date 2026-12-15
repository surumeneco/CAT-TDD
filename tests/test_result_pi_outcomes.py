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

    def bidirectional(self,root,providers,frames='',**kwargs):
        p,pis,tce=self.build(root,**kwargs)
        pi,result=pis
        p.write_text(p.read_text(encoding='utf-8').replace('| demo.result.pi |\n',''),encoding='utf-8')
        text=pi.read_text(encoding='utf-8')
        text=text.replace('| input.extra | receive | boolean | optional |\n','')
        text=text.replace('## Operations\n',f'| output.result | send | {fixture_module.DOMAIN} | required |\n## Operations\n')
        text=text.replace('| submit_op | accept | submit |','| submit_op | accept | submit |\n'+providers)
        text=text.replace('## Constraints\n',frames+'\n## Constraints\n')
        text=text.rstrip()+f'\n| `{fixture_module.PRED}` |\n'
        pi.write_text(text,encoding='utf-8')
        return p,pi,tce

    def test_bidirectional_and_explicit_alternative_provide_cuts(self):
        one='| response | provide | submit |'
        two='| reply_ok | provide | submit |\n| reply_bad | provide | submit |'
        frames=('## Output frames\n| Trigger | Behavior | Outcome | Operation | Mode |\n'
                '| --- | --- | --- | --- | --- |\n'
                '| submit | demo.accept | 1 | reply_ok | one |\n'
                '| submit | demo.reject | 1 | reply_bad | one |\n')
        for providers,rows,kwargs,passed in [
                (one,'',{},True),(two,frames,{},True),(two,'',{},False),
                (two,frames,{'code':'"#ABCDEF"'},False),(one,'',{'h':'360'},False)]:
            with self.subTest(providers=providers,rows=rows,kwargs=kwargs),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce=self.bidirectional(root,providers,rows,**kwargs)
                model=self.check(root,p,pi,tce,passed)
                if passed:
                    self.assertEqual(model['coverage_claim'],'closed')
                    vectors=c.selection_vectors(model)
                    cases=c.expand_cases(model,vectors)
                    self.assertTrue(cases)
                    if rows:
                        for case in cases:
                            expected=['reply_ok'] if case['input']['input.enabled'] else ['reply_bad']
                            self.assertEqual(case['output_operations'],expected)
                            self.assertEqual(case['allowed'][0]['output_operations'],expected)

    def test_inactive_explicit_frame_preserves_result_constraint(self):
        providers='| response | provide | submit |'
        frames=('## Output frames\n| Trigger | Behavior | Outcome | Operation | Mode |\n'
                '| --- | --- | --- | --- | --- |\n'
                '| submit | demo.accept | 1 | response | zero-or-one |\n'
                '| submit | demo.reject | 1 | — | zero-or-one |\n')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.bidirectional(root,providers,frames)
            tce.write_text(tce.read_text(encoding='utf-8').replace(
                'output.accepted = false; output.result = {"kind":"invalid","reason":"bad"}','state.ready = false'),
                encoding='utf-8')
            model=self.check(root,p,pi,tce,True)
            for case in c.expand_cases(model,c.selection_vectors(model)):
                expected=['response'] if case['input']['input.enabled'] else []
                self.assertEqual(case['output_operations'],expected)
                self.assertEqual(case['allowed'][0]['output_operations'],expected)

    def test_foreign_frame_cannot_bind_owned_result_constraint(self):
        from catlib.output_frame_contract import provided_operation_at_outcome
        ops=[{'id':'reply','source_pi':'owner','direction':'provide','trigger':'submit'}]
        rows=[{'source_pi':'owner','trigger':'submit','rule':'r','outcome':1,'operation':'reply'},
              {'source_pi':'another','trigger':'submit','rule':'r','outcome':1,'operation':'another_reply'}]
        self.assertEqual(provided_operation_at_outcome('owner',rows,ops,'submit','r',1)['id'],'reply')
        self.assertIsNone(provided_operation_at_outcome('owner',rows,ops,'submit','r',2))

    def test_missing_result_does_not_prove(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pis,tce=self.build(root)
            tce.write_text(tce.read_text(encoding='utf-8').replace('; output.result = {"kind":"invalid","reason":"bad"}',''),encoding='utf-8')
            self.check(root,p,pis,tce,False)

if __name__=='__main__':unittest.main()
