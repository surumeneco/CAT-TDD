#!/usr/bin/env python3
"""Deterministic rule-level verifier dispatch with traceable, bounded evidence.

No verifier registration or author-supplied result alone constitutes a pass.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from catlib import semantic_types
from catlib.semantic_rules import explicit_process_targets

SCHEMA='cat-verifier-registry/v1'
OPERATORS={'eq','ne','present','absent','contains','length'}
PATH=re.compile(r'[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*|\[[0-9]+\])*')
MISSING=object()

class VerifierError(ValueError):
    pass

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def resolve(root,name):
    if not isinstance(name,str) or not name or chr(0) in name:
        raise VerifierError('invalid verifier fixture path')
    relative=Path(name)
    if relative.is_absolute() or '..' in relative.parts or relative==Path('.'):
        raise VerifierError('verifier path must be relative and cannot traverse parents')
    root=Path(root).resolve(strict=True)
    # Resolve the symbolic path only after proving every original component
    # is a normal directory or file. An in-root symlink is not trusted even
    # if the target file would have exactly the same SHA256.
    candidate=root
    for component in relative.parts:
        candidate=candidate/component
        if candidate.is_symlink():
            raise VerifierError('verifier path contains symlink')
    target=candidate.resolve(strict=True)
    if target==root or root not in target.parents:
        raise VerifierError('verifier path outside registry directory')
    if not target.is_file() or target.is_symlink():
        raise VerifierError('verifier source is not a regular file')
    return target

def value_at(obj,path):
    if not isinstance(path,str) or not PATH.fullmatch(path):
        raise VerifierError('invalid assertion path')
    for segment in re.findall(r'[A-Za-z_][A-Za-z0-9_-]*|\[[0-9]+\]',path):
        if segment.startswith('['):
            index=int(segment[1:-1])
            obj=obj[index] if isinstance(obj,list) and index<len(obj) else MISSING
        else:
            obj=obj.get(segment,MISSING) if isinstance(obj,dict) else MISSING
        if obj is MISSING:break
    return obj

def assertion(assertion_,observed):
    if not isinstance(assertion_,dict) or set(assertion_)-{'id','path','op','expected'}:
        raise VerifierError('invalid assertion object')
    aid=assertion_.get('id')
    op=assertion_.get('op')
    if not isinstance(aid,str) or not aid or op not in OPERATORS:
        raise VerifierError('invalid assertion id/operator')
    actual=value_at(observed,assertion_.get('path'))
    if op in ('eq','ne','contains','length') and 'expected' not in assertion_:
        raise VerifierError('assertion expected value missing')
    expected=assertion_.get('expected')
    if op=='present':ok=actual is not MISSING
    elif op=='absent':ok=actual is MISSING
    elif actual is MISSING:ok=False
    elif op=='eq':ok=semantic_types.same(actual,expected)
    elif op=='ne':ok=not semantic_types.same(actual,expected)
    elif op=='contains':
        ok=isinstance(actual,list) and any(semantic_types.same(v,expected) for v in actual)
    elif op=='length':
        ok=type(expected) is int and isinstance(actual,(dict,list,str)) and len(actual)==expected
    else:raise VerifierError('invalid operator')
    return {'id':aid,'status':'passed' if ok else 'failed','path':assertion_['path'],
            'op':op,'expected':expected,'actual':{'missing':True} if actual is MISSING else actual}

def _run(entry,root,fixture,fixture_sha):
    runner=entry.get('runner')
    if not runner:
        return None,'not-run','verifier has no registered runner'
    if not isinstance(runner,dict) or set(runner)!={'type','path','sha256'}:
        raise VerifierError('runner identity requires type/path/sha256')
    if runner['type']!='python-json-v1':
        raise VerifierError('unsupported verifier runtime')
    script=resolve(root,runner['path'])
    if digest(script.read_bytes())!=runner['sha256']:
        raise VerifierError('verifier runner hash mismatch')
    try:
        completed=subprocess.run([sys.executable,'-I',str(script),str(fixture)],
                                 cwd=root,capture_output=True,text=True,check=False,timeout=60)
    except subprocess.TimeoutExpired:
        return None,'failed','verifier runner timeout'
    if completed.returncode!=0:
        return None,'failed','verifier runner nonzero exit '+str(completed.returncode)
    try:result=json.loads(completed.stdout)
    except (ValueError,TypeError):
        return None,'failed','verifier runner did not produce JSON evidence'
    if not isinstance(result,dict) or set(result)!={'schema','rule_id','subject','fixture_sha256','observed'}:
        raise VerifierError('verifier runner output schema invalid')
    if result['schema']!='cat-verifier-observation/v1' or result['rule_id']!=entry['rule_id'] or result['subject']!=entry['subject'] or result['fixture_sha256']!=fixture_sha:
        raise VerifierError('verifier runner output identity mismatch')
    return result['observed'],'passed','runner executed against fixed fixture'

def evaluate(model_file,registry_file,*,phase='all'):
    if phase not in ('all','model'):raise VerifierError('invalid verification phase')
    model_file=Path(model_file).resolve(strict=True)
    registry_file=Path(registry_file).resolve(strict=True)
    root=registry_file.parent
    model_bytes=model_file.read_bytes()
    model=json.loads(model_bytes)
    registry=read_json(registry_file)
    if not isinstance(registry,dict) or registry.get('schema')!=SCHEMA:
        raise VerifierError('registry schema mismatch')
    if registry.get('model_sha256')!=digest(model_bytes):
        raise VerifierError('model/registry hash mismatch')
    entries=registry.get('entries')
    if not isinstance(entries,list):
        raise VerifierError('registry entries must be a list')
    # The registry's model hash binds the bytes, not the uniqueness or
    # authenticity of the model inventory. A re-hashed malformed model must
    # never collapse two distinct normative obligations into one rule ID.
    def unique_inventory(items,label):
        if not isinstance(items,list):
            raise VerifierError(label+' inventory must be a list')
        found={}
        for item in items:
            if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not item['id']:
                raise VerifierError(label+' inventory ID missing')
            if item['id'] in found:
                raise VerifierError('duplicate '+label+' ID '+item['id'])
            found[item['id']]=item
        return found
    rules=unique_inventory(model.get('rule_obligations',[]),'normative rule')
    docs=unique_inventory(model.get('normative_rule_inputs',[]),'normative source')
    records=model.get('source_records')
    if records is not None:
        recorded=unique_inventory(records,'source record')
        for source_id,doc in docs.items():
            if source_id not in recorded or recorded[source_id].get('sha256')!=doc.get('sha256'):
                raise VerifierError('source record hash mismatch for '+source_id)
            if recorded[source_id].get('kind')!=doc.get('kind'):
                raise VerifierError('source record kind mismatch for '+source_id)
    not_applicable={}
    for rid,rule in rules.items():
        source_id=rule.get('source_artifact')
        if source_id not in docs:
            raise VerifierError('unbound normative rule source '+rid)
        source=docs[source_id]
        responsibility=rule.get('responsibility','model')
        if responsibility not in ('model','domain-conformance'):
            raise VerifierError('unknown Rule responsibility '+rid)
        if responsibility=='domain-conformance' and (
                source.get('kind')!='domain-spec'
                or str(rule.get('requirement','')).startswith('@cat:')
                or str(rule.get('verification_contract','')).startswith('cat:intrinsic-model/')):
            raise VerifierError('invalid domain-conformance responsibility '+rid)
        # A Registry with a rehashed Model is only internal consistency
        # evidence. Check the Rule's own provenance, including applicable
        # Source-bound Process scopes, before evaluating even a test fixture.
        # Do not exempt free-text / unscoped Rules from provenance checks.
        # Registry SHA and model SHA are not an independent Source proof, but
        # every Rule obligation must at least bind its owning Source record
        # before fixture execution and Rule fingerprinting.
        if rule.get('source_sha256')!=source.get('sha256'):
            raise VerifierError('normative rule source SHA mismatch for '+rid)
        if rule.get('source_kind')!=source.get('kind'):
            raise VerifierError('normative rule source kind mismatch for '+rid)
        declaring_process=source.get('process')
        evaluated_process=model.get('process')
        # A verifier result cannot be borrowed across Source Process scopes,
        # even when a free-text Rule has no explicit target list. Preserve the
        # legacy synthetic fixture format when *both* Process fields are absent;
        # a partially declared or conflicting scope is never sufficient.
        if declaring_process is not None or evaluated_process is not None:
            if (not isinstance(declaring_process,str) or not declaring_process
                or not isinstance(evaluated_process,str) or not evaluated_process
                or (evaluated_process != declaring_process
                    and not evaluated_process.startswith(declaring_process+'.'))):
                raise VerifierError('normative rule Process scope mismatch (scope binding) for '+rid)
        if isinstance(declaring_process,str) and declaring_process:
            targets=explicit_process_targets(rule.get('condition'),declaring_process)
            if targets is not None:
                expected={'schema':'cat-rule-explicit-process-scope/v1',
                          'targets':list(targets),
                          'evaluated_process':model.get('process'),
                          'source_sha256':source.get('sha256')}
                if (rule.get('scope_binding')!=expected or
                    rule.get('source_sha256')!=source.get('sha256') or
                    rule.get('verification_status')!=
                    ('unverified' if model.get('process') in targets else 'not-applicable')):
                    raise VerifierError('applicable rule scope binding invalid for '+rid)
            elif rule.get('scope_binding') is not None:
                raise VerifierError('unsupported normative rule scope binding for '+rid)
        if rule.get('verification_status')!='not-applicable':
            continue
        # Only a traceable, syntactically unambiguous Process exclusion may
        # suppress a verifier obligation. This verifies the Model's internal
        # source binding; independent Source-to-Model verification is separate.
        scope=rule.get('scope_binding')
        source=docs[source_id]
        condition=rule.get('condition')
        targets=[part.strip() for part in condition.split(';')] if isinstance(condition,str) else []
        declaring_process=source.get('process')
        evaluated_process=model.get('process')
        def in_declaring_tree(process):
            return (isinstance(declaring_process,str) and bool(declaring_process)
                    and isinstance(process,str) and
                    (process==declaring_process or process.startswith(declaring_process+'.')))
        if (not isinstance(scope,dict)
            or set(scope)!={'schema','targets','evaluated_process','source_sha256'}
            or scope.get('schema')!='cat-rule-explicit-process-scope/v1'
            or not isinstance(model.get('process'),str)
            or scope['evaluated_process']!=model['process']
            or scope['source_sha256']!=source.get('sha256')
            or rule.get('source_sha256')!=source.get('sha256')
            or not targets or any(not re.fullmatch(r'[^\W\d][\w-]*(?:\.[^\W\d][\w-]*)+',target,re.UNICODE)
                                  for target in targets)
            # The original Source-bound scope grammar only permits descendants
            # of its declaring Process. Internal Model/Registry hashes alone
            # cannot justify a Rule exemption for a foreign Process.
            or not in_declaring_tree(evaluated_process)
            or not all(in_declaring_tree(target) for target in targets)
            or scope['targets']!=targets or model['process'] in targets):
            raise VerifierError('not-applicable scope binding invalid for '+rid)
        not_applicable[rid]={
            'rule_id':rid,'source_artifact':source_id,
            'source_sha256':source['sha256'],
            'status':'not-applicable','normative_status':'not-applicable',
            'reason':'source-bound Process target list excludes evaluated Process',
            'scope_binding':scope,'verification_scope':'explicit-process-scope-only',
            'normative_rule_sha256':digest(json.dumps(rule,sort_keys=True,ensure_ascii=False).encode('utf-8')),
        }
    deferred={rid for rid,rule in rules.items()
              if phase=='model' and rule.get('responsibility')=='domain-conformance'
              and rid not in not_applicable}
    def deferred_result(rid):
        rule=rules[rid]
        return {'rule_id':rid,'source_artifact':rule['source_artifact'],
                'source_sha256':rule['source_sha256'],'scope_binding':rule.get('scope_binding'),
                'status':'not-run','normative_status':'inconclusive',
                'verification_scope':'domain-conformance-deferred',
                'reason':'domain conformance belongs to implementation verification'}
    seen=set();out=[]
    for e in entries:
        if not isinstance(e,dict) or not {'rule_id','source_artifact','source_sha256','subject','verifier_id','fixture','assertions'}<=set(e):
            raise VerifierError('malformed registry entry')
        rid=e['rule_id']
        if rid in seen or rid not in rules:
            raise VerifierError('duplicate/unknown rule '+str(rid))
        seen.add(rid)
        rule=rules[rid]
        if rid in not_applicable:
            raise VerifierError('cannot register verifier for not-applicable rule '+rid)
        source=docs.get(e['source_artifact'])
        if rule['source_artifact']!=e['source_artifact'] or source is None or source['sha256']!=e['source_sha256']:
            raise VerifierError('rule/source hash mismatch '+rid)
        subject=e['subject']
        # The subject is an observation identity label, not a proof of
        # responsibility. Source ID/hash/Process scope and the runner's
        # exact observation identity are checked separately. Free text
        # and a fixed list of technologies cannot establish equivalence.
        if (not isinstance(subject,str) or not subject.strip()
                or not isinstance(e['verifier_id'],str) or not e['verifier_id'].strip()):
            raise VerifierError('invalid verifier identity label')
        if rid in deferred:
            out.append(deferred_result(rid));continue
        fixture=e['fixture']
        if not isinstance(fixture,dict) or set(fixture)!={'path','sha256'}:
            raise VerifierError('fixture must bind path and SHA256')
        path=resolve(root,fixture['path'])
        fixture_bytes=path.read_bytes()
        if digest(fixture_bytes)!=fixture['sha256']:
            raise VerifierError('fixture hash mismatch '+rid)
        assertions=e['assertions']
        if not isinstance(assertions,list) or not assertions:
            raise VerifierError('each rule requires one or more assertions')
        aids=[a.get('id') for a in assertions]
        if len(aids)!=len(set(aids)):
            raise VerifierError('duplicate assertion ID')
        if 'runner' in e:
            observed,state,reason=_run(e,root,path,fixture['sha256'])
        else:
            # A fixture is authored input, not independently observed evidence.
            # Even static/structural rules need an executable, pinned verifier.
            observed,state,reason=None,'not-run','verifier requires an executable, hash-bound runner'
        checks=[assertion(a,observed) for a in assertions] if state=='passed' else []
        if state=='passed' and any(c['status']=='failed' for c in checks):
            state,reason='failed','one or more deterministic assertions failed'
        out.append({'rule_id':rid,'source_artifact':rule['source_artifact'],'subject':subject,
                    'source_sha256':source['sha256'],
                    'scope_binding':rule.get('scope_binding'),
                    'normative_rule_sha256':digest(json.dumps(rule,sort_keys=True,ensure_ascii=False).encode('utf-8')),
                    'verifier_id':e['verifier_id'],'status':state,'reason':reason,
                    # Asserted fixture observations are not a semantic proof
                    # of the normative Requirement (nor independent runtime fact).
                    'normative_status':'inconclusive',
                    'verification_scope':'fixture-assertions-only',
                    'fixture_sha256':fixture['sha256'],
                    'runner_sha256':e.get('runner',{}).get('sha256'),
                    'checks':checks})
    for rid in sorted(set(rules)-seen):
        if rid in not_applicable:
            out.append(not_applicable[rid])
        elif rid in deferred:
            out.append(deferred_result(rid))
        else:
            obligation=rules[rid]
            source=docs[obligation['source_artifact']]
            out.append({'rule_id':rid,'source_artifact':obligation['source_artifact'],
                        'source_sha256':source['sha256'],
                        'scope_binding':obligation.get('scope_binding'),
                        'normative_rule_sha256':digest(json.dumps(obligation,sort_keys=True,ensure_ascii=False).encode('utf-8')),
                        'status':'not-run','reason':'no registered verifier for normative rule'})
    statuses=[e['status'] for e in out if e['status']!='not-applicable' and e['rule_id'] not in deferred]
    if 'failed' in statuses:status='failed'
    elif 'not-run' in statuses:status='inconclusive'
    elif statuses and all(s=='passed' for s in statuses):status='passed'
    else:status='inconclusive'
    return {'schema':'cat-verifier-result/v1','status':status,
            **({'evaluation_phase':'model'} if phase=='model' else {}),
            # The status above is only the fixture assertion verdict.
            # No arbitrary runner/registry can prove source-text equivalence.
            'normative_status':'inconclusive',
            'verification_scope':'fixture-assertions-only',
            'model_sha256':digest(model_bytes),
            'registry_sha256':digest(registry_file.read_bytes()),
            'results':out}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',required=True)
    p.add_argument('--registry',required=True)
    p.add_argument('--output',required=True)
    args=p.parse_args(argv)
    try:
        result=evaluate(args.model,args.registry)
        dest=Path(args.output)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2,default=str)+'\n',encoding='utf-8')
        print(json.dumps({'status':result['status'],'result':str(dest)},ensure_ascii=False))
        return 2 if result['status']=='failed' else 0
    except (VerifierError,ValueError,OSError,KeyError) as exc:
        print(json.dumps({'status':'blocked','error':str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2

if __name__=='__main__':
    raise SystemExit(main())
