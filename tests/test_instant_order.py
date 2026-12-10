"""Exact required instant ordering; no implicit date-string conversion."""
import json
import os
import subprocess
import xml.etree.ElementTree as ET
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction
from test_cat_compile_readable import write_v2
import cat_compile_v2 as compiler
import cat_model_conformance as independent
from catlib import semantic_json_instant as clock


class InstantOrderTests(unittest.TestCase):
    def fixture(self, root, right_domain='instant', presence='required',
                yes='input.at < input.expires', no='input.at >= input.expires'):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace(
            '| input.enabled | receive | boolean | required |',
            f'| input.at | receive | instant | required |\n| input.expires | receive | {right_domain} | {presence} |'),encoding='utf-8')
        tce.write_text(tce.read_text(encoding='utf-8').replace('`input.enabled`',f'`{yes}`').replace('`not input.enabled`',f'`{no}`'),encoding='utf-8')
        for f in (p,pi,tce):
            f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce

    def test_exact_order_closure_and_independent_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root)
            model=compiler.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['coverage_checks']['submit']['result'],'proved')
            self.assertEqual(model['unverified_effect_ids'],[])
            for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                target=root/name;target.write_text(data,encoding='utf-8')
                result=independent.validate(p,pi,tce,target)
                self.assertEqual(result['status'],'passed',result)
            vectors=compiler.selection_vectors(model)
            self.assertEqual(vectors['semantic_value_transport'],'cat-exact-values/v1')
            self.assertEqual(len(compiler.expand_cases(model,vectors)),2)

    def test_exact_submillisecond_order_and_offset_equivalence(self):
        fields={n:{'id':n,'role':'input','presence':'required','domain':{'type':'instant'}} for n in ('input.at','input.expires')}
        early=clock.decode_offset_datetime('2026-12-10T00:00:00.000000001Z')
        late=clock.decode_offset_datetime('2026-12-10T09:00:00.000000002+09:00')
        equal=clock.decode_offset_datetime('2026-12-10T09:00:00.000000001+09:00')
        for op,expected in [('<',(True,False,False)),('<=',(True,True,False)),('>',(False,False,True)),('>=',(False,True,True))]:
            expr=compiler.parse_expr_text('input.at '+op+' input.expires')
            self.assertEqual(compiler.inspect_expr(expr,fields,{}),'boolean')
            for value,want in zip((early,equal,late),(expected[0],expected[1],expected[2])):
                other=late if value is early else early
                self.assertIs(compiler.eval_expr(expr,{'input.at':value,'input.expires':other},{}),want)
        self.assertEqual(late.seconds-early.seconds,Fraction(1,1000000000))

    def test_missing_equality_branch_and_ambiguous_overlap_not_passed(self):
        for right,status in [('input.at > input.expires','uncovered'),('input.at <= input.expires','conflict')]:
            with self.subTest(right=right),tempfile.TemporaryDirectory() as tmp:
                p,pi,tce=self.fixture(Path(tmp),no=right)
                model=compiler.load(p,pi,tce,allow_draft=True)
                self.assertEqual(model['coverage_checks']['submit']['result'],status)
                self.assertTrue(model['coverage_checks']['submit']['uncovered' if status=='uncovered' else 'overlaps'])
                with self.assertRaises(compiler.Blocked):compiler.load(p,pi,tce)

    def test_mixed_nullable_and_optional_not_passed(self):
        for domain,presence in [('string','required'),('integer','required'),('nullable<instant>','required'),('instant','optional')]:
            with self.subTest(domain=domain,presence=presence),tempfile.TemporaryDirectory() as tmp:
                p,pi,tce=self.fixture(Path(tmp),right_domain=domain,presence=presence)
                with self.assertRaisesRegex(compiler.Blocked,'invalid operand types'):
                    compiler.load(p,pi,tce)


    def test_modified_model_guard_cannot_inherit_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root)
            model=compiler.load(p,pi,tce)
            next(r for r in model['rules'] if r['id']=='demo.accept')['when']['op']='le'
            target=root/'Model.json';target.write_text(json.dumps(model),encoding='utf-8')
            result=independent.validate(p,pi,tce,target)
            self.assertNotEqual(result['status'],'passed')

    def test_generated_vitest_exact_expiry(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('requires installed real Vitest runner')
        entry=Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            p,pi,tce=self.fixture(root);model=compiler.load(p,pi,tce)
            vectors=compiler.selection_vectors(model)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2',
                'process':model['process'],'driver':'./driver','semantic_value_transport':'cat-exact-values/v1'}),encoding='utf-8')
            (root/'expiry.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for operator,success in [('<',True),('<=',False)]:
                with self.subTest(operator=operator):
                    (root/'driver.ts').write_text("""export function createDriver() {
  let ready = false;
  return {
    semanticValueTransport: 'cat-exact-values/v1',
    async prepare(pre: Record<string,unknown>) { ready = pre['state.ready'] as boolean; },
    async observeState() { return {'state.ready': ready}; },
    async trigger(_id: string, input: Record<string,any>) {
      const a = input['input.at'].$cat_instant;
      const b = input['input.expires'].$cat_instant;
      const accepted = BigInt(a.n) * BigInt(b.d) OP BigInt(b.n) * BigInt(a.d);
      if (accepted) ready = true;
      return {'output.accepted':accepted};
    }
  };
}""".replace(' OP ',f' {operator} '),encoding='utf-8')
                    report=root/'report.xml';report.unlink(missing_ok=True)
                    run=subprocess.run(['node',str(entry),'run','expiry.test.ts','--reporter=junit',f'--outputFile={report}'],
                        cwd=root,capture_output=True,text=True,timeout=60)
                    self.assertTrue(report.is_file(),run.stdout+run.stderr)
                    cases=ET.parse(report).getroot().findall('.//testcase')
                    self.assertEqual(len(cases),2)
                    self.assertTrue(all(c.find('error') is None and c.find('skipped') is None for c in cases))
                    failures=[c for c in cases if c.find('failure') is not None]
                    if success:
                        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                        self.assertFalse(failures)
                    else:
                        self.assertNotEqual(run.returncode,0)
                        self.assertEqual(len(failures),1)
                        self.assertIn('case.demo.reject',failures[0].get('name',''))
