"""J6: preserve every tagged alternative when filtering a sequence by a common member."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as c
from cat_model_conformance import validate
from catlib import semantic_types as typed
from catlib.independent_effect_proof import _certifies
from test_domain_rule_responsibility import fixture

DOMAIN='sequence<union<record<kind:enum{a},request:string,value:integer>,record<kind:enum{b},request:string,reason:string>>>'
EXPR='filter_map_indices(state.rows,"i",record_get(sequence_at(state.rows,local.i),"request") != observation.request,sequence_at(state.rows,local.i))'

class SharedUnionProjection(unittest.TestCase):
    def fields(self,domain=DOMAIN):
        return {'state.rows':{'role':'state','presence':'required','domain':typed.parse(domain)},
                'observation.request':{'role':'observation','presence':'required','domain':typed.parse('string')}}

    def test_filter_preserves_whole_variants(self):
        fields=self.fields();expr=c.parse_expr_text(EXPR);c._bind_member_refs(expr,fields)
        self.assertEqual(c.inspect_expr(expr,fields,{}),'sequence')
        w={'target':'state.rows','expr':expr};r={'id':'filter','source_artifact':'test','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
        self.assertTrue(_certifies(r,w,fields,{},{}))
        rows=[{'kind':'a','request':'keep','value':1},{'kind':'b','request':'drop','reason':'x'}, {'kind':'b','request':'keep','reason':'y'}, {'kind':'a','request':'drop','value':2}, {'kind':'a','request':'keep','value':1}]
        self.assertEqual(c.eval_expr(expr,{'state.rows':rows,'observation.request':'drop'},{}),[rows[0],rows[2],rows[4]])
        self.assertEqual(c.eval_expr(expr,{'state.rows':[],'observation.request':'drop'},{}),[])

    def test_unconditional_filter_requires_total_comparable_member_in_every_variant(self):
        for domain in (DOMAIN.replace('kind:enum{b},request:string,','kind:enum{b},'), DOMAIN.replace('kind:enum{b},request:string,','kind:enum{b},request[optional]:string,'), DOMAIN.replace('kind:enum{b},request:string,','kind:enum{b},request:integer,')):
            with self.subTest(domain=domain):
                fields=self.fields(domain);expr=c.parse_expr_text(EXPR);c._bind_member_refs(expr,fields)
                # Possible member types can be inferred even for a partial
                # read. This unguarded filter must not gain a totality proof.
                self.assertEqual(c.inspect_expr(expr,fields,{}),'sequence')
                w={'target':'state.rows','expr':expr}
                r={'id':'filter','source_artifact':'test','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
                self.assertNotEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
                self.assertFalse(_certifies(r,w,fields,{},{}))

    def test_unproved_read_is_not_total(self):
        for mode in ('optional-observation','wrong-index'):
            with self.subTest(mode=mode):
                fields=self.fields();text=EXPR
                if mode=='optional-observation':fields['observation.request']['presence']='optional'
                else:text=text.replace('sequence_at(state.rows,local.i),"request"','sequence_at(state.rows,local.i+1),"request"')
                expr=c.parse_expr_text(text);c._bind_member_refs(expr,fields)
                w={'target':'state.rows','expr':expr};r={'id':'filter','source_artifact':'test','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
                try:c.inspect_expr(expr,fields,{})
                except c.Blocked:pass
                else:self.assertNotEqual(next(iter(c._effect_totality_checks([r],fields,{}).values()))['result'],'proved')
                self.assertFalse(_certifies(r,w,fields,{},{}))

    def test_formal_source_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            p.write_text(p.read_text().replace('state.ready | boolean','state.rows | '+DOMAIN).replace('| ID | Source | Domain |\n| --- | --- | --- |','| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |').replace('## Actions','| observation.request | request | string | submit |\n## Actions'),encoding='utf-8')
            tce.write_text(tce.read_text().replace('state.ready = true', 'state.rows = '+EXPR),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')
            # This fixture exercises closure with a live, non-finite observation.
            # Vector materialization has a separate observation-binding contract.

    def test_guard_independent_nonfinite_state_vector(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            p.write_text(p.read_text().replace('state.ready | boolean','state.rows | '+DOMAIN),encoding='utf-8')
            pi.write_text(pi.read_text().replace('| input.enabled | receive | boolean | required |','| input.enabled | receive | boolean | required |\n| input.request | receive | string | required |'),encoding='utf-8')
            tce.write_text(tce.read_text().replace('state.ready = true','state.rows = '+EXPR.replace('observation.request','input.request')),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed')
            vectors=c.selection_vectors(m)
            self.assertEqual(vectors,c.selection_vectors(m))
            cases=c.expand_cases(m,vectors)
            self.assertEqual({case['source_tce'] for case in cases},{'demo.accept','demo.reject'})
            for case in cases:
                rows=case['initial_state']['state.rows']
                self.assertTrue(rows)
                self.assertTrue(typed.contains(typed.parse(DOMAIN),rows))
                accepted=case['input']['input.enabled']
                expected=[row for row in rows if row['request']!=case['input']['input.request']] if accepted else rows
                self.assertEqual(case['allowed'][0]['state']['state.rows'],expected)
            for key,reason in [('coverage_checks','lacks a source-backed finite closure proof'),
                               ('effect_checks','cannot enumerate or soundly partition domain/Presence of state.rows')]:
                forged={**m,key:{k:{'result':'unproven'} for k in m[key]}}
                with self.assertRaisesRegex(c.Blocked,reason):
                    c.selection_vectors(forged)

if __name__=='__main__':unittest.main()
