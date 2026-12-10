"""Required raw JSON shape predicates, independent Source proof and transport."""
import json
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from test_cat_compile_readable import write_v2
import cat_compile_v2 as compiler
import cat_model_conformance as independent
from catlib import semantic_types as types
from catlib import semantic_json_instant as codec

KINDS=('null','boolean','number','string','array','object')


class JsonShapePredicates(unittest.TestCase):
    def fixture(self, root, domain='json', presence='required', *, omit=None, overlap=False):
        p,pi,tce=write_v2(root,False)
        pi.write_text(pi.read_text(encoding='utf-8').replace(
            '| input.enabled | receive | boolean | required |',
            f'| input.raw | receive | {domain} | {presence} |'),encoding='utf-8')
        raw='input.raw'
        object_pred=f'json_kind_is({raw}, "object")'
        has=f'json_has_member({raw}, "revision")'
        null=f'json_member_kind_is({raw}, "revision", "null")'
        # Partition all raw JSON roots, then distinguish object missing/null/non-null.
        rules=[(k,f'json_kind_is({raw}, "{k}")',False) for k in KINDS if k!='object']
        rules += [('missing',f'{object_pred} and not {has}',False),
                  ('null-member',null,True),
                  ('other-member',f'{has} and not {null}',False)]
        if overlap:rules.append(('overlap',has,False))
        text=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
        text+=''.join(f'| demo.{k} | submit | `{expr}` | 1 | `output.accepted = {str(result).lower()}` |\n' for k,expr,result in rules if k!=omit)
        tce.write_text(text,encoding='utf-8')
        for f in (p,pi,tce):
            f.write_text(f.read_text(encoding='utf-8').replace('status: draft','status: confirmed').replace("decision_ref: ''","decision_ref: 'https://example.org/decision'"),encoding='utf-8')
        return p,pi,tce

    def test_exact_partition_and_independent_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root)
            model=compiler.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['coverage_checks']['submit']['proof_method'],'total-predicate-logic/v1')
            self.assertEqual(model['coverage_checks']['submit']['result'],'proved')
            self.assertFalse(model['unverified_effect_ids'])
            for name,data in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                dest=root/name;dest.write_text(data,encoding='utf-8')
                result=independent.validate(p,pi,tce,dest)
                self.assertEqual(result['status'],'passed',result)
            vectors=compiler.selection_vectors(model)
            self.assertEqual(vectors['semantic_value_transport'],'cat-exact-values/v1')
            self.assertEqual(len(compiler.expand_cases(model,vectors)),8)
            next(r for r in model['rules'] if r['id']=='demo.null-member')['when']['args'][2]['literal']='string'
            dest=root/'modified.json';dest.write_text(json.dumps(model),encoding='utf-8')
            self.assertNotEqual(independent.validate(p,pi,tce,dest)['status'],'passed')

    def test_gap_and_overlap(self):
        for opts,status in [({'omit':'missing'},'uncovered'),({'overlap':True},'conflict')]:
            with self.subTest(opts=opts),tempfile.TemporaryDirectory() as tmp:
                p,pi,tce=self.fixture(Path(tmp),**opts)
                model=compiler.load(p,pi,tce,allow_draft=True)
                self.assertEqual(model['coverage_checks']['submit']['result'],status)
                with self.assertRaises(compiler.Blocked):compiler.load(p,pi,tce)

    def test_total_predicates_no_coercion(self):
        fields={'input.raw':{'role':'input','presence':'required','domain':{'type':'json','root':'value'}}}
        def run(expr,value):
            ast=compiler.parse_expr_text(expr)
            self.assertEqual(compiler.inspect_expr(ast,fields,{}),'boolean')
            return compiler.eval_expr(ast,{'input.raw':value},{})
        values=(None,False,Decimal('1.00000000000000000001'),'',[],{})
        for kind,value in zip(KINDS,values):
            for probe in KINDS:
                self.assertIs(run(f'json_kind_is(input.raw,"{probe}")',value),probe==kind)
            self.assertFalse(run('json_has_member(input.raw,"revision")',value))
            self.assertFalse(run('json_member_kind_is(input.raw,"revision","null")',value))
            self.assertTrue(run('json_has_member(input.raw,"revision")',{'revision':value}))
            self.assertTrue(run(f'json_member_kind_is(input.raw,"revision","{kind}")',{'revision':value}))
        self.assertTrue(run('json_has_member(input.raw,"__proto__")',{'__proto__':None}))
        for invalid in (float('inf'),types.UNDEFINED,{1:'bad'}):
            with self.assertRaises(compiler.Blocked):run('json_kind_is(input.raw,"object")',invalid)

    def test_exact_scalar_literal_equality(self):
        fields={'input.raw':{'role':'input','presence':'required','domain':{'type':'json','root':'value'}}}
        for literal,expected,other in [('"inherit"','inherit','override'),('1',Decimal('1.00'),True),('true',True,1),('null',None,'null')]:
            expr=compiler.parse_expr_text(f'json_member_equals(input.raw,"mode",{literal})')
            self.assertEqual(compiler.inspect_expr(expr,fields,{}),'boolean')
            self.assertTrue(compiler.eval_expr(expr,{'input.raw':{'mode':expected}},{}))
            for value in ({},[],{'mode':other}):
                self.assertFalse(compiler.eval_expr(expr,{'input.raw':value},{}))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root)
            # These are distinct exact quotient cells of the same key: absent,
            # string literal equality, other present values, and nonobjects.
            text=tce.read_text(encoding='utf-8').split('| demo.null |')[0]
            has='json_has_member(input.raw,"mode")'
            equals='json_member_equals(input.raw,"mode","inherit")'
            obj='json_kind_is(input.raw,"object")'
            rows=[('other-root',f'not {obj}',False),('missing',f'{obj} and not {has}',False),
                  ('inherit',equals,True),('other-present',f'{has} and not {equals}',False)]
            text+=''.join(f'| demo.{k} | submit | `{guard}` | 1 | `output.accepted = {str(out).lower()}` |\n' for k,guard,out in rows)
            tce.write_text(text,encoding='utf-8')
            model=compiler.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(len(compiler.expand_cases(model,compiler.selection_vectors(model))),4)
            dest=root/'Model.json';dest.write_text(json.dumps(model),encoding='utf-8')
            self.assertEqual(independent.validate(p,pi,tce,dest)['status'],'passed')

    def test_object_root_and_distinct_literal_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,pi,tce=self.fixture(root,domain='json-object')
            prefix=tce.read_text(encoding='utf-8').split('| demo.null |')[0]
            a='json_member_equals(input.raw,"a",1)'
            b='json_member_equals(input.raw,"b",true)'
            for expected in ('proved','conflict'):
                # A property of key a cannot substitute for a property of b.
                guards=[('both',f'{a} and {b}'),('a-only',f'{a} and not {b}'),
                        ('b-only',f'not {a} and {b}'),('neither',f'not {a} and not {b}')]
                # For the negative contrast keep every original branch reachable
                # but add one extra overlapping guard.
                if expected=='conflict':
                    guards.append(('wrong-key',a))
                text=prefix+''.join(f'| demo.{key} | submit | `{guard}` | 1 | `output.accepted = false` |\n' for key,guard in guards)
                tce.write_text(text,encoding='utf-8')
                model=compiler.load(p,pi,tce,allow_draft=True)
                self.assertEqual(model['coverage_checks']['submit']['result'],expected)
            # A nonobject branch is impossible under json-object; no witness
            # search failure is promoted into a reachable behavior.
            tce.write_text(prefix+'| demo.object | submit | `json_kind_is(input.raw,"object")` | 1 | `output.accepted = false` |\n',encoding='utf-8')
            model=compiler.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')

    def test_reject_unsafe_coordinates_and_shapes(self):
        for domain,presence in [('string','required'),('record<revision:string>','required'),('json','optional'),('nullable<json>','required')]:
            with self.subTest(domain=domain,presence=presence),tempfile.TemporaryDirectory() as tmp:
                p,pi,tce=self.fixture(Path(tmp),domain,presence)
                with self.assertRaises(compiler.Blocked):compiler.load(p,pi,tce)
        fields={'input.raw':{'role':'input','presence':'required','domain':{'type':'json','root':'value'}}}
        for expr in ('json_kind_is(input.raw,"missing")','json_has_member(input.raw,1)',
                     'json_member_kind_is(input.raw,"revision","undefined")','json_kind_is(input.raw)',
                     'json_member_equals(input.raw,"revision",1.5)','json_member_equals(input.raw,"revision",input.raw)'):
            with self.assertRaises(compiler.Blocked):compiler.inspect_expr(compiler.parse_expr_text(expr),fields,{})

    def test_generated_vitest_null_not_missing(self):
        entry=os.environ.get('CAT_SYNC_VITEST_ENTRY')
        if not entry:self.skipTest('requires installed real Vitest runner')
        entry=Path(entry).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'node_modules').symlink_to(entry.parent.parent,target_is_directory=True)
            p,pi,tce=self.fixture(root);model=compiler.load(p,pi,tce)
            vectors=compiler.selection_vectors(model)
            binding=root/'binding.json';binding.write_text(json.dumps({'schema':'cat-test-driver/v2','process':model['process'],'driver':'./driver','semantic_value_transport':'cat-exact-values/v1'}),encoding='utf-8')
            (root/'shape.test.ts').write_text(compiler.emit_vitest(model,vectors,binding),encoding='utf-8')
            for wrong in (False,True):
                (root/'driver.ts').write_text('''export function createDriver() {
  let ready = false;
  return {
    semanticValueTransport: 'cat-exact-values/v1',
    async prepare(pre: Record<string,unknown>) { ready = pre['state.ready'] as boolean; },
    async observeState() { return {'state.ready': ready}; },
    async trigger(_id: string, input: Record<string,any>) {
      const raw = input['input.raw'].$cat_json;
      const member = raw[0] === 'object' ? raw[1].find((p: any[]) => p[0] === 'revision') : undefined;
      const accepted = CONDITION;
      return {'output.accepted': accepted};
    }
  };
}'''.replace('CONDITION',"raw[0] === 'object' && (member === undefined || member[1][0] === 'null')" if wrong else "member !== undefined && member[1][0] === 'null'"),encoding='utf-8')
                report=root/'report.xml';report.unlink(missing_ok=True)
                run=subprocess.run(['node',str(entry),'run','shape.test.ts','--reporter=junit',f'--outputFile={report}'],cwd=root,capture_output=True,text=True,timeout=60)
                self.assertTrue(report.is_file(),run.stdout+run.stderr)
                cases=ET.parse(report).getroot().findall('.//testcase')
                self.assertEqual(len(cases),8)
                self.assertTrue(all(c.find('error') is None and c.find('skipped') is None for c in cases))
                failures=[c for c in cases if c.find('failure') is not None]
                self.assertEqual(len(failures),int(wrong),run.stdout+run.stderr)
                self.assertEqual(run.returncode!=0,wrong)
                if wrong:self.assertIn('case.demo.missing',failures[0].get('name',''))
