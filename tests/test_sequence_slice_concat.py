"""Exact half-open sequence slices and order/multiplicity-preserving concatenation."""
import sys,unittest,json,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as t
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture
S='input.request.items'
O='input.request.other'
I='input.request.start'
J='input.request.end'
SL=f'sequence_slice({S},{I},{J})'
G=f'0<={I} and {I}<={J} and {J}<=length({S})'
REQ='record<items:sequence<integer[0..255]>,other:sequence<integer[0..255]>,start:integer,end:integer>'
class SequenceSliceConcat(unittest.TestCase):
    def fields(self,target='sequence<integer[0..255]>'):
        return {'input.request':{'id':'input.request','role':'input','presence':'required','domain':t.parse(REQ)},'output.accepted':{'id':'output.accepted','role':'output','domain':t.parse(target)}}
    def proof(self,expr,guard,expected,target='sequence<integer[0..255]>',fields=None):
        f=fields or self.fields(target);e=c.parse_expr_text(expr);g=c.parse_expr_text(guard)
        c._bind_member_refs(e,f);c._bind_member_refs(g,f);c.inspect_expr(e,f,{})
        w={'target':'output.accepted','expr':e};r={'id':'demo','source_artifact':'demo','trigger':'submit','when':g,'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved',expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.request':'required'}),expected)
        return e
    def test_slice_and_concat(self):
        e=self.proof(f'sequence_concat({SL},{O},{SL})',G,True)
        env={'input.request':{'items':[1,2,3,4],'other':[9,9],'start':1,'end':3}}
        self.assertEqual(c.eval_expr(e,env,{}),[2,3,9,9,2,3])
        for bad in [G.replace(f'{J}<=length({S})',f'{J}<=length({O})'),f'{I}<={J} and {J}<=length({S})',f'0<={I} and {J}<=length({S})',f'({G}) or true']:
            self.proof(SL,bad,False)
        self.proof(SL,G,False,'sequence<integer[0..254]>')
        self.proof(f'sequence_slice({S},0,length({S}))','true',True)
        for start,end in ((-1,2),(2,1),(0,5)):
            env['input.request'].update(start=start,end=end)
            with self.assertRaises(c.Blocked):c.eval_expr(e,env,{})
    def test_exact_integer_offset_bounds(self):
        expr=f'sequence_slice({S},{I},{I}+1)'
        good=f'0<={I} and {I}<length({S})'
        e=self.proof(expr,good,True)
        env={'input.request':{'items':[4,5,6],'other':[9,9,9,9],'start':2,'end':0}}
        self.assertEqual(c.eval_expr(e,env,{}),[6])
        for bad in (f'0<={I} and {I}<=length({S})',
                    f'0<={I} and {I}<length({O})',
                    f'{I}<length({S})',f'({good}) or true'):
            self.proof(expr,bad,False)
        # Equivalent literal translations are exact, not clamped.
        self.proof(f'sequence_slice({S},{I}-1,{I})',f'1<={I} and {I}<=length({S})',True)
        self.proof(f'sequence_slice({S},{I}-1,{I})',f'0<={I} and {I}<=length({S})',False)

    def test_bytes_remove_interval(self):
        f=self.fields('bytes')
        f['input.request']['domain']=t.parse('record<raw:bytes,start:integer,end:integer>')
        raw='bytes_octets(record_get(input.request,"raw"))'
        expr=f'octets_bytes(sequence_concat(sequence_slice({raw},0,{I}),sequence_slice({raw},{J},length({raw}))))'
        guard=f'0<={I} and {I}<={J} and {J}<=length({raw}) and {I}<=length({raw}) and 0<={J}'
        e=self.proof(expr,guard,True,fields=f)
        for carrier in ([0,1,2,3,4],bytes(range(5)),bytearray(range(5))):
            self.assertEqual(c.eval_expr(e,{'input.request':{'raw':carrier,'start':1,'end':3}},{}),[0,3,4])
        self.proof(expr,guard.replace(f'{I}<=length({raw})','true'),False,fields=f)
    def test_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',f'input.request | receive | {REQ}').replace('| input.extra | receive | boolean | optional |\n','').replace('output.accepted | send | boolean','output.accepted | send | sequence<integer[0..255]>'),encoding='utf-8')
            # Length alone is not used to approximate content. Use an indexed
            # total predicate to establish a concrete-witness partition.
            condition=f'all_indices({S},"i",sequence_at({S},local.i)>=0)'
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            expr=f'sequence_concat(sequence_slice({S},0,length({S})),{O})'
            tce.write_text(header+f'| demo.accept | submit | `{condition}` | 1 | `output.accepted = {expr}` |\n',encoding='utf-8')
            # The abstract prover does not know all octets >=0. Use a true
            # Guard for this Effect proof and verify the independent Model.
            tce.write_text(tce.read_text(encoding='utf-8').replace(condition,'true'),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
if __name__=='__main__':unittest.main()
