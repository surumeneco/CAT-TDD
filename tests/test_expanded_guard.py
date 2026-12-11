"""Declared typed definitions and their alpha-equivalent expansions."""
import json,tempfile,unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
import test_typed_length_guard

class ExpandedGuard(unittest.TestCase):
    def source(self,root,source='values',term='sequence_at(record_get(input.raw,"values"),local.j)',extra=''):
        p,pi,tce,d=test_typed_length_guard.TypedLengthGuard().source(root)
        d.write_text(d.read_text(encoding='utf-8').split('| Good |')[0]+'''| Item | p: sequence<integer>, i: integer | `sequence_at(p,i)` | integer | `i>=0 and i<length(p) and length(p)>0` |
| Sum | p: sequence<integer> | `sum_indices(p,"i",0,Item(p,local.i))` | integer | — |
| Good | p: sequence<integer> | `length(p)>=2 and Sum(p)!=0` | boolean | — |
''',encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.r0 |')[0]
        r='record_get(input.raw,"'+source+'")'
        guards=[f'Good(record_get(input.raw,"values")) and sum_indices({r},"j",0,{term}) != 0'+extra,'not Good(record_get(input.raw,"values"))']
        tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = "{i}"` |\n' for i,g in enumerate(guards)),encoding='utf-8')
        return p,pi,tce,d
    def test_source_and_independent_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=self.source(root)
            m=c.load(p,pi,tce,d)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),2)
            w={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(w),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,w,'process-closure')['status'],'passed')
    def test_changed_expression_and_carrier_not_proved(self):
        for src,term in [('values','sequence_at(record_get(input.raw,"values"),local.j)-1'),('other','sequence_at(record_get(input.raw,"other"),local.j)')]:
            with self.subTest(src=src,term=term),tempfile.TemporaryDirectory() as td:
                p,pi,tce,d=self.source(Path(td),src,term)
                m=c.load(p,pi,tce,d,allow_partial=True,allow_draft=True)
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')

    def test_nested_binder_scope_is_not_erased(self):
        from catlib import logical_guard as lg
        def parse(s):return c.parse_expr_text(s)
        a='all_indices(input.raw,"i",all_indices(input.raw,"j",local.i == local.j))'
        b='all_indices(input.raw,"x",all_indices(input.raw,"y",local.x == local.y))'
        different='all_indices(input.raw,"x",all_indices(input.raw,"y",local.y == local.y))'
        self.assertIsNotNone(lg._definition_partition([parse(a),parse('not ('+b+')')],0,{}))
        self.assertIsNone(lg._definition_partition([parse(a),parse('not ('+different+')')],0,{}))

    def test_integer_precondition_same_coordinate_bounds(self):
        from catlib import typed_domain_rule as dr,independent_effect_proof as ip,semantic_types as types
        I={'type':'integer'};seq=types.parse('sequence<integer>')
        defs={'First':{'id':'First','params':['p'],'param_domains':[seq],'result_domain':I,
                       'body':c.parse_expr_text('sequence_at(p,0)',['p']),
                       'precondition':c.parse_expr_text('length(p)>0',['p'])}}
        fields={k:{'role':'input','presence':'required','domain':seq} for k in ('input.a','input.b')}
        effect=c.parse_expr_text('First(input.a)')
        for symbolic in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for text in ('length(input.a)>=3','2 < length(input.a)','length(input.a)==5'):
                self.assertTrue(dr.prove_effect(effect,I,fields,defs,symbolic,c.inspect_expr,c.parse_expr_text(text)))
            for text in ('length(input.b)>=3','length(input.a)>=0','length(input.a)>=3 or length(input.b)>=3'):
                with self.assertRaises(dr.RuleError):
                    dr.prove_effect(effect,I,fields,defs,symbolic,c.inspect_expr,c.parse_expr_text(text))

    def test_direct_sequence_and_string_partitions_reject_nested_calls(self):
        from catlib import independent_coverage as ic,semantic_types as types
        for domain,field,helper,length in ((types.parse('sequence<integer>'),'input.raw',ic._independent_sequence_lengths,'length'),
                                           ({'type':'string'},'input.raw',ic._independent_utf16_lengths,'utf16_length')):
            clauses=[c.parse_expr_text(f'{length}({field})>=2 and Good({field})')]
            self.assertIsNone(helper(domain,field,clauses))
            self.assertIsNotNone(helper(domain,field,[c.parse_expr_text(f'{length}({field})>=2')]))
