"""M1-02c: the declared record is preserved when accessing its sequence member."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture

class SequenceMemberProjection(unittest.TestCase):
    def source(self, root, dynamic=False):
        p,pi,tce,_=fixture(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.request | receive | record<vertices:sequence<record<x:rational,z:rational>>,phase:string,index:integer[0..2]>').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | record<x:rational,z:rational>'),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        idx='input.request.index' if dynamic else '0'
        tce.write_text(header+f'| demo.accept | submit | `{idx} < length(input.request.vertices)` | 1 | `output.accepted = sequence_at(input.request.vertices, {idx})` |\n| demo.reject | submit | `{idx} >= length(input.request.vertices)` | 1 | `output.accepted = {{"x":rational(0,1),"z":rational(0,1)}}` |\n',encoding='utf-8')
        return p,pi,tce

    def test_source_record_sequence_length_and_projection(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.source(root)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                r=case['input']['input.request'];self.assertIn('phase',r);self.assertIn('index',r)
                if r['vertices']:self.assertEqual(case['allowed'][0]['output']['output.accepted'],r['vertices'][0])
                self.assertEqual(case['allowed'][0]['output']['output.accepted']['x']['$cat_value'],'rational')

    def test_finite_index_in_same_record(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.source(root,dynamic=True)
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                r=case['input']['input.request'];i=r['index']
                if i<len(r['vertices']):self.assertEqual(case['allowed'][0]['output']['output.accepted'],r['vertices'][i])

    def test_unread_required_record_sibling(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=self.source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('phase:string','point:record<x:integer[-5..5],z:integer[-5..5]>'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('coverage_checks'))
            out=root/'Model.json';out.write_text(json.dumps(m),encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                point=case['input']['input.request']['point']
                self.assertTrue(typed.contains(typed.parse('record<x:integer[-5..5],z:integer[-5..5]>'),point))

    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse('record<vertices:sequence<integer[0..5]>,other:sequence<integer>,index:integer[0..2]>')},'output.v':{'id':'output.v','role':'output','domain':typed.parse('integer[0..5]')}}

    def test_same_member_bound_and_domain(self):
        for guard,expected in [('length(input.request.vertices)>0',True),('length(input.request.other)>0',False),('length(input.request.vertices)>0 or true',False),('true',False)]:
            with self.subTest(guard=guard):
                fields=self.fields();e=c.parse_expr_text('sequence_at(input.request.vertices,0)');g=c.parse_expr_text(guard)
                c._bind_member_refs(e,fields);c._bind_member_refs(g,fields);self.assertEqual(c.inspect_expr(e,fields,{}),'integer')
                w={'target':'output.v','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'demo','when':g,'allowed':[{'write':[w]}]}
                self.assertEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result']=='proved',expected)
                self.assertEqual(_certifies(r,w,fields,{}, {'input.request':'required'}),expected)

    def test_optional_members_and_wrong_target_are_rejected(self):
        fields=self.fields()
        fields['input.request']['domain']=typed.parse('record<vertices[optional]:sequence<integer>,index:integer>')
        with self.assertRaises(c.Blocked):
            c._bind_member_refs(c.parse_expr_text('sequence_at(input.request.vertices,0)'),fields)
        fields=self.fields();fields['input.request']['presence']='optional'
        with self.assertRaises(c.Blocked):
            c._bind_member_refs(c.parse_expr_text('sequence_at(input.request.vertices,0)'),fields)
        fields=self.fields();fields['output.v']['domain']=typed.parse('integer[0..4]')
        e=c.parse_expr_text('sequence_at(input.request.vertices,0)');g=c.parse_expr_text('length(input.request.vertices)>0')
        c._bind_member_refs(e,fields);c._bind_member_refs(g,fields)
        w={'target':'output.v','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'demo','when':g,'allowed':[{'write':[w]}]}
        self.assertNotEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
        self.assertFalse(_certifies(r,w,fields,{}, {'input.request':'required'}))

    def test_unbounded_index_is_not_length_partition(self):
        f=self.fields();f['input.request']['domain']=typed.parse('record<vertices:sequence<integer>,index:integer>')
        g=c.parse_expr_text('input.request.index < length(input.request.vertices)');c._bind_member_refs(g,f)
        self.assertEqual(c._record_projection_values(f,['input.request'],[g],{'input.request':'required'},{},guard_only=True),{})

    def test_read_sequence_contents_not_length_partition(self):
        f=self.fields();g=c.parse_expr_text('input.request.vertices == input.request.other');c._bind_member_refs(g,f)
        self.assertEqual(c._record_projection_values(f,['input.request'],[g],{'input.request':'required'},{},guard_only=True),{})

if __name__=='__main__':unittest.main()
