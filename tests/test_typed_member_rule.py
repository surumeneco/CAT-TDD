"""Required Source members in typed rule calls: original carrier and precondition identity."""
import json
import tempfile
import unittest
from pathlib import Path
import test_ascii_lexical_rule as lexical
from test_ascii_lexical_rule import regex
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from catlib import semantic_types as types


class TypedMemberRule(unittest.TestCase):
    def test_member_source_gate_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=lexical.AsciiLexicalRule().source(root)
            pi.write_text(pi.read_text(encoding='utf8').replace('input.raw | receive | string','input.raw | receive | record<id:string,other:string>'),encoding='utf8')
            tce.write_text(tce.read_text(encoding='utf8').replace('Valid(input.raw)','Valid(input.raw.id)').replace('Value(input.raw)','Value(record_get(input.raw,"id"))'),encoding='utf8')
            model=c.load(p,pi,tce,d)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            self.assertNotIn('input.raw.id',{f['id'] for f in model['fields']})
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                f=root/name;f.write_text(body,encoding='utf8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            # Both Source spellings remain bound to their real parent.
            forged=json.loads(json.dumps(model));forged['rules'][0]['allowed'][0]['write'][0]['expr']['args'][0]['args'][1]['literal']='other'
            f=root/'Forged.json';f.write_text(json.dumps(forged),encoding='utf8')
            self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'blocked')
            cases=c.expand_cases(model,c.selection_vectors(model))
            self.assertEqual(len(cases),2)
            for case in cases:
                raw=case['input']['input.raw']['id']
                expected=raw.lower() if c.eval_expr(c.parse_expr_text(regex('input.id')),{'input.id':raw},{}) else 'invalid'
                self.assertEqual(case['allowed'][0]['output']['output.accepted'],expected)
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')

    def test_member_proof_coordinates(self):
        valid={'id':'Valid','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text(regex('x'),['x']),'result_domain':types.parse('boolean')}
        val={'id':'Value','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text('ascii_lower(x)',['x']),'result_domain':types.parse('string'),'precondition':valid['body']}
        definitions={'Valid':valid,'Value':val}
        def member(ref,key='id'):
            return {'op':'member','args':[{'ref':ref},{'literal':key}]}
        def call(name,arg):return {'op':'call','name':name,'args':[arg]}
        fields={k:{'role':'input','presence':'required','domain':types.parse('record<id:string,other:string>')} for k in ('input.raw','input.other')}
        get=c.parse_expr_text('record_get(input.raw,"id")')
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertTrue(dr.prove_predicate(call('Valid',member('input.raw')),fields,definitions,symbolic,c.inspect_expr))
            self.assertTrue(dr.prove_effect(call('Value',get),types.parse('string'),fields,definitions,symbolic,c.inspect_expr,call('Valid',member('input.raw'))))
            self.assertTrue(dr.prove_effect(call('Value',member('input.raw')),types.parse('string'),fields,definitions,symbolic,c.inspect_expr,call('Valid',get)))
            for guard in (call('Valid',member('input.other')),call('Valid',member('input.raw','other')),
                          {'op':'not','args':[call('Valid',member('input.raw'))]},
                          {'op':'or','args':[call('Valid',member('input.raw')),call('Valid',member('input.other'))]}):
                with self.assertRaises(dr.RuleError):dr.prove_effect(call('Value',get),types.parse('string'),fields,definitions,symbolic,c.inspect_expr,guard)
            for bad in ('record<id[optional]:string>','record<id:integer>','record<other:string>'):
                changed={**fields,'input.raw':{**fields['input.raw'],'domain':types.parse(bad)}}
                with self.assertRaises((dr.RuleError,c.Blocked)):dr.prove_predicate(call('Valid',member('input.raw')),changed,definitions,symbolic,c.inspect_expr)
            for bad in ('optional','absent','undefined'):
                changed={**fields,'input.raw':{**fields['input.raw'],'presence':bad}}
                with self.assertRaises((dr.RuleError,c.Blocked)):dr.prove_predicate(call('Valid',member('input.raw')),changed,definitions,symbolic,c.inspect_expr)

            observation={**fields,'input.raw':{**fields['input.raw'],'role':'observation'}}
            self.assertTrue(dr.prove_predicate(call('Valid',get),observation,definitions,symbolic,c.inspect_expr))
            self.assertTrue(dr.prove_effect(call('Value',get),types.parse('string'),observation,definitions,symbolic,c.inspect_expr,call('Valid',get)))
            with self.assertRaises(dr.RuleError):dr.prove_predicate(call('Valid',member('input.raw')),observation,definitions,symbolic,c.inspect_expr)
