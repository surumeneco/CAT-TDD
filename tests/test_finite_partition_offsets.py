"""J11 finite deterministic partition: exact semantics, not a format parser."""
import itertools
from copy import deepcopy
import json
import tempfile
import unittest
from pathlib import Path

import cat_compile_v2 as c
import cat_model_conformance as conformance
import cat_flow
from catlib import semantic_types as types
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture

E='partition_offsets(input.value)'
RAW='bytes_octets(input.value)'
LENGTHS=f'filter_map_indices({RAW},"i",true,sequence_at({RAW},local.i)+1)'
RAW_E=f'partition_offsets({LENGTHS})'


def oracle(s):
    # Independent relation: enumerate all interior cut subsets.
    if not s:return [0]
    found=[]
    for mask in range(1<<(len(s)-1)):
        cuts=[0]+[i for i in range(1,len(s)) if mask & (1<<(i-1))]+[len(s)]
        if all(s[a]==b-a for a,b in zip(cuts,cuts[1:])):
            found.append(cuts)
    if len(found)>1:raise AssertionError('deterministic grammar ambiguous')
    return found[0] if found else []


class FinitePartitionOffsets(unittest.TestCase):
    def proof(self,expr,source,target,expected):
        f={'input.value':{'id':'input.value','role':'input','presence':'required','domain':types.parse(source)},
           'output.accepted':{'id':'output.accepted','role':'output','domain':types.parse(target)}}
        e=c.parse_expr_text(expr)
        r={'id':'demo','source_artifact':'demo','trigger':'submit','when':{'literal':True},
           'allowed':[{'write':[{'target':'output.accepted','expr':e}]}]}
        w=r['allowed'][0]['write'][0]
        if expected:c.inspect_expr(e,f,{})
        try:actual=next(iter(c._effect_totality_checks([r],f,{}).values()))['result']=='proved'
        except c.Blocked:actual=False
        self.assertEqual(actual,expected)
        self.assertEqual(_certifies(r,w,f,{}, {'input.value':'required'}),expected)
        return e

    def test_exact_total_partition_and_derived_sequence(self):
        expr=self.proof(E,'sequence<integer>','sequence<integer>',True)
        self.proof(E,'sequence<boolean>','sequence<integer>',False)
        self.proof(E,'sequence<integer>','sequence<boolean>',False)
        self.proof(E,'sequence<integer>','sequence<integer[0..1]>',False)
        self.proof(RAW_E,'bytes','sequence<integer>',True)
        self.proof(LENGTHS,'bytes','sequence<integer[1..256]>',True)
        self.proof(LENGTHS,'bytes','sequence<integer[1..255]>',False)
        self.proof(LENGTHS.replace('local.i)+1','local.i+1)+1'),
                   'bytes','sequence<integer>',False)
        self.proof('all_indices('+E+',"i",sequence_at('+E+',local.i)>=0)',
                   'sequence<integer>','boolean',True)
        self.proof('all_indices('+E+',"i",sequence_at('+E+',local.i+1)>=0)',
                   'sequence<integer>','boolean',False)
        count=0
        for n in range(7):
            for s in itertools.product((-1,0,1,2,3),repeat=n):
                got=c.eval_expr(expr,{'input.value':list(s)}, {})
                self.assertEqual(got,oracle(s))
                count+=1
        self.assertEqual(count,19531)
        for s,expected in [([], [0]),([2,-1,1],[0,2,3]),([2],[]),([1,0],[]),
                           ([10**100],[]),([0],[])]:
            self.assertEqual(c.eval_expr(expr,{'input.value':s},{}),expected)
        raw=c.parse_expr_text(RAW_E)
        for s,expected in [([], [0]),([1,255,0],[0,2,3]),([1],[]),([0,0],[0,1,2])]:
            self.assertEqual(c.eval_expr(raw,{'input.value':s},{}),expected)

    def test_raw_source_model_closure_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',
                'input.value | receive | bytes').replace('| input.extra | receive | boolean | optional |\n','')
                .replace('output.accepted | send | boolean','output.accepted | send | sequence<integer>'),encoding='utf-8')
            h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(h+f'| demo.accept | submit | `true` | 1 | `output.accepted = {RAW_E}` |\n',encoding='utf-8')
            model=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            vectors=c.selection_vectors(model)
            self.assertEqual(len(c.expand_cases(model,vectors)),1)
            self.assertTrue(vectors['cases'][0]['input']['input.value'])
            fields={f['id']:f for f in model['fields']}
            observed={'input.value'}
            def witness(m=model,guards=None,presence=None):
                return c._ordered_effect_witness_values(m,'submit',fields,guards or set(),
                    observed,presence or {'input.value':'required'}, {})
            self.assertEqual(witness()['input.value'],[[0]])
            self.assertEqual(witness(guards={'input.value'}),{})
            self.assertEqual(witness(presence={'input.value':'optional'}),{})
            bad=deepcopy(model)
            for check in bad['effect_checks'].values():check['result']='unproven'
            self.assertEqual(witness(bad),{})
            bad=deepcopy(model)
            bad['rules'][0]['allowed'][0]['write'][0]['expr']=c.parse_expr_text(
                'partition_offsets(filter_map_indices(bytes_octets(input.value),"i",true,sequence_at(bytes_octets(input.value),local.i+1)))')
            self.assertEqual(witness(bad),{})
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'allow_partial':True,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(conformance.validate(p,pi,tce,out)['status'],'passed')
            out=root/'Model.md';out.write_text(c.render_model_markdown(model).replace('partition_offsets','sequence_flatten'),encoding='utf-8')
            self.assertEqual(conformance.validate(p,pi,tce,out)['status'],'blocked')

if __name__=='__main__':unittest.main()
