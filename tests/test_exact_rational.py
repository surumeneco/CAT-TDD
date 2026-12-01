"""J5: exact rational Source values, guarded arithmetic, and independent proof."""
from fractions import Fraction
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

class ExactRational(unittest.TestCase):
    def expr(self, text, env=None):
        return c.eval_expr(c.parse_expr_text(text),env or {},{})

    def test_type_and_exact_arithmetic(self):
        d=typed.parse('有理数')
        self.assertEqual(d,{'type':'rational'})
        self.assertEqual(c.format_domain(d,'ja'),'有理数')
        self.assertTrue(typed.contains(d,Fraction(1,3)))
        self.assertFalse(typed.contains(d,1.0))
        self.assertFalse(typed.contains(d,True))
        self.assertFalse(typed.contains(d,1))
        for e,expected in [('rational(1, 3) * 3',Fraction(1)),('rational(2, -6)',Fraction(-1,3)),
                           ('rational(1, 3) + rational(1, 6)',Fraction(1,2)),
                           ('rational(2,3) / rational(4,5)',Fraction(5,6)),
                           ('floor(rational(-3,2))',-2),('rational(1,2) < 1',True),
                           ('rational(2,2) == 1',True),('rational(9007199254740993,2) * 2',Fraction(9007199254740993))]:
            with self.subTest(e=e):
                value=self.expr(e);self.assertEqual(type(value),type(expected));self.assertEqual(value,expected)
                self.assertEqual(c.parse_expr_text(c.format_expr(c.parse_expr_text(e))),c.parse_expr_text(e))
        self.assertIs(type(self.expr('1 / 3')),float)
        for expr in ('rational(1,0)','rational(1,2) + 0.5','rational(1,2) == 0.5','rational(true,2)'):
            with self.subTest(expr=expr),self.assertRaises(c.Blocked):self.expr(expr)

    def make(self,root,denominator='integer', guard='input.d != 0',target='rational',effect='rational(input.n,input.d)'):
        p,pi,tce,_=fixture(root)
        s=pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |','| input.n | receive | integer | required |\n| input.d | receive | '+denominator+' | required |').replace('| output.accepted | send | boolean | required |','| output.accepted | send | '+target+' | required |').replace('| input.extra | receive | boolean | optional |\n','')
        pi.write_text(s,encoding='utf-8')
        s=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+'| demo.accept | submit | `'+guard+'` | 1 | `output.accepted = '+effect+'` |\n| demo.reject | submit | `not ('+guard+')` | 1 | `output.accepted = rational(0,1)` |\n'
        tce.write_text(s,encoding='utf-8');return p,pi,tce

    def test_guarded_unbounded_denominator_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            p,pi,tce=self.make(Path(td))
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=Path(td)/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            vectors=c.selection_vectors(m)
            self.assertEqual(vectors['semantic_value_transport'],'cat-exact-values/v1')
            cases=c.expand_cases(m,vectors)
            for case in cases:
                value=case['allowed'][0]['output']['output.accepted']
                self.assertEqual(value['$cat_value'],'rational')
                self.assertEqual(type(value['numerator']),str)
                self.assertGreater(int(value['denominator']),0)
            # Vectors are JSON, never a binary64 approximation or a host object.
            json.dumps(cases)

    def test_nonzero_guard_must_actually_imply_nonzero(self):
        fields={'input.n':{'id':'input.n','role':'input','domain':{'type':'integer'},'presence':'required'},
                'input.d':{'id':'input.d','role':'input','domain':{'type':'integer'},'presence':'required'},
                'output.q':{'id':'output.q','role':'output','domain':{'type':'rational'}}}
        expr=c.parse_expr_text('rational(input.n,input.d)')
        write={'target':'output.q','expr':expr}
        for guard,expected in [('input.d != 0',True),('input.d > 0',True),('input.d < 0',True),
                               ('true',False),('input.n != 0',False),('input.d != 0 or true',False),('input.d == 0',False)]:
            with self.subTest(guard=guard):
                rule={'id':'demo','source_artifact':'demo','trigger':'demo','when':c.parse_expr_text(guard),'allowed':[{'write':[write]}]}
                checks=c._effect_totality_checks([rule],fields,{})
                self.assertEqual(next(iter(checks.values()))['result']=='proved',expected,checks)
                self.assertEqual(_certifies(rule,write,fields,{}, {'input.n':'required','input.d':'required'}),expected)

    def test_symbolic_composition_and_domain_bounded_divisor(self):
        fields={
            'input.n':{'id':'input.n','role':'input','domain':{'type':'integer'},'presence':'required'},
            'input.d':{'id':'input.d','role':'input','domain':{'type':'integer','min':1},'presence':'required'},
            'input.q':{'id':'input.q','role':'input','domain':{'type':'rational'},'presence':'required'},
            'output.q':{'id':'output.q','role':'output','domain':{'type':'rational'}}}
        for text,guard,target,expected in [
            ('rational(input.n,input.d) + input.q','true','rational',True),
            ('input.q / input.d','true','rational',True),
            ('input.n / input.q','input.q != 0','rational',True),
            ('input.n / input.q','true','rational',False),
            ('floor(input.q / input.d)','true','integer',True),
            ('input.q + 0.1','true','rational',False),
            ('input.n / input.d','true','rational',False),
            ('input.q / rational(0,1)','true','rational',False),
            ('input.q / rational(2,3)','true','rational',True),
            ('rational(input.n,0)','true','rational',False),
            ('{"q":rational(input.n,input.d)}','true','record<q:rational>',True),
        ]:
            with self.subTest(text=text,guard=guard):
                fields['output.q']['domain']=typed.parse(target)
                write={'target':'output.q','expr':c.parse_expr_text(text)}
                rule={'id':'demo','source_artifact':'demo','trigger':'demo','when':c.parse_expr_text(guard),'allowed':[{'write':[write]}]}
                result=c._effect_totality_checks([rule],fields,{})
                self.assertEqual(next(iter(result.values()))['result']=='proved',expected,result)
                self.assertEqual(_certifies(rule,write,fields,{}, {x:'required' for x in fields if x.startswith('input.')}),expected)
        # A proof of denominator nonzero is not proof that an optional read is available.
        fields['output.q']['domain']=typed.parse('rational')
        fields['input.d']['presence']='optional'
        rule={'id':'demo','source_artifact':'demo','trigger':'demo','when':c.parse_expr_text('true'),'allowed':[{'write':[{'target':'output.q','expr':c.parse_expr_text('input.q / input.d')}]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([rule],fields,{}).values()))['result'],'unproven')
        self.assertFalse(_certifies(rule,rule['allowed'][0]['write'][0],fields,{}, {'input.d':'optional','input.q':'required','input.n':'required'}))

    def test_required_record_rational_rounding_and_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |','| input.q | receive | record<value:rational> | required |').replace('| input.extra | receive | boolean | optional |\n','').replace('| output.accepted | send | boolean | required |','| output.accepted | send | union<record<kind:enum{ok},value:integer>,record<kind:enum{invalid},reason:string>> | required |'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            for clauses in [('true',),('input.q.value < 0','input.q.value >= 0')]:
                with self.subTest(clauses=clauses):
                    tce.write_text(header+''.join(f'| demo.rule{i} | submit | `{g}` | 1 | `output.accepted = {{"kind":"ok","value":floor(input.q.value + rational(1,2))}}` |\n' for i,g in enumerate(clauses)),encoding='utf-8')
                    m=c.load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
                    for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                        out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
                    vectors=c.selection_vectors(m);cases=c.expand_cases(m,vectors)
                    self.assertEqual(len(cases),len(clauses))
            tce.write_text(header+'| demo.bad | submit | `true` | 1 | `output.accepted = {"kind":"ok","value":floor(1 / input.q.value)}` |\n',encoding='utf-8')
            with self.assertRaisesRegex(c.Blocked,'Domain inclusion unproved'):c.load(p,pi,tce,allow_partial=True)

    def test_nonzero_record_denominator(self):
        fields={'input.args':{'id':'input.args','role':'input','presence':'required',
                             'domain':typed.parse('record<n:rational,d:rational,i:integer[1..]>')},
                'output.q':{'id':'output.q','role':'output','domain':typed.parse('rational')}}
        for expression,guard,expected in [
            ('input.args.n / input.args.d','input.args.d != 0',True),
            ('input.args.n / input.args.d','0 < input.args.d',True),
            ('input.args.n / input.args.d','input.args.d != rational(0,7)',True),
            ('input.args.n / input.args.d','input.args.d != rational(1,7)',False),
            ('input.args.n / input.args.d','input.args.d != rational(0,0)',False),
            ('input.args.n / input.args.d','not (input.args.d == 0)',True),
            ('input.args.n / input.args.d','input.args.d != 0 or input.args.d < 0',True),
            ('input.args.n / input.args.i','true',True),
            ('input.args.n / input.args.d','true',False),
            ('input.args.n / input.args.d','input.args.n != 0',False),
            ('input.args.n / input.args.d','input.args.d != 0 or true',False),
            ('input.args.n / input.args.d','input.args.d >= 0',False),
        ]:
            with self.subTest(expression=expression,guard=guard):
                expr=c.parse_expr_text(expression);condition=c.parse_expr_text(guard)
                c._bind_member_refs(expr,fields);c._bind_member_refs(condition,fields)
                write={'target':'output.q','expr':expr}
                rule={'id':'demo','source_artifact':'demo','trigger':'demo','when':condition,'allowed':[{'write':[write]}]}
                result=c._effect_totality_checks([rule],fields,{})
                self.assertEqual(next(iter(result.values()))['result']=='proved',expected,result)
                self.assertEqual(_certifies(rule,write,fields,{}, {'input.args':'required'}),expected)

    def test_source_bound_record_denominator_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('| input.enabled | receive | boolean | required |','| input.q | receive | record<n:rational,d:rational> | required |').replace('| input.extra | receive | boolean | optional |\n','').replace('| output.accepted | send | boolean | required |','| output.accepted | send | rational | required |'),encoding='utf-8')
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            tce.write_text(header+'| demo.accept | submit | `input.q.d != 0` | 1 | `output.accepted = input.q.n / input.q.d` |\n| demo.reject | submit | `input.q.d == 0` | 1 | `output.accepted = rational(0,1)` |\n',encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m))
            self.assertEqual(len(cases),2)
            self.assertTrue(all(case['allowed'][0]['output']['output.accepted']['$cat_value']=='rational' for case in cases))

    def test_exact_vector_carrier_and_forgery(self):
        domain=typed.parse('record<q:rational>')
        q=Fraction(9007199254740993,7)
        packet=c._encode_vector_value(domain,{'q':q})
        self.assertEqual(packet,{'q':{'$cat_value':'rational','numerator':'9007199254740993','denominator':'7'}})
        self.assertEqual(c._decode_vector_value(domain,packet),{'q':q})
        for n,d in [('2','4'),('1','0'),('1','-2'),('01','2')]:
            with self.subTest(n=n,d=d),self.assertRaises((c.Blocked,typed.DomainError)):
                c._decode_vector_value({'type':'rational'},{'$cat_value':'rational','numerator':n,'denominator':d})

if __name__=='__main__':unittest.main()
