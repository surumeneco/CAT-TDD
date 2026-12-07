"""Regression: retired independent runtime boundary obligations."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPTS=ROOT/'.cat-system/scripts'
sys.path.insert(0,str(SCRIPTS))
import cat_flow
from catlib.work import work_file
from cat_implementation_obligations import item, aggregate


def source(kind,pid,ident,refs,body):
    return (f"---\ncat_version: '0.3'\nkind: {kind}\nid: {ident}\nstatus: confirmed\nprocess: {pid}\n"
            'source_refs: ["synthetic-test-only"]\ndecision_ref: synthetic-test-only\n'
            f'refs: {json.dumps(refs)}\nsemantic_contract: markdown-v2\nlanguage: en\n---\n\n'+body+'\n')


def flow(work,*args):
    run=subprocess.run([sys.executable,str(SCRIPTS/'cat_flow.py'),args[0],'--work',str(work),*args[1:]],
        capture_output=True,text=True,encoding='utf-8',timeout=60)
    return run,json.loads(run.stdout or run.stderr)


def fixture(root):
    docs=root/'work';docs.mkdir(); works={}
    for pid,peer_in,peer_out,expr in [('producer','caller','receiver','input.flag'),('receiver','producer','observer','not(input.flag)')]:
        folder=docs/pid;folder.mkdir()
        p=folder/'Process.md';pis=[folder/'In.md',folder/'Out.md'];tce=folder/'TCE.md'
        ids=[pid+'.in',pid+'.out']
        p.write_text(source('process',pid,pid,ids, f'''# Process
## Contract
Closed world: true
## Interfaces
| PI |
| --- |
| {ids[0]} |
| {ids[1]} |
## State
| ID | Domain |
| --- | --- |
## Observations
| ID | Source | Domain |
| --- | --- | --- |
## Actions
| ID | Target | Domain |
| --- | --- | --- |
## Triggers
| ID | Source |
| --- | --- |
| start | {ids[0]}/receive |
'''),encoding='utf-8')
        for pi,ident,peer,direction,field,op,role in zip(pis,ids,[peer_in,peer_out],['receive','send'],['input.flag','output.flag'],['receive','emit'],['accept','provide']):
            pi.write_text(source('pi',pid,ident,[],f'''# PI
## Boundary
| Peer process | Direction |
| --- | --- |
| {peer} | {direction} |
## Fields
| ID | Direction | Domain | Presence |
| --- | --- | --- | --- |
| {field} | {direction} | boolean | required |
## Operations
| ID | Direction | Trigger |
| --- | --- | --- |
| {op} | {role} | start |
## Constraints
| Expression |
| --- |
'''),encoding='utf-8')
        tce.write_text(source('tce',pid,pid+'.tce',ids,f'''# TCE
Coverage requirement: closed
## Behaviors
| ID | Trigger | Condition | Outcome | Effects |
| --- | --- | --- | --- | --- |
| transfer | start | `true` | 1 | `output.flag = {expr}` |
'''),encoding='utf-8')
        w={'schema':'cat-work/v1','id':pid+'.work','entry':'confirmed-spec','mode':'implementation','flow':'spec-implementation','work_kind':'implementation','parent':'','depends_on':[],'issue_ref':'synthetic-test-only','project_entry_ref':'synthetic-test-only','normative':[{'uri':'synthetic-test-only'}],'evidence':[{'uri':'synthetic-test-only'}],'specification':{'status':'confirmed','decision_ref':'synthetic-test-only','artifact_refs':[pid+'.tce']},'scope':{'process_ids':[pid],'changed_ids':[],'preserved_ids':[]},'technologies':[],'repositories':[],'checks':[],'gates':[],'compilation':{'schema':'cat-compile/v2','process':'Process.md','pi':'In.md','pis':['In.md','Out.md'],'tce':'TCE.md','model':'Model.json','obligations':'Obligations.json','allow_draft':False}}
        wp=folder/'Work.json';wp.write_text(json.dumps(w),encoding='utf-8');works[pid]=wp
        for args in [('conformance','--kind','process-closure'),('compile','--kind','model'),('conformance','--kind','model-conformance'),('obligations',)]:
            run,rec=flow(wp,*args)
            if rec.get('status')!='passed':raise AssertionError((pid,args,run.stdout,run.stderr))
    return works

class BoundaryRetirementTest(unittest.TestCase):
    def test_current_gate_and_old_skeleton(self):
        with tempfile.TemporaryDirectory() as td:
            wp=fixture(Path(td))['producer'];ob=wp.parent/'Obligations.json'
            data=json.loads(ob.read_text(encoding='utf-8'))
            self.assertEqual({i['category'] for i in data['items']},{'interface','capability','domain','implementation-constraint'})
            self.assertEqual({i['id'] for i in data['items'] if i['category']=='interface'},{'interface.receive','interface.emit'})
            _,result=flow(wp,'conformance','--kind','implementation-conformance')
            self.assertEqual(result['status'],'inconclusive',result)
            self.assertEqual(result['missing_categories'],[])
            self.assertEqual(result['tce_test_evidence']['status'],'not-run')
            self.assertNotIn('runtime_boundary_evidence',result)
            old=item('cross-process.boundary.producer.out.receiver','cross-process','producer.out#receiver','integration-contract')
            old.update(status='passed',evidence='historical-only')
            data['items'].append(old)
            ob.write_text(json.dumps(data),encoding='utf-8')
            self.assertEqual(flow(wp,'conformance','--kind','implementation-conformance')[1]['status'],'blocked')
            legacy=aggregate(data)['items'][-1]
            self.assertEqual(legacy['status'],'inconclusive')
            self.assertNotIn('evidence',legacy)

    def test_legacy_binding_and_receipt_cannot_be_reused(self):
        with tempfile.TemporaryDirectory() as td:
            wp=fixture(Path(td))['producer']
            _,result=flow(wp,'conformance','--kind','implementation-conformance')
            path=Path(result['evidence']);receipt=json.loads(path.read_text(encoding='utf-8'))
            receipt['runtime_boundary_evidence']={'path':'old.json','sha256':'0'*64}
            path.write_text(json.dumps(receipt),encoding='utf-8')
            p,w=work_file(wp)
            self.assertEqual(cat_flow.conformance_evidence_status(p,w,'implementation-conformance')['status'],'stale')
            w['compilation']['runtime_boundary_binding']='old.json'
            wp.write_text(json.dumps(w),encoding='utf-8')
            _,result=flow(wp,'validate')
            self.assertNotEqual(result['status'],'passed')
            self.assertIn('runtime_boundary_binding',json.dumps(result))


if __name__=='__main__':unittest.main()
