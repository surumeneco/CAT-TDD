"""Finite recurrence with a closed accumulator Domain (not an algorithm mandate)."""
import binascii
import json
import tempfile
import unittest
from pathlib import Path
from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
from catlib import typed_domain_rule as dr, independent_effect_proof as ip

SEQ='sequence<integer[0..255]>'
ACC='integer[0..255]'
BODY=f'fold_sequence(x,"{SEQ}",0,"{ACC}","a","b",(local.a+local.b)%256)'

class FiniteSequenceFold(unittest.TestCase):
    def test_typed_induction_and_negative(self):
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions({'Fold':definition('Fold',['x'],[SEQ],BODY,ACC)},sym,c.inspect_expr),{'Fold'})
            for bad in [BODY.replace('0,"integer[0..255]"','256,"integer[0..255]"'),
                        BODY.replace('(local.a+local.b)%256','local.a+local.b'),
                        BODY.replace('"a","b"','"a","a"'),
                        BODY.replace('local.b','local.unknown'),
                        BODY.replace('sequence<integer[0..255]>','sequence<integer[0..1]>')]:
                with self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                    dr.verify_definitions({'Fold':definition('Fold',['x'],[SEQ],bad,ACC)},sym,c.inspect_expr)
        defs={'Fold':definition('Fold',['x'],[SEQ],BODY,ACC)}
        for x,want in [([],0),([255,1],0),([1,2,255],2),([255]*1000,(-1000)%256)]:
            self.assertEqual(dr.evaluate('Fold',[x],defs,c.eval_expr),want)
        step=f'fold_sequence(input.x,"{SEQ}",0,"{ACC}","a","b",(local.a*3+local.b)%256)'
        self.assertEqual(c.eval_expr(c.parse_expr_text(step),{'input.x':[1,2]},{}),5)
        self.assertEqual(c.eval_expr(c.parse_expr_text(step),{'input.x':[2,1]},{}),7)
        self.assertEqual(c.used_refs(c.parse_expr_text(step),{}),{'input.x'})

    def test_crc32_exact_recurrence(self):
        word='integer[0..4294967295]'
        defs={}
        def add(name,params,domains,body,result):
            defs[name]=definition(name,params,domains,body,result)
        add('XorBit',['a','b','p'],[word,word,'integer[1..2147483648]'],
            '(floor(a/p)+floor(b/p))%2','integer[0..1]')
        add('XorWord',['a','b'],[word,word],
            '+'.join(f'{1<<i}*XorBit(a,b,{1<<i})' for i in range(32)),word)
        add('Round',['a'],[word],'XorWord(floor(a/2),XorBit(a,0,1)*3988292384)',word)
        step='XorWord(a,b)'
        for _ in range(8):step='Round('+step+')'
        add('Byte',['a','b'],[word,'integer[0..255]'],step,word)
        add('Finish',['a'],[word],'4294967295-a',word)
        add('CRC',['x'],[SEQ],
            f'Finish(fold_sequence(x,"{SEQ}",4294967295,"{word}","a","b",Byte(local.a,local.b)))',word)
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
        for x in (b'',b'123456789',b'IHDR'+bytes(range(13))):
            self.assertEqual(dr.evaluate('CRC',[list(x)],defs,c.eval_expr),binascii.crc32(x))

    def test_source_model_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture.TypedSemanticRule().source(root,SEQ,'x: '+SEQ,BODY,'Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+ACC),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8').replace('| boolean |','| '+ACC+' |'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                           '| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule);self.assertEqual(model['status'],'confirmed')
            work={'id':'demo.fold','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);self.assertTrue(c.expand_cases(model,v))
            mb=json.dumps(model).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
