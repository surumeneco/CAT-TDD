"""Source-bound finite union correlations and concrete row witness search."""
import itertools,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import logical_guard as lg, semantic_types as types
from test_ascii_lexical_rule import AsciiLexicalRule

class CorrelatedGuard(unittest.TestCase):
    def test_tagged_profiles(self):
        fields={'obs.auth':{'role':'observation','presence':'required','domain':types.parse('union<record<kind:enum{allowed},id:string>,record<kind:enum{exception},reason:enum{unauthorized,forbidden,lookup_error}>>')}}
        exprs=['record_get(obs.auth,"kind") == "allowed"','record_get(obs.auth,"kind") == "exception"',*[f'record_get(obs.auth,"reason") == "{v}"' for v in ('unauthorized','forbidden','lookup_error')]]
        atoms={json.dumps(c.parse_expr_text(x),sort_keys=True,separators=(',',':')):i for i,x in enumerate(exprs)}
        profiles=lg._finite_atom_profiles(atoms,fields)
        actual={row for row in itertools.product((False,True),repeat=5) if all(tuple(row[i] for i in ix) in allowed for ix,allowed in profiles)}
        expected={(True,False,*row) for row in itertools.product((False,True),repeat=3)}|{(False,True,*row) for row in [(True,False,False),(False,True,False),(False,False,True)]}
        self.assertEqual(actual,expected)
    def test_profiles_do_not_correlate_different_carriers_or_optional_members(self):
        d=types.parse('union<record<kind:enum{allowed},reason[optional]:enum{a,b}>,record<kind:enum{exception},reason:enum{a,b}>>')
        fields={k:{'role':'observation','presence':'required','domain':d} for k in ('obs.left','obs.right')}
        exprs=['record_get(obs.left,"kind") == "allowed"','record_get(obs.right,"kind") == "exception"','record_get(obs.right,"reason") == "a"','record_get(obs.right,"reason") == "b"']
        atoms={json.dumps(c.parse_expr_text(x),sort_keys=True,separators=(',',':')):i for i,x in enumerate(exprs)}
        profiles=lg._finite_atom_profiles(atoms,fields)
        actual={row for row in itertools.product((False,True),repeat=4) if all(tuple(row[i] for i in ix) in allowed for ix,allowed in profiles)}
        self.assertIn((True,True,True,False),actual)
        self.assertIn((False,False,True,True),actual)
        self.assertNotIn((True,True,True,True),actual)

    def test_witness_shells(self):
        dimensions=[list(range(3)),list(range(5)),[0,1]]
        with patch.object(lg,'LIMIT',8):
            rows=list(lg.witness_rows(dimensions))
        self.assertEqual(len(rows),len(set(rows)))
        self.assertEqual(set(rows),set(itertools.product(*dimensions)))
        self.assertEqual(set(rows[:8]),set(itertools.product(range(2),repeat=3)))
        dimensions=[[0,1],list(range(lg.LIMIT+1))]
        self.assertIn((1,1),list(itertools.islice(lg.witness_rows(dimensions),8)))

    def test_tagged_union_source(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=AsciiLexicalRule().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('| output.accepted | send | string | required |','| input.auth | receive | union<record<kind:enum{allowed},id:string>,record<kind:enum{exception},reason:enum{unauthorized,forbidden,lookup_error}>> | required |\n| output.accepted | send | string | required |'), encoding='utf-8')
            allowed='record_get(input.auth,"kind") == "allowed"';exception='record_get(input.auth,"kind") == "exception"'
            guards=[f'{allowed} and Valid(input.raw)',f'{allowed} and not Valid(input.raw)',*[f'{exception} and record_get(input.auth,"reason") == "{v}"' for v in ('unauthorized','forbidden','lookup_error')]]
            header=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]
            def write(guards):
                tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = "{i}"` |\n' for i,g in enumerate(guards)), encoding='utf-8')
            write(guards);m=c.load(p,pi,tce,d)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body, encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            self.assertEqual(len(c.expand_cases(m,c.selection_vectors(m))),5)
            for bad,want in ((guards[:-1],'uncovered'),([*guards,guards[-1]],'conflict')):
                write(bad);m=c.load(p,pi,tce,d,allow_partial=True,allow_draft=True)
                self.assertEqual(m['coverage_checks']['submit']['result'],want)

    def test_compound_rows_source(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=AsciiLexicalRule().source(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('input.raw | receive | string','input.raw | receive | record<id:string,kind:string>').replace('| output.accepted | send | string | required |','| input.rows | receive | sequence<record<id:string,status:enum{draft,published},kind:enum{public,tourist}>> | required |\n| output.accepted | send | string | required |'), encoding='utf-8')
            prefix='(input.raw.kind == "public" or input.raw.kind == "tourist") and Valid(input.raw.id)'
            match='any_indices(input.rows,"i",record_get(sequence_at(input.rows, local.i),"status") == "published" and record_get(sequence_at(input.rows, local.i),"id") == Value(input.raw.id) and record_get(sequence_at(input.rows,local.i),"kind") == input.raw.kind)'
            text=tce.read_text(encoding='utf-8').split('| demo.accept |')[0]+f'| demo.accept | submit | `{prefix} and {match}` | 1 | `output.accepted = "found"` |\n| demo.not_found | submit | `{prefix} and not ({match})` | 1 | `output.accepted = "not_found"` |\n| demo.reject | submit | `not ({prefix})` | 1 | `output.accepted = "invalid"` |\n';tce.write_text(text, encoding='utf-8')
            m=c.load(p,pi,tce,d);self.assertEqual(m['coverage_claim'],'closed')
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body, encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            cases=c.expand_cases(m,c.selection_vectors(m));self.assertEqual(len(cases),3)
            found=next(x for x in cases if x['allowed'][0]['output']['output.accepted']=='found');raw=found['input']['input.raw'];self.assertTrue(any(r['id']==raw['id'].lower() and r['kind']==raw['kind'] and r['status']=='published' for r in found['input']['input.rows']))
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work), encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            # Unreachable match is never established by the witness palette.
            tce.write_text(text.replace('== "published"','== "not_declared"'), encoding='utf-8')
            try:bad=c.load(p,pi,tce,d,allow_partial=True,allow_draft=True)
            except c.Blocked:return
            self.assertNotEqual(bad['coverage_checks']['submit']['result'],'proved')
