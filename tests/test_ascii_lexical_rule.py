"""J12: fixed ASCII ECMAScript lexical predicates and exact ASCII mapping."""
import json
import tempfile
import unittest
from pathlib import Path
from test_cat_compile_readable import write_v2, fm
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from catlib import semantic_types as types

PATTERN='^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
VALID='ABCDEF01-2345-6789-ABCD-EF0123456789'

def regex(ref, pattern=PATTERN, flags='i'):
    return f'ecma_regex_test({ref},{json.dumps(pattern)},{json.dumps(flags)})'

class AsciiLexicalRule(unittest.TestCase):
    def test_exact_operators_and_rejection(self):
        fields={'input.raw':{'role':'input','presence':'required','domain':{'type':'string'}}}
        ast=c.parse_expr_text(regex('input.raw'))
        self.assertEqual(c.inspect_expr(ast,fields,{}),'boolean')
        for x,want in [(VALID,True),(VALID.lower(),True),(VALID+'\n',False),(' '+VALID,False),
                       (VALID.replace('-6','-0'),False),(VALID.replace('-A','-7'),False),
                       ('K'+VALID[1:],False),('ſ'+VALID[1:],False),('',False)]:
            self.assertIs(c.eval_expr(ast,{'input.raw':x},{}),want)
        lower=c.parse_expr_text('ascii_lower(input.raw)')
        self.assertEqual(c.inspect_expr(lower,fields,{}),'string')
        self.assertEqual(c.eval_expr(lower,{'input.raw':'AKİΣ\ud800😀Z\n'},{}),'aKİΣ\ud800😀z\n')
        for pattern,flags in [('^[a-z]+$','i'),('^[a-z]{1,2}$','i'),('^a$','iu'),('^a$','m'),('a','i'),('^[a-z]$','g'),('^.$','i'),('^[^a]$','i'),('^[a-Z]$','i')]:
            with self.subTest(pattern=pattern,flags=flags),self.assertRaises(c.Blocked):
                c.inspect_expr(c.parse_expr_text(regex('input.raw',pattern,flags)),fields,{})
        for presence in ('optional','undefined'):
            fields['input.raw']['presence']=presence
            for e in (ast,lower):
                with self.assertRaises(c.Blocked):c.inspect_expr(e,fields,{})

    def source(self, root, *, wrong=False):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.raw | receive | string')
                      .replace('output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0].replace('  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')+
                       '| demo.accept | submit | `Valid(input.raw)` | 1 | `output.accepted = Value(input.raw)` |\n'+
                       ('| demo.reject | submit | `not Valid(input.raw)` | 1 | `output.accepted = Value(input.raw)` |\n' if wrong else
                        '| demo.reject | submit | `not Valid(input.raw)` | 1 | `output.accepted = "invalid"` |\n'),encoding='utf-8')
        d=root/'DomainRule.md';d.write_text(fm('domain-rule','demo.domain',[],language='en')+
            '\n# Domain Rule: demo\n## Definitions\n| ID | Parameters | Expression | Result Domain | Precondition |\n| --- | --- | --- | --- | --- |\n'+
            f'| Valid | x: string | `{regex("x")}` | boolean | — |\n'+
            f'| Value | x: string | `ascii_lower(x)` | string | `{regex("x")}` |\n',encoding='utf-8')
        for f in (p,pi,tce,d):f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce,d

    def test_source_gate_models_vectors_and_precondition(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=self.source(root);model=c.load(p,pi,tce,d)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            vectors=c.selection_vectors(model); self.assertEqual(len(vectors['cases']),2)
            accepted=next(x for x in c.expand_cases(model,vectors) if x['input']['input.raw']!='')
            self.assertEqual(accepted['allowed'][0]['output']['output.accepted'],accepted['input']['input.raw'].lower())
            self.assertNotEqual(accepted['input']['input.raw'],accepted['allowed'][0]['output']['output.accepted'])
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            self.source(root,wrong=True)
            try:bad=c.load(p,pi,tce,d)
            except c.Blocked:pass
            else:self.assertTrue(bad['unverified_effect_ids'])

    def test_same_coordinate_and_exact_precondition(self):
        fields={k:{'role':'input','presence':'required','domain':{'type':'string'}} for k in ['input.raw','input.other']}
        valid={'id':'Valid','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text(regex('x'),['x']),'result_domain':types.parse('boolean')}
        val={'id':'Value','params':['x'],'param_domains':[types.parse('string')],'body':c.parse_expr_text('ascii_lower(x)',['x']),'result_domain':types.parse('string'),'precondition':valid['body']}
        definitions={'Valid':valid,'Value':val}
        e=c.parse_expr_text('Value(input.raw)')
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertTrue(dr.prove_effect(e,types.parse('string'),fields,definitions,symbolic,c.inspect_expr,c.parse_expr_text('Valid(input.raw)')))
            for guard in ('Valid(input.other)','not Valid(input.raw)','Valid(input.raw) or Valid(input.other)',regex('input.raw','^[a-z]$')):
                with self.assertRaises(dr.RuleError):dr.prove_effect(e,types.parse('string'),fields,definitions,symbolic,c.inspect_expr,c.parse_expr_text(guard))
        with self.assertRaises(dr.RuleError):dr.evaluate('Value',['bad'],definitions,c.eval_expr)
