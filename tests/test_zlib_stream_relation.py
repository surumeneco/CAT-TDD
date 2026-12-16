"""RFC1950/1951 complete stream relation with exact output and extent."""
import json
import random
import tempfile
import unittest
from pathlib import Path
import zlib
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
import test_typed_semantic_rule as fixture
from catlib import semantic_standard as std, typed_domain_rule as dr, independent_effect_proof as ip
from test_typed_semantic_rule import definition

PROFILE='rfc1950-1951/closed'
RESULT='union<record<kind:enum{ok},data:bytes>,record<kind:enum{invalid}>,record<kind:enum{dictionary-required}>,record<kind:enum{output-limit}>,record<kind:enum{unproved}>>'

class ZlibStreamRelation(unittest.TestCase):
    def evaluate(self,raw,limit):
        return std.evaluate('zlib-stream',[list(raw),limit,PROFILE])

    def test_all_block_kinds_and_exact_extent(self):
        for data in (b'',b'abc',bytes(range(256))*30,b'abc'*10000):
            for level,strategy in ((0,zlib.Z_DEFAULT_STRATEGY),(6,zlib.Z_FIXED),(9,zlib.Z_DEFAULT_STRATEGY)):
                with self.subTest(length=len(data),level=level,strategy=strategy):
                    enc=zlib.compressobj(level,zlib.DEFLATED,zlib.MAX_WBITS,8,strategy)
                    raw=enc.compress(data)+enc.flush()
                    result=self.evaluate(raw,len(data))
                    self.assertEqual(result['kind'],'ok')
                    self.assertEqual(bytes(result['data']),data)
                    for bad in (raw+b'\0',raw[:-1],raw[:-1]+bytes([raw[-1]^1]),b'\0'+raw[1:]):
                        self.assertEqual(self.evaluate(bad,len(data))['kind'],'invalid')
                    if data:self.assertEqual(self.evaluate(raw,len(data)-1)['kind'],'output-limit')

    def test_dictionary_and_invalid_blocks(self):
        enc=zlib.compressobj(zdict=b'hello there')
        raw=enc.compress(b'hello there hello there')+enc.flush()
        self.assertEqual(self.evaluate(raw,100)['kind'],'dictionary-required')
        self.assertEqual(self.evaluate(raw[:5],100)['kind'],'invalid')
        plain=zlib.compress(b'x',level=0)
        corrupted=bytearray(plain);corrupted[5]^=1
        self.assertEqual(self.evaluate(corrupted,1)['kind'],'invalid')
        self.assertEqual(self.evaluate(bytes([0x78,0x01,0x07])+b'\0'*4,0)['kind'],'invalid')

    def test_unbounded_declared_limit_and_typed_arguments(self):
        self.assertEqual(self.evaluate(zlib.compress(b'x'),10**100)['kind'],'ok')
        body=f'zlib_stream(x,n,"{PROFILE}")'
        defs={'Inflate':definition('Inflate',['x','n'],['bytes','integer[0..]'],body,RESULT)}
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Inflate'})
            for d,bad in [('integer',body),('integer[0..]',body.replace(PROFILE,'latest'))]:
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions({'Inflate':definition('Inflate',['x','n'],['bytes',d],bad,RESULT)},sym,c.inspect_expr)

    def test_generated_streams_and_window(self):
        random_=random.Random(123)
        for i in range(100):
            n=random_.randrange(5000)
            data=random_.randbytes(n) if i%2 else bytes(random_.randrange(16) for _ in range(n))
            enc=zlib.compressobj(i%10,zlib.DEFLATED,9+i%7,8,[0,1,2,3,4][i%5])
            result=self.evaluate(enc.compress(data)+enc.flush(),len(data))
            self.assertEqual(result['kind'],'ok')
            self.assertEqual(bytes(result['data']),data)
        prefix=random_.randbytes(300)
        raw=zlib.compress(prefix*3)
        # Re-declare a 256-byte advertised window but keep a valid FCHECK.
        # The original data require a longer back-reference.
        flags=raw[1]&0xc0;cmf=0x08
        flags+=(-(cmf*256+flags))%31
        self.assertEqual(self.evaluate(bytes((cmf,flags))+raw[2:],900)['kind'],'invalid')

    def test_source_model_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);body=f'zlib_stream(x,20,"{PROFILE}")'
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'bytes','x: bytes',body,'Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                'output.accepted | send | boolean','output.accepted | send | '+RESULT),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8').replace('| boolean |','| '+RESULT+' |'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                '| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule);self.assertEqual(model['status'],'confirmed')
            work={'id':'demo.deflate','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);self.assertTrue(c.expand_cases(model,v))
            mb=json.dumps(model).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
