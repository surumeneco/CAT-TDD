"""J6: total string concatenation inside typed Effect construction."""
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

EXPR='concat("prefix:",concat(observation.day,""))'
RECORD='record<event_id:string,day:string>'
RECORD_EXPR='{"event_id":'+EXPR+',"day":observation.day}'

class StringConcatEffect(unittest.TestCase):
    def prove(self,text,target='string',source='string',presence='required',role='observation'):
        fields={'observation.day':{'role':role,'presence':presence,'domain':typed.parse(source)},
                'state.payload':{'role':'state','presence':'required','domain':typed.parse(target)}}
        expr=c.parse_expr_text(text);c._bind_member_refs(expr,fields)
        w={'target':'state.payload','expr':expr};r={'id':'concat','source_artifact':'test','trigger':'submit','when':{'literal':True},'allowed':[{'write':[w]}]}
        return (c._symbolic_effect_containment(expr,fields['state.payload']['domain'],fields,r['when']) is True,
                _certifies(r,w,fields,{},{}))

    def test_string_and_nested_record_proof(self):
        self.assertEqual(self.prove(EXPR),(True,True))
        self.assertEqual(self.prove(RECORD_EXPR,RECORD),(True,True))
        self.assertEqual(c.eval_expr(c.parse_expr_text(EXPR),{'observation.day':'日本語'},{}),'prefix:日本語')

    def test_unavailable_wrong_type_and_narrow_target(self):
        for kwargs in ({'source':'integer'},{'role':'action'},{'role':'input','presence':'optional'}, {'target':'enum{a,b}'}):
            with self.subTest(kwargs=kwargs):self.assertEqual(self.prove(EXPR,**kwargs),(False,False))

    def test_formal_source_and_independent_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            p.write_text(p.read_text().replace('state.ready | boolean','state.payload | '+RECORD).replace('| ID | Source | Domain |\n| --- | --- | --- |','| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |').replace('## Actions','| observation.day | day | string | submit |\n## Actions'),encoding='utf-8')
            tce.write_text(tce.read_text().replace('state.ready = true','state.payload = '+RECORD_EXPR),encoding='utf-8')
            m=c.load(p,pi,tce,allow_partial=True)
            self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                out=root/name;out.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,out)['status'],'passed')

if __name__=='__main__':unittest.main()
