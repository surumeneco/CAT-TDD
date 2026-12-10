"""Source-bound constructive record relations; no single-result narrowing."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from test_domain_rule_responsibility import fixture, compiler, conformance, closure
from catlib import independent_effect_proof as audit
from test_quantified_slice_bounds import op, lit, ref


class ConstructiveRecordRelation(unittest.TestCase):
    def setUp(self):
        self.carrier = 'record<value:sequence<integer>>'
        self.seq = compiler.typed.parse('sequence<integer>')
        self.domain = compiler.typed.parse(self.carrier)
        self.source = ref('input.values')
        self.result = op('record-get', ref('local.r'), lit('value'))
        self.size = op('length', self.source)
        self.guard = op('gt', self.size, lit(0))
        self.fields = {
            'input.values': {'id':'input.values','role':'input','presence':'required','domain':self.seq},
            'input.other': {'id':'input.other','role':'input','presence':'required','domain':self.seq},
            'output.result': {'id':'output.result','role':'output','presence':'required','domain':self.domain},
        }
        self.witness = op('record-value', lit('value'), self.source)
        self.length_eq = op('eq',op('length',self.result),self.size)
        self.index = ref('local.i')
        self.bound = op('lt', self.index,op('length',self.result))
        self.eq = op('eq',op('sequence-at',self.result,self.index),
                     op('sequence-at',self.source,op('mod',op('add',ref('local.k'),self.index),self.size)))
        self.predicate = op('and', self.length_eq,
                            op('any-indices', self.source,lit('k'),op('and',self.length_eq,
                               op('all-indices',self.source,lit('i'),op('and',self.bound,self.eq)))))

    def expr(self, predicate=None, witness=None):
        return op('result-where',lit(self.carrier),lit('r'),predicate or self.predicate,witness or self.witness)

    def prove(self, expected, predicate=None, witness=None, guard=None, fields=None, presence=None):
        fields = fields or self.fields
        write={'target':'output.result','expr':self.expr(predicate,witness)}
        rule={'when': self.guard if guard is None else guard}
        result=compiler._finite_result_relation_check(rule,write,fields,{},4096)
        actual=audit._certifies(rule,write,fields,{},presence or {},4096)
        self.assertEqual((result['result']=='proved',actual),(expected,expected),result)

    def test_proves_all_contexts_not_only_selected_value(self):
        self.prove(True)
        for v in ([1,2,3],[2,3,1],[3,1,2]):
            self.assertTrue(compiler.eval_expr(self.predicate,{'input.values':[1,2,3],'local.r':{'value':v}},{}))
        for v in ([1,3,2],[1,2],[],[1,2,4]):
            self.assertFalse(compiler.eval_expr(self.predicate,{'input.values':[1,2,3],'local.r':{'value':v}},{}))

    def test_empty_source_and_wrong_witness(self):
        self.prove(False,guard=lit(True))
        self.prove(False,witness=op('record-value',lit('value'),ref('input.other')))
        self.prove(False,witness=op('record-value',lit('value'),self.result))

    def test_unsafe_or_false_predicate(self):
        for mutate in ('wrong-source','offset','missing-bound','shadow','false','wrong-member'):
            p=copy.deepcopy(self.predicate)
            ex=p['args'][1]; allq=ex['args'][2]['args'][1]; eq=allq['args'][2]['args'][1]
            if mutate=='wrong-source':ex['args'][0]=ref('input.other')
            if mutate=='offset':eq['args'][1]['args'][1]['args'][0]['args'].append(lit(1))
            if mutate=='missing-bound':allq['args'][2]=eq
            if mutate=='shadow':allq['args'][1]=lit('k')
            if mutate=='false':allq['args'][2]['args'].append(lit(False))
            if mutate=='wrong-member':eq['args'][0]['args'][0]['args'][1]=lit('missing')
            with self.subTest(mutate=mutate):self.prove(False,predicate=p)

    def test_target_containment_and_context_presence(self):
        fields=copy.deepcopy(self.fields); fields['output.result']['domain']=compiler.typed.parse('record<value:sequence<integer[0..1]>>')
        self.prove(False,fields=fields)
        fields=copy.deepcopy(self.fields); fields['input.values']['presence']='optional'
        self.prove(False,fields=fields,presence={'input.values':'optional'})
        write={'target':'output.result','expr':self.expr()}
        self.assertFalse(audit._certifies({'when':self.guard},write,self.fields,{}, {'input.values':'optional'}))

    def test_nonempty_derived_source(self):
        src=op('sequence-concat',op('sequence-slice',self.source,lit(0),lit(1)),self.source)
        def replace(n):
            if n==self.source:return src
            if 'args' in n:return {**n,'args':[replace(a) for a in n['args']]}
            return n
        self.prove(True,predicate=replace(self.predicate),witness=replace(self.witness))
        self.prove(False,predicate=replace(self.predicate),witness=replace(self.witness),guard=lit(True))

    def test_vector_transport_refuses_witness_substitution(self):
        write={'target':'output.result','expr':self.expr()}
        with self.assertRaisesRegex(compiler.Blocked,'record relation vector transport unsupported'):
            compiler._constructive_result_descriptor(write,self.fields,{'input.values':[1,2,3]}, {})

    def test_record_members_and_union_target(self):
        self.carrier='record<kind:enum{"ok"},value:sequence<record<a:integer,b:integer>>>'
        self.domain=compiler.typed.parse(self.carrier)
        self.fields['input.values']['domain']=compiler.typed.parse('sequence<record<a:integer,b:integer>>')
        self.fields['output.result']['domain']=compiler.typed.parse('Union<'+self.carrier+',record<kind:enum{"invalid"},reason:string>>')
        self.witness=op('record-value',lit('kind'),lit('ok'),lit('value'),self.source)
        p=copy.deepcopy(self.predicate)
        body=p['args'][1]['args'][2]['args'][1]['args'][2]
        left,right=body['args'][1]['args']
        body['args'][1:]=[op('eq',op('record-get',left,lit(k)),op('record-get',right,lit(k))) for k in ('a','b')]
        self.prove(True,predicate=p)
        bad=copy.deepcopy(p)
        bad['args'][1]['args'][2]['args'][1]['args'][2]['args'][2]['args'][1]['args'][1]=lit('a')
        self.prove(False,predicate=bad)
        env={'input.values':[{'a':1,'b':2},{'a':3,'b':4}], 'local.r':{'kind':'ok','value':[{'a':3,'b':4},{'a':1,'b':2}]}}
        self.assertTrue(compiler.eval_expr(p,env,{}))
        env['local.r']['value'][0]['b']=99
        self.assertFalse(compiler.eval_expr(p,env,{}))

    def test_source_model_and_gate_preserve_relation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=fixture(root);p,pi,tce,_=paths
            pi.write_text(pi.read_text(encoding="utf-8").replace('| input.extra | receive | boolean | optional |',
                 '| input.values | receive | sequence<integer> | required |\n| output.result | send | record<value:sequence<integer>> | required |'), encoding="utf-8")
            e='result_where("record<value:sequence<integer>>", "r", length(record_get(local.r, "value")) == length(input.values) and any_indices(input.values, "k", length(record_get(local.r, "value")) == length(input.values) and all_indices(input.values, "i", local.i < length(record_get(local.r, "value")) and sequence_at(record_get(local.r, "value"), local.i) == sequence_at(input.values, (local.k + local.i) % length(input.values)))), {"value": input.values})'
            body=tce.read_text(encoding="utf-8").replace('`input.enabled`','`input.enabled and length(input.values) > 0`').replace('output.accepted = true`',f'output.accepted = true; output.result = {e}`').replace('`not input.enabled`','`not (input.enabled and length(input.values) > 0)`').replace('output.accepted = false`','output.accepted = false; output.result = {"value": []}`')
            tce.write_text(body,encoding="utf-8")
            model=compiler.load(p,pi,tce,allow_partial=True)
            self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
            for name,content in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                dest=root/name;dest.write_text(content,encoding="utf-8");self.assertEqual(conformance.validate(p,pi,tce,dest)['status'],'passed')
            self.assertEqual(closure(paths)['status'],'passed')
            # A changed source relation must not be accepted with the old Model.
            tce.write_text(body.replace('local.k + local.i','local.k + local.i + 1'),encoding='utf-8')
            self.assertNotEqual(conformance.validate(p,pi,tce,root/'Model.json')['status'],'passed')

if __name__=='__main__':unittest.main()
