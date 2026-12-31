#!/usr/bin/env python3
"""Validate TDD Queue Green receipts against exact model/vectors and pre-transition hashes.

Queue items are lifecycle references, not execution proof. Do not accept a
"done" flag or user-supplied evidence_ref as sufficient proof of Green.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import cat_compile_v2 as compiler
import cat_queue
from catlib.common import Blocked, require, json_bytes, sha, read_json
from catlib import junit_evidence, decimal_integer
from catlib.work import (ID as CHECK_ID, compilation_path, compilation_paths,
                         compilation_tce_paths, compilation_pi_paths)
import xml.etree.ElementTree as ET


def report_ids(model, items, binding_path, technologies):
    binding, renderer, _ = compiler.resolve_test_renderer(binding_path, technologies=technologies)
    targets = {item['id']: renderer.suite_report_id(model, binding, item['vector_ref'])
               for item in items}
    require(all(isinstance(x, str) and x for x in targets.values()) and
            len(set(targets.values())) == len(targets), 'invalid or duplicate Queue report identity')
    return targets


def generated_identity(model, vectors, item, binding_path, technologies):
    """Reproduce the exact generated test and binding used by a selected item."""
    binding_path=Path(binding_path)
    before=sha(binding_path.read_bytes())
    binding, renderer, _ = compiler.resolve_test_renderer(binding_path, technologies=technologies)
    chosen=[case for case in vectors['cases'] if case['id']==item['vector_ref']]
    require(len(chosen)==1, 'Queue vector must resolve exactly once')
    generated=compiler.render_selected_tests(model,{**vectors,'cases':chosen},binding,renderer)
    require(before==sha(binding_path.read_bytes()), 'test binding changed during rendering')
    return {'binding_sha256':before, 'test_sha256':sha(generated.encode('utf-8'))}


def verify_generated(receipt, expected):
    context=receipt.get('queue_context') or {}
    identity=context.get('generated_test') or {}
    require(identity.get('binding_sha256')==expected['binding_sha256'],
            'Green receipt does not identify the current test binding')
    key=identity.get('input')
    require(isinstance(key,str) and key and
            (receipt.get('input_sha256') or {}).get(key)==expected['test_sha256'],
            'Green receipt does not identify the canonical generated test')


def report_path(evidence_root, receipt):
    key = receipt.get('check_id')
    require(isinstance(key, str) and CHECK_ID.fullmatch(key), 'invalid Green check identity')
    root = Path(evidence_root).parent / 'reports'
    path = root / (key + '.xml')
    require(not root.is_symlink() and not path.is_symlink() and
            path.resolve().is_relative_to(root.resolve()), 'Green report outside script-owned reports')
    return path


def verify_target(receipt, target, evidence_root):
    require(receipt.get('runner') == 'junit' and receipt.get('exit_code') == 0 and
            receipt.get('observed_targets') == {target: 'passed'},
            'Green receipt target differs from canonical Queue vector')
    report = report_path(evidence_root, receipt)
    require(report.is_file() and sha(report.read_bytes()) == receipt.get('junit_sha256'),
            'Green JUnit report missing or changed')
    try:
        all_outcomes, named = junit_evidence.report(report, [target])
    except (ET.ParseError, OSError) as exc:
        raise Blocked('invalid Green JUnit report: ' + str(exc)) from exc
    require(named == {target: 'passed'} and all(v == 'passed' for v in all_outcomes.values()),
            'Green JUnit report does not establish canonical target success')


def verify(work_id,queue_path,model_path,vectors_path,evidence_root,*,binding_path,technologies,model=None):
    qpath,q=cat_queue.load(queue_path)
    model_bytes=Path(model_path).read_bytes()
    vectors_bytes=Path(vectors_path).read_bytes()
    if compiler.is_markdown_model(model_path):
        require(isinstance(model,dict) and model_bytes==compiler.render_model_markdown(model).encode('utf-8'),
                'canonical Source-derived TestModel Markdown required')
    else:
        parsed=compiler.decimal_integer.loads(model_bytes)
        require(model is None or model==parsed,'TestModel content mismatch')
        model=parsed
    vectors=compiler.decimal_integer.loads(vectors_bytes)
    compiler.validate_queue(q,model,vectors,model_bytes,vectors_bytes)
    cases=compiler.expand_cases(model,vectors)
    refs={c['id']:c['source_tce'] for c in cases}
    require(len(refs)==len(cases),'duplicate derived vector ID')
    for entry in q['items']:
        require(refs.get(entry['vector_ref'])==entry['model_ref'],
                'Queue model_ref does not match actual vector oracle')
    evidence_dir=Path(evidence_root).resolve(strict=True)
    require(evidence_dir.is_dir(),'script-owned Green evidence directory missing')
    items=q['items']
    targets=report_ids(model,items,binding_path,technologies)
    verified={}
    seen_not_done=False
    for index,item in enumerate(items):
        if item['status']!='done':
            seen_not_done=True
            continue
        require(not seen_not_done,'Queue done items must be an ordered prefix')
        ref=item.get('evidence_ref')
        require(isinstance(ref,str) and ref,'done Queue item lacks evidence_ref')
        path=cat_queue.resolve_evidence(ref, evidence_root)
        raw=path.read_bytes()
        try:receipt=json.loads(raw)
        except (ValueError,TypeError) as exc:raise Blocked('Green evidence is not JSON') from exc
        require(isinstance(receipt,dict) and receipt.get('schema')=='cat-flow-evidence/v1',
                'wrong Green evidence schema')
        require(receipt.get('work_id')==work_id and receipt.get('stage')=='green'
                and receipt.get('verdict')=='passed',
                'Green evidence does not prove passed work stage')
        if ref.startswith(cat_queue.WORK_EVIDENCE):
            require(path.stem == receipt.get('check_id'), 'Work receipt name differs from its Check ID')
        previous=deepcopy(q)
        for n,entry in enumerate(previous['items']):
            if n<index:continue
            entry['status']='current' if n==index else 'pending'
            entry['evidence_ref']=None
        ctx=receipt.get('queue_context') or {}
        require(ctx.get('current_item_id')==item['id'] and
                ctx.get('sha256')==sha(json_bytes(previous)),
                'Green evidence does not match Queue pre-transition content')
        verify_target(receipt,targets[item['id']],evidence_dir)
        verify_generated(receipt,generated_identity(model,vectors,item,binding_path,technologies))
        verified.setdefault(item['model_ref'],[]).append(
            str(path)+'#sha256='+hashlib.sha256(raw).hexdigest())
    return verified


def work_test_model(wpath,w):
    conf=w['compilation']
    path=Path(compilation_path(wpath,w,conf,'model',True))
    if not compiler.is_markdown_model(path):
        return read_json(path)
    # Markdown TestModel is a canonical rendering, not an alternate parser.
    # Reconstruct it from exactly the same Source inventory as the Compiler.
    model=compiler.load(compilation_path(wpath,w,conf,'process',True),
                        compilation_pi_paths(wpath,w,conf,True),
                        compilation_tce_paths(wpath,w,conf,True),
                        compilation_path(wpath,w,conf,'domain_rule',True) if conf.get('domain_rule') else None,
                        False, common_rules=compilation_paths(wpath,w,conf,'common_rules','common_rule',True),
                        domain_specs=compilation_paths(wpath,w,conf,'domain_specs','domain_spec',True),
                        allow_partial=conf.get('allow_partial',True))
    require(path.read_bytes()==compiler.render_model_markdown(model).encode('utf-8'),
            'stale TestModel Markdown')
    return model


def current_tdd_target(wpath,w):
    conf=w['compilation']
    _, queue=cat_queue.load(compilation_path(wpath,w,conf,'queue',True))
    item=cat_queue.current(queue)
    require(item is not None, 'named TDD check requires current Queue item')
    model=work_test_model(wpath,w)
    targets=report_ids(model,[item],compilation_path(wpath,w,conf,'binding',True),w.get('technologies',[]))
    return targets[item['id']]


def current_tdd_generated(wpath,w):
    conf=w['compilation']
    for key in ('vectors','tests_output'):
        require(conf.get(key), 'canonical TDD requires compilation.'+key)
    queue_path=Path(compilation_path(wpath,w,conf,'queue',True))
    model_path=Path(compilation_path(wpath,w,conf,'model',True))
    vectors_path=Path(compilation_path(wpath,w,conf,'vectors',True))
    model=work_test_model(wpath,w)
    vectors=compiler.decimal_integer.loads(vectors_path.read_bytes())
    _,queue=cat_queue.load(queue_path)
    item=compiler.validate_queue(queue,model,vectors,model_path.read_bytes(),vectors_path.read_bytes())
    require(item is not None,'canonical TDD requires current Queue item')
    identity=generated_identity(model,vectors,item,
               compilation_path(wpath,w,conf,'binding',True),w.get('technologies',[]))
    test=Path(compilation_path(wpath,w,conf,'tests_output',True))
    require(sha(test.read_bytes())==identity['test_sha256'],
            'current generated test differs from canonical Queue vector')
    return test,identity


def regression_inputs(wpath,w):
    conf=w['compilation']
    return {key: {'path':str(path),'sha256':sha(path.read_bytes())}
            for key in ('model','vectors','queue','binding','tests_output')
            for path in (Path(compilation_path(wpath,w,conf,key,True)),)}


def regression_report_ids(model,vectors,binding,renderer):
    identities=[x['id'] for x in vectors['cases']]
    targets=getattr(renderer,'selected_report_ids',None)
    require(callable(targets),'selected renderer does not expose full-selection report identities')
    targets=targets(model,binding,identities)
    require(len(targets)==len(identities) and all(isinstance(x,str) and x for x in targets)
            and len(set(targets))==len(targets),'invalid full-selection report identities')
    return targets


def queue_state_work(wpath,w,evidence_path):
    conf=w.get('compilation') or {}
    require(conf.get('queue'),'queue-state requires Compilation Queue')
    qpath=Path(compilation_path(wpath,w,conf,'queue',True))
    allowed=wpath.parent/'.cat-flow'/'evidence'
    ref = str(evidence_path)
    receipt_path = cat_queue.resolve_evidence(
        ref if ref.startswith(cat_queue.WORK_EVIDENCE) else str(Path(ref).absolute()), allowed)
    if conf.get('binding'):
        # Refuse an incorrectly named report before mutating a formal Queue.
        target=current_tdd_target(wpath,w)
        receipt=read_json(receipt_path)
        verify_target(receipt,target,allowed)
        _, expected=current_tdd_generated(wpath,w)
        verify_generated(receipt,expected)
    result=cat_queue.done_from_green(
        qpath,receipt_path,
        expected_work_id=w['id'],allowed_evidence_root=allowed)
    result.update(queue=str(qpath),
                  next_stage='tests' if result['outcome']=='next-item' else ('regression' if conf.get('binding') else 'implementation-conformance'))
    return result
