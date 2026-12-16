"""Finite JSON container views preserve shape, presence and exact values."""
import json
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
import test_typed_semantic_rule as fixture
from catlib import semantic_standard as std, typed_domain_rule as dr, independent_effect_proof as ip
from test_typed_semantic_rule import definition

ARRAY='union<record<kind:enum{array},items:sequence<json>>,record<kind:enum{other}>>'
OBJECT='union<record<kind:enum{object},members:sequence<record<key:string,value:json>>>,record<kind:enum{other}>>'

class JsonCollectionProjection(unittest.TestCase):
    def test_shape_and_arbitrary_keys(self):
        self.assertEqual(std.evaluate('json-array-items',[[]]),{'kind':'array','items':[]})
        self.assertEqual(std.evaluate('json-array-items',[None]),{'kind':'other'})
        self.assertEqual(std.evaluate('json-array-items',[{}]),{'kind':'other'})
        x=[None,True,Decimal('1.234567890123456789'),{'a.b':'x'}]
        self.assertEqual(std.evaluate('json-array-items',[x]),{'kind':'array','items':x})
        self.assertEqual(std.evaluate('json-object-members',[{}]),{'kind':'object','members':[]})
        self.assertEqual(std.evaluate('json-object-members',[[]]),{'kind':'other'})
        self.assertEqual(std.evaluate('json-object-members',[{'z':True,'a.b':None,'😀':10**60}]),
                         {'kind':'object','members':[{'key':'a.b','value':None},{'key':'z','value':True},{'key':'😀','value':10**60}]})
    def test_nested_xml_css_shape_projection(self):
        # Exactly the structural carrier of XML start events / CSS token
        # children, not a product-specific attribute algorithm.
        view='json_array_items(record_get(x,"attributes"))'
        item=f'sequence_at(record_get({view},"items"),local.i)'
        body=f'json_has_member(x,"attributes") and record_get({view},"kind")=="array" and all_indices(record_get({view},"items"),"i",json_kind_is({item},"object"))'
        definitions={'Check':definition('Check',['x'],['json-object'],body),
                     'ArrayView':definition('ArrayView',['x'],['json'],'json_array_items(x)',ARRAY),
                     'ObjectView':definition('ObjectView',['x'],['json'],'json_object_members(x)',OBJECT)}
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(definitions,sym,c.inspect_expr),set(definitions))
            for bad in (body.replace(f'record_get({view},"kind")=="array" and ',''),
                        body.replace('json_has_member(x,"attributes") and ',''),
                        body.replace(f'record_get({view},"kind")=="array"', 'true')):
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions({'Check':definition('Check',['x'],['json-object'],bad)},sym,c.inspect_expr)
        other=view.replace('"attributes"','"other"')
        wrong=f'json_has_member(x,"attributes") and json_has_member(x,"other") and record_get({view},"kind")=="array" and record_get({other},"kind")=="array" and all_indices(record_get({view},"items"),"i",json_kind_is(sequence_at(record_get({other},"items"),local.i),"object"))'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                dr.verify_definitions({'Check':definition('Check',['x'],['json-object'],wrong)},sym,c.inspect_expr)
        for x,want in [({'attributes':[]},True),({'attributes':[{'name':{'local':'href'},'value':'#abc'}]},True),
                       ({'attributes':[None]},False),({'attributes':None},False),({},False)]:
            self.assertIs(dr.evaluate('Check',[x],definitions,c.eval_expr),want)

    def test_dynamic_object_member_values(self):
        view='json_object_members(x)'
        members=f'record_get({view},"members")'
        value=f'record_get(sequence_at({members},local.i),"value")'
        body=f'record_get({view},"kind")=="object" and all_indices({members},"i",json_kind_is({value},"string"))'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            defs={'Check':definition('Check',['x'],['json'],body)}
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Check'})
            for bad in (body.replace('local.i','local.i+1'),
                        body.replace('"kind")=="object"','"kind")=="other"')):
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions({'Check':definition('Check',['x'],['json'],bad)},sym,c.inspect_expr)
        for x,want in [({},True),({'a.b':'x','😀':'y'},True),({'a':None},False),([],False)]:
            self.assertIs(dr.evaluate('Check',[x],defs,c.eval_expr),want)

    def test_original_xml_events_compose_without_external_flags(self):
        from catlib import semantic_document as document
        from xml.parsers import expat
        view='json_array_items(record_get(x,"attributes"))'
        item=f'sequence_at(record_get({view},"items"),local.i)'
        attr=f'json_has_member(x,"attributes") and record_get({view},"kind")=="array" and all_indices(record_get({view},"items"),"i",json_kind_is({item},"object"))'
        parsed=f'xml_document(x,"{document.XML}")'
        events=f'record_get({parsed},"events")'
        event=f'sequence_at({events},local.j)'
        body=f'record_get({parsed},"kind")=="ok" and all_indices({events},"j",not json_member_equals({event},"kind","start") or Check({event}))'
        defs={'Check':definition('Check',['x'],['json-object'],attr),
              'Events':definition('Events',['x'],['bytes'],body)}
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),set(defs))
            for bad in (body.replace('"kind")=="ok"','"kind")=="invalid"'),
                        body.replace(events,events.replace('xml_document(x,','xml_document(y,'))):
                wrong={'Check':defs['Check'],'Events':definition('Events',['x','y'],['bytes','bytes'],bad)}
                with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                    dr.verify_definitions(wrong,sym,c.inspect_expr)
        if expat.EXPAT_VERSION== 'expat_2.7.1':
            for raw,want in [(b'<s:svg xmlns:s="http://www.w3.org/2000/svg"><s:rect id="a"/></s:svg>',True),
                             (b'<svg><g></svg>',False)]:
                self.assertIs(dr.evaluate('Events',[list(raw)],defs,c.eval_expr),want)

    def test_formal_source_model_queue(self):
        view='json_array_items(record_get(x,"attributes"))'
        item=f'sequence_at(record_get({view},"items"),local.i)'
        body=f'json_has_member(x,"attributes") and record_get({view},"kind")=="array" and all_indices(record_get({view},"items"),"i",json_kind_is({item},"object"))'
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=fixture.TypedSemanticRule().source(root,'json-object','x: json-object',body,'Predicate(input.value)')
            model=c.load(p,pi,tce,rule);self.assertEqual(model['status'],'confirmed')
            work={'id':'demo.doc','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name;c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
            v=c.selection_vectors(model);self.assertEqual(len(c.expand_cases(model,v)),2)
            mb=json.dumps(model).encode();vb=json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
