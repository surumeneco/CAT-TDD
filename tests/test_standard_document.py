"""R-D document analysis retains structure and never equates decoder success with validity."""
import io
import os
import shutil
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from test_standard_value import expr
import cat_compile_v2 as c
from catlib import semantic_standard as s, semantic_json_instant as jt

H='typesafe-config-1.4.3/closed'
X='xml-1.0/expat-2.7.1'

class StandardDocument(unittest.TestCase):
    def require_hocon(self):
        if not os.environ.get('CAT_STANDARD_HOCON_JAR') or not shutil.which('java'):
            if os.environ.get('CAT_TEST_STANDARD_DOCUMENT_RUNTIME')=='required':self.fail('pinned HOCON dependency unavailable')
            self.skipTest('pinned HOCON dependency unavailable')

    def hocon(self,text):return c.eval_expr(expr('hocon-document',text,H),{}, {})

    def test_hocon_structure_and_exact_values(self):
        self.require_hocon()
        a=self.hocon('a { x = 1\n y = 0.123456789012345678901 }\na.z = [true, null, "a\\n"]')
        b=self.hocon('{"a": {"x":1,"y":0.123456789012345678901,"z":[true,null,"a\\n"]}}')
        self.assertEqual(a['kind'],'ok');self.assertEqual(b['kind'],'ok')
        self.assertTrue(jt.json_equal(a['value'],b['value']))
        self.assertEqual(a['value']['a']['y'],Decimal('0.123456789012345678901'))
        self.assertEqual(self.hocon('base = {x: 1}\ncopy = ${base}\nbase.y = 2')['value'],{'base':{'x':1,'y':2},'copy':{'x':1,'y':2}})
        d=self.hocon('x = 1\nx = 2')
        self.assertEqual(d['value'],{'x':2});self.assertEqual([f['path'] for f in d['syntax']['children']],[['x'],['x']])
        self.assertEqual(self.hocon('x = {')['kind'],'invalid')
        self.assertEqual(self.hocon('include file("/not-read")')['kind'],'context-required')
        self.assertEqual(self.hocon('include url("https://example.invalid/private")')['kind'],'context-required')
        self.assertEqual(self.hocon('x=${missing}')['kind'],'context-required')
        self.assertEqual(self.hocon('x=${?missing}')['value'],{})
        # Numeric tokens keep mathematical values even outside the host
        # parser's signed-64-bit and binary64 representations. Strings
        # produced by concatenation retain the original numeric lexeme.
        big='123456789012345678901234567890'
        exact=self.hocon('x='+big+'\ncopy=${x}\nquoted="'+big+'"\ntext=${x}"!"\narr=[${x}, 1e400]\nobj { n = '+big+' }\nobj.y=2')
        self.assertEqual(exact['kind'],'ok')
        self.assertEqual(exact['value'],{'x':Decimal(big),'copy':Decimal(big),'quoted':big,
                         'text':big+'!','arr':[Decimal(big),Decimal('1e400')],'obj':{'n':Decimal(big),'y':2}})
        override=self.hocon('x='+big+'\nx='+str(int(big)+1)+'\ncopy=${x}')
        self.assertEqual(override['value'],{'x':Decimal(str(int(big)+1)),'copy':Decimal(str(int(big)+1))})
        self.assertEqual([f['path'] for f in override['syntax']['children']],[['x'],['x'],['copy']])
        with patch.dict(os.environ,{'CAT_STANDARD_HOCON_JAR':'/absent/config.jar'}):
            with self.assertRaises(c.Blocked):self.hocon('x=1')

    def xml(self,raw):return c.eval_expr(expr('xml-document',list(raw),X),{}, {})

    def test_xml_structure_and_forbidden_markup_distinction(self):
        from xml.parsers import expat
        if expat.EXPAT_VERSION!='expat_2.7.1':self.skipTest('fixed Expat unavailable')
        a=self.xml(b'<?xml version="1.0"?><s:svg xmlns:s="http://www.w3.org/2000/svg"><s:text a="&amp;">a<![CDATA[b]]></s:text></s:svg>')
        self.assertEqual(a['kind'],'ok')
        starts=[e for e in a['events'] if e['kind']=='start']
        self.assertEqual(starts[0]['name'],{'namespace':'http://www.w3.org/2000/svg','local':'svg','prefix':'s'})
        self.assertEqual(starts[1]['attributes'][0]['value'],'&')
        self.assertEqual(''.join(e['value'] for e in a['events'] if e['kind']=='text'),'ab')
        self.assertEqual(self.xml(b'<s:svg/>')['kind'],'invalid')
        self.assertEqual(self.xml(b'<svg><g></svg>')['kind'],'invalid')
        self.assertEqual(self.xml(b'<!DOCTYPE svg SYSTEM "file:///etc/passwd"><svg/>')['kind'],'doctype')
        b=self.xml(b'<?xml version="1.0"?><?test value?><svg/>')
        self.assertEqual(b['kind'],'ok');self.assertTrue(any(e['kind']=='processing-instruction' for e in b['events']))
        self.assertEqual(self.xml('<svg>é</svg>'.encode('utf-16'))['kind'],'ok')

    def test_css_structured_tokens_and_errors(self):
        try:import tinycss2
        except ImportError:self.skipTest('CSS tokenizer unavailable')
        if tinycss2.__version__!='1.5.1':self.skipTest('fixed CSS tokenizer unavailable')
        f=lambda raw,mode:c.eval_expr(expr('css-document',raw,mode,'tinycss2-1.5.1'),{}, {})
        a=f('fill: url(#local); stroke: rgb(1,2,3); --x: 1.00000000000000000001','declarations')
        self.assertEqual(a['kind'],'parsed')
        d=[n for n in a['nodes'] if n['type']=='declaration']
        self.assertEqual([n['name'] for n in d],['fill','stroke','--x'])
        self.assertEqual([n['value'] for n in d[0]['children'] if n['type']=='url'],['#local'])
        self.assertEqual([n['representation'] for n in d[2]['children'] if n['type']=='number'],['1.00000000000000000001'])
        self.assertEqual(f('@import url(https://example.invalid/a);','stylesheet')['nodes'][0]['at_keyword'],'import')
        self.assertTrue(any(n['type']=='error' for n in f('fill red','declarations')['nodes']))
        self.assertTrue(any(n['type']=='function' and n['name']=='url' for n in f('url("#local")','values')['nodes']))

    def test_raster_decode_is_not_format_conformance(self):
        try:from PIL import Image,features
        except ImportError:self.skipTest('fixed raster decoder unavailable')
        if Image.__version__!='12.3.0' or features.version('libjpeg_turbo')!='3.1.4.1' or features.version('webp')!='1.6.0' or features.version('zlib')!='1.3.1':self.skipTest('fixed raster codec versions unavailable')
        f=lambda raw,fmt:c.eval_expr(expr('raster-decode',list(raw),fmt,'pillow-12.3.0/jpeg-turbo-3.1.4.1/webp-1.6.0/zlib-1.3.1'),{}, {})
        for fmt in ('JPEG','PNG','WEBP'):
            with self.subTest(fmt=fmt):
                b=io.BytesIO();Image.new('RGB',(3,2),'red').save(b,format=fmt);raw=b.getvalue()
                self.assertEqual(f(raw,fmt),{'kind':'decoded','frames':1})
                self.assertEqual(f(raw[:12],fmt)['kind'],'rejected')
                other=next(x for x in ('JPEG','PNG','WEBP') if x!=fmt)
                self.assertEqual(f(raw,other)['kind'],'rejected')
                if fmt=='WEBP':
                    # Decoder acceptance does not establish RIFF extent validity.
                    self.assertEqual(f(raw+b'extra',fmt)['kind'],'decoded')
        b=io.BytesIO();Image.new('RGB',(3,2),'red').save(b,format='WEBP',save_all=True,append_images=[Image.new('RGB',(3,2),'blue')],duration=20,loop=0)
        self.assertEqual(f(b.getvalue(),'WEBP'),{'kind':'decoded','frames':2})

    def test_document_operator_types_and_source_roundtrip(self):
        import json,tempfile
        import test_typed_semantic_rule as fixture
        import cat_flow,cat_model_conformance as independent
        from catlib import semantic_document as doc,typed_domain_rule as dr,independent_effect_proof as proof
        contracts=[('string',f'hocon_document(x,"{H}")',doc.HOCON_RESULT),
                   ('bytes',f'xml_document(x,"{X}")',doc.XML_RESULT),
                   ('string',f'css_document(x,"declarations","{doc.CSS}")',doc.CSS_RESULT),
                   ('bytes',f'raster_decode(x,"PNG","{doc.RASTER}")',doc.RASTER_RESULT)]
        for typ,body,result in contracts:
            with self.subTest(body=body):
                d=fixture.definition('Read',['x'],[typ],body,result)
                for sym in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                    self.assertEqual(dr.verify_definitions({'Read':d},sym,c.inspect_expr),{'Read'})
                    bad=fixture.definition('Read',['x'],['boolean'],body,result)
                    with self.assertRaises((c.Blocked,dr.RuleError,ValueError)):dr.verify_definitions({'Read':bad},sym,c.inspect_expr)
        self.require_hocon()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);typ='enum{"x=1","x={"}';result=doc.HOCON_RESULT
            p,pi,tce,rule=fixture.TypedSemanticRule().source(root,typ,'x: '+typ,contracts[0][1],'Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+result),encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8').replace('| boolean |','| '+result+' |'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+'| demo.accept | submit | `input.value == "x=1"` | 1 | `output.accepted = Predicate(input.value)` |\n'+'| demo.reject | submit | `not (input.value == "x=1")` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule);self.assertFalse(model['unverified_effect_ids'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False);self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);cases=c.expand_cases(model,v);mb=json.dumps(model).encode();vb=json.dumps(v).encode();c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
            self.assertEqual(len(cases),2)
            for case in cases:
                value=case['input']['input.value'];actual=case['allowed'][0]['output']['output.accepted']
                self.assertEqual(actual['kind'],'ok' if value=='x=1' else 'invalid')
            for emit,b in [(c.emit_vitest,{'schema':c.D,'process':model['process'],'driver':'./driver'}),(c.emit_junit,{'schema':'cat-junit-driver-binding/v1','process':model['process'],'test_package':'probe','test_class':'DocumentTest','driver_class':'probe.Driver'})]:
                binding=root/'Binding.json';binding.write_text(json.dumps({**b,'semantic_value_transport':'cat-exact-values/v2'}),encoding='utf-8')
                self.assertIn(c.result_membership_runtime_sha256(),emit(model,v,binding))
