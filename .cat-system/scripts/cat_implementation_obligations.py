#!/usr/bin/env python3
"""Generate traceable implementation-conformance obligations from confirmed CAT semantics."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from cat_compile_v2 import Blocked, load, read_artifact
from catlib import semantic_transition_relation


def item(identifier, category, source_ref, method):
    return {
        'id': identifier,
        'category': category,
        'source_ref': source_ref,
        'method': method,
        'status': 'not-run',
        'reason': 'verification evidence not collected',
        'limitation': 'verification has not yet established this obligation',
    }


def generate(process_path, pi_path, tce_paths, domain_path=None, technologies=(),
             common_rules=(), domain_specs=()):
    # Do not skip declared normative inputs, and never infer closed coverage
    # from a partially specified or open-world Process.
    model = load(process_path, pi_path, tce_paths, domain_path,
                 common_rules=common_rules, domain_specs=domain_specs,
                 allow_draft=False, allow_partial=True)
    pf, process = read_artifact(process_path, 'process', False)
    pi_paths=list(pi_path) if isinstance(pi_path,(list,tuple)) else [pi_path]
    pi_docs=[read_artifact(path, 'pi', False) for path in pi_paths]
    obligations = []
    # Alternative frames are source-to-model correspondence metadata.
    # They are NOT independent runtime reachability obligations.
    model_outcome_frames = []

    for pif,pi in pi_docs:
        operations = pi.get('operations', [])
        if operations:
            for op in operations:
                obligations.append(item(
                    'interface.' + op['id'], 'interface',
                    pif['id'] + '#' + op['id'],
                    'technology-inspector:public-interface',
                ))
        else:
            obligations.append(item(
                'interface.boundary.' + pif['id'], 'interface',
                pif['id'], 'technology-inspector:public-interface',
            ))

    capabilities = list(process.get('observations', [])) + list(process.get('actions', []))
    for cap in capabilities:
        obligations.append(item(
            'capability.' + cap['id'],
            'capability',
            pf['id'] + '#' + cap['id'],
            'technology-inspector:capability',
        ))
    obligations.append(item(
        'capability.closed-set',
        'capability',
        pf['id'],
        'technology-inspector:capability-closed-set',
    ))

    for rule in model['rules']:
        source = rule.get('source_artifact') or pf['id']
        # TCE behavior and allowed-set membership belong to the canonical
        # selected-vector execution evidence, not a second implementation
        # obligation. Preserve the Source-to-Model frame correspondence.
        for n, _ in enumerate(rule['allowed'], 1):
            model_outcome_frames.append({
                'rule_id': rule['id'],
                'outcome': n,
                'source_ref': source + '#' + rule['id'] + ':outcome:' + str(n),
                'semantic_role': 'source-to-model-frame-correspondence',
            })

    for pif,pi in pi_docs:
        boundary=pi.get('boundary')
        peers=boundary.get('peers',[boundary['peer']]) if boundary else [None]
        for peer in peers:
            obligations.append(item(
                'cross-process.boundary.' + pif['id'] + ('.'+peer if peer else ''),
                'cross-process',
                pif['id'] + (('#'+peer) if peer else ''),
                'integration-contract',
            ))

    # These rules have meaning independent of TCE tests; preserve each as a
    # first-class implementation obligation with source attribution.
    for rule in model.get('rule_obligations',[]):
        # An explicit source-bound exclusion is a verified lack of obligation
        # for this Process, not an outstanding runtime Rule check. Keep the
        # original Rule and its evidence in TestModel; do not silently discard
        # it from the normative inventory.
        if rule.get('verification_status')=='not-applicable':
            continue
        obligations.append(item(
            'normative-rule.' + rule['id'], 'domain',
            rule['source_artifact']+'#'+rule['id'],
            'normative-rule-verifier',
        ))
        if rule.get('responsibility')=='domain-conformance':
            obligations[-1]['responsibility']='domain-conformance'

    # DomainRule definitions are expressions in the Source/Model relation,
    # not required runtime functions. The existing semantic-map obligation
    # covers their correspondence; TCE-derived tests own observed behavior.
    # Independent normative CommonRule/DomainSpec obligations above remain.
    obligations.append(item(
        'domain.semantic-map',
        'domain',
        pf['id'],
        'model-conformance',
    ))

    techs = sorted(set(technologies))
    if techs:
        for tech in techs:
            safe = ''.join(ch if ch.isalnum() else '-' for ch in tech).strip('-').lower()
            obligations.append(item(
                'implementation-constraint.' + (safe or 'technology'),
                'implementation-constraint',
                'technology:' + tech,
                'technology-skill:' + tech,
            ))
    else:
        obligations.append(item(
            'implementation-constraint.none-declared',
            'implementation-constraint',
            'technology:none-declared',
            'project-constraint-review',
        ))

    identifiers=[x['id'] for x in obligations]
    if len(identifiers)!=len(set(identifiers)):
        raise Blocked('duplicate implementation obligation ID')
    source_records = model.get('source_records', [])
    return {
        'schema': 'cat-implementation-obligations/v1',
        'process': model['process'],
        'source_sha256': {x['id']: x['sha256'] for x in source_records},
        'model_semantic_authority': model.get('semantic_authority'),
        'model_status': model.get('status'),
        'unresolved_rule_ids': sorted(set(model.get('unverified_rule_ids',[]))
                                      | set(model.get('unverified_domain_rule_ids',[]))),
        # A source-bound Model proof is not a runtime implementation effect.
        'unresolved_effect_ids': model.get('unverified_effect_ids',[]),
        # Script-owned, source-digest-bound structural proofs. Observed runner
        # assertions are separate evidence and cannot self-promote free text.
        'intrinsic_rule_proofs': model.get('intrinsic_rule_proofs',[]),
        'model_outcome_frames': model_outcome_frames,
        'items': obligations,
    }



def aggregate(document, queue=None, technology_results=(), model_conformance=None,
              rule_verification=None, verified_green=None, verified_boundary=None):
    """Evaluate non-TCE obligations; legacy receipt aggregation is for historical documents only."""
    result=json.loads(json.dumps(document))
    items=result.get('items',[])
    # The caller must verify model/vectors hashes, pre-transition Queue SHA and
    # the script-owned Green receipt before passing this evidence map.
    done_by_rule=verified_green or {}
    tech=list(technology_results or [])
    tech_pass=bool(tech) and all(x.get('status')=='passed' for x in tech)
    model_pass=bool(model_conformance and model_conformance.get('status')=='passed')
    model_evidence=(model_conformance or {}).get('evidence','')
    for ob in items:
        method=ob.get('method','')
        source=ob.get('source_ref','')
        evidence=[]
        limitation=''
        if method=='normative-rule-verifier':
            source_artifact,rid=(source.split('#',1)+[''])[:2]
            source_hash=result.get('source_sha256',{}).get(source_artifact)
            proofs=[p for p in result.get('intrinsic_rule_proofs',[])
                    if p.get('rule_id')==rid
                    and p.get('source_artifact')==source_artifact
                    and p.get('source_sha256')==source_hash
                    and p.get('proof_method')=='cat:intrinsic-model/v1'
                    and p.get('verification_contract')=='cat:intrinsic-model/v1'
                    and (p.get('scope')=='assembled-process'
                         or (p.get('requirement')=='@cat:declared-outcome-output-presence/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('fresh-output ')
                             and len(p['scope'].split(' '))==5
                             and all(p['scope'].split(' ')))
                         or (p.get('requirement')=='@cat:all-trigger-state-equality-preservation/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('initial-state-equality ')
                             and len(p['scope'].split(' '))==3
                             and all(p['scope'].split(' ')))
                         or (p.get('requirement')=='@cat:finite-state-guard-invariant/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('initial-state-relation '))
                         or semantic_transition_relation.matches(p.get('requirement'),p.get('scope'))
                         or (p.get('requirement')=='@cat:trigger-observation-relation/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('observation-relation ')))
                    and p.get('status')=='passed']
            observed=next((r for r in (rule_verification or {}).get('results',[])
                           if r.get('rule_id')==rid and r.get('source_artifact')==source_artifact),None)
            # An actually evaluated, source-bound verifier receipt can refute
            # its *own submitted evidence*. It cannot refute a free-text Rule.
            # Do not downgrade failed runner/assertion evidence to the same
            # inconclusive verdict as a successfully executed but non-normative
            # fixture. The formal Work caller runs the pinned registry/runner;
            # this aggregator must not infer failure from a bare status claim.
            receipt=rule_verification or {}
            bound_failure=(source_hash and observed and observed.get('status')=='failed'
                           and receipt.get('schema')=='cat-verifier-result/v1'
                           and all(isinstance(receipt.get(key),str)
                                   and len(receipt[key])==64
                                   and all(ch in '0123456789abcdef' for ch in receipt[key])
                                   for key in ('model_sha256','registry_sha256'))
                           and isinstance(observed.get('fixture_sha256'),str))
            if bound_failure:
                ob.update(status='failed',
                          evidence='cat-verifier-result/v1:'+receipt['registry_sha256']+':'+rid,
                          reason='registered verifier fixture/runner failed; normative meaning remains unproved')
                limitation='failed fixture/runner evidence does not disprove the source Rule'
            elif (model_pass and source_hash and len(proofs)==1
                  and ob.get('responsibility')!='domain-conformance'):
                ob.update(status='passed',evidence='cat:intrinsic-model/v1:'+rid)
                ob.pop('reason',None)
                limitation='source-bound model predicate only; no external implementation effect is proved'
            else:
                detail=('runner observation passed but normative predicate equivalence is unproved'
                        if observed and observed.get('status')=='passed'
                        else 'missing or non-passing source-bound rule verification')
                ob.update(status='inconclusive',reason=detail)
                ob.pop('evidence',None)
                limitation='fixture/runner evidence cannot discharge free-text semantics without a source-bound proof'
        elif method in ('generated-test','generated-test-allowed-set'):
            # Historical reports only. Current skeleton generation never
            # emits these methods, and the final Gate rechecks that skeleton.
            rule=source.split('#',1)[1] if '#' in source else ''
            evidence=done_by_rule.get(rule,[])
            if evidence and (method=='generated-test' or model_pass):
                proof=';'.join(sorted(set(evidence)))
                if method=='generated-test-allowed-set':
                    proof+=';'+(model_evidence or 'model-conformance')
                ob.update(status='passed',evidence=proof)
                ob.pop('reason',None)
                limitation=('observed output was a member of the declared allowed set for a selected vector; '
                            'neither every alternative being reached nor all executions is proved'
                            if method=='generated-test-allowed-set' else
                            'finite deterministic selected-vector evidence; not a general proof over all executions')
            else:
                detail=('independent source-to-model conformance and a verified selected-vector Green required'
                        if method=='generated-test-allowed-set' else
                        'no completed Queue evidence for referenced TestModel rule')
                ob.update(status='inconclusive',reason=detail)
                ob.pop('evidence',None)
                limitation='absence of an outcome observation is not a proof of impossibility or a reachability requirement'
        elif method=='generated-test-frame':
            # Historical v1 skeletons must not self-upgrade each alternative
            # to a separate observed/reachable outcome on rule-level Green.
            ob.update(status='inconclusive',
                      reason='legacy per-outcome invariant cannot be discharged by rule-level Green')
            ob.pop('evidence',None)
            limitation='alternative frame source mapping belongs to Model Conformance; occurrence was not established'
        elif method.startswith('technology-inspector:'):
            # A global inspector success is not proof that this particular
            # interface/capability was inspected. Require explicit coverage.
            matched=[x for x in tech if x.get('status')=='passed'
                     and ob['id'] in x.get('covered_obligation_ids',[])]
            if matched:
                ob.update(status='passed',evidence=';'.join('technology-inspector:'+x.get('technology','unknown')
                                                         for x in matched))
                ob.pop('reason',None)
                limitation='proof is limited to the explicitly named inspector obligation and current source state'
            else:
                ob.update(status='inconclusive',reason='technology inspection did not cover this specific obligation')
                ob.pop('evidence',None)
                limitation='generic inspector success does not establish the public interface/capability'
        elif method=='model-conformance':
            if model_pass:
                ob.update(status='passed',evidence=model_evidence or 'model-conformance')
                ob.pop('reason',None)
                limitation='proves semantic mapping/domain relation, not arbitrary runtime implementation behavior'
            else:
                ob.update(status='inconclusive',reason='model-conformance evidence is absent or non-passing')
                ob.pop('evidence',None)
                limitation='semantic mapping cannot substitute for implementation evidence'
        elif method=='deterministic-domain-verifier':
            # Historical skeletons are not upgraded to passed. The current
            # Gate independently requires regeneration of the skeleton.
            ob.update(status='inconclusive',reason='legacy per-definition obligation requires skeleton regeneration')
            ob.pop('evidence',None)
            limitation='DomainRule expression correspondence belongs to Model Conformance; TCE owns observed behavior'
        elif method=='integration-contract':
            # Only cat_flow's fresh independent runtime evaluator supplies this
            # parameter. A submitted trace, Queue flag or inspector result is
            # never sufficient to discharge a boundary obligation.
            if (verified_boundary and verified_boundary.get('status')=='passed'
                    and ob['id'] in verified_boundary.get('covered_obligation_ids',[])):
                ob.update(status='passed',evidence='live-runtime-boundary:'+ob['id'])
                ob.pop('reason',None)
                limitation=verified_boundary['limitation']
            else:
                ob.update(status='inconclusive',reason='independent cross-process runtime evidence required')
                ob.pop('evidence',None)
                limitation='model/technology inspection is not remote integration evidence'
        elif method.startswith('technology-skill:'):
            tech_name=method.split(':',1)[1]
            # An Inspector may only have checked PI symbols/capabilities. A
            # globally passing result does not also prove technology rules.
            matched=[x for x in tech if x.get('technology')==tech_name
                     and x.get('status')=='passed'
                     and ob['id'] in x.get('covered_obligation_ids',[])]
            if matched:
                ob.update(status='passed',evidence='technology-inspector:'+tech_name)
                ob.pop('reason',None)
                limitation='bounded to the explicitly covered implementation constraint'
            else:
                ob.update(status='inconclusive',reason='no passing deterministic inspector explicitly covered this technology constraint')
                ob.pop('evidence',None)
                limitation='a technology Inspector pass on another obligation does not prove this constraint'
        else:
            ob.update(status='inconclusive',reason='verification method has no deterministic aggregator')
            ob.pop('evidence',None)
            limitation='requires an explicit deterministic verifier or conditional reviewer'
        ob['limitation']=limitation
    result['evaluation']='deterministic-aggregate/v1'
    return result

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('process')
    ap.add_argument('pi')
    ap.add_argument('tce', nargs='+')
    ap.add_argument('--domain-rule')
    ap.add_argument('--pi-extra', action='append', default=[])
    ap.add_argument('--common-rule', action='append', default=[])
    ap.add_argument('--domain-spec', action='append', default=[])
    ap.add_argument('--technology', action='append', default=[])
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    try:
        result = generate(args.process, [args.pi,*args.pi_extra], args.tce, args.domain_rule,
                          args.technology,args.common_rule,args.domain_spec)
        content = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + '\n'
        path = Path(args.output)
        if args.check:
            if not path.is_file() or path.read_text(encoding='utf-8') != content:
                raise Blocked('implementation obligations differ or are missing')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        print(json.dumps({'status': 'passed', 'output': str(path), 'items': len(result['items'])},
                         ensure_ascii=False, sort_keys=True))
        return 0
    except (Blocked, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False), file=__import__('sys').stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
