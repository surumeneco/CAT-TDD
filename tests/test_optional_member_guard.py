"""Exact Guard partitions preserve optional member absence and value classes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_string_partition as sp
from test_domain_rule_responsibility import fixture


class OptionalMemberGuard(unittest.TestCase):
    def build(self,root,domain,guard):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text().replace('| input.extra | receive | boolean | optional |',
            '| input.request | receive | '+domain+' | required |'),encoding='utf-8')
        tce.write_text(tce.read_text().replace('`input.enabled`','`'+guard+'`').replace(
            '`not input.enabled`','`not ('+guard+')`'),encoding='utf-8')
        return p,pi,tce

    def assert_closed(self,root,p,pi,tce,count):
        m=c.load(p,pi,tce,allow_partial=True)
        proof=m['coverage_checks']['submit']
        self.assertEqual(proof.get('proof_method'),'required-record-member-partition/v1',proof)
        self.assertEqual((proof['result'],proof['abstract_state_count']),('proved',count))
        self.assertEqual(m['status'],'confirmed')
        for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
            out=root/name;out.write_text(body,encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
        return m

    def test_optional_real_comparisons_and_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);term='record_get(input.request,"x")'
            guard=f'is_present({term}) and {term}>=0.0 and {term}<1.0'
            p,pi,tce=self.build(root,'record<x[optional]:real>',guard)
            m=self.assert_closed(root,p,pi,tce,4)
            self.assertIn('record-get',json.dumps(m['rules'][0]['when']))
            for v,expected in [({},False),({'x':-1},False),({'x':0},True),({'x':.5},True),({'x':1},False)]:
                self.assertIs(c.eval_expr(m['rules'][0]['when'],{'input.request':v},{}),expected)

    def test_optional_radix_grammar_with_presence_only_record_sibling(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);term='record_get(input.request,"code")';sibling='record_get(input.request,"other")'
            guard=f'is_missing({sibling}) and is_present({term}) and radix_match({term},"0123456789abcdef","0123456789ABCDEF",2,"#")'
            p,pi,tce=self.build(root,'record<code[optional]:string,other[optional]:record<n:integer[0..255]>>',guard)
            m=self.assert_closed(root,p,pi,tce,6)
            for value,expected in [({},False),({'code':'#aF'},True),({'code':'#AF','other':{'n':1}},False),({'code':'#A'},False),({'code':' #AF'},False),({'code':'#AF\n'},False)]:
                self.assertIs(c.eval_expr(m['rules'][0]['when'],{'input.request':value},{}),expected)

    def test_missing_read_not_proved_and_unhandled_radix_relations(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);term='record_get(input.request,"x")'
            guard=f'{term}>=0.0 and is_present({term})'
            p,pi,tce=self.build(root,'record<x[optional]:real>',guard)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'unproven')
            self.assertEqual(m['status'],'draft')
            m['status']='confirmed';m['coverage_requirement']='closed';m['coverage_claim']='closed'
            out=root/'Forged.json';out.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(validate(p,pi,tce,out)['status'],'blocked')
        atoms=[c.parse_expr_text(x) for x in ['radix_match(input.x,"01","01",2,"#")','radix_match(input.x,"01","01",3,"#")','input.x=="#11"']]
        d={'type':'string'}
        self.assertEqual(sp.single_radix_partition_values(d,'input.x',[atoms[0]]),['','#00'])
        self.assertIsNone(sp.single_radix_partition_values(d,'input.x',atoms[:2]))
        self.assertIsNone(sp.single_radix_partition_values(d,'input.x',[atoms[0],atoms[2]]))


if __name__=='__main__':unittest.main()
