"""Explicit Euclidean remainder and cyclic sequence indexing (J6)."""
import json
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
import test_sequence_member_projection as fixture_source


class ModuloSequenceIndex(unittest.TestCase):
    def fields(self):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':typed.parse('record<vertices:sequence<record<x:rational,z:rational>>,other:sequence<record<x:rational,z:rational>>,index:integer[-5..5]>')},'output.q':{'id':'output.q','role':'output','domain':typed.parse('rational')}}

    def proof(self,expr,guard,fields,target='output.q'):
        e=c.parse_expr_text(expr);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,fields);c._bind_member_refs(g,fields);c.inspect_expr(e,fields,{})
        w={'target':target,'expr':e};r={'id':'demo','source_artifact':'demo','trigger':'demo','when':g,'allowed':[{'write':[w]}]}
        return e,next(iter(c._effect_totality_checks([r],fields,{}).values()))['result']=='proved',_certifies(r,w,fields,{}, {'input.request':'required'})

    def test_same_sequence_positive_and_negative_index(self):
        expr='record_get(sequence_at(input.request.vertices,(input.request.index+1) % length(input.request.vertices)),"x")'
        for guard in ('length(input.request.vertices)>0','1<=length(input.request.vertices)','length(input.request.vertices)==3'):
            with self.subTest(guard=guard):
                e,compiler,independent=self.proof(expr,guard,self.fields());self.assertTrue(compiler and independent)
                env={'input.request':{'vertices':[{'x':Fraction(1,7)},{'x':Fraction(2,7)},{'x':Fraction(3,7)}],'index':-2}}
                self.assertEqual(c.eval_expr(e,env,{}),Fraction(3,7))
        for guard in ('true','length(input.request.other)>0','length(input.request.vertices)>=0','length(input.request.vertices)>0 or true'):
            with self.subTest(guard=guard):
                _,compiler,independent=self.proof(expr,guard,self.fields());self.assertFalse(compiler or independent)

    def test_wrong_divisor_and_noninteger(self):
        # A remainder relative to a different sequence has integer type,
        # but its value is not proved to index the requested sequence.
        expr='record_get(sequence_at(input.request.vertices,1 % length(input.request.other)),"x")'
        _,compiler,independent=self.proof(expr,'length(input.request.other)>0',self.fields())
        self.assertFalse(compiler or independent)
        # The exact requested-source range can be established independently.
        _,compiler,independent=self.proof(expr,'length(input.request.other)>0 and 1 % length(input.request.other)<length(input.request.vertices)',self.fields())
        self.assertTrue(compiler and independent)
        f=self.fields();e=c.parse_expr_text('sequence_at(input.request.vertices,1.5 % length(input.request.vertices))');c._bind_member_refs(e,f)
        with self.assertRaises(c.Blocked):c.inspect_expr(e,f,{})
        for expr in ('2 % 0','2 % -2','true % 2'):
            with self.subTest(expr=expr),self.assertRaises(c.Blocked):c.inspect_expr(c.parse_expr_text(expr),{}, {})

    def test_remainder_range(self):
        f=self.fields();f['output.q']['domain']=typed.parse('integer[0..2]')
        e,a,b=self.proof('(input.request.index * 3 - 1) % 3','true',f)
        self.assertTrue(a and b);self.assertEqual(c.eval_expr(e,{'input.request':{'index':-3}},{}),2)
        f['output.q']['domain']=typed.parse('integer[0..1]')
        _,a,b=self.proof('(input.request.index * 3 - 1) % 3','true',f);self.assertFalse(a or b)

    def test_model_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce=fixture_source.SequenceMemberProjection().source(root)
            tce.write_text(tce.read_text(encoding='utf-8').replace('sequence_at(input.request.vertices, 0)','sequence_at(input.request.vertices, (input.request.index + 1) % length(input.request.vertices))'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),2)
            for case in cases:
                r=case['input']['input.request'];i=r['index']
                if r['vertices']:self.assertEqual(case['allowed'][0]['output']['output.accepted'],r['vertices'][(i+1)%len(r['vertices'])])

if __name__=='__main__':unittest.main()
