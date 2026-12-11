"""Combine exact expanded predicate identity and existing finite profiles."""
import json,tempfile,unittest
from pathlib import Path
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
import test_expanded_guard

class ComposedGuardPartition(unittest.TestCase):
    def source(self,root,bad=None):
        p,pi,tce,d=test_expanded_guard.ExpandedGuard().source(root)
        pi.write_text(pi.read_text(encoding='utf-8').replace('other:sequence<integer>>','other:sequence<integer>,phase:enum{preview,submit}>'),encoding='utf-8')
        header=tce.read_text(encoding='utf-8').split('| demo.r0 |')[0]
        good='Good(record_get(input.raw,"values"))'
        expanded='sum_indices(record_get(input.raw,"values"),"j",0,sequence_at(record_get(input.raw,"values"),local.j)) != 0'
        first=f'{good} and {expanded} and input.raw.phase == "preview"'
        second=f'{good} and {expanded} and input.raw.phase == "submit"'
        if bad=='gap': second=second.replace('"submit"','"preview"')
        if bad=='carrier': second=second.replace('"values"),"j"','"other"),"j"').replace('"values"),local.j','"other"),local.j')
        guards=[first,second,'not '+good]
        tce.write_text(header+''.join(f'| demo.r{i} | submit | `{g}` | 1 | `output.accepted = "{i}"` |\n' for i,g in enumerate(guards)),encoding='utf-8')
        return p,pi,tce,d
    def test_composition(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,d=self.source(root)
            m=c.load(p,pi,tce,d,allow_partial=True)
            self.assertEqual(m['coverage_checks']['submit']['result'],'proved',m['coverage_checks'])
            for name,body in [('Model.json',json.dumps(m)),('Model.md',c.render_model_markdown(m))]:
                f=root/name;f.write_text(body,encoding='utf-8');self.assertEqual(independent.validate(p,pi,tce,f,d)['status'],'passed')
            work={'id':'demo.work','scope':{'process_ids':['demo.process']},'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,'domain_rule':d.name,'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8');self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
    def test_no_false_positive(self):
        for bad in ('gap','carrier'):
            with self.subTest(bad=bad),tempfile.TemporaryDirectory() as td:
                p,pi,tce,d=self.source(Path(td),bad)
                m=c.load(p,pi,tce,d,allow_partial=True,allow_draft=True)
                self.assertNotEqual(m['coverage_checks']['submit']['result'],'proved')
