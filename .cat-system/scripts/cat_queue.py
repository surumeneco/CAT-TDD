#!/usr/bin/env python3
"""Deterministic TDD Execution Queue state manager.

Queue holds lifecycle references only. It never stores scenarios, expected results or oracle text.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

from catlib.common import Blocked, require
from catlib.work import ID as CHECK_ID

Q = 'cat-tdd-queue/v1'
STATUSES = ('pending','current','done','blocked')


def load(path):
    p=Path(path)
    q=json.loads(p.read_text(encoding='utf-8'))
    require(isinstance(q,dict) and q.get('schema')==Q,'wrong Queue schema')
    require(isinstance(q.get('items'),list),'Queue items must be array')
    seen=set();current=[];orders=[]
    forbidden={'scenario','expected','oracle','condition','effect','allowed','input','state','output'}
    for item in q['items']:
        require(isinstance(item,dict),'Queue item must be object')
        require(set(item)=={'id','model_ref','vector_ref','order','status','evidence_ref'},
                'Queue item may contain lifecycle references/status only')
        require(not (forbidden & set(item)),'Queue contains semantic fields')
        require(isinstance(item['id'],str) and item['id'] and item['id'] not in seen,'invalid/duplicate Queue item id')
        seen.add(item['id'])
        require(isinstance(item['model_ref'],str) and item['model_ref'],'model_ref required')
        require(isinstance(item['vector_ref'],str) and item['vector_ref'],'vector_ref required')
        require(isinstance(item['order'],int) and item['order']>0,'positive integer order required')
        orders.append(item['order'])
        require(item['status'] in STATUSES,'invalid Queue status')
        require(item['evidence_ref'] is None or isinstance(item['evidence_ref'],str),'invalid evidence_ref')
        if item['status']=='current':current.append(item)
    require(len(set(orders))==len(orders) and orders==sorted(orders),'Queue order must be unique and sorted')
    require(len(current)<=1,'Queue may contain at most one current item')
    return p,q

def save(path,q):
    Path(path).write_text(json.dumps(q,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8',newline='\n')

def current(q):
    hit=[x for x in q['items'] if x['status']=='current']
    return hit[0] if hit else None

def activate_next(q):
    require(current(q) is None,'cannot activate next while a current item exists')
    pending=[x for x in q['items'] if x['status']=='pending']
    if pending:
        pending[0]['status']='current'
        return pending[0]
    return None


WORK_EVIDENCE = '@work/.cat-flow/evidence/'


def resolve_evidence(ref, evidence_root):
    """Resolve an address without searching for a replacement after a move."""
    require(isinstance(ref, str) and ref, 'missing Queue evidence reference')
    root = Path(evidence_root) if evidence_root is not None else None
    if ref.startswith(WORK_EVIDENCE):
        require(root is not None and root.parts[-2:] == ('.cat-flow', 'evidence'),
                'Work root required to verify a Work-relative receipt')
        name = ref[len(WORK_EVIDENCE):]
        require(name.endswith('.json') and CHECK_ID.fullmatch(name[:-5]),
                'invalid Work evidence reference')
        path = root / name
    else:
        path = Path(ref)
        require(path.is_absolute(), 'absolute or @work evidence reference required')
    if root is not None:
        require(not root.is_symlink() and not root.parent.is_symlink()
                and path.parent.resolve() == root.resolve() and not path.parent.is_symlink()
                and not path.parent.parent.is_symlink(), 'Green evidence outside script-owned evidence directory')
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1,
            'Green evidence file missing or linked, rerun the Check in its original Work')
    return path.resolve(strict=True)


def evidence_ref(path, root):
    if root is not None and Path(root).parts[-2:] == ('.cat-flow', 'evidence'):
        require(path.suffix == '.json' and CHECK_ID.fullmatch(path.stem), 'invalid Work evidence filename')
        return WORK_EVIDENCE + path.name
    return str(path)


def _evidence(path):
    p=Path(path).resolve()
    require(p.is_file() and not Path(path).is_symlink() and p.parent.parts[-2:] != ('.cat-flow','previous'),
            'Queue transition evidence file missing or inactive')
    data=json.loads(p.read_text(encoding='utf-8'))
    require(data.get('schema')=='cat-flow-evidence/v1','Queue transition requires cat-flow execution evidence')
    return p,data


def require_unused_evidence(q, evidence_path, check_id=None, evidence_root=None):
    """Do not overwrite an accepted item's receipt or its named report."""
    path=Path(evidence_path).resolve()
    root = evidence_root
    if root is None and path.parent.parts[-2:] == ('.cat-flow','evidence'):
        root = path.parent
    for item in q['items']:
        if item['status']!='done' or not item['evidence_ref']:
            continue
        previous=resolve_evidence(item['evidence_ref'], root)
        require(previous!=path, 'Check evidence already belongs to a completed Queue item: '+item['id'])
        if check_id is not None:
            _,receipt=_evidence(previous)
            require(receipt.get('check_id')!=check_id,
                    'Check report already belongs to a completed Queue item: '+item['id'])


def done_from_green(queue_path,evidence_path,expected_work_id=None,allowed_evidence_root=None):
    path,q=load(queue_path)
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    item=current(q)
    require(item is not None,'Queue has no current item')
    if allowed_evidence_root is not None:
        evidence_path = resolve_evidence(str(evidence_path), allowed_evidence_root)
    ep,ev=_evidence(evidence_path)
    require_unused_evidence(q,ep,ev.get('check_id'),allowed_evidence_root)
    if expected_work_id is not None:
        require(ev.get('work_id')==expected_work_id,'Green evidence Work mismatch')
    require(ev.get('stage')=='green' and ev.get('verdict')=='passed',
            'Queue item can be done only from passed Green evidence')
    context=ev.get('queue_context') or {}
    require(context.get('current_item_id')==item['id'],'Green evidence does not belong to current Queue item')
    require(context.get('sha256')==before,'Queue changed since Green evidence')
    item['status']='done';item['evidence_ref']=evidence_ref(ep,allowed_evidence_root)
    nxt=activate_next(q)
    save(path,q)
    return {'status':'passed','transitioned':item['id'],'new_status':'done','current':nxt,
            'outcome':'next-item' if nxt else 'complete',
            'queue_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def block_from_evidence(queue_path,evidence_path,allowed_evidence_root=None):
    path,q=load(queue_path)
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    item=current(q);require(item is not None,'Queue has no current item')
    if allowed_evidence_root is not None:
        evidence_path = resolve_evidence(str(evidence_path), allowed_evidence_root)
    ep,ev=_evidence(evidence_path)
    require_unused_evidence(q,ep,ev.get('check_id'),allowed_evidence_root)
    context=ev.get('queue_context') or {}
    require(context.get('current_item_id')==item['id'],'evidence does not belong to current Queue item')
    require(context.get('sha256')==before,'Queue changed since transition evidence')
    require(ev.get('verdict') in ('blocked','inconclusive'),'block requires blocked/inconclusive execution evidence')
    item['status']='blocked';item['evidence_ref']=evidence_ref(ep,allowed_evidence_root);save(path,q)
    return {'status':'passed','transitioned':item['id'],'new_status':'blocked','current':None,
            'queue_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--queue',required=True)
    sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('status')
    done=sub.add_parser('done');done.add_argument('--evidence-file',required=True)
    block=sub.add_parser('block');block.add_argument('--evidence-file',required=True)
    resume=sub.add_parser('resume');resume.add_argument('--id',required=True)
    args=ap.parse_args(argv)
    try:
        path,q=load(args.queue)
        before=hashlib.sha256(path.read_bytes()).hexdigest()
        if args.command=='status':
            result={'status':'passed','current':current(q),'remaining':sum(x['status'] in ('pending','current','blocked') for x in q['items']),
                    'queue_sha256':before}
        elif args.command=='done':
            result=done_from_green(path,args.evidence_file)
        elif args.command=='block':
            result=block_from_evidence(path,args.evidence_file)
        else:
            target=next((x for x in q['items'] if x['id']==args.id),None)
            require(target is not None and target['status']=='blocked','resume requires a blocked item')
            require(current(q) is None,'another current item exists')
            target['status']='current';target['evidence_ref']=None;save(path,q)
            result={'status':'passed','current':target,'queue_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        print(json.dumps(result,ensure_ascii=False,sort_keys=True)+'\n',end='')
        return 0
    except (Blocked,OSError,ValueError,json.JSONDecodeError) as exc:
        print(json.dumps({'status':'blocked','error':str(exc)},ensure_ascii=False)+'\n',file=sys.stderr,end='')
        return 2

if __name__=='__main__':
    raise SystemExit(main())
