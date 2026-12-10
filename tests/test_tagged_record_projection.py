"""Same-source discriminated record union projection, not a nullable read."""
import json
import os
import subprocess
import xml.etree.ElementTree as ET
import tempfile
import unittest
from pathlib import Path
from test_cat_compile_readable import write_v2
import cat_compile_v2 as compiler
import cat_model_conformance as independent
from catlib.independent_effect_proof import _record_projection

class TaggedProjection(unittest.TestCase):
    DOMAIN='union<record<kind:enum{ok},id:string>,record<kind:enum{failed}>>'
    def fixture(self,root,observation=False,condition=None):
        p,pi,tce=write_v2(root,False)
        ref='observation.result' if observation else 'input.result'
        if observation:
            p.write_text(p.read_text(encoding='utf-8').replace('| ID | Source | Domain |\n| --- | --- | --- |','| ID | Source | Domain | Available on |\n| --- | --- | --- | --- |\n| '+ref+' | acquired same result | '+self.DOMAIN+' | submit |',1),encoding='utf-8')
        s=pi.read_text(encoding='utf-8').replace('| output.accepted | send | boolean | required |','| output.accepted | send | string | required |')
        if not observation:s=s.replace('| input.enabled | receive | boolean | required |','| '+ref+' | receive | '+self.DOMAIN+' | required |')
        pi.write_text(s,encoding='utf-8')
        guard=condition or f'record_get({ref}, "kind") == "ok"'
        prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(prefix+f'| demo.accept | submit | `{guard}` | 1 | `output.accepted = record_get({ref}, "id")` |\n| demo.reject | submit | `not ({guard})` | 1 | `output.accepted = "failed"` |\n',encoding='utf-8')
        for f in (p,pi,tce):f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce

    def test_same_tag_guard_source_model(self):
        for observation in (False,True):
            with self.subTest(observation=observation),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);src=self.fixture(root,observation);model=compiler.load(*src)
                self.assertEqual(model['coverage_claim'],'closed')
                self.assertFalse(model['unverified_effect_ids'])
                for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                    out=root/name;out.write_text(data,encoding='utf-8')
                    self.assertEqual(independent.validate(*src,out)['status'],'passed')
                if not observation:
                    cases=compiler.selection_vectors(model)['cases'];self.assertEqual(len(cases),2)
                    self.assertEqual({c['input']['input.result']['kind'] for c in cases},{'ok','failed'})

    def test_unsafe_guard(self):
        for condition in ('record_get(input.result, "kind") == "failed"','record_get(input.result, "kind") == "ok" or state.ready'):
            with self.subTest(condition=condition),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);src=self.fixture(root,condition=condition);model=compiler.load(*src)
                self.assertTrue(model['unverified_effect_ids'])
                with self.assertRaises(compiler.Blocked):compiler.selection_vectors(model)
                # An independent Source reconstruction must not certify the partial read.
                rule=next(r for r in model['rules'] if r['id']=='demo.accept')
                expr=rule['allowed'][0]['write'][0]['expr']
                fields={f['id']:f for f in model['fields']}
                self.assertIsNone(_record_projection(expr,fields,rule['when']))

    def test_required_discriminator_and_same_coordinate(self):
        domain=compiler.parse_domain_text(self.DOMAIN)
        fields={k:{'role':'observation','presence':'required','domain':domain} for k in ('observation.a','observation.b')}
        get=compiler.parse_expr_text('record_get(observation.a, "id")')
        for condition,ok in [('record_get(observation.a, "kind") == "ok"',True),
                             ('"ok" == record_get(observation.a, "kind")',True),
                             ('not (record_get(observation.a, "kind") != "ok")',True),
                             ('record_get(observation.b, "kind") == "ok"',False),
                             ('true',False)]:
            guard=compiler.parse_expr_text(condition)
            expected={'type':'string'} if ok else None
            self.assertEqual(compiler._record_get_domain(get,fields,guard,prove=True),expected)
            self.assertEqual(_record_projection(get,fields,guard),expected)
        # Real auth record has an instant sibling. Comparing its tag must not
        # compare the instant or the entire carrier.
        fields['observation.a']['domain']=compiler.parse_domain_text(self.DOMAIN.replace('id:string','id:string,at:instant'))
        tag=compiler.parse_expr_text('record_get(observation.a, "kind") == "ok"')
        self.assertEqual(compiler.inspect_expr(tag,fields,{}),'boolean')
        self.assertEqual(compiler._record_get_domain(get,fields,tag,prove=True),{'type':'string'})
        for bad in (self.DOMAIN.replace('enum{failed}','enum{ok}'), self.DOMAIN.replace('id:string','id[optional]:string')):
            fields['observation.a']['domain']=compiler.parse_domain_text(bad)
            self.assertIsNone(compiler._record_get_domain(get,fields,tag,prove=True))
            self.assertIsNone(_record_projection(get,fields,tag))

    def test_generated_real_vitest(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('requires installed real Vitest runner')
        entry=Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            model=compiler.load(*self.fixture(root));vectors=compiler.selection_vectors(model)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver'}),encoding='utf-8')
            (root/'tag.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for wrong in (False,True):
                (root/'driver.ts').write_text("""export function createDriver() {let state=false; return {
async prepare(pre:Record<string,any>){state=pre['state.ready'];},
async observeState(){return {'state.ready':state};},
async trigger(_id:string,input:Record<string,any>){const r=input['input.result'];return {'output.accepted':r.kind==='ok'?r.id:FAIL};}};}""".replace('FAIL','""' if wrong else '"failed"'),encoding='utf-8')
                report=root/'report.xml';report.unlink(missing_ok=True)
                proc=subprocess.run(['node',str(entry),'run','tag.test.ts','--reporter=junit',f'--outputFile={report}'],cwd=root,capture_output=True,text=True,timeout=60)
                self.assertTrue(report.is_file(),proc.stdout+proc.stderr)
                cases=ET.parse(report).findall('.//testcase');self.assertEqual(len(cases),2)
                failed=[c for c in cases if c.find('failure') is not None]
                self.assertEqual(len(failed),int(wrong),proc.stdout+proc.stderr)
                self.assertEqual(proc.returncode!=0,wrong)
                if wrong:self.assertIn('demo.reject',failed[0].get('name'))

if __name__=='__main__':unittest.main()
