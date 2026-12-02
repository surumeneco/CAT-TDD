"""Fixed positional-code relation, including the complete two-way RGB example."""
import json,sys,tempfile,unittest,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as t
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
A='"0123456789abcdef"';B='"0123456789ABCDEF"'
RGB='record_get(input.request,"rgb")'
HEX='record_get(input.request,"hex")'
MATCH=f'radix_match({HEX},{A},{B},6,"#")'
N=f'radix_decode({HEX},{A},{B},6,"#")'
ENC=lambda n:f'radix_encode({n},{A},6,"#")'
COMP=lambda k:f'record_get({RGB},"{k}")'
NUMBER=f'({COMP("r")}*65536+{COMP("g")}*256+{COMP("b")})'
COLOR='record<r:integer[0..255],g:integer[0..255],b:integer[0..255]>'
REQ=f'record<direction:enum{{rgb_to_hex,hex_to_rgb}},rgb[optional]:{COLOR},hex[optional]:string>'
OUT=f'union<record<kind:enum{{ok}},value:record<rgb:{COLOR},hex:string>>,record<kind:enum{{invalid}}>>'
RGBOK='is_present('+RGB+')'
HEXOK=f'(is_present({HEX}) and {MATCH})'
VALUE=lambda rgb,h:'{"kind":"ok","value":{"rgb":'+rgb+',"hex":'+h+'}}'
DECODED='{"r":floor('+N+'/65536),"g":floor('+N+'/256)%256,"b":'+N+'%256}'
ROWS=[('input.request.direction=="rgb_to_hex" and '+RGBOK,VALUE(RGB,ENC(NUMBER))),
      ('input.request.direction=="rgb_to_hex" and not '+RGBOK,'{"kind":"invalid"}'),
      ('input.request.direction=="hex_to_rgb" and '+HEXOK,VALUE(DECODED,ENC(N))),
      ('input.request.direction=="hex_to_rgb" and not '+HEXOK,'{"kind":"invalid"}')]
class RadixRelation(unittest.TestCase):
    def fields(self):
        return {'input.request':{'role':'input','id':'input.request','presence':'required','domain':t.parse(REQ)}}
    def parse(self,x):
        f=self.fields();e=c.parse_expr_text(x);c._bind_member_refs(e,f);c.inspect_expr(e,f,{})
        return e
    def result(self,request):
        env={'input.request':request}
        hits=[v for g,v in ROWS if c.eval_expr(self.parse(g),env,{})]
        self.assertEqual(len(hits),1)
        return c.eval_expr(self.parse(hits[0]),env,{})
    def test_concrete_exact_grammar(self):
        for n in (0,1,255,256,65535,65536,0xABCDEF,0xFFFFFF):
            value={'r':n>>16,'g':(n>>8)&255,'b':n&255}
            s=f'#{n:06x}'
            for request in ({'direction':'rgb_to_hex','rgb':value},{'direction':'hex_to_rgb','hex':s.upper()}):
                self.assertEqual(self.result(request),{'kind':'ok','value':{'rgb':value,'hex':s}})
        for s in ('','#abc','#000000\n',' #000000','#00000000','#00g000','#００００００','#abcdef '):
            self.assertEqual(self.result({'direction':'hex_to_rgb','hex':s}),{'kind':'invalid'})
        for direction in ('rgb_to_hex','hex_to_rgb'):
            self.assertEqual(self.result({'direction':direction}),{'kind':'invalid'})
        for e in ('radix_encode(0,"001",2,"")','radix_match("0","01","10",1,"")','radix_decode("0","01","01",0,"")'):
            with self.assertRaises(c.Blocked):self.parse(e)
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean',f'output.accepted | send | {OUT}'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = {v}` |\n' for i,(g,v) in enumerate(ROWS)),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),4)
            for case in cases:self.assertEqual(case['allowed'][0]['output']['output.accepted'],self.result(case['input']['input.request']))
if __name__=='__main__':unittest.main()
