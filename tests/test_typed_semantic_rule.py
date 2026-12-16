"""J12: reusable, typed semantic predicates preserve the original carriers."""
import json
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction
from test_cat_compile_readable import write_v2, fm
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import typed_domain_rule as dr, independent_effect_proof as proof
from catlib import semantic_types as types, semantic_json_instant as codec


def definition(name, params, domains, expression, result='boolean'):
    return {'id':name,'params':params,'param_domains':[types.parse(d) for d in domains],
            'body':c.parse_expr_text(expression,params),'result_domain':types.parse(result)}


class TypedSemanticRule(unittest.TestCase):
    def test_admitted_proofs_and_exact_evaluation(self):
        definitions={
            'Blank':definition('Blank',['s'],['string'],'utf16_all_in(s,[9,32])'),
            'Before':definition('Before',['a','b'],['instant','instant'],'a < b'),
            'Raw':definition('Raw',['x'],['json'],'json_kind_is(x,"object")'),
            'Mode':definition('Mode',['x'],['record<value[optional]:json>'],'json_member_equals(x,"value","inherit")')}
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(definitions,symbolic,c.inspect_expr),set(definitions))
        a=codec.InstantValue(Fraction(0));b=codec.InstantValue(Fraction(1,10**12))
        checks=[('Blank',[" \t"],True),('Blank',['\u0085'],False),('Before',[a,b],True),
                ('Before',[a,a],False),('Raw',[{}],True),('Raw',[[]],False),
                ('Mode',[{}],False),('Mode',[{'value':None}],False),('Mode',[{'value':'inherit'}],True)]
        for name,args,want in checks:
            self.assertIs(dr.evaluate(name,args,definitions,c.eval_expr),want)
        for name,args in [('Before',['2026-01-01',a]),('Mode',[{'value':types.UNDEFINED}]),('Raw',[types.UNDEFINED])]:
            with self.assertRaises(dr.RuleError):dr.evaluate(name,args,definitions,c.eval_expr)
        for bad in (definition('Bad',['x'],['json'],'x == "inherit"'),
                    definition('Bad',['x'],['record<value[optional]:json>'],'json_member_equals(x,"missing","inherit")'),
                    definition('Bad',['x'],['instant'],'x < 0'),
                    definition('Bad',['x'],['record<value[optional]:json>'],'record_get(x,"value")','json')):
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.assertRaises((dr.RuleError,c.Blocked)):dr.verify_definitions({'Bad':bad},symbolic,c.inspect_expr)

    def source(self, root, domain, signature, expression, call):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean','input.value | receive | '+domain),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
                       .replace('  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')+
                       f'| demo.accept | submit | `{call}` | 1 | `output.accepted = true` |\n'
                       f'| demo.reject | submit | `not ({call})` | 1 | `output.accepted = false` |\n',encoding='utf-8')
        rule=root/'DomainRule.md'
        rule.write_text(fm('domain-rule','demo.domain',[],language='en')+
                       '\n# Domain Rule: demo\n## Definitions\n| ID | Parameters | Expression | Result Domain |\n'
                       '| --- | --- | --- | --- |\n'+f'| Predicate | {signature} | `{expression}` | boolean |\n',encoding='utf-8')
        for f in (p,pi,tce,rule):
            f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                         .replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce,rule

    def test_call_diagnostics_precede_guard_proof(self):
        valid='Predicate(input.value)'
        prefix=r'demo\.process / demo\.accept / when'
        for call,reason in [
            (valid,None),
            ('Missing(input.value)',prefix+r': unknown DomainRule Missing'),
            (valid+' and Missing(input.value)',prefix+r' / and\[2\]: unknown DomainRule Missing'),
            (valid+' and Predicate(input.value,input.value)',prefix+r' / and\[2\]: DomainRule arity mismatch Predicate: expected 1, got 2'),
            ('Predicate(Missing(input.value))',prefix+r' / Predicate\[1\]: unknown DomainRule Missing'),
            (valid+' and input.value','Guard totality or Boolean Domain unproved')]:
            with self.subTest(call=call),tempfile.TemporaryDirectory() as td:
                paths=self.source(Path(td),'integer','x: integer','x >= 0',call)
                for check in (c.load,independent.source_semantics):
                    with self.subTest(check=check.__name__):
                        if reason is None:check(*paths)
                        else:
                            with self.assertRaisesRegex(c.Blocked,reason):check(*paths)

    def test_short_circuit_record_member_argument(self):
        member='record_get(input.value,"value")'
        present=f'is_present({member})'
        call=f'Predicate({member},input.mime)'
        domain='record<value[optional]:json,other[optional]:json>'
        other='is_present(record_get(input.value,"other"))'
        for guard,missing in [
            (f'{present} and {call}',False),
            (f'if_value("boolean",{present},{call},false)',False),
            (f'not {present} or {call}',True),
            (f'({present} or ({other} and {present})) and {call}',False),
            (f'{call} and {present}',None),
            (f'{present} or {call}',None),
            (f'{other} and {call}',None),
            (f'({present} or {other}) and {call}',None),
            (f'if_value("boolean",not {present},{call},false)',None),
            (call,None)]:
            with self.subTest(guard=guard),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                p,pi,tce,rule=self.source(root,domain,'x: json, k: string','exact_equal("json",x,k)',guard)
                pi.write_text(pi.read_text(encoding='utf-8').replace('| output.accepted | send',
                              '| input.mime | receive | string | required |\n| output.accepted | send'),encoding='utf-8')
                if missing is None:
                    for check in (c.load,independent.source_semantics):
                        with self.assertRaisesRegex(c.Blocked,'Guard totality'):check(p,pi,tce,rule)
                    continue
                model=c.load(p,pi,tce,rule)
                expr=model['rules'][0]['when']
                defs={d['id']:d for d in model['definitions']}
                for value,want in [({},missing),({'value':None},False),({'value':False},False),
                                   ({'value':0},False),({'value':'m'},True),({'value':'n'},False)]:
                    env={'input.value':value,'input.mime':'m'}
                    self.assertIs(c.eval_expr(c.parse_expr_text(present),env,defs),'value' in value)
                    self.assertIs(c.eval_expr(expr,env,defs),want)
                for name in ('Model.json','Model.md'):
                    dest=root/name
                    c.write(dest,c._model_content(model,dest),False)
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_source_model_vector_semantics(self):
        for domain,expression in [('string','x == "inherit"'),('json','json_member_equals(x,"mode","inherit")'),
                                  ('record<value[optional]:json>','json_member_equals(x,"value","inherit")')]:
            with self.subTest(domain=domain),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.source(root,domain,'x: '+domain,expression,'Predicate(input.value)')
                model=c.load(p,pi,tce,rule)
                self.assertEqual(model['coverage_claim'],'closed')
                self.assertEqual(len(c.selection_vectors(model)['cases']),2)
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                     'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    dest=root/name;dest.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_instant_guard_and_exact_identity_effects(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=self.source(root,'instant','a: instant, b: instant','a < b','Predicate(input.value,input.other)')
            pi.write_text(pi.read_text(encoding='utf-8').replace('| input.value | receive | instant | required |',
                          '| input.value | receive | instant | required |\n| input.other | receive | instant | required |'),encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(len(c.selection_vectors(model)['cases']),2)
            out=root/'Model.json';out.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')
        for domain in ('json','instant','record<value[optional]:json>'):
            with self.subTest(domain=domain),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.source(root,domain,'x: '+domain,'x','Predicate(input.value)')
                pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | '+domain),encoding='utf-8')
                rule.write_text(rule.read_text(encoding='utf-8').replace('| `x` | boolean |','| `x` | '+domain+' |'),encoding='utf-8')
                prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
                tce.write_text(prefix+'| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',encoding='utf-8')
                model=c.load(p,pi,tce,rule);self.assertFalse(model['unverified_effect_ids'])
                vectors=c.selection_vectors(model);self.assertEqual(len(vectors['cases']),1)
                case=c.expand_cases(model,vectors)[0]
                self.assertEqual(case['input']['input.value'],case['allowed'][0]['output']['output.accepted'])
                out=root/'Model.json';out.write_text(json.dumps(model),encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,out,rule)['status'],'passed')

    def test_scalar_comparison_preserves_semantic_carriers(self):
        instant=codec.InstantValue(Fraction(0))
        for typ in ('integer','instant','json','record<at:instant>'):
            for expr in ('length(x)==0','length(x)!=1','length(x)+1==1'):
                with self.subTest(typ=typ,expr=expr):
                    defs={'Predicate':definition('Predicate',['x'],['sequence<'+typ+'>'],expr)}
                    for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                        self.assertEqual(dr.verify_definitions(defs,symbolic,c.inspect_expr),{'Predicate'})
                    self.assertIs(dr.evaluate('Predicate',[[]],defs,c.eval_expr),True)
        for typ,value in [('integer',1),('instant',instant),('json',{'a':1}),
                          ('record<at:instant>',{'at':instant})]:
            for expr in ('x != null','not (x == null)','null != x'):
                with self.subTest(typ=typ,expr=expr):
                    defs={'Predicate':definition('Predicate',['x'],['nullable<'+typ+'>'],expr)}
                    for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                        self.assertEqual(dr.verify_definitions(defs,symbolic,c.inspect_expr),{'Predicate'})
                    self.assertIs(dr.evaluate('Predicate',[None],defs,c.eval_expr),False)
                    self.assertIs(dr.evaluate('Predicate',[value],defs,c.eval_expr),True)
        for typ in ('instant','json','sequence<instant>','record<at:instant>'):
            fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':types.parse(typ)}}
            with self.subTest(typ=typ),self.assertRaisesRegex(c.Blocked,'explicit domain binding'):
                c.inspect_expr(c.parse_expr_text('input.x == input.x'),fields,{})
        bad=definition('Bad',['x'],['union<record<kind:enum{none}>,record<kind:enum{rows},values:sequence<instant>>>'],
                       'length(record_get(x,"values")) == 0')
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            with self.assertRaises((dr.RuleError,c.Blocked)):
                dr.verify_definitions({'Bad':bad},symbolic,c.inspect_expr)

    def test_scalar_comparison_source_model_vectors(self):
        for domain,expr in [
            ('sequence<instant>','length(x)==0'),
            ('sequence<record<at:instant>>','length(x)==0'),
            ('nullable<instant>','x != null'),
            ('nullable<json>','x != null'),
            ('record<account:union<record<kind:enum{not_read}>,record<kind:enum{rows},values:sequence<record<at:instant>>>>>',
             '(record_get(record_get(x,"account"),"kind")=="rows") and (length(record_get(record_get(x,"account"),"values"))==0)')]:
            with self.subTest(domain=domain),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.source(root,domain,'x: '+domain,expr,'Predicate(input.value)')
                model=c.load(p,pi,tce,rule)
                self.assertEqual(model['coverage_claim'],'closed')
                self.assertEqual(len(c.selection_vectors(model)['cases']),2)
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                     'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    dest=root/name;dest.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_string_concat_composes_existing_typed_rules(self):
        defs={'Join':definition('Join',['a','b'],['string','string'],'concat(a,b)','string'),
              'Wrap':definition('Wrap',['x'],['string'],'concat("[",Join(x,"😀"),"]")','string')}
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            self.assertEqual(dr.verify_definitions(defs,symbolic,c.inspect_expr),set(defs))
        for value in ('','x','😀','é',' x\n'):
            self.assertEqual(dr.evaluate('Wrap',[value],defs,c.eval_expr),'['+value+'😀]')
        for bad in (definition('Bad',['a'],['integer'],'concat("x",a)','string'),
                    definition('Bad',['a'],['string'],'concat(a,"!")','enum{x}'),
                    definition('Bad',['a'],['nullable<string>'],'concat(a,"!")','string'),
                    definition('Bad',['a'],['string'],'concat(a)','string')):
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(bad=bad,symbolic=symbolic),self.assertRaises((dr.RuleError,c.Blocked)):
                    dr.verify_definitions({'Bad':bad},symbolic,c.inspect_expr)

    def test_string_concat_source_model_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,rule=self.source(root,'string','x: string',
                'concat("[",Join(x,"😀"),"]")','Predicate(input.value)')
            pi.write_text(pi.read_text(encoding='utf-8').replace(
                'output.accepted | send | boolean','output.accepted | send | string'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+
                '| demo.accept | submit | `true` | 1 | `output.accepted = Predicate(input.value)` |\n',
                encoding='utf-8')
            rule.write_text(rule.read_text(encoding='utf-8').replace(
                '| boolean |\n','| string |\n')+
                '| Join | a: string, b: string | `concat(a,b)` | string |\n',encoding='utf-8')
            model=c.load(p,pi,tce,rule)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertFalse(model['unverified_effect_ids'])
            case=c.expand_cases(model,c.selection_vectors(model))[0]
            self.assertEqual(case['allowed'][0]['output']['output.accepted'],
                             '['+case['input']['input.value']+'😀]')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                dest=root/name;dest.write_text(body,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_typed_parameter_presence_matches_proof(self):
        for kind,values in [('string',['abc']),('nullable<string>',[None,'abc']),('json',[None,{},False,0,''])]:
            for operator,want in [('is_present',True),('is_missing',False),('is_undefined',False)]:
                defs={'Test':definition('Test',['x'],[kind],operator+'(x)')}
                for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                    self.assertEqual(dr.verify_definitions(defs,symbolic,c.inspect_expr),{'Test'})
                for value in values:
                    with self.subTest(kind=kind,operator=operator,value=value):
                        self.assertIs(dr.evaluate('Test',[value],defs,c.eval_expr),want)

    def test_all_value_proof_paths_require_evaluated_presence(self):
        # Presence is a read boundary, not a special case of JSON or Boolean.
        checks=[('integer','input.x + 1','integer','input.x > 0'),
                ('sequence<integer>','input.x','sequence<integer>','length(input.x) < 1'),
                ('sequence<record<id:integer>>','stable_sort_by(input.x,"id","asc")','sequence<record<id:integer>>','length(input.x) < 1'),
                ('string','concat(input.x,"x")','string','input.x == "x"'),
                ('boolean','input.x','boolean','input.x'),
                ('json','input.x','json','json_kind_is(input.x,"object")')]
        for kind,effect,result,predicate in checks:
            fields={n:{'id':n,'role':'input','presence':'optional','domain':types.parse(kind)}
                    for n in ('input.x','input.other')}
            target=types.parse(result);expr=c.parse_expr_text(effect)
            for presence in ('optional','absent','undefined','required'):
                fields['input.x']['presence']=presence
                for guard in ('true','is_present(input.x)','is_present(input.other)',
                              'is_present(input.x) or is_present(input.other)'):
                    want=presence=='required' or (presence=='optional' and guard=='is_present(input.x)')
                    premise=c.parse_expr_text(guard)
                    for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                        with self.subTest(kind=kind,presence=presence,guard=guard,proof=symbolic):
                            try:got=dr.prove_value(expr,target,fields,{},symbolic,c.inspect_expr,premise)
                            except (ValueError,c.Blocked,KeyError,TypeError):got=False
                            self.assertIs(got,want)
                for guard in (predicate,'is_present(input.x) and '+predicate,
                              'not is_present(input.x) or '+predicate,
                              'is_present(input.other) and '+predicate,predicate+' and is_present(input.x)'):
                    want=presence=='required' or (presence=='optional' and guard in
                         ('is_present(input.x) and '+predicate,'not is_present(input.x) or '+predicate))
                    premise=c.parse_expr_text(guard)
                    for checker in (c._total_index_predicate,proof._index_predicate):
                        with self.subTest(kind=kind,presence=presence,guard=guard,checker=checker):
                            self.assertIs(checker(premise,fields,{'literal':True}),want)

    def test_guarded_presence_totality_and_type_binding(self):
        fields={name:{'id':name,'role':'input','presence':'optional','domain':types.parse(typ)}
                for name,typ in [('input.body','json'),('input.other','json'),('input.flag','boolean')]}
        defs={'IsObject':definition('IsObject',['x'],['json'],'json_kind_is(x,"object")')}
        positive=['is_present(input.body) and json_kind_is(input.body,"object")',
                  'not is_present(input.body) or json_kind_is(input.body,"object")',
                  'is_missing(input.body) or json_member_kind_is(input.body,"content","string")',
                  'is_present(input.body) and IsObject(input.body)',
                  'not is_present(input.body) or IsObject(input.body)']
        negative=['json_kind_is(input.body,"object")',
                  'json_kind_is(input.body,"object") and is_present(input.body)',
                  'is_present(input.other) and json_kind_is(input.body,"object")',
                  'is_present(input.body) or json_kind_is(input.body,"object")',
                  '(is_present(input.body) or is_present(input.other)) and json_kind_is(input.body,"object")',
                  'IsObject(input.body)','is_present(input.other) and IsObject(input.body)',
                  'IsObject(input.body) and is_present(input.body)','input.flag']
        for source in positive+negative:
            expr=c.parse_expr_text(source);want=source in positive
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(source=source,symbolic=symbolic):
                    try:proved=dr.prove_predicate(expr,fields,defs,symbolic,c.inspect_expr)
                    except (dr.RuleError,c.Blocked,ValueError,KeyError):proved=False
                    self.assertIs(proved,want)
            if not dr.has_call(expr,defs):
                self.assertIs(c._total_index_predicate(expr,fields,{'literal':True}),want)
                self.assertIs(proof._index_predicate(expr,fields,{'literal':True}),want)
        expr=c.parse_expr_text(positive[0])
        self.assertEqual([c.eval_expr(expr,{'input.body':v},{}) for v in
                          (types.MISSING,types.UNDEFINED,None,[],{}, {'content':'x'})],
                         [False,False,False,False,True,True])
        self.assertEqual(fields['input.body']['presence'],'optional')

    def test_guarded_presence_source_model_and_vectors(self):
        guards=['is_present(input.value) and json_kind_is(input.value,"object")',
                'not is_present(input.value) or json_kind_is(input.value,"object")',
                'is_present(input.value) and Predicate(input.value)',
                'not is_present(input.value) or Predicate(input.value)']
        for i,guard in enumerate(guards):
            with self.subTest(guard=guard),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=self.source(root,'json','x: json','json_kind_is(x,"object")',guard)
                pi.write_text(pi.read_text(encoding='utf-8').replace(
                    'input.value | receive | json | required','input.value | receive | json | optional'),encoding='utf-8')
                if i==0:
                    text=tce.read_text(encoding='utf-8').replace(
                        '`not ('+guard+')`','`not is_present(input.value)`')
                    text+=('| demo.other | submit | `is_present(input.value) and not json_kind_is(input.value,"object") and not json_kind_is(input.value,"array")` | 1 | `output.accepted = false` |\n'
                           '| demo.array | submit | `is_present(input.value) and json_kind_is(input.value,"array")` | 1 | `output.accepted = true` |\n')
                    tce.write_text(text,encoding='utf-8')
                if i==2:
                    pi.write_text(pi.read_text(encoding='utf-8').replace(
                        '| output.accepted | send | boolean | required |',
                        '| output.accepted | send | boolean | required |\n| output.body | send | json | required |'),encoding='utf-8')
                    tce.write_text(tce.read_text(encoding='utf-8').replace(
                        'output.accepted = true`','output.accepted = true; output.body = Identity(input.value)`').replace(
                        'output.accepted = false`','output.accepted = false; output.body = null`'),encoding='utf-8')
                    rule.write_text(rule.read_text(encoding='utf-8')+'| Identity | x: json | `x` | json |\n',encoding='utf-8')
                model=c.load(p,pi,tce,rule)
                self.assertEqual(model['coverage_claim'],'closed')
                self.assertFalse(model['unverified_effect_ids'])
                self.assertEqual(next(f for f in model['fields'] if f['id']=='input.value')['presence'],'optional')
                self.assertEqual(len(c.selection_vectors(model)['cases']),4 if i==0 else 2)
                if i==2:
                    for case in c.expand_cases(model,c.selection_vectors(model)):
                        out=case['allowed'][0]['output']
                        if out['output.accepted']:
                            self.assertEqual(out['output.body'],case['input']['input.value'])
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                     'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    dest=root/name;dest.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_guarded_json_member_projection_contract(self):
        fields={n:{'id':n,'role':'input','presence':'optional','domain':types.parse('json')}
                for n in ('input.body','input.other')}
        prefix='is_present(input.body) and json_member_kind_is(input.body,"content","string")'
        measure='utf16_length(record_get(input.body,"content")) <= 2000'
        guard=prefix+' and '+measure+' and not utf16_all_in(record_get(input.body,"content"),[32,9,10,13])'
        defs={'Identity':definition('Identity',['s'],['string'],'s','string'),
              'Small':definition('Small',['s'],['string'],'utf16_length(s) <= 2000'),
              'Readable':definition('Readable',['x'],['json'],'json_member_kind_is(x,"content","string")')}
        positive=[guard,'not ('+guard+')',prefix+' and Small(record_get(input.body,"content"))',
                  'not is_present(input.body) or not json_member_kind_is(input.body,"content","string") or '+measure,
                  prefix+' and ecma_regex_test(record_get(input.body,"content"),"^[a-z]{2}$","")',
                  'is_present(input.body) and Readable(input.body) and '+measure,
                  'is_present(input.body) and Readable(input.body) and Small(record_get(input.body,"content"))']
        negative=[measure,'is_present(input.body) and '+measure,
                  prefix.replace('"content"','"other"')+' and '+measure,
                  prefix.replace('"string"','"number"')+' and '+measure,
                  prefix+' or '+measure,
                  'is_present(input.body) and (json_member_kind_is(input.body,"content","string") or json_member_kind_is(input.body,"other","string")) and '+measure]
        for source in positive+negative:
            expr=c.parse_expr_text(source);want=source in positive
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                with self.subTest(source=source,symbolic=symbolic):
                    try:proved=dr.prove_predicate(expr,fields,defs,symbolic,c.inspect_expr)
                    except (dr.RuleError,c.Blocked,ValueError,KeyError,TypeError):proved=False
                    self.assertIs(proved,want)
            if not dr.has_call(expr,defs):
                self.assertIs(c._total_index_predicate(expr,fields,{'literal':True}),want)
                self.assertIs(proof._index_predicate(expr,fields,{'literal':True}),want)
        for source in ('record_get(input.body,"content")','Identity(record_get(input.body,"content"))'):
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                self.assertTrue(dr.prove_value(c.parse_expr_text(source),types.parse('string'),fields,defs,symbolic,c.inspect_expr,c.parse_expr_text(guard)))
        for value,want in [(types.MISSING,False),(types.UNDEFINED,False),(None,False),([],False),({},False),
                           ({'content':None},False),({'content':12},False),({'content':' \t'},False),
                           ({'content':'😀'*1000,'extra':0},True),({'content':'😀'*1000+'x'},False)]:
            self.assertIs(c.eval_expr(c.parse_expr_text(guard),{'input.body':value},defs),want)

    def test_guarded_json_projection_preserves_source_model_and_original_string(self):
        prefix='is_present(input.value) and json_member_kind_is(input.value,"content","string")'
        member='record_get(input.value,"content")'
        for mode in ('direct','typed-guard','typed-effect','typed-kind'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                guard=prefix+' and utf16_length('+member+') <= 2000 and not utf16_all_in('+member+',[32,9,10,13])'
                if mode=='typed-guard':guard=prefix+' and Small('+member+')'
                if mode=='typed-kind':guard='is_present(input.value) and Predicate(input.value) and utf16_length('+member+') <= 2000'
                p,pi,tce,rule=self.source(root,'json','x: json','json_member_kind_is(x,"content","string")',guard)
                pi.write_text(pi.read_text(encoding='utf-8').replace(
                    'input.value | receive | json | required','input.value | receive | json | optional').replace(
                    '| output.accepted | send | boolean | required |','| output.accepted | send | boolean | required |\n| output.body | send | string | required |'),encoding='utf-8')
                output='Identity('+member+')' if mode in ('typed-effect','typed-kind') else member
                tce.write_text(tce.read_text(encoding='utf-8').replace(
                    'output.accepted = true`','output.accepted = true; output.body = '+output+'`').replace(
                    'output.accepted = false`','output.accepted = false; output.body = ""`'),encoding='utf-8')
                rule.write_text(rule.read_text(encoding='utf-8')+'| Identity | x: string | `x` | string |\n| Small | x: string | `utf16_length(x) <= 2000` | boolean |\n',encoding='utf-8')
                model=c.load(p,pi,tce,rule);self.assertEqual(model['coverage_claim'],'closed')
                self.assertFalse(model['unverified_effect_ids'])
                field=next(f for f in model['fields'] if f['id']=='input.value')
                self.assertEqual(field['presence'],'optional')
                self.assertEqual(field['domain'],types.parse('json'))
                cases=c.expand_cases(model,c.selection_vectors(model))
                self.assertEqual(len(cases),2)
                self.assertEqual({case['allowed'][0]['output']['output.accepted'] for case in cases},{True,False})
                for case in cases:
                    out=case['allowed'][0]['output']
                    if out['output.accepted']:
                        original=codec.decode_json_transport(case['input']['input.value'])
                        self.assertEqual(out['output.body'],original['content'])
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                     'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    dest=root/name;dest.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_exact_json_key_sets_and_totality(self):
        fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':types.parse('json')}}
        for keys in ([],['a'],['a','b'],['b','a'],['']):
            expr=c.parse_expr_text('json_keys_equal(input.x,'+json.dumps(keys)+')')
            for value in (None,False,0,'',[],{}, {'a':None},{'a':'','b':0},
                          {'a':0,'unknown':True},{'':0},{'a':1,'b':2,'extra':3}):
                self.assertIs(c.eval_expr(expr,{'input.x':value},{}),type(value) is dict and set(value)==set(keys))
        for source,want in [('json_keys_equal(input.x,["a","b"])',True),('json_keys_equal(input.x,[])',True),
                            ('json_keys_equal(input.x,["a","a"])',False),('json_keys_equal(input.x,[1])',False),
                            ('json_keys_equal(input.x,"a")',False)]:
            expr=c.parse_expr_text(source)
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                try:got=dr.prove_predicate(expr,fields,{},symbolic,c.inspect_expr)
                except (ValueError,c.Blocked,KeyError,TypeError):got=False
                self.assertIs(got,want,(source,symbolic))

    def test_exact_json_keys_license_only_the_named_member_reads(self):
        fields={'input.x':{'id':'input.x','role':'input','presence':'optional','domain':types.parse('json')}}
        defs={'Keys':definition('Keys',['x'],['json'],'json_keys_equal(x,["a"])')}
        for source,want in [('is_present(input.x) and json_keys_equal(input.x,["a"])',True),
                            ('is_present(input.x) and Keys(input.x)',True),
                            ('is_present(input.x) and json_keys_equal(input.x,["b"])',False),
                            ('is_present(input.x) and (json_keys_equal(input.x,["a"]) or json_keys_equal(input.x,["b"]))',False)]:
            for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
                try:got=dr.prove_value(c.parse_expr_text('record_get(input.x,"a")'),types.parse('json'),
                                       fields,defs,symbolic,c.inspect_expr,c.parse_expr_text(source))
                except (ValueError,c.Blocked,KeyError,TypeError):got=False
                self.assertIs(got,want,(source,symbolic))

    def test_exact_json_key_set_quotient_preserves_shape_correlations(self):
        import itertools
        from catlib import logical_guard as lg
        fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':types.parse('json')}}
        sources=['json_kind_is(input.x,"object")','json_keys_equal(input.x,["a"])',
                 'json_keys_equal(input.x,["b","a"])','json_keys_equal(input.x,["a","b"])',
                 'json_has_member(input.x,"a")','json_member_kind_is(input.x,"b","string")',
                 'json_has_member(input.x,"extra")']
        expressions=[c.parse_expr_text(x) for x in sources]
        atoms={json.dumps(x,sort_keys=True):i for i,x in enumerate(expressions)}
        profiles=lg._json_atom_profiles(atoms,fields)
        def admitted(bits):
            return all(tuple(bits[i] for i in indices) in possible for indices,possible in profiles)
        samples=[None,False,0,'',[]]
        samples.extend({k:v for k,v in zip(('a','b','extra','other'),vs) if v is not types.MISSING}
                       for vs in itertools.product([None,0,'',False,types.MISSING],repeat=4))
        for value in samples:
            bits=[c.eval_expr(e,{'input.x':value},{}) for e in expressions]
            self.assertTrue(admitted(bits),(value,bits))
        valid=[bits for bits in itertools.product((False,True),repeat=len(expressions)) if admitted(bits)]
        self.assertTrue(valid)
        self.assertTrue(all((not b[1] or (b[0] and b[4] and not b[5] and not b[6]))
                            and b[2]==b[3] and not(b[1] and b[2]) for b in valid))

    def test_exact_json_keys_compose_with_presence_projection_and_model(self):
        for mode in ('direct','typed-guard','typed-effect','typed-kind'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as td:
                root=Path(td);member='record_get(input.value,"content")'
                prefix='is_present(input.value) and json_keys_equal(input.value,["content"])'
                guard=prefix+' and json_member_kind_is(input.value,"content","string") and utf16_length('+member+') <= 2000'
                if mode=='typed-guard':guard=prefix+' and json_member_kind_is(input.value,"content","string") and Small('+member+')'
                if mode=='typed-kind':guard=prefix+' and Predicate(input.value) and utf16_length('+member+') <= 2000'
                p,pi,tce,rule=self.source(root,'json','x: json','json_member_kind_is(x,"content","string")',guard)
                pi.write_text(pi.read_text(encoding='utf-8').replace(
                    'input.value | receive | json | required','input.value | receive | json | optional').replace(
                    '| output.accepted | send | boolean | required |','| output.accepted | send | boolean | required |\n| output.body | send | string | required |'),encoding='utf-8')
                output='Identity('+member+')' if mode in ('typed-effect','typed-kind') else member
                tce.write_text(tce.read_text(encoding='utf-8').replace(
                    'output.accepted = true`','output.accepted = true; output.body = '+output+'`').replace(
                    'output.accepted = false`','output.accepted = false; output.body = ""`'),encoding='utf-8')
                rule.write_text(rule.read_text(encoding='utf-8')+'| Identity | x: string | `x` | string |\n| Small | x: string | `utf16_length(x) <= 2000` | boolean |\n',encoding='utf-8')
                model=c.load(p,pi,tce,rule);self.assertEqual(model['coverage_claim'],'closed')
                self.assertFalse(model['unverified_effect_ids'])
                cases=c.expand_cases(model,c.selection_vectors(model))
                self.assertEqual({case['allowed'][0]['output']['output.accepted'] for case in cases},{True,False})
                for case in cases:
                    out=case['allowed'][0]['output']
                    if out['output.accepted']:
                        original=codec.decode_json_transport(case['input']['input.value'])
                        self.assertEqual(set(original),{'content'})
                        self.assertEqual(out['output.body'],original['content'])
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':rule.name,
                                     'allow_partial':False,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    dest=root/name;dest.write_text(body,encoding='utf-8')
                    self.assertEqual(independent.validate(p,pi,tce,dest,rule)['status'],'passed')

    def test_deep_json_parameter(self):
        data={}
        for _ in range(1500):data=[data]
        definitions={'Array':definition('Array',['x'],['json'],'json_kind_is(x,"array")')}
        self.assertTrue(c.eval_expr(c.parse_expr_text('Array(input.value)'),{'input.value':data},definitions))
