"""Universal observation equality keeps the context Domain and every legal candidate."""
import json
from pathlib import Path
import tempfile
import unittest
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import semantic_types as types, independent_effect_proof as audit, typed_domain_rule as dr
from test_typed_semantic_rule import definition
from test_cat_compile_readable import write_v2


def eq(left,right,domain='integer[1..]',observed='integer',name='w'):
    return f'equal_for_all("{domain}","{name}","{observed}",{left},{right})'


def draw(source):
    # The two octets encode a rate and an offset. Additional bytes are metadata.
    # A short encoding has its own defined observation.
    seq = f'bytes_octets({source})'
    return (f'if_value("integer",length({seq})>=2,'
            f'sequence_at({seq},0)*local.w+sequence_at({seq},1),0)')


def relation(right=None, witness='input.raw'):
    comparison=eq(draw('input.raw'),right or draw('local.r'))
    return f'result_where("bytes","r",{comparison},{witness})'


class UniversalObservation(unittest.TestCase):
    def test_closed_form_and_counterexamples(self):
        for expression,expected in [
            (eq('local.w*local.w-1','(local.w-1)*(local.w+1)'),True),
            (eq('local.w','100'),False),
            (eq('(local.w-1)*(local.w-2)*(local.w-3)','0'),False),
            (eq('local.w*(local.w-1)','0','integer[0..1]'),True),
            (eq('if_value("integer",local.w==10000000000000000000000,1,0)','0'),False),
            (eq('if_value("integer",local.w<1,9,0)','0'),True),
            (eq('local.w+local.w','local.w*rational(2,1)','rational','rational'),True),
            (eq('if_value("integer",local.w>0 and local.w<1,1,0)','0','rational'),False),
            (eq('if_value("integer",local.w,1,0)','0','boolean'),False),
        ]:
            node=c.parse_expr_text(expression)
            with self.subTest(expression=expression):
                self.assertIs(c.eval_expr(node,{},{}),expected)
                self.assertEqual(c.used_refs(node,{}),set())
                for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
                    self.assertTrue(dr.prove_predicate(node,{}, {},sym,c.inspect_expr))

    def test_multiple_axes_and_lexical_binding(self):
        domain='record<width:integer[1..],height:integer[1..],dark:boolean>'
        w,h,d=(f'record_get(local.w,"{field}")' for field in ('width','height','dark'))
        for right,expected in [(f'({h}+1)*{w}',True),
                               (f'if_value("integer",{d},{h}*{w}+{w},{h}*{w}+{h})',False)]:
            node=c.parse_expr_text(eq(f'{w}*{h}+{w}',right,domain))
            self.assertIs(c.eval_expr(node,{},{}),expected)
            for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
                self.assertTrue(dr.prove_predicate(node,{}, {},sym,c.inspect_expr))
        defs={'Scale':definition('Scale',['n','w'],['integer','integer'],'n*w','integer')}
        call=c.parse_expr_text(eq('Scale(input.n,local.w)','local.w*input.n'))
        self.assertEqual(c.used_refs(call,defs),{'input.n'})
        self.assertTrue(c.eval_expr(call,{'input.n':3},defs))
        for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
            fields={'input.n':{'role':'input','domain':types.parse('integer')}}
            self.assertTrue(dr.prove_predicate(call,fields,defs,sym,c.inspect_expr))

    def test_unproved_or_ill_typed_never_passes(self):
        for e in (eq('local.w%2','0'),eq('local.w','true'),eq('local.w','local.other'),
                  eq('local.w','local.w',observed='integer[0..5]'),
                  eq('local.w','local.w',name='bad name'),eq('local.w','local.w','string'),
                  eq('local.w','local.w','integer','boolean'),eq('1','1',name='r')):
            for sym in (c._typed_rule_symbolic,audit._typed_rule_symbolic):
                with self.subTest(e=e,sym=sym.__module__):
                    try:
                        ok=dr.prove_predicate(c.parse_expr_text(e),{}, {},sym,c.inspect_expr,
                                              result_binding=('local.r',types.parse('bytes')))
                    except (ValueError,c.Blocked,types.DomainError):
                        ok=False
                    self.assertFalse(ok)

    def test_bytes_membership_is_not_the_witness_or_one_context(self):
        fields={k:{'id':k,'role':k.split('.')[0],'presence':'required','domain':types.parse('bytes')}
                for k in ('input.raw','input.other','output.result')}
        rule={'when':{'literal':True}}
        for text,want in [(relation(),True),(relation('100'),False),(relation(witness='input.other'),False)]:
            write={'target':'output.result','expr':c.parse_expr_text(text)}
            self.assertEqual(c._finite_result_relation_check(rule,write,fields,{},4096)['result']=='proved',want)
            self.assertEqual(audit._certifies(rule,write,fields,{}, {},4096),want)
            if not want:continue
            desc=c._constructive_result_descriptor(write,fields,{'input.raw':[1,0,9]},{},rule['when'])
            self.assertNotIn('witness',desc)
            self.assertTrue(c.result_relation_accept(desc,[1,0,8,7]))
            self.assertFalse(c.result_relation_accept(desc,[0,100]))
            self.assertFalse(c.result_relation_accept(desc,[1,0,256]))

    def test_formal_models_and_queue(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce=write_v2(root,False)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.raw | receive | bytes')
                          .replace('output.accepted | send | boolean','output.result | send | bytes'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                           '| demo.accept | submit | `true` | 1 | `output.result = '+relation()+'` |\n',encoding='utf-8')
            for f in (p,pi,tce):
                f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                             .replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
            model=c.load(p,pi,tce)
            work={'id':'demo.universal','scope':{'process_ids':['demo.process']},'compilation':
                  {'process':p.name,'pi':pi.name,'tce':tce.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json'
            wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name in ('Model.json','Model.md'):
                out=root/name
                c.write(out,c._model_content(model,out),False)
                self.assertEqual(independent.validate(p,pi,tce,out)['status'],'passed')
                out.write_text(out.read_text(encoding='utf-8').replace('integer[1..]','integer[1..1]'),encoding='utf-8')
                self.assertNotEqual(independent.validate(p,pi,tce,out)['status'],'passed')
            v=c.selection_vectors(model)
            cases=c.expand_cases(model,v)
            self.assertTrue(cases)
            for case in cases:
                desc=case['allowed'][0]['relations']['output.result']
                raw=case['input']['input.raw']
                self.assertTrue(c.result_relation_accept(desc,raw[:2]+[9] if len(raw)>=2 else [0,0,9]))
            mb,vb=json.dumps(model).encode(),json.dumps(v).encode()
            c.validate_queue(c.make_queue(model,v,mb,vb),model,v,mb,vb)
