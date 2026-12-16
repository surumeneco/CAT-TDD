"""Independent composition probes. The miniature grammars are not format validators."""
import unittest
from xml.parsers import expat
from test_typed_semantic_rule import definition
import cat_compile_v2 as c
from catlib import typed_domain_rule as dr, independent_effect_proof as audit, semantic_standard as std

NAME='record<namespace:string,local:string,prefix:string>'
ATTR=f'record<name:{NAME},value:string>'
START=f'record<kind:enum{{start}},name:{NAME},attributes:sequence<{ATTR}>>'
S='http://www.w3.org/2000/svg'
PARSE='xml_document(x,"xml-1.0/expat-2.7.1")'
EVENTS=f'record_get({PARSE},"events")'
EVENT=f'sequence_at({EVENTS},local.j)'
ATTRS='record_get(x,"attributes")'
ATTR_AT=f'sequence_at({ATTRS},local.i)'
LOCAL='record_get(record_get(x,"name"),"local")'
NS='record_get(record_get(x,"name"),"namespace")'
VALUE='record_get(x,"value")'


def rules():
    css='record_get(css_document(x,"declarations","tinycss2-1.5.1"),"nodes")'
    node=f'sequence_at({css},local.k)'
    token='record<type:enum{declaration},name:string,lower_name:string,important:boolean,children:sequence<json-object>>'
    view=f'json_view("{token}",{node})'
    children='record_get(x,"children")'
    start=f'json_view("{START}",x)'
    return {d['id']:d for d in (
        definition('Fill',['x'],[token],
            f'record_get(x,"lower_name")=="fill" and length({children})==1 and '
            f'json_member_equals(sequence_at({children},0),"type","ident") and '
            f'json_member_equals(sequence_at({children},0),"value","red")'),
        definition('Style',['x'],['string'],
            f'length({css})>0 and all_indices({css},"k",record_get({view},"kind")=="match" and '
            f'Fill(record_get({view},"value")))'),
        definition('Attribute',['x'],[ATTR],
            f'{NS}=="" and (({LOCAL}=="width" and ({VALUE}=="100%" or {VALUE}=="100")) or '
            f'({LOCAL}=="style" and Style({VALUE})))'),
        definition('Element',['x'],[START],
            f'{NS}=="{S}" and (({LOCAL}=="svg" and length({ATTRS})==0) or '
            f'({LOCAL}=="rect" and all_indices({ATTRS},"i",Attribute({ATTR_AT}))))'),
        definition('Allowed',['x'],['json-object'],
            f'record_get({start},"kind")=="match" and Element(record_get({start},"value"))'),
        definition('Static',['x'],['bytes'],
            f'record_get({PARSE},"kind")=="ok" and all_indices({EVENTS},"j",'
            f'not json_member_equals({EVENT},"kind","processing-instruction") and '
            f'(not json_member_equals({EVENT},"kind","start") or Allowed({EVENT})))'),
        definition('PercentWidth',['x'],[ATTR],f'{LOCAL}=="width" and {VALUE}=="100%"'),
        definition('Relative',['x'],[START],f'any_indices({ATTRS},"i",PercentWidth({ATTR_AT}))'),
        definition('RelativeStart',['x'],['json-object'],
            f'record_get({start},"kind")=="match" and Relative(record_get({start},"value"))'),
        definition('RelativeDocument',['x'],['bytes'],
            f'record_get({PARSE},"kind")=="ok" and any_indices({EVENTS},"j",RelativeStart({EVENT}))'),
    )}


class StructuralObservation(unittest.TestCase):
    def test_no_coercion_or_coordinate_transfer(self):
        self.assertEqual(std.evaluate('json-view',['string',123]),{'kind':'other'})
        self.assertEqual(std.evaluate('json-view',['record<id:string>',{'id':'a','other':3}]),{'kind':'other'})
        self.assertEqual(std.evaluate('json-view',['sequence<string>',[]]),{'kind':'match','value':[]})
        for d in ('integer','sequence<integer>','bytes','set<string>','record<x:rational>'):
            with self.assertRaises(ValueError):
                std.evaluate('json-view',[d,[]])
        for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
            for cond in ('true','record_get(json_view("string",y),"kind")=="match"'):
                bad=definition('Unsafe',['x','y'],['json','json'],
                               cond+' and record_get(json_view("string",x),"value")=="ok"')
                with self.assertRaises(ValueError):
                    dr.verify_definitions({'Unsafe':bad},sym,c.inspect_expr)

    def test_exact_profile_and_universal_membership(self):
        defs=rules()
        for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
        def width(x):
            return f'if_value("integer",RelativeDocument({x}),local.width,100)'
        expr=('result_where("bytes","r",Static(local.r) and equal_for_all("integer[1..]","width","integer",'
              +width('input.raw')+','+width('local.r')+'),input.raw)')
        write={'target':'output.result','expr':c.parse_expr_text(expr)}
        fields={n:{'id':n,'role':n.split('.')[0],'presence':'required','domain':{'type':'bytes'}}
                for n in ('input.raw','output.result')}
        rule={'when':c.parse_expr_text('Static(input.raw)')}
        self.assertEqual(c._finite_result_relation_check(rule,write,fields,defs,4096)['result'],'proved')
        self.assertTrue(audit._certifies(rule,write,fields,defs,{},4096))
        if expat.EXPAT_VERSION!='expat_2.7.1':
            self.skipTest('fixed XML runtime unavailable')
        try:import tinycss2
        except ImportError:self.skipTest('CSS tokenizer unavailable')
        if tinycss2.__version__!='1.5.1':self.skipTest('fixed CSS tokenizer unavailable')
        source=f'<svg xmlns="{S}"><rect width="100%" style="fill:red"/></svg>'
        alternate=f'<s:svg xmlns:s="{S}"><s:rect style="fill:red" width="100%"></s:rect></s:svg>'
        raw=lambda s:list(s.encode())
        desc=c._constructive_result_descriptor(write,fields,{'input.raw':raw(source)},defs,rule['when'])
        self.assertTrue(c.result_relation_accept(desc,raw(alternate)))
        for bad in (alternate.replace('100%','100'),alternate.replace(S,'urn:other'),
                    alternate.replace('fill:red','fill:url(https://example.invalid)'),
                    alternate.replace('fill:red','animation:none'),alternate.replace('rect','script'),
                    alternate.replace('style=','onload='),'<?link external?>'+alternate):
            self.assertFalse(c.result_relation_accept(desc,raw(bad)),bad)

    def test_unique_typed_local_references_and_cycles(self):
        row='record<id:string,role:string,link:string>'
        rows=f'sequence<{row}>'
        current='sequence_at(x,local.i)'
        other='sequence_at(x,local.j)'
        identifier='record_get(r,"id")'
        dest='record_get(r,"link")'
        kind=f'record_get({other},"role")'
        identity=f'record_get({other},"id")'
        checks=(f'{identifier}!="" and length(filter_map_indices(x,"j",{identity}=={identifier},local.j))==1 and '
                f'({dest}=="" or (record_get(r,"role")=="use" and '
                f'any_indices(x,"j",{identity}=={dest} and ({kind}=="shape" or {kind}=="use"))))')
        links=('filter_map_indices(x,"i",record_get('+current+',"link")!="",'
               '{"from":record_get('+current+',"id"),"to":record_get('+current+',"link")})')
        defs={'ValidRow':definition('ValidRow',['x','r'],[rows,row],checks),
              'Valid':definition('Valid',['x'],[rows],
                  f'all_indices(x,"i",ValidRow(x,{current})) and directed_acyclic({links})')}
        for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
        def item(name,role='use',link=''):
            return {'id':name,'role':role,'link':link}
        a,b,c1=item('a',link='b'),item('b',link='c'),item('c','shape')
        for doc,want in [([a,b,c1],True),([a,b],False),([a,b,c1,c1],False),
                         ([a,b,item('c','metadata')],False),([a,b,item('c',link='a')],False),
                         ([item('a',link='a')],False),([item('a',link='https://example.invalid')],False)]:
            self.assertIs(dr.evaluate('Valid',[doc],defs,c.eval_expr),want)

    def test_same_bytes_decode_and_container_extent(self):
        from catlib import semantic_document as doc
        seq='sequence<integer[0..255]>'
        ends={'JPEG':[255,217],'PNG':[0,0,0,0,73,69,78,68,174,66,96,130]}
        defs={}
        for fmt in ('JPEG','PNG','WEBP'):
            if fmt in ends:
                tail=ends[fmt]
                check=(f'length(x)>={len(tail)} and bytes_equal(octets_bytes('
                       f'sequence_slice(x,length(x)-{len(tail)},length(x))),octets_bytes({tail}))')
            else:
                check='length(x)>=12 and length(x)==8+'+'+'.join(
                    f'{256**i}*sequence_at(x,{i+4})' for i in range(4))
            defs['Extent'+fmt]=definition('Extent'+fmt,['x'],[seq],check)
            decoded=f'record_get(raster_decode(raw,"{fmt}","{doc.RASTER}"),"kind")=="decoded"'
            defs['Check'+fmt]=definition('Check'+fmt,['raw'],['bytes'],f'Extent{fmt}(bytes_octets(raw)) and {decoded}')
        for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
        import io
        try:from PIL import Image,features
        except ImportError:self.skipTest('fixed raster decoder unavailable')
        if (Image.__version__,features.version('libjpeg_turbo'),features.version('webp'),features.version('zlib'))!=(
                '12.3.0','3.1.4.1','1.6.0','1.3.1'):
            self.skipTest('fixed raster codecs unavailable')
        for fmt in ('JPEG','PNG','WEBP'):
            stream=io.BytesIO()
            Image.new('RGB',(3,2),'red').save(stream,format=fmt)
            data=stream.getvalue()
            for raw,want in ((data,True),(data[:12],False),(data+b'extra',False),(data[:-1],False)):
                self.assertIs(dr.evaluate('Check'+fmt,[list(raw)],defs,c.eval_expr),want)

    def test_structural_view_guard_reaches_both_outcomes(self):
        import json
        from pathlib import Path
        import tempfile
        import cat_flow
        import cat_model_conformance as independent
        from test_typed_semantic_rule import TypedSemanticRule
        from catlib.logical_guard import candidates

        view='json_view("record<name:string>",x)'
        body=f'record_get({view},"kind")=="match" and record_get(record_get({view},"value"),"name")=="expected"'
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce,d=TypedSemanticRule().source(root,'json','x: json',body,'Predicate(input.value)')
            work={'id':'demo.view','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            path=root/'Work.json'
            path.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(path,work,'process-closure')['status'],'passed')
            model=c.load(p,pi,tce,d)
            for name in ('Model.json','Model.md'):
                out=root/name
                c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,d)['status'],'passed')
            vectors=c.selection_vectors(model)
            cases=c.expand_cases(model,vectors)
            self.assertEqual(len(cases),2)
            for case in cases:
                value=c._decode_vector_value(c.typed.parse('json'),case['input']['input.value'])
                self.assertIs(case['allowed'][0]['output']['output.accepted'],value=={'name':'expected'})
            mb,vb=json.dumps(model).encode(),json.dumps(vectors).encode()
            c.validate_queue(c.make_queue(model,vectors,mb,vb),model,vectors,mb,vb)
            d.write_text(d.read_text(encoding='utf-8').replace('=="expected"',
                         '=="expected" and record_get(record_get('+view+',"value"),"name")=="other"'),encoding='utf-8')
            self.assertNotEqual(cat_flow.conformance_work(path,work,'process-closure')['status'],'passed')
        nested=c.parse_expr_text('json_view("record<data:json>",input.raw)')
        palette=candidates(c.typed.parse('json-object'),[nested])
        self.assertTrue(any('data' in x for x in palette))
        self.assertTrue(all(type(x) is dict for x in palette))
