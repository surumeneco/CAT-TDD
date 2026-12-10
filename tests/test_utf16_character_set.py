"""Explicit character-set predicate for the raw RequestTextBlank requirement."""
import json
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from test_cat_compile_readable import write_v2
import cat_compile_v2 as compiler
import cat_model_conformance as independent

# Exact ECMAScript WhiteSpace and LineTerminator code units, declared by
# this fixture, not implicit whitespace semantics of the CAT engine.
TRIM_UNITS = [9,10,11,12,13,32,160,5760,*range(8192,8203),8232,8233,8239,8287,12288,65279]
PRED = 'utf16_all_in(input.text, '+json.dumps(TRIM_UNITS)+')'

class Utf16CharacterSet(unittest.TestCase):
    def fixture(self, root, domain='string', presence='required', overlap=False):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace(
            '| input.enabled | receive | boolean | required |',
            f'| input.text | receive | {domain} | {presence} |'),encoding='utf-8')
        rows=[('busy','state.ready','false'),('blank',f'not state.ready and {PRED}','false'),
              ('long',f'not state.ready and not {PRED} and utf16_length(input.text) > 2000','false'),
              ('send',f'not state.ready and not {PRED} and utf16_length(input.text) '+('>= 2000' if overlap else '<= 2000'),'true')]
        prefix=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        tce.write_text(prefix+''.join(f'| demo.{id_} | submit | `{guard}` | 1 | `output.accepted = {out}` |\n' for id_,guard,out in rows),encoding='utf-8')
        for f in (p,pi,tce):
            f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce

    def test_exact_partition_and_independent_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root)
            model=compiler.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['coverage_checks']['submit']['proof_method'],'total-predicate-logic/v1')
            self.assertFalse(model['unverified_effect_ids'])
            for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                target=root/name;target.write_text(data,encoding='utf-8')
                self.assertEqual(independent.validate(p,pi,tce,target)['status'],'passed')
            vectors=compiler.selection_vectors(model)
            self.assertEqual(len(vectors['cases']),4)
            blank=next(c for c in vectors['cases'] if c['id']=='case.demo.blank')['input']['input.text']
            self.assertTrue(blank, 'blank witness must not be only the empty string')
            long=next(c for c in vectors['cases'] if c['id']=='case.demo.long')['input']['input.text']
            self.assertGreater(len(long.encode('utf-16-le'))//2,2000)
            modified=root/'modified.json'
            next(r for r in model['rules'] if r['id']=='demo.blank')['when']['args'][1]['args'][1]['literal']=[32]
            modified.write_text(json.dumps(model),encoding='utf-8')
            self.assertNotEqual(independent.validate(p,pi,tce,modified)['status'],'passed')

    def test_exact_unit_semantics(self):
        fields={'input.text':{'role':'input','presence':'required','domain':{'type':'string'}}}
        expr=compiler.parse_expr_text(PRED)
        self.assertEqual(compiler.inspect_expr(expr,fields,{}),'boolean')
        for value,want in [('',True),(''.join(map(chr,TRIM_UNITS)),True),('\u0085',False),('\u001c',False),('\u180e',False),('\u200b',False),(' a ',False),('😀',False)]:
            self.assertIs(compiler.eval_expr(expr,{'input.text':value},{}),want)
        # A different explicit alphabet is permitted, not a hardcoded trim.
        self.assertTrue(compiler.eval_expr(compiler.parse_expr_text('utf16_all_in(input.text, [55357,56832])'),{'input.text':'😀'},{}))
        self.assertFalse(compiler.eval_expr(compiler.parse_expr_text('utf16_all_in(input.text, [])'),{'input.text':' '},{}))
        for invalid in ('utf16_all_in(input.text, [true])','utf16_all_in(input.text, [-1])','utf16_all_in(input.text, [65536])','utf16_all_in(input.text, input.text)'):
            with self.assertRaises(compiler.Blocked):compiler.inspect_expr(compiler.parse_expr_text(invalid),fields,{})

    def test_unproved_inputs(self):
        for domain,presence in [('integer','required'),('nullable<string>','required'),('string','optional')]:
            with self.subTest(domain=domain,presence=presence),tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(compiler.Blocked):compiler.load(*self.fixture(Path(tmp),domain,presence))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(compiler.Blocked):compiler.load(*self.fixture(Path(tmp),overlap=True))

    def test_real_ecmascript_and_generated_vitest(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('requires installed real Vitest runner')
        actual=json.loads(subprocess.check_output(['node','-e','console.log(JSON.stringify(Array.from({length:65536},(_,i)=>i).filter(i=>String.fromCharCode(i).trim()==="")))'],text=True,timeout=30))
        self.assertEqual(actual,TRIM_UNITS)
        entry=Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            model=compiler.load(*self.fixture(root));vectors=compiler.selection_vectors(model)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver'}),encoding='utf-8')
            (root/'blank.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for blank,wrong_case in [('text.trim().length === 0',None),('text.length === 0','blank'),("text.trim().replace(/\\u0085/g, '').length === 0",'send')]:
                wrong=wrong_case is not None
                (root/'driver.ts').write_text('''export function createDriver() {
let busy = false;
return {async prepare(pre: Record<string,unknown>) {busy = pre['state.ready'] as boolean;},
async observeState() {return {'state.ready':busy};},
async trigger(_id: string, input: Record<string,any>) {
const text = input['input.text'];
return {'output.accepted': !busy && !(BLANK) && text.length <= 2000};
}};}'''.replace('BLANK',blank),encoding='utf-8')
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',str(entry),'run','blank.test.ts','--reporter=junit',f'--outputFile={report}'],cwd=root,capture_output=True,text=True,timeout=60)
                self.assertTrue(report.is_file(),run.stdout+run.stderr)
                cases=ET.parse(report).getroot().findall('.//testcase')
                self.assertEqual(len(cases),4)
                self.assertFalse(any(c.find('error') is not None or c.find('skipped') is not None for c in cases))
                failures=[c for c in cases if c.find('failure') is not None]
                self.assertEqual(len(failures),int(wrong),run.stdout+run.stderr)
                self.assertEqual(run.returncode!=0,wrong)
                if wrong:self.assertIn('case.demo.'+wrong_case,failures[0].get('name',''))
