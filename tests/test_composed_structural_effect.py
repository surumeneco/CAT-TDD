"""Structural Effect proofs compose without inventing a value or a source field."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cat_compile_v2 as c
import cat_flow
from cat_model_conformance import validate
from catlib import semantic_types as types
from catlib.independent_effect_proof import _certifies, _record_projection
import test_effect_totality


class ComposedStructuralEffect(unittest.TestCase):
    union = 'union<record<kind:enum{ok},value:string>,record<kind:enum{failed}>>'
    row = 'record<q:string,result:' + union + '>'
    seq = 'sequence<' + row + '>'
    filtered = 'filter_map_indices(input.rows,"i",record_get(sequence_at(input.rows,local.i),"q")==input.q,sequence_at(input.rows,local.i))'
    selected = 'record_get(sequence_at(' + filtered + ',0),"result")'
    tag = 'record_get(' + selected + ',"kind")=="ok"'
    value = 'record_get(' + selected + ',"value")'
    size = 'length(' + filtered + ')>0'

    def fields(self, target):
        return {key: {'id': key, 'role': 'output' if key == 'output.accepted' else 'input',
                      'presence': 'required', 'domain': types.parse(domain)}
                for key, domain in [('input.rows', self.seq), ('input.other', self.seq),
                                    ('input.q', 'string'), ('input.item', self.union),
                                    ('input.raw', 'bytes'), ('output.accepted', target)]}

    def proof(self, text, guard, target, expected, fields=None):
        fields = fields or self.fields(target)
        expr, condition = c.parse_expr_text(text), c.parse_expr_text(guard)
        write = {'target': 'output.accepted', 'expr': expr}
        rule = {'id': 'demo.r', 'source_artifact': 'demo.tce', 'trigger': 'submit',
                'when': condition, 'allowed': [{'write': [write]}]}
        c.inspect_expr(expr, fields, {})
        a = next(iter(c._effect_totality_checks([rule], fields, {}).values()))
        b = _certifies(rule, write, fields, {}, {k: f['presence'] for k, f in fields.items()})
        self.assertEqual(a['result'] == 'proved', expected, a)
        self.assertEqual(b, expected)
        return expr

    def test_append_of_derived_sequence_and_nested_record(self):
        self.proof('sequence_append('+self.filtered+',{"q":input.q,"result":input.item})',
                   'true', self.seq, True)
        target = 'record<raw:sequence<bytes>>'
        self.proof('{"raw":sequence_append([],input.raw)}','true',target,True)
        self.proof('{"raw":sequence_append([],input.raw)}','true','record<raw:sequence<string>>',False)
        self.proof('sequence_append('+self.filtered+',{"q":input.q,"result":input.item,"extra":true})',
                   'true',self.seq,False)
        fields=self.fields(target);fields['input.raw']['presence']='optional'
        self.proof('{"raw":sequence_append([],input.raw)}','true',target,False,fields)
        self.proof('{"raw":sequence_append([],input.raw)}','is_present(input.raw)',target,True,fields)
        self.proof('sequence_append(sequence_slice(input.rows,0,1),{"q":input.q,"result":input.item})',
                   'true',self.seq,False)

    def test_derived_tag_read_requires_same_total_coordinate(self):
        guard=self.size+' and '+self.tag
        self.assertEqual(c.inspect_expr(c.parse_expr_text(self.tag), self.fields('string'), {}),'boolean')
        self.proof(self.value,guard,'string',True)
        self.proof(self.value,self.size,'string',False)
        self.proof(self.value,self.tag,'string',False)
        self.proof(self.value,self.size+' and '+self.tag.replace('input.rows','input.other'),'string',False)
        self.proof(self.value,self.size+' and ('+self.tag+' or input.q=="x")','string',False)
        self.proof(self.value,self.size+' and not ('+self.tag+')','string',False)
        self.proof(self.value,guard,'integer',False)
        fields=self.fields('string');fields['input.rows']['presence']='absent'
        with self.assertRaises(c.Blocked):
            c.inspect_expr(c.parse_expr_text(self.value),fields,{})
        self.assertIsNone(_record_projection(c.parse_expr_text(self.value),fields,c.parse_expr_text(guard)))

    def test_heterogeneous_payload_projection_requires_each_guard(self):
        result_a = self.union
        result_b = 'union<record<kind:enum{ok},value:integer>,record<kind:enum{failed}>>'
        payload = ('union<record<operation:enum{a},result:'+result_a+'>,'
                   'record<operation:enum{b},result:'+result_b+'>>')
        fields=self.fields('string')
        fields['input.rows']['domain']=types.parse('sequence<record<q:string,result:'+payload+'>>')
        inner='record_get('+self.selected+',"result")'
        discriminator='record_get('+self.selected+',"operation")=="a"'
        result_tag='record_get('+inner+',"kind")=="ok"'
        value='record_get('+inner+',"value")'
        guard=self.size+' and '+discriminator+' and '+result_tag
        self.assertEqual(c.inspect_expr(c.parse_expr_text(value),fields,{}),'union')
        self.proof(value,guard,'string',True,fields)
        self.proof(value,self.size+' and '+result_tag,'string',False,fields)
        self.proof(value,self.size+' and '+discriminator,'string',False,fields)
        self.proof(value,guard.replace('=="a"','=="b"'),'string',False,fields)
        # The type-only union of possible projected values is not totality.
        self.assertEqual(c._record_get_domain(c.parse_expr_text(value),fields),
                         {'type':'union','variants':[{'type':'string'},{'type':'integer'}]})
        self.assertTrue(c._total_index_predicate(c.parse_expr_text(guard),fields,{'literal':True}))
        from catlib.independent_effect_proof import _index_predicate
        self.assertTrue(_index_predicate(c.parse_expr_text(guard),fields,{'literal':True}))
        self.assertFalse(c._total_index_predicate(c.parse_expr_text(result_tag+' and '+self.size),fields,{'literal':True}))
        self.assertFalse(_index_predicate(c.parse_expr_text(result_tag+' and '+self.size),fields,{'literal':True}))

    def test_closed_source_and_independent_models_for_composed_append(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce=test_effect_totality.EffectTotalityTests().fixture(root,score_domain='sequence<integer>',
                output_domain='record<values:sequence<integer>>',
                effect='{"values":sequence_append(sequence_append(input.score,1),2)}')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m['effect_checks'])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                dest=root/name;dest.write_text(body,encoding='utf-8')
                report=validate(p,pi,tce,dest)
                self.assertEqual(report['status'],'passed',report)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')

    def test_guarded_heterogeneous_member_through_source_admission(self):
        from test_tagged_record_projection import TaggedProjection
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            fixture=TaggedProjection()
            fixture.DOMAIN='union<record<kind:enum{ok},id:string>,record<kind:enum{failed},id:integer>>'
            p,pi,tce=fixture.fixture(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m['effect_checks'])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                dest=root/name;dest.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,dest)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            # The opposite discriminator selects the integer arm, not string.
            tce.write_text(tce.read_text(encoding='utf-8').replace('== "ok"','== "failed"'),encoding='utf-8')
            with self.assertRaises(c.Blocked): c.load(p,pi,tce,allow_partial=True)

    def test_forged_nested_append_is_rejected_independently(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce=test_effect_totality.EffectTotalityTests().fixture(root,score_domain='sequence<integer>',
                output_domain='record<values:sequence<integer>>',
                effect='{"values":sequence_append(input.score,"bad")}')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertTrue(m['unverified_effect_ids'])
            forged={k:{'result':'proved'} for k in m['effect_checks']}
            m.update(status='confirmed',unverified_effect_ids=[],effect_checks=forged)
            dest=root/'Model.json';dest.write_text(json.dumps(m),encoding='utf-8')
            with patch('cat_model_conformance._effect_totality_checks',return_value=forged):
                result=validate(p,pi,tce,dest)
            self.assertEqual(result['status'],'blocked',result)
            self.assertIn('effect_totality_independent',result['mismatches'])


if __name__=='__main__': unittest.main()
